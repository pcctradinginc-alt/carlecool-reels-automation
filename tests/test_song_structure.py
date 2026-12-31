"""Sync V4 phase 2: song events, the owner's markers and the cut rules on them (docs/sync-v4.md)."""
import json
import random
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np
import pytest

from carlecool import analysis, cinematic, direction, render, song_markers, song_structure as ss, storytelling, validation
from carlecool.cinematic import Shot
from test_sync_v4 import _clip, needs_ffmpeg

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import structure_sweep  # noqa: E402

LIMITS = {name: json.loads(Path(f"directors/{name}.json").read_text(encoding="utf-8"))["v2"]["cut"]
          for name in ("dexter_navy", "woodkid", "anthony_mandler", "diamond_visuals", "sport", "visual_sampling")}


def ev(kind, t, end=None, confidence=0.9, source="auto"):
    return ss._event(kind, t, .8, confidence, source, end=end)


# ---- detection
@pytest.mark.parametrize("name", ["steady hip-hop 96", "steady sparse 84", "break 4 bars 96", "break + build 124",
                                  "stop 1 beat 96", "stop 2 beats 124", "fill 96", "intro 4 bars 96"])
def test_events_of_synthetic_songs_are_found_and_nothing_is_invented(name):
    pytest.importorskip("librosa")
    row = structure_sweep.measure(name)
    assert row["found"] == row["expected"] and not row["false"], row
    for kind, error in row["errors_ms"]:
        assert abs(error) <= (5 if kind in ("drop", "break_end", "fill") else 25), row


def test_silence_noise_and_short_input_have_no_events():
    pytest.importorskip("librosa")
    beats = np.arange(0, 20, .5)
    rng = np.random.RandomState(1)
    assert ss.detect_events(np.zeros(22050 * 20), 22050, beats) == []
    assert ss.detect_events(rng.randn(22050 * 20) * .1, 22050, beats) == []
    assert ss.detect_events(rng.randn(22050 * 20) * .1, 22050, beats[:8]) == []


def test_uncertain_events_are_marked_and_do_not_touch_the_edit():
    e = ev("drop", 4.0, confidence=.5)
    assert e["uncertain"] is True and "uncertain" not in ev("drop", 4.0)
    assert ss.pins([e], 10, .5) == [] and ss.sure([e], "drop") == []
    assert ss.apply_rules([2.0] * 5, [ev("break_start", 2, 6, confidence=.4)], np.arange(0, 10, .5), .5, 4.5) == ([2.0] * 5, [])


def test_events_are_cut_to_the_excerpt():
    events = [ev("break_start", 8, 14), ev("break_end", 14), ev("drop", 14), ev("drop", 40), ev("break_start", 19, 30)]
    out = ss.in_excerpt(events, 10, 10)
    assert [(e["type"], e["time_s"], e.get("end_s")) for e in out] == [
        ("break_start", 0.0, 4.0), ("break_end", 4.0, None), ("drop", 4.0, None), ("break_start", 9.0, 10)]


# ---- the owner's markers
def test_the_template_has_every_song_of_the_pool_and_no_values():
    data = json.loads(Path("data/song-markers.json").read_text(encoding="utf-8"))
    assert len(data["songs"]) == 13            # ten of the pool and the three of the EP (made at one tempo)
    assert sorted(s["bpm"] for s in data["songs"].values() if s.get("steady")) == [140.0, 141.0, 141.0]
    for track, entry in data["songs"].items():
        assert track.isdigit() and entry["title"] and set(song_markers.FIELDS) <= set(entry)
        song_markers.check(entry)      # filled-in values must stay readable


def test_filling_the_template_again_never_changes_what_is_written():
    first = song_markers.template({"1": "a"})
    first["songs"]["1"]["drops"] = [12.5]
    again = song_markers.template({"1": "a", "2": "b"}, first)
    assert again["songs"]["1"]["drops"] == [12.5] and again["songs"]["2"]["drops"] is None


