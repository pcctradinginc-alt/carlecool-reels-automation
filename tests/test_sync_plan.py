"""Sync V4 phase 4: clip and song planned together."""
import json
import subprocess
from pathlib import Path

import numpy as np
import pytest

from carlecool import clip_motion as cm, edit_sync, library, media, render, scene_store, song_structure, sync_plan as sp, sync_v4
from carlecool.cinematic import FPS, Shot
from test_clip_motion import H, W, archive, entry, record, scene
from test_sync_v4 import _song, needs_ffmpeg


def rec(*times, strength=.8, confidence=.9, cuts=(), fps=60.0, fit="hit", **fits):
    return {"impulses": [{"t": t, "strength": strength, "confidence": confidence} for t in times], "cuts": list(cuts),
            "real_fps": fps, "fit": fit, "fits": {"hit": 0, "flow": 0, "hold": 0, **fits}}


def on(plan):
    """Every point really shows its movement on its accent."""
    tempos = {i: sp.tempo_of(s, plan["speeds"]) for i, s in enumerate(plan["board"])}
    return all(sync_v4.problem(p, plan["impulses"][sync_v4.key(p)], plan["board"], tempos) is None for p in plan["points"])


BOARD = [Shot(0, 0, 2.0), Shot(1, 0, 2.0), Shot(2, 0, 2.0), Shot(0, 5, 2.0)]


# ---- all impulses against all accents
def test_the_strong_second_accent_wins_over_the_weak_first_one():
    p = sp.plan(BOARD, {2.5: .2, 3.5: 1.0}, {1: rec(4.0)}, [20] * 3, fixed={0, 3})
    assert p["points"] == [3.5] and on(p)


def test_a_clear_impulse_wins_over_a_strong_unclear_one_and_all_are_tried():
    r = rec(3.0, 6.0, 9.0)
    r["impulses"][0].update(strength=1.0, confidence=.4)
    r["impulses"][2].update(strength=.5, confidence=.5)
    p = sp.plan(BOARD, {3.0: 1.0}, {1: r}, [20] * 3, fixed={0, 3})
    assert p["impulses"][3.0] == (1, 6.0) and on(p)


def test_two_impulses_on_two_accents_count_twice_in_real_time():
    p = sp.plan(BOARD, {2.5: .5, 3.5: .5}, {1: rec(4.0, 5.0)}, [20] * 3, fixed={0, 3})
    assert p["points"] == [2.5, 3.5] and not p["speeds"] and on(p)


def test_a_small_tempo_change_only_for_a_second_hit_and_never_with_repeated_frames():
    grid = {2.5: .5, 3.5: .5}
    p = sp.plan(BOARD, grid, {1: rec(4.0, 5.06)}, [20] * 3, fixed={0, 3})
    assert len(p["points"]) == 2 and list(p["speeds"].values()) == [pytest.approx(1.06)] and on(p)
    slower = sp.plan(BOARD, grid, {1: rec(4.0, 4.94)}, [20] * 3, fixed={0, 3})
    assert len(slower["points"]) == 2 and list(slower["speeds"].values()) == [pytest.approx(.94)] and on(slower)
    few = sp.plan(BOARD, grid, {1: rec(4.0, 4.94, fps=24.0)}, [20] * 3, fixed={0, 3})       # 24 × 0.94 < 24
    assert len(few["points"]) == 1 and not few["speeds"] and on(few)
    far = sp.plan(BOARD, grid, {1: rec(4.0, 5.2)}, [20] * 3, fixed={0, 3})                  # 1.2 is out of range
    assert len(far["points"]) == 1 and not far["speeds"]


def test_without_a_clear_impulse_the_shot_stays_and_is_no_motion_sync():
    p = sp.plan(BOARD, {3.0: 1.0, 5.0: 1.0}, {1: rec(), 2: rec(.1)}, [20] * 3, fixed={0, 3})
    assert p["points"] == [] and p["board"] == BOARD
    assert p["report"]["no_clear_impulse"] == [2] and p["report"]["not_placeable"] == [3]


# ---- limits
def test_the_same_footage_is_not_shown_twice():
    board = [Shot(0, 0, 2.0), Shot(1, 0, 2.0), Shot(2, 0, 2.0), Shot(1, 0, 2.0), Shot(0, 5, 2.0)]
    p = sp.plan(board, {3.0: 1.0, 7.0: .8}, {1: rec(5.0, 12.0)}, [20] * 3, fixed={0, 4})
    a, b = p["board"][1].source_offset, p["board"][3].source_offset
    assert len(p["points"]) == 2 and abs(a - b) >= 2.0 and on(p)
    one = sp.plan(board, {3.0: 1.0, 7.0: .8}, {1: rec(5.0)}, [20] * 3, fixed={0, 4})
    assert one["points"] == [3.0] and abs(one["board"][1].source_offset - one["board"][3].source_offset) >= 2.0