def test_manual_values_come_first_and_empty_lists_mean_none():
    found = [ev("break_start", 10, 14), ev("build", 12, 14), ev("break_end", 14), ev("drop", 14), ev("stop", 30, 30.5)]
    out = song_markers.merge(found, {"breaks": [[20, 24]], "drops": [24.0], "stops": []}, .5)
    assert [(e["type"], e["time_s"], e["source"]) for e in out] == [
        ("break_start", 20, "manual"), ("break_end", 24, "manual"), ("drop", 24, "manual")]
    assert song_markers.merge(found, {}, .5) == found
    one = song_markers.merge([], {"stops": [8.0]}, .5)[0]
    assert (one["time_s"], one["end_s"], one["confidence"]) == (8.0, 8.5, 1.0)


@pytest.mark.parametrize("entry", [{"bpm": 9}, {"drops": ["1:20"]}, {"breaks": [[9, 4]]}, {"stops": 3}, {"drops": [-1]}])
def test_a_wrong_entry_is_reported_and_not_used(tmp_path, capsys, entry):
    p = tmp_path / "m.json"
    p.write_text(json.dumps({"songs": {"7": dict({"bpm": 96}, **entry)}}))
    assert song_markers.load("7", p) == {} and "not used" in capsys.readouterr().out
    assert song_markers.load("8", p) == {} and song_markers.load("7", tmp_path / "none.json") == {}


def test_bpm_and_first_downbeat_set_the_grid_without_drifting():
    true = 0.31 + np.arange(400) * 60 / 95.7
    beats, one = song_markers.beat_grid(np.delete(true, slice(40, 60)), {"bpm": 96, "first_downbeat_s": .31}, 250)
    assert one == 0 and max(np.min(np.abs(beats - t)) for t in np.r_[true[:40], true[70:390]]) < .01
    _, one = song_markers.beat_grid(true, {"first_downbeat_s": float(true[6])}, 250)
    assert one == 2


# ---- cut rules inside every director's limits
@pytest.mark.parametrize("name", LIMITS)
def test_rules_keep_length_limits_and_protected_cuts(name):
    cut = LIMITS[name]
    mn, mx = float(cut["min"]), float(cut["max"])
    rng = random.Random(name)
    applied = 0
    for _ in range(150):
        beat = rng.choice([.4, .484, .625, .7])
        beats = [i * beat for i in range(int(16 / beat))]
        total = round(len(beats) * beat * 24) / 24
        base = direction.shape_cuts(cinematic.snap_to_frames([total / 8] * 8, total), cut, beats)
        a = rng.randrange(2, 10)
        b = rng.randrange(a + 4, len(beats) - 2)
        events = [ev("break_start", beats[a], beats[b]), ev("break_end", beats[b]), ev("drop", beats[b])]
        if b - a >= 8 and rng.random() < .5:
            events.append(ev("build", beats[b - 4], beats[b]))
        if rng.random() < .5 and b + 4 < len(beats):
            events.append(ev("stop", beats[b + 2], beats[b + 3]))
        start, kept = ss.add_pins(base, ss.pins(events, total, max(mn, .5)), mn, mx)
        shaped = direction.shape_cuts(start, cut, beats, protected=kept)
        out, notes = ss.apply_rules(shaped, events, beats, mn, mx, kept)
        assert sum(out) == pytest.approx(total, abs=1e-3)
        assert min(out) >= min(mn, min(shaped)) - 1e-3 and max(out) <= max(mx, max(shaped)) + 1e-3
        edges = np.cumsum(out)
        assert all(min(abs(edges - p)) <= 1 / 48 + 1e-3 for p in kept)
        applied += any(n["applied"] for n in notes)
        for n in notes:
            if n["rule"] == "stop" and n["applied"]:
                assert not any(n["from_s"] - .05 < x < n["to_s"] - .05 and not ss.pinned(x, kept) for x in edges)
    assert applied > 60


def test_a_break_becomes_one_long_shot_and_the_drop_a_cut():
    beats = np.arange(0, 12, .5)
    events = [ev("break_start", 4, 8), ev("break_end", 8), ev("drop", 8)]
    pins = ss.pins(events, 12, .5)
    out, _ = ss.apply_rules([1.0] * 12, events, beats, .35, 4.5, pins)
    assert pins == [8.0] and out == [1.0] * 4 + [4.0] + [1.0] * 4