def test_no_window_across_a_cut_and_a_poor_stretch_is_left_out():
    p = sp.plan(BOARD, {2.5: 1.0, 3.7: .3}, {1: rec(5.0, cuts=[5.8])}, [20] * 3, fixed={0, 3})
    assert p["points"] == [3.7] and on(p)
    dark = tuple((k / 2, 5.0, .001) for k in range(40))
    assert sp.plan(BOARD, {3.0: 1.0}, {1: rec(5.0)}, [20] * 3, fixed={0, 3}, samples=lambda k: dark)["points"] == []


def test_the_payoff_takes_part_but_keeps_its_moment():
    board = [Shot(0, 0, 2.0), Shot(1, 8.0, 2.0), Shot(2, 0, 2.0), Shot(0, 5, 2.0)]
    p = sp.plan(board, {3.0: 1.0}, {1: rec(3.0, 9.2)}, [20] * 3, fixed={0, 3}, payoff=1)
    assert p["impulses"][3.0] == (1, 9.2)
    assert sp.plan(board, {3.0: 1.0}, {1: rec(3.0)}, [20] * 3, fixed={0, 3}, payoff=1)["board"] == board
    swapped = sp.plan(board, {3.0: 1.0}, {2: rec(3.0)}, [20] * 3, fixed={0, 3}, payoff=1)
    assert swapped["board"][1].source_index == 1                      # its clip stays, too


# ---- exchange
def test_a_cut_moves_onto_the_sound_it_belongs_to():
    frame = lambda t: round(t * FPS) / FPS  # noqa: E731
    cuts = lambda parts: [round(sum(parts[:i]), 3) for i in range(1, len(parts))]  # noqa: E731
    planned = [2.0, 2.0, 2.0, 2.0]
    out = sp.cuts_on_heard(planned, [1.84, 2.4, 4.0, 6.2, 6.6], (), .5, 4.5)
    assert cuts(out) == [pytest.approx(frame(t), abs=2e-3) for t in (1.84, 4.0, 6.2)] and sum(out) == pytest.approx(8.0)
    # nothing audible near, a protected cut and the limits of the shot lengths: no change
    assert sp.cuts_on_heard(planned, [3.0, 5.0], (), .5, 4.5) == planned and sp.cuts_on_heard(planned, None) == planned
    assert cuts(sp.cuts_on_heard(planned, [1.84, 4.1], (2.0,), .5, 4.5)) == [2.0, pytest.approx(frame(4.1), abs=2e-3), 6.0]
    assert sp.cuts_on_heard(planned, [2.2], (), 2.0, 2.1) == planned
    # a song heard on every second beat only: the cuts go there together, one beat further
    beats = sp.cuts_on_heard([1.0, 1.0, 1.0, 3.0], [1.5, 2.5, 3.5, 4.5], (), .8, 4.5, beat=.5)
    assert cuts(beats) == [1.5, 2.5, 3.5]
    assert sp.cuts_on_heard([1.0, 1.0, 1.0, 3.0], [1.5, 2.5, 3.5, 4.5], (), .8, 4.5) == [1.0, 1.0, 1.0, 3.0]
    # a shot that is shorter than allowed for a reason may stay, but not get shorter
    assert sp.cuts_on_heard([.3, 3.7], [.1], (), .5, 4.5) == [.3, 3.7]


def test_a_shot_keeps_an_accent_for_its_movement_when_the_cut_can_choose():
    # two sounds equally far from the planned cut: the one that leaves an accent inside both shots
    out = sp.cuts_on_heard([2.0, 1.0, 2.0], [1.8, 2.2, 2.6, 3.0, 4.0], (), .5, 4.5)
    assert out[0] == pytest.approx(round(2.2 * FPS) / FPS, abs=2e-3) and sum(out) == pytest.approx(5.0)
    assert 2 * sp.NO_ACCENT_INSIDE < sp.SILENT_CUT - sp.MOVED_CUT + 1e-9          # an audible cut comes first


def _take(shot, points, seen):
    return {"shot": shot, "points": points, "seen": seen, "impulses": {}, "slowmo": 1.0}


def test_a_shot_that_hides_its_movement_is_rendered_from_another_moment():
    a, b, c = (Shot(0, x, 2.0) for x in (1.0, 2.0, 3.0))
    new = lambda shot: _take(shot, [1.0], None)  # noqa: E731
    asked = []
    propose = lambda takes: asked.append([t["shot"] for t in takes]) or new(b)  # noqa: E731
    assert sp.next_take([_take(a, [1.0], 1)], propose) is None and not asked      # clear: nothing to do
    assert sp.next_take([_take(a, [1.0], 0)], propose)["shot"] == b and asked == [[a]]
    # nothing left to try: the best take seen, or the last one when no other was better
    none = lambda takes: None  # noqa: E731
    assert sp.next_take([_take(a, [1.0, 1.5], 1), _take(b, [1.0], 0)], none)["shot"] == a
    assert sp.next_take([_take(a, [1.0], 0), _take(b, [1.0], 0)], none) is None
    # a picture that stands still after the movement: another moment, and the sync limit decides between the rest
    still, close, far = (dict(_take(x, [1.0], n), **kw) for x, n, kw in (
        (a, 1, {"still": True}), (b, 0, {"late": .047}), (c, 0, {"late": -.2})))
    assert sp.next_take([still], propose)["shot"] == b
    assert sp.next_take([close, still, far], none)["shot"] == b and sp.next_take([far, still], none) is None
    assert sp.next_take([close, dict(still, still=False, seen=0, late=-.074)], none)["shot"] == b     # the nearer one
    # and it ends, whatever the picture shows
    many = [_take(c, [1.0], 0)] * (sp.MAX_RENDERS + 2)
    assert sp.next_take(many, propose) is None


def test_another_moment_of_the_clip_is_new_clean_and_not_shown_elsewhere():
    record = rec(2.0, 5.0, 8.0)
    board = [Shot(1, 0.0, 2.0), Shot(0, 1.0, 2.0), Shot(0, 7.0, 2.0)]
    see = lambda k, o, n, v: [dict(i, t=i["t"] - o, lead=1.0) for i in record["impulses"] if o <= i["t"] <= o + n]  # noqa: E731
    how = dict(grid={3.0: 1.0}, records={0: record}, durations=[10.0, 9.0])
    first = _take(board[1], [3.0], 0)
    got = sp.another(board, 1, how["grid"], how["records"], how["durations"], [first], preview=see)
    assert got["shot"] == Shot(0, 4.0, 2.0) and got["points"] == [3.0] and got["impulses"] == {3.0: (0, 5.0)}
    assert sp.another(board, 1, how["grid"], how["records"], how["durations"], [first, _take(got["shot"], [3.0], 0)], preview=see) is None
    # the payoff keeps the moment it was chosen for
    assert sp.another(board, 1, how["grid"], how["records"], how["durations"], [first], payoff=1, preview=see) is None
    # a movement that shows clearly but 0.08 s early: the same moment, that much earlier in the clip
    early = dict(first, late=-.08)
    near = sp.another(board, 1, how["grid"], how["records"], how["durations"], [early], preview=see)
    assert near["shot"] == Shot(0, .92, 2.0) and near["points"] == [3.0] and near["impulses"] == {3.0: (0, pytest.approx(1.92))}
    # ... unless the clip does not reach that far
    edge = dict(_take(Shot(0, .03, 2.0), [3.0], 0), late=-.08)
    assert sp.another(board, 1, how["grid"], how["records"], how["durations"], [edge], preview=see)["shot"] != Shot(0, -.05, 2.0)


def test_the_accents_come_from_the_sound_of_the_finished_reel(tmp_path):
    """Planned and measured with one ear on one sound: what the plan hears, the finished file has too."""
    import wave
    from carlecool import validation
    sr, rng = 48000, np.random.default_rng(1)
    y = .01 * rng.standard_normal(sr * 14)
    for n, t in enumerate(np.arange(1.0, 13.0, .5)):
        x = np.arange(int(.12 * sr)) / sr
        y[int(t * sr):int(t * sr) + len(x)] += (.6 if n % 2 else .12) * np.exp(-x / .03) * np.sin(2 * np.pi * 70 * x)
    song = tmp_path / "song.wav"
    with wave.open(str(song), "wb") as f:
        f.setnchannels(1), f.setsampwidth(2), f.setframerate(sr)
        f.writeframes((np.clip(y, -1, 1) * 32767).astype("<i2").tobytes())
    heard = edit_sync.heard_accents(song, 2.0, 8.0, tmp_path)
    out = tmp_path / "reel.m4a"
    media.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-t", "0.1", "-i", "color=s=16x16", "-i", str(song),
                 "-filter_complex", media.loop_audio_graph(song, 2.0, 8.0), "-map", "[a]", *media.REEL_AAC, str(out)])
    assert len(heard) >= 8 and heard == [t for t, _ in validation.band_accents(validation.decode_audio(out))]