@pytest.mark.parametrize("name", LIMITS)
def test_the_calm_part_before_a_build_is_never_cut_faster_than_needed(name):
    cut = LIMITS[name]
    beats = [i * .484 for i in range(29)]
    events = [ev("break_start", beats[5], beats[21]), ev("build", beats[13], beats[21]), ev("break_end", beats[21]),
              ev("drop", beats[21])]
    total = round(28 * .484 * 24) / 24
    pins = ss.pins(events, total, .5)
    plan, pins = ss.add_pins(cinematic.snap_to_frames([total / 14] * 14, total), pins, cut["min"], cut["max"])
    out, notes = ss.apply_rules(plan, events, beats, cut["min"], cut["max"], pins)
    edges = np.r_[0, np.cumsum(out)]
    inside = [b - a for a, b in zip(edges, edges[1:]) if a > beats[5] - .05 and b < beats[13] + .05]
    assert all(n["applied"] for n in notes) and len(inside) == int(np.ceil(8 * .484 / cut["max"])) and min(inside) > 1.8
    build = [b - a for a, b in zip(edges, edges[1:]) if a > beats[13] - .05 and b < beats[21] + .05]
    assert len(build) >= 2 and all(a >= b - .05 for a, b in zip(build, build[1:]))


@pytest.mark.parametrize("count", range(4, 13))
def test_a_build_too_short_for_two_shots_stays_one_shot(count):
    """31 Dec, BLUR CLUB [ff] variant C: a short build with long shots divided by zero."""
    beat = 60 / 141
    beats = [round(i * beat, 3) for i in range(count)]
    for mn, mx in ((2.0, 8.5), (3.6, 5.6), (0.4, 8.5), (6.0, 6.2)):
        cuts = ss.build_steps(0.0, count * beat, beats, mn, mx)
        edges = [0.0, *cuts, count * beat]
        assert not cuts or min(b - a for a, b in zip(edges, edges[1:])) >= mn - 0.05


def test_a_build_gets_shorter_towards_the_drop():
    beats = np.arange(0, 12, .5)
    events = [ev("break_start", 2, 8), ev("build", 4, 8), ev("drop", 8)]
    out, notes = ss.apply_rules([2.0] * 6, events, beats, .35, 4.5, [8.0])
    assert out == [2.0, 2.0, 2.0, 1.0, .5, .5, 2.0, 2.0] and all(n["applied"] for n in notes)
    # with too few clips the build may not add shots
    out, notes = ss.apply_rules([2.0] * 6, events, beats, .35, 4.5, [8.0], limit=6)
    assert len(out) <= 6 and [n["applied"] for n in notes if n["rule"] == "build"] == [False]


def test_a_stop_holds_the_picture_until_the_music_is_back():
    beats = np.arange(0, 12, .5)
    out, _ = ss.apply_rules([2.0] * 6, [ev("stop", 4.0, 5.0)], beats, .35, 4.5)
    assert 4.0 not in np.cumsum(out) and 5.0 in np.cumsum(out)


# ---- later steps
def test_no_later_step_removes_a_protected_cut():
    even = [.5] * 12
    assert 3.0 not in np.cumsum(cinematic.merge_to_count(even, 3, max_len=4.5, strengths=[1] * 5 + [0] + [1] * 5))
    kept = cinematic.merge_to_count(even, 3, max_len=4.5, strengths=[1] * 5 + [0] + [1] * 5, protected=[3.0])
    assert 3.0 in np.cumsum(kept)
    cut = {"avg": [2.5, 3.5], "min": 2.0, "max": 5}
    assert 3.0 in np.cumsum(direction.shape_cuts(even, cut, protected=[3.0]))
    assert storytelling.hold_payoff([1.0] * 6, 1, 3.0)[0][1] == 3.0
    assert storytelling.hold_payoff([1.0] * 6, 1, 3.0, protected=[3.0])[0][1] == 2.0
    assert ss.guard([1, 1, 1], [1, 2], [2.0]) == [1, 1, 1] and ss.guard([1, 1, 1], [2, 1], [2.0]) == [2, 1]