def test_the_first_and_last_shot_take_part_with_their_clip():
    board = [Shot(0, 3.0, 2.0), Shot(1, 0, 2.0), Shot(2, 1.0, 2.0)]
    records = {0: rec(6.0), 2: rec(4.0)}
    got = sp.ends(board, {1.0: 1.0, 5.0: 1.0}, records, [20] * 3, [0, 2])
    assert got["points"] == [1.0, 5.0] and got["synced"] == [1, 3] and got["board"][1] == board[1]
    assert [s.source_index for s in got["board"]] == [0, 1, 2] and on(dict(got, speeds={}))
    # an opening that would get weaker stays; so does one whose footage is already shown elsewhere
    assert sp.ends(board, {1.0: 1.0}, records, [20] * 3, [0], allow=lambda shot: False)["board"] == board
    shown = [board[0], Shot(0, 5.0, 2.0), board[2]]
    assert sp.ends(shown, {1.0: 1.0}, records, [20] * 3, [0])["board"] == shown


def test_a_closed_loop_stays_closed_when_the_opening_moves_onto_the_music():
    board = [Shot(0, 3.0, 2.0), Shot(1, 0, 2.0), Shot(0, 1.5, 1.5)]
    closed = lambda b: abs(b[-1].source_offset + b[-1].duration - b[0].source_offset) < 1e-3  # noqa: E731
    for grid, records, slot in (({1.0: 1.0}, {0: rec(5.0)}, 1), ({4.8: 1.0}, {0: rec(3.0)}, 3)):
        got = sp.ends(board, grid, records, [20] * 2, [0, 2], sealed=True)
        assert got["synced"] == [slot] and closed(got["board"]) and on(dict(got, speeds={}))
    # no footage before the opening for the last shot, or a cut of the clip in it: nothing moves
    assert sp.ends(board, {1.0: 1.0}, {0: rec(1.5)}, [20] * 2, [0, 2], sealed=True)["board"] == board
    assert sp.ends(board, {1.0: 1.0}, {0: rec(5.0, cuts=[3.2])}, [20] * 2, [0, 2], sealed=True)["board"] == board
    # the pair moves once: a second placement would undo the first
    both = sp.ends(board, {1.0: 1.0, 4.8: 1.0}, {0: rec(5.0)}, [20] * 2, [0, 2], sealed=True)
    assert len(both["synced"]) == 1 and on(dict(both, speeds={}))


def test_a_moving_clip_changes_to_the_accent_and_a_calm_one_into_the_break():
    records = {1: rec(hold=1.0, fit="hold"), 2: rec(6.0, hit=.8)}
    p = sp.plan(BOARD, {3.0: 1.0}, records, [20] * 3, fixed={0, 3}, calm=[(4.0, 6.0)])
    assert [s.source_index for s in p["board"]] == [0, 2, 1, 0] and p["points"] == [3.0] and on(p)
    assert p["report"]["exchanged"] == [[2, 3]]
    kept = sp.plan(BOARD, {3.0: 1.0}, records, [20] * 3, fixed={0, 3}, keep_clip={1}, calm=[(4.0, 6.0)])
    assert [s.source_index for s in kept["board"]] == [0, 1, 2, 0]
    mixed = sp.plan(BOARD, {3.0: 1.0}, records, [20] * 3, fixed={0, 3}, calm=[(4.0, 6.0)], groups=["a", "a", "b"])
    assert mixed["report"]["exchanged"] == []                          # the 70/30 mix is not touched
    dear = sp.plan(BOARD, {3.0: 1.0}, records, [20] * 3, fixed={0, 3}, calm=[(4.0, 6.0)],
                   coherence=lambda b: 1.0 if b[1].source_index == 1 else 0.0)
    assert dear["report"]["exchanged"] == []                           # costs more than it gains


def test_an_unused_clip_of_the_pool_may_take_a_shot():
    p = sp.plan(BOARD, {3.0: 1.0}, {3: rec(6.0)}, [20] * 4, fixed={0, 3}, spare=[1, 3])
    assert p["board"][1].source_index == 3 and p["points"] == [3.0] and on(p)
    assert sp.plan(BOARD, {3.0: 1.0}, {3: rec(6.0)}, [20] * 4, fixed={0, 3})["points"] == []


# ---- only what the finished shot shows
def test_a_movement_the_finished_shot_does_not_show_is_not_planned():
    kw = dict(records={1: rec(5.0)}, durations=[20] * 3, fixed={0, 3})
    see = lambda at, **x: lambda k, o, n, s: ({"t": at - o, "strength": .8, "confidence": .9, "lead": .5, **x},)  # noqa: E731
    assert sp.plan(BOARD, {3.0: 1.0}, preview=see(5.0), **kw)["points"] == [3.0]
    moved = sp.plan(BOARD, {3.0: 1.0}, preview=see(5.05), **kw)        # 24 of 30 frames: it peaks 50 ms later
    assert moved["board"][1].source_offset == pytest.approx(4.05) and moved["impulses"][3.0][1] == pytest.approx(5.05)
    assert sp.plan(BOARD, {3.0: 1.0}, preview=see(5.0, strength=.2), **kw)["points"] == []
    assert sp.plan(BOARD, {3.0: 1.0}, preview=see(5.0, lead=.05), **kw)["points"] == []
    assert sp.plan(BOARD, {3.0: 1.0}, preview=lambda *a: (), **kw)["points"] == []


def clip(path, fps, **kw):
    f, _ = scene(fps, 9, **kw)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{W}x{H}", "-r", str(fps),
                    "-i", "-", "-vf", "scale=270:480", "-pix_fmt", "yuv420p", "-crf", "14", str(path)],
                   input=f.tobytes(), check=True)
    return path


@needs_ffmpeg
@pytest.mark.parametrize("fps,offset", [(24, 1.02), (25, .513), (30, .987), (60, .771)])
@pytest.mark.parametrize("speed", [1.0, 1.06])
def test_the_preview_is_what_ffmpeg_renders(tmp_path, fps, offset, speed):
    src, out = clip(tmp_path / "s.mp4", fps, swings=(2.0,), noise=2), tmp_path / "o.mp4"
    tempo = sync_v4.tempo_filter((1 / speed, False)) if speed != 1 else "null"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{offset:.3f}", "-i", str(src), "-vf",
                    f"{tempo},fps=24:start_time=0", "-frames:v", "48", str(out)], check=True)
    seen = cm.preview(str(src), offset, 2.0, speed)
    assert len(seen) == 1
    real = sp.measure(out, [seen[0]["t"]], [])
    assert real["points"] == 1 and abs(real["errors_ms"][0]) <= 500 / FPS      # half a frame
    # 24 of 25 or 30 frames: the dropped one can move the peak by a frame, which is why it is previewed
    assert seen[0]["t"] == pytest.approx((2.0 - offset) / speed, abs=1.5 / FPS)


# ---- choice of the private clips
def test_the_loaded_clips_hold_enough_of_both_kinds_in_the_given_order():
    ids = [f"c{i}" for i in range(20)]
    records = {f"c{i}": {"fit": "hit"} for i in (12, 13, 14, 15, 16)} | {f"c{i}": {"fit": "hold"} for i in (17, 18)}
    got = scene_store.beat_mix(ids, 10, records, keep={"c9"})
    assert len(got) == 10 and got == sorted(got, key=ids.index) and "c9" in got
    assert [c for c in got if records.get(c, {}).get("fit") == "hit"] == ["c12", "c13", "c14", "c15", "c16"]
    assert {"c17", "c18"} <= set(got) and got[:3] == ["c0", "c1", "c9"]     # 5 hits, 2 calm, the kept one, the best two
    assert scene_store.beat_mix(ids, 10, {}) == ids[:10]                # nothing measured: nothing changes
    assert scene_store.beat_mix(ids[:4], 10, records) == ids[:4]
    # judged like the planner: a weak movement is no hit, a clear one in a flowing clip is
    records = {"c10": {"fit": "hit", "impulses": [{"t": 1.0, "strength": .1}]},
               "c11": {"fit": "flow", "impulses": [{"t": 1.0, "strength": .6}]}}
    got = scene_store.beat_mix(ids, 10, records)
    assert "c11" in got and "c10" not in got and len(got) == 10
    # calm clips are never pushed out completely: the breaks need them
    records = {c: {"fit": "hold" if n < 10 else "hit"} for n, c in enumerate(ids)}
    assert sum(records[c]["fit"] == "hold" for c in scene_store.beat_mix(ids, 10, records)) == 3


@pytest.mark.parametrize("switch,hits", [("on", 2), ("off", 0)])
def test_hydrate_loads_hits_only_with_v4_and_keeps_every_gate(tmp_path, monkeypatch, switch, hits):
    gh, client, _ = archive(0)
    clips = {}
    for i in range(8):
        cid, data = f"scene-{i:x}" + "0" * 31, b"c%d" % i
        clips[cid] = dict(entry(data, "running"), dna={"quality": 9 - i}, title="x")
        client.put_object(Bucket="r", Key=f"{scene_store.PREFIX}clips/{cid}.mp4", Body=data)
    ids = list(clips)
    clips[ids[5]]["consent"] = False
    move = [{"t": 1.0, "strength": .5, "confidence": 1.0}]
    records = {ids[i]: record(clips[ids[i]]["sha256"], impulses=move) for i in (5, 6, 7)}
    monkeypatch.setenv("CARLECOOL_SYNC_V4", switch)
    monkeypatch.setattr(scene_store, "runtime", lambda: (client, "r", clips))
    monkeypatch.setattr(scene_store, "motion", lambda: records)
    monkeypatch.setattr(scene_store, "local", lambda cid: tmp_path / f"{cid}.mp4")
    data = {}
    scene_store.hydrate(data, "sport", "running", set(), set(), set(), 2)
    assert len(data["clips"]) == 4 and sum(c in records for c in data["clips"]) == hits
    assert ids[5] not in data["clips"]                                  # no consent: never, however well it moves