def test_without_protected_cuts_the_old_functions_are_unchanged():
    for name, cut in LIMITS.items():
        plan = [.6, 1.4, .3, 2.2, 5.5, .9, 1.1]
        assert direction.shape_cuts(plan, cut, [1, 2, 3]) == direction.shape_cuts(plan, cut, [1, 2, 3], protected=[]), name


def test_the_drop_gets_the_strongest_movement():
    calm, wild = np.full(48, .1), np.r_[np.full(30, .1), np.full(18, 5.0)]
    board = [Shot(0, 0, 1), Shot(1, 0, 1), Shot(2, 0, 1.5), Shot(3, 0, 1), Shot(4, 0, 1)]
    lines = {0: wild, 1: calm, 2: calm, 3: wild, 4: calm}
    out = ss.strongest_at(board, 1, lines, [8.0] * 5, {0, 4})
    assert out[1] == Shot(3, 5.0, 1) and out[3].source_index == 1 and [s.duration for s in out] == [1, 1, 1.5, 1, 1]
    assert ss.strongest_at(board, 1, lines, [8.0] * 5, {0, 1, 4}) == board
    assert ss.strongest_at(board, 1, lines, [8.0] * 5, {0, 4}, swap=False)[1].source_index == 1


# ---- the whole way: song file → events → edit → finished MP4
@pytest.fixture(scope="module")
def clips(tmp_path_factory):
    folder = tmp_path_factory.mktemp("clips")
    return [_clip(folder / f"{i}.mp4", 3 + .4 * i, i + 1, seconds=7) for i in range(8)]


@needs_ffmpeg
@pytest.mark.parametrize("director,sync", [("dexter_navy", "kick"), ("anthony_mandler", "downbeat")])
def test_a_rendered_reel_cuts_on_the_drop(tmp_path, monkeypatch, clips, director, sync):
    pytest.importorskip("librosa")
    for k, v in {"CARLECOOL_SYNC_V4": "on", "REEL_WIDTH": "270", "REEL_HEIGHT": "480", "CARLECOOL_TEXT_AVOID": "off"}.items():
        monkeypatch.setenv(k, v)
    y, truth, beat = structure_sweep.song(bpm=100, bars=14, breaks=[(6, 2)])
    audio = tmp_path / "s.wav"
    with wave.open(str(audio), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(22050)
        w.writeframes((y * 30000).astype(np.int16).tobytes())
    f = analysis.analyze_audio(str(audio), 14.4, fixed_start=4 * 4 * beat - .1, window=(14, 15))
    drop = 8 * 4 * beat - f.excerpt_start
    assert any(e["type"] == "drop" and abs(e["time_s"] - drop) < .01 for e in f.song_events)
    cut = dict(LIMITS[director], sync=sync)
    d = render.render_reel(audio, clips, f, tmp_path / "o/r.mp4", f.reel_length, fit_email=False,
                           look={"cut_rules": cut, "dissolve": .5, "dissolve_below": .9}, dna=[{}] * 8, v3_director=director)
    pin = next(c for c in d["song_structure"]["protected_cuts"] if abs(c["at_s"] - drop) < .05)
    assert pin["in_plan"] and abs(pin["error_ms"]) <= 1000 / 24 + .5
    breaks = [n for n in d["song_structure"]["rules"] if n["rule"] == "break"]
    assert breaks and breaks[0]["applied"]
    facts = validation.sync_facts(d)["structure"]
    assert facts["protected_cuts"] == facts["measured"] == facts["within_one_frame"] >= 1
    json.dumps(d["song_structure"])


def test_switched_off_no_events_are_computed(tmp_path, monkeypatch):
    pytest.importorskip("librosa")
    monkeypatch.delenv("CARLECOOL_SYNC_V4", raising=False)
    monkeypatch.setattr(ss, "detect_events", lambda *a: pytest.fail("detection ran while V4 is off"))
    monkeypatch.setattr(song_markers, "load", lambda *a: pytest.fail("markers read while V4 is off"))
    y, _, _ = structure_sweep.song(bars=12)
    monkeypatch.setattr(analysis, "_decode", lambda path, rate: y)
    assert analysis.analyze_audio("x", 12, window=(9, 13), track_id="1").song_events == ()