def test_private_first_keeps_films_apart_and_brings_hits(monkeypatch):
    from types import SimpleNamespace
    entries = {f"c{i}": {"private_scene": True, "source_url": f"f{i}"} for i in range(8)}
    monkeypatch.setattr(scene_store, "motion", lambda: {"c7": {"fit": "hit"}})
    pool = [SimpleNamespace(id=c) for c in entries]
    for switch, last in (("off", "c3"), ("on", "c7")):
        monkeypatch.setenv("CARLECOOL_SYNC_V4", switch)
        assert [v.id for v in library.private_first(pool, entries, 4, 4)][-1] == last


def test_calm_spans_end_at_the_next_event():
    ev = [{"type": "break_start", "time_s": 4.0, "confidence": 1}, {"type": "break_end", "time_s": 8.0, "confidence": 1},
          {"type": "break_start", "time_s": 12.0, "confidence": 1}, {"type": "break_start", "time_s": 1.0, "confidence": .1}]
    assert song_structure.calm_spans(ev, 14.0) == [(4.0, 8.0), (12.0, 14.0)]


# ---- the finished file
@needs_ffmpeg
@pytest.mark.parametrize("director,sync", [("dexter_navy", "kick"), ("anthony_mandler", "downbeat"), ("woodkid", "phrase")])
def test_real_movements_are_on_the_music_in_the_finished_file(tmp_path, monkeypatch, director, sync):
    paths = [clip(tmp_path / f"{i}.mp4", (24, 30, 60)[i % 3], swings=(1.7 + .13 * i, 4.4 + .1 * i, 7.0), noise=1, seed=i + 1)
             for i in range(6)]
    for k, v in {"CARLECOOL_SYNC_V4": "on", "REEL_WIDTH": "270", "REEL_HEIGHT": "480", "CARLECOOL_TEXT_AVOID": "off"}.items():
        monkeypatch.setenv(k, v)
    audio, features = _song(tmp_path)
    d = render.render_reel(audio, paths, features, tmp_path / "o/r.mp4", 10.0, fit_email=False,
                           look={"cut_rules": {"avg": [2.0, 2.0], "min": .5, "max": 3.5, "sync": sync}},
                           dna=[{}] * 6, v3_director=director)
    m = d["motion_sync"]
    assert m["planned"] == len(d["sync_points"]) >= 2 and m["points"] / m["planned"] >= .8
    assert sum(abs(e) <= 80 for e in m["errors_ms"]) / m["points"] >= .8 and m["median_abs_ms"] <= 45
    json.dumps(d["sync_plan"])


@needs_ffmpeg
def test_a_movement_hidden_in_the_rendered_shot_gets_another_moment_of_the_clip(tmp_path, monkeypatch):
    """The first take of one inner shot counts as hidden: it is rendered again elsewhere, and nothing is counted twice."""
    paths = [clip(tmp_path / f"{i}.mp4", 30, swings=(1.7 + .13 * i, 4.4 + .1 * i, 7.0), noise=1, seed=i + 1) for i in range(6)]
    for k, v in {"CARLECOOL_SYNC_V4": "on", "REEL_WIDTH": "270", "REEL_HEIGHT": "480", "CARLECOOL_TEXT_AVOID": "off"}.items():
        monkeypatch.setenv(k, v)
    audio, features = _song(tmp_path)
    how = dict(fit_email=False, dna=[{}] * 6, v3_director="anthony_mandler",
               look={"cut_rules": {"avg": [2.0, 2.0], "min": .5, "max": 3.5, "sync": "downbeat"}})
    run, starts = render._run, {}

    def note(args, *more, **kw):
        if Path(str(args[-1])).name.startswith("clip_0") and "-ss" in args:
            starts.setdefault(Path(str(args[-1])).name, []).append((args[args.index("-ss") + 1], args[args.index("-i") + 1]))
        return run(args, *more, **kw)
    monkeypatch.setattr(render, "_run", note)
    first = render.render_reel(audio, paths, features, tmp_path / "a/r.mp4", 10.0, **how)
    a, starts = starts, {}
    real, hidden = sp.seen_in_shot, []

    def eye(part, points, length):
        if not hidden and not str(part).endswith("clip_000.mp4"):
            hidden.append(str(part))
            return 0, None
        return real(part, points, length)
    monkeypatch.setattr(sp, "seen_in_shot", eye)
    again = render.render_reel(audio, paths, features, tmp_path / "b/r.mp4", 10.0, **how)
    part = Path(hidden[0]).name
    assert all(len(v) == 1 for v in a.values()) and {k for k in a if a[k] != starts[k]} == {part}
    (one, clip_one), (two, clip_two) = starts[part]
    assert [(one, clip_one)] == a[part] and clip_two == clip_one and one != two     # the same clip, another moment
    assert len(again["shot_look"]) == len(first["shot_look"]) == len(a)
    m = again["motion_sync"]
    assert m["planned"] == len(again["sync_points"]) and m["points"] / m["planned"] >= .8 and m["median_abs_ms"] <= 45
    assert again["sync_plan"]["again"] == {int(part[5:8]) + 1: 1} and not first["sync_plan"]["again"]


@needs_ffmpeg
def test_a_shot_that_stands_still_is_judged_like_the_finished_file(tmp_path):
    from carlecool import validation
    moving, held = tmp_path / "a.mp4", tmp_path / "b.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=270x480:r=24:d=2", str(moving)], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(moving), "-vf", "trim=end_frame=24,tpad=stop_mode=clone:stop=12",
                    str(held)], check=True)
    assert not validation.stands_still(moving, 24) and validation.stands_still(held, 24)


def test_cuts_are_seen_by_the_new_picture_and_not_by_movement_or_light(monkeypatch):
    from carlecool import validation
    monkeypatch.setattr(cm, "decode", lambda p: scene(24, 6, swings=(1.0, 4.6), cuts=(2.0, 3.5), flash=(5.2,)))
    assert validation.flow_cuts("x") == [pytest.approx(2.0, abs=.03), pytest.approx(3.5, abs=.03)]
    monkeypatch.setattr(cm, "decode", lambda p: tuple(x[:3] for x in scene(24, 6)))
    assert validation.flow_cuts("x") is None


def test_the_measurement_does_not_count_what_it_cannot_see(monkeypatch):
    monkeypatch.setattr(cm, "decode", lambda p: scene(24, 6, swings=(2.0,)))
    m = sp.measure("x", [2.0, 4.0], [3.0])
    assert m["planned"] == 2 and m["points"] == 1 and abs(m["errors_ms"][0]) <= 25
    monkeypatch.setattr(cm, "decode", lambda p: scene(24, 6))
    none = sp.measure("x", [2.0], [3.0])
    assert none["points"] == 0 and none["median_abs_ms"] is None and np.sum(none["errors_ms"]) == 0


# ---- accents beside the beat, clips without a tail
def test_a_heard_kick_beside_the_beat_is_a_weaker_accent():
    from types import SimpleNamespace
    f = SimpleNamespace(beats=(0.5, 1.0, 1.5), kicks=(0.5, 1.25), snares=())
    grid = sp.accents(f, [Shot(0, 0, 2.0)], {0.5: 1.5, 1.0: 1.5, 1.25: 1.5, 1.5: 1.5})
    assert grid[0.5] == 1.0 and grid[1.25] == 0.5
    assert 0.9 <= sp.accents(f, [Shot(0, 0, 2.0)], {0.5: .1}, marks=[0.4])[0.5] <= 1.0


def test_a_movement_near_the_end_of_its_clip_is_used_but_one_with_a_tail_wins():
    late = sp.plan(BOARD, {3.0: 1.0}, {1: rec(4.9)}, [20, 6.0, 20], fixed={0, 3})
    assert late["points"] == [3.0] and late["board"][1].source_offset == pytest.approx(3.9)
    both = sp.plan(BOARD, {3.0: 1.0}, {1: rec(2.0, 4.9)}, [20, 6.0, 20], fixed={0, 3})
    assert both["impulses"][3.0] == (1, 2.0)
    assert sp.plan(BOARD, {3.0: 1.0}, {1: rec(5.5)}, [20, 6.0, 20], fixed={0, 3})["points"] == []   # past the end


# ---- the proof (scripts/sync_v4_pairs.py)
def test_the_pools_of_the_proof_hold_only_permitted_clips():
    import importlib.util
    spec = importlib.util.spec_from_file_location("pairs", "scripts/sync_v4_pairs.py")
    pairs = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pairs)
    clips = {f"c{i}": {"private_scene": True, "consent": i != 3, "source": "upload", "director": "sport",
                       "theme": "basketball" if i != 4 else "tennis", "dna": {"quality": i / 40}} for i in range(30)}
    got = pairs.permitted(clips, "sport", "basketball")
    assert len(got) == pairs.POOL and not {"c3", "c4"} & set(got) and got[0] == "c29"
    from carlecool import directors
    assert set(pairs.PAIRS) == {"dexter_navy", "woodkid", "anthony_mandler", "diamond_visuals", "sport", "visual_sampling"}
    assert all(directors.get(d) for d in pairs.PAIRS)
    assert sum(bool(song.get("breaks")) for _, song in pairs.PAIRS.values()) >= 3


# ---- 24 Dec 2026: the six demo Reels with real songs had no movement on the music at all
SR = 22050


def _dense_mix(seed=0, seconds=8):
    """Steady bass and chord as in a mastered song, with a kick or snare every half second."""
    rng, t = np.random.default_rng(seed), np.arange(SR * seconds) / SR
    y = .12 * sum(np.sin(2 * np.pi * f * t) for f in (55, 110, 220, 277, 330)) + .03 * rng.standard_normal(len(t))
    hits = [k * .5 for k in range(1, 2 * seconds - 1)]
    for k, at in enumerate(hits):
        n = int(.12 * SR)
        x = np.arange(n) / SR
        sound = .9 * np.sin(2 * np.pi * 70 * x) if k % 2 else .3 * rng.standard_normal(n)
        y[int(at * SR):int(at * SR) + n] += sound * np.exp(-x / .04)
    return y, hits


def test_accents_of_a_dense_mix_are_heard_where_they_are():
    from carlecool import validation
    y, hits = _dense_mix()
    found = [t for t, _ in validation.band_accents(y)]
    errors = [min(abs(t - h) for t in found) for h in hits]
    assert sum(e <= 0.03 for e in errors) >= 0.9 * len(hits)
    assert len(found) <= len(hits) + 1          # nothing invented between them


def test_nothing_is_heard_where_there_is_no_accent():
    from carlecool import validation
    t = np.arange(SR * 8) / SR
    assert validation.band_accents(np.zeros(len(t))) == []
    assert validation.band_accents(.3 * np.sin(2 * np.pi * 60 * t)) == []
    noise = .1 * np.random.default_rng(1).standard_normal(len(t))
    assert len(validation.band_accents(noise)) <= 4   # 8 s of steady noise


def test_a_movement_is_checked_against_its_planned_accent_only():
    """A movement 0.2 s off its accent is no hit because another sound is near; without a sound at the
    planned accent it stays unverified."""
    from carlecool import validation
    assert validation.errors_to_plan([1.2, 2.02], [1.0, 2.0], [1.01, 1.2]) == [190.0]


def test_clips_with_a_clear_movement_are_known_before_the_choice(monkeypatch):
    kinds = {"a": {"impulses": [{"t": 1.0, "strength": 0.6}]}, "b": {"impulses": [{"t": 1.0, "strength": 0.1}]},
             "c": {"impulses": []}, "d": None}
    monkeypatch.setattr(cm, "for_file", lambda path: kinds[path])
    assert sp.with_movement({1: "a", 2: "b", 3: "c", 4: "d"}) == {1}


def test_the_sound_of_the_reel_is_compared_with_the_song_itself():
    from carlecool import validation
    song, _ = _dense_mix(seconds=9)
    reel = song[:8 * SR]
    assert validation.offset_to_source(reel, reel) == {"audio_offset_vs_plan_ms": 0.0, "audio_drift_ms": 0.0}
    late = np.r_[np.zeros(int(.09 * SR)), reel[:-int(.09 * SR)]]
    found = validation.offset_to_source(late, reel)
    assert abs(found["audio_offset_vs_plan_ms"] - 90) <= 1 and abs(found["audio_drift_ms"]) <= 1
    other = np.random.default_rng(5).standard_normal(len(reel))
    assert validation.offset_to_source(other, reel)["audio_offset_vs_plan_ms"] is None


def test_a_movement_lost_in_slow_motion_keeps_its_shot_in_real_time():
    shot, slow = Shot(0, 1.0, 2.0), (2.0, False)
    clear = lambda *a: ({"t": 0.8, "strength": 0.6, "lead": 0.4},)
    soft = lambda *a: ({"t": 0.8, "strength": 0.1, "lead": 0.4},)
    assert sp.clear_in_slow_motion(shot, 3.0, [3.8], slow, clear)
    assert not sp.clear_in_slow_motion(shot, 3.0, [3.8], slow, soft)
    assert not sp.clear_in_slow_motion(shot, 3.0, [4.2], slow, clear)       # clear, but beside the accent
    assert not sp.clear_in_slow_motion(shot, 3.0, [3.8], sync_v4.RAMP, clear)
    assert sp.clear_in_slow_motion(shot, 3.0, [9.0], slow, soft)            # nothing on the music here
