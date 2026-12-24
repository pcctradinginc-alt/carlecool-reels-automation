"""Creative Engine V3: dual-director configs, rotation, lengths, sampling, twist, validation,
opening, manifest, learning modes, branding and the mail block. Synthetic data only."""
import json
import shutil
import subprocess
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pytest

from carlecool import (brief, branding, manifest, opening, performance, review, rotation, sampling,
                       twist, v3, validation, vision)
from carlecool.analysis import AudioFeatures
from carlecool.cinematic import Shot

DUOS = ("dexter_navy", "woodkid", "anthony_mandler", "diamond_visuals", "sport", "visual_sampling")
FFMPEG = shutil.which("ffmpeg") is not None


def ff(*args):
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


# ------------------------------------------------------------------ configuration

def test_every_duo_has_a_valid_v3_block_and_every_key_a_consumer():
    for name in DUOS:
        assert v3.validate(name) == [], name
        b = v3.block(name)
        assert b["creative_director"] and b["creative_partner"] and b["identity"]
    assert set(v3.REQUIRED) <= set(v3.CONSUMERS)


def test_invalid_v3_block_is_refused(monkeypatch):
    from carlecool import directors
    doc = json.loads(json.dumps(directors.get("woodkid")))
    doc["v3"]["duration"] = [3, 30]
    doc["v3"]["editing_grammar"]["techniques"] = ["teleport"]
    del doc["v3"]["negative_rules"]
    monkeypatch.setattr(directors, "get", lambda n: doc if n == "woodkid" else None)
    errors = " ".join(v3.validate("woodkid"))
    assert "duration" in errors and "teleport" in errors and "negative_rules" in errors


def test_duos_make_different_production_decisions():
    ranges = {n: v3.duration(n) for n in DUOS}
    assert len(set(ranges.values())) >= 5
    tech = {n: tuple(v3.techniques(n)) for n in DUOS}
    assert "stutter" in tech["visual_sampling"] and "stutter" not in tech["woodkid"]
    assert v3.format_weights("sport", sport=True)["unfinished_action"] == pytest.approx(0.4)
    assert "unfinished_action" not in v3.format_weights("woodkid", sport=False)
    assert v3.negative_prompts("diamond_visuals") != v3.negative_prompts("woodkid")


# ------------------------------------------------------------------ lengths

def test_length_windows_follow_the_brief_and_the_duo(monkeypatch):
    monkeypatch.delenv("CARLECOOL_LENGTH", raising=False)
    assert performance.bucket(6.0) == performance.bucket(9.0) == "very_short"
    assert performance.bucket(9.04) == performance.bucket(13.0) == "short"
    assert performance.bucket(13.04) == performance.bucket(20.0) == "narrative"
    for name, never in (("anthony_mandler", "very_short"), ("visual_sampling", "narrative")):
        seen = {performance.choose_length("t", [], 15, f"r{i}", director=name)["bucket"] for i in range(40)}
        assert never not in seen, (name, seen)
        for i in range(10):
            c = performance.choose_length("t", [], 15, f"r{i}", director=name)
            lo, hi = v3.duration(name)
            assert lo - 1e-6 <= c["min"] and c["max"] <= hi + 1e-6
    monkeypatch.setenv("CARLECOOL_LENGTH", "narrative")  # the owner's override wins over the duo
    assert performance.choose_length("t", [], 15, "r", director="visual_sampling")["bucket"] == "narrative"


def test_six_seconds_is_possible_end_to_end_in_the_length_plan():
    from carlecool.analysis import MIN_REEL, grid_length
    assert MIN_REEL <= 6.0
    beats = [i * 0.5 for i in range(80)]  # 120 BPM: 3 bars = exactly 6 s on the detected grid
    assert grid_length(beats, 0.0, 3, 6.2, 40.0) == pytest.approx(6.0)


# ------------------------------------------------------------------ rotation

def test_v3_rotation_is_balanced_over_35_days_including_a_clock_change(monkeypatch):
    start = date(2027, 3, 14)  # 28 Mar 2027: CET → CEST inside the window
    monkeypatch.setattr(rotation, "v3_from", lambda: start)
    plan = rotation.plan(start, 35)
    assert {s.director for s in plan if s.number == rotation.SPORT_SLOT} == {"sport"}
    free = [s for s in plan if s.number != rotation.SPORT_SLOT]
    assert Counter(s.director for s in free) == {d: 28 for d in rotation.ORDER_V3}
    for n in (1, 2, 3, 5):
        assert Counter(s.director for s in free if s.number == n) == {d: 7 for d in rotation.ORDER_V3}
    for d in range(35):
        day = [s.director for s in plan if s.day == start + timedelta(days=d) and s.number != rotation.SPORT_SLOT]
        assert len(set(day)) == 4
    clock = [s for s in plan if s.day in (date(2027, 3, 27), date(2027, 3, 28))]
    assert all(s.starts.strftime("%H:%M") in ("05:17", "08:47", "12:17", "17:17", "20:47") for s in clock)
    assert all(rotation.parse_key(s.key).director == s.director for s in plan)  # retries resolve the same


def test_v3_rotation_is_off_until_the_owner_sets_v3_from(monkeypatch):
    monkeypatch.setattr(rotation, "v3_from", lambda: None)
    assert "visual_sampling" not in {s.director for s in rotation.plan(date(2027, 1, 1), 20)}
    # owner, 15 Dec 2026: V3 rotation starts on 16 Dec 2026 (Berlin day); the old plan runs before it
    assert json.loads(rotation.CONFIG.read_text())["v3_from"] == "2026-12-16"


# ------------------------------------------------------------------ formats, twist, branding, brief

def test_twist_rate_types_and_refusals(monkeypatch):
    monkeypatch.delenv("CARLECOOL_TWIST", raising=False)
    drawn = [twist.choose("visual_sampling", f"run{i}") for i in range(500)]
    active = [t for t in drawn if t["active"]]
    assert 0.14 < len(active) / 500 < 0.26
    assert {t["type"] for t in active} <= set(v3.block("visual_sampling")["creative_twist"]["types"])
    monkeypatch.setenv("CARLECOOL_TWIST", "scale_transformation")
    t = twist.choose("woodkid", "x")
    assert t["active"] is False and "no renderer" in t["reason"]
    monkeypatch.setenv("CARLECOOL_TWIST", "off")
    assert twist.choose("woodkid", "x")["active"] is False


def test_branding_keeps_the_owner_signature_unless_tested(monkeypatch):
    monkeypatch.delenv("CARLECOOL_BRANDING", raising=False)
    assert branding.choose("woodkid", "r")["variant"] == "early_signature"
    monkeypatch.setenv("CARLECOOL_BRANDING", "test")
    variants = {branding.choose("visual_sampling", f"r{i}")["variant"] for i in range(60)}
    assert variants <= set(branding.IMPLEMENTED) and "end_title" in variants


def test_brief_is_complete_and_follows_the_duo():
    b = brief.make("anthony_mandler", track_id="1", excerpt="hook", theme="road_trip",
                   format_choice={"format": "impossible_loop"}, twist={"active": False}, run_key="r")
    for key in ("director_id", "director_version", "creative_concept", "narrative_format", "visual_question",
                "opening_action", "payoff", "resolution", "loop_concept", "required_shot_roles",
                "musical_anchors", "continuity_requirements", "creative_twist", "fallback_concept"):
        assert key in b
    assert b["creative_partner"] == "Ringan Ledwidge" and b["required_shot_roles"][0] == "hook"


# ------------------------------------------------------------------ sampling plan

def _feats(n_beats=40, pause_at=None):
    beats = tuple(i * 0.5 for i in range(n_beats))
    energy = [0.8] * n_beats
    if pause_at is not None:
        energy[pause_at] = 0.2
    return AudioFeatures(bpm=120, energy=.5, excerpt_start=0, mood="x", seconds=60, beats=beats,
                         beat_energy=tuple(energy), downbeats=beats[::4])


def test_sampling_plan_needs_musical_and_visual_basis():
    board = [Shot(i % 3, 1.0, 2.0) for i in range(6)]
    moving = np.r_[np.zeros(30), np.full(30, 9.0), np.zeros(60)]
    still = np.zeros(120)
    plan = sampling.plan(board, _feats(pause_at=15), {0: moving, 1: still, 2: moving}, [12.0] * 3,
                         ["stutter", "freeze", "recursive_zoom"], fps=30, max_share=0.5)
    kinds = {e["kind"] for e in plan["effects"].values()}
    assert "freeze" in kinds  # beat 15 = 7.5 s lies in shot 3 (6–8 s), within 0.8 s of its end
    assert plan["skipped"]["recursive_zoom"] == "not implemented in this version"
    for i, e in plan["effects"].items():
        assert 0 < i < len(board) - 1
        if e["kind"] == "stutter":
            assert board[i].source_index != 1  # never on a still clip
    none = sampling.plan(board, _feats(), {0: still, 1: still, 2: still}, [12.0] * 3, ["stutter"], fps=30,
                         max_share=0.5)
    assert none["effects"] == {} and "no movement" in none["skipped"]["stutter"]


def test_climax_is_never_frozen():
    # run 51168147452: the only musical pause lay in the climax, which was frozen there
    board = [Shot(i % 3, 1.0, 2.0) for i in range(6)]
    args = (board, _feats(pause_at=15), {}, [12.0] * 3, ["freeze"])
    assert sampling.plan(*args, fps=30)["effects"][3]["kind"] == "freeze"
    kept = sampling.plan(*args, fps=30, no_freeze={3})
    assert kept["effects"] == {} and "climax stays in motion" in kept["skipped"]["freeze"]
    assert sampling.plan(*args, fps=30, no_freeze={2})["effects"][3]["kind"] == "freeze"  # elsewhere allowed


def test_anchored_shot_stutters_from_its_impulse_and_is_never_reversed():
    board = [Shot(i % 3, 1.0, 2.0) for i in range(6)]
    steady = np.full(120, 5.0)
    plan = sampling.plan(board, _feats(), {0: steady, 1: steady, 2: steady}, [12.0] * 3,
                         ["stutter", "reverse"], fps=30, max_share=1.0, anchors={2: 4.5})
    eff = plan["effects"].get(2)
    assert eff is None or (eff["kind"] == "stutter" and eff["beat_s"] == 4.5)
    assert all(not (i == 2 and e["kind"] == "reverse") for i, e in plan["effects"].items())


def test_match_order_brings_alike_shapes_together():
    shapes = {0: "circle", 1: "bars", 2: "circle", 3: "bars", 4: "square"}
    board = [Shot(0, 0.0, 1.0), Shot(1, 0.0, 1.0), Shot(2, 0.0, 1.0), Shot(3, 0.0, 1.0), Shot(4, 0.0, 1.0)]

    def grab(path, t):
        return path
    out, matches = sampling.match_order(board, list(range(5)), [5.0] * 5, locked={0, 4},
                                        grab=grab, describe=lambda k: shapes[k],
                                        compare=lambda a, b: 1.0 if a == b else 0.1)
    assert [sh.source_index for sh in out][0] == 0 and matches
    assert any(shapes[out[i].source_index] == shapes[out[i + 1].source_index] for i, _ in matches)


# ------------------------------------------------------------------ rendered effects (FFmpeg)

@pytest.mark.skipif(not FFMPEG, reason="ffmpeg missing")
@pytest.mark.parametrize("kind", ["stutter", "freeze", "reverse"])
def test_effects_render_and_verify(tmp_path, kind):
    src = tmp_path / "src.mp4"
    ff("-f", "lavfi", "-i", "testsrc2=size=320x128:rate=30:d=3", "-vf",
       "crop=72:128:x='t*30':y=0", "-pix_fmt", "yuv420p", str(src))  # a steady pan
    frames = 45
    effect = {"stutter": {"kind": "stutter", "start_frame": 10, "size": 6, "repeats": 2},
              "freeze": {"kind": "freeze", "hold_from_frame": 30},
              "reverse": {"kind": "reverse"}}[kind]
    out = tmp_path / "out.mp4"
    chain = ["fps=30"] + sampling.filters(effect, 30, frames, 72, 128)
    ff("-ss", "0.5", "-i", str(src), "-frames:v", str(frames), "-vf", ",".join(chain),
       "-c:v", "libx264", "-qp", "0", "-pix_fmt", "yuv444p", str(out))
    got = vision.frames(out, 0.0, frames, 30)
    assert len(got) == frames
    if kind == "reverse":
        a = sampling.global_shift(vision.frames(src, 0.5, frames, 30))
        b = sampling.global_shift(got)
        assert a * b < 0
    else:
        assert sampling.verify(effect, got, 30)["verified"] is True


# ------------------------------------------------------------------ post-render validation

@pytest.mark.skipif(not FFMPEG, reason="ffmpeg missing")
def test_validation_measures_cuts_av_and_black_frames(tmp_path):
    parts = []
    for k, (colour, d) in enumerate((("red", 1.0), ("blue", 0.5), ("black", 0.5), ("green", 1.0))):
        p = tmp_path / f"p{k}.mp4"
        ff("-f", "lavfi", "-i", f"color=c={colour}:size=90x160:rate=30:d={d}", "-pix_fmt", "yuv420p", str(p))
        parts.append(p)
    (tmp_path / "list.txt").write_text("".join(f"file '{p.name}'\n" for p in parts))
    video = tmp_path / "v.mp4"
    ff("-f", "concat", "-safe", "0", "-i", str(tmp_path / "list.txt"), "-c", "copy", str(video))
    reel = tmp_path / "reel.mp4"
    # a click every 0.5 s: the audible accents the cuts are checked against (audit 15 Dec: the
    # exported audio is the reference, a steady tone gives none)
    ff("-i", str(video), "-f", "lavfi", "-i",
       "aevalsrc='0.4*sin(2*PI*900*t)*lt(mod(t\\,0.5)\\,0.012)':s=48000:d=3", "-map", "0:v", "-map", "1:a",
       "-c:v", "copy", "-c:a", "aac", "-shortest", str(reel))
    m = validation.measure(reel, fps=30, planned_cuts=[1.0, 1.5, 2.0], music_events=[0.0, 1.0, 1.5, 2.0, 2.5],
                           motion={"errors_ms": [10, -20, 95], "planned": 4}, planned_holds=[], planned_length=3.0)
    assert m["cuts_matched"] == 3 and m["cuts_checked_against_audio"] == 3 and m["cut_sync_within_40ms"] == 1.0
    assert m["motion_sync_within_80ms"] == pytest.approx(2 / 3, abs=1e-3)
    assert m["motion_unmeasurable_share"] == 0.25
    assert m["black_frames"] >= 14
    assert m["av_start_offset_ms"] is not None and abs(m["av_end_offset_ms"]) < 40
    assert m["verdict"]["status"] == "limited" and any("black" in v for v in m["verdict"]["violations"])
    assert m["verdict"]["technical"] == "failed" and m["verdict"]["creative"] == "awaiting owner review"


def test_missing_measurements_are_never_counted_as_hits():
    """Audit 15 Dec (P0.4): a gap is "unverified", never "ok"."""
    m = {"cuts_planned": 3, "cut_sync_within_80ms": None, "motion_events_planned": 2,
         "motion_sync_within_80ms": None, "av_start_offset_ms": 0.0, "av_end_offset_ms": 0.0}
    v = validation.verdict(m, {}, 33.3)
    assert "cuts ±80 ms" in v["unmeasured"] and "motion ±80 ms" in v["unmeasured"]
    assert v["technical"] == "unverified" and v["status"] == "unverified" and not v["violations"]


@pytest.mark.skipif(not FFMPEG, reason="ffmpeg missing")
def test_opening_flags_a_black_static_start(tmp_path):
    p = tmp_path / "black.mp4"
    ff("-f", "lavfi", "-i", "color=c=black:size=90x160:rate=30:d=3", "-pix_fmt", "yuv420p", str(p))
    o = opening.measure(p, 30, None)
    assert "black first frame" in o["flags"] and any("static" in f for f in o["flags"])


# ------------------------------------------------------------------ manifest, learning, mail

def test_manifest_has_every_field_and_no_urls(tmp_path):
    meta = {"reel_facts": {"director": "woodkid", "excerpt_start": 3.0, "experiment": "excerpt"},
            "duration": 12.0, "creative_brief": {"director_version": "3.0.0", "creative_partner": "Fleur Fortuné"},
            "footage_sources": [{"id": "a", "provider": "wikimedia", "license": "CC0",
                                 "page_url": "https://example.org/x", "note": "see https://signed.example/abc"}],
            "edit_plan": [{"source_index": 0, "source_offset": 1.0, "duration": 2.0}]}
    m = manifest.build(meta, audio=None, director_file=None)
    assert set(manifest.FIELDS) <= set(m)
    assert "http" not in json.dumps(m)
    assert m["excerpt_end"] == 15.0 and m["director_version"] == "3.0.0"


def test_manifest_reads_the_real_track_id_time_attempts_and_hash():
    """Audit 15 Dec: track_id was empty (main writes it at the top level) and processing_time
    0.0 (timer started at the late manifest import)."""
    import time
    meta = {"track_id": "1000", "sha256": "ab" * 32,
            "reel_facts": {"experiment": "excerpt", "trend_variant": "A"},
            "v3": {"validation": {"render_attempts": 2}, "corrections": [{"pass": 1, "fix": "audio re-muxed"}]}}
    m = manifest.build(meta, audio=None, director_file=None, started=time.time() - 42)
    assert m["track_id"] == "1000"
    assert 41 <= m["processing_time"] <= 60 and m["processing_time_from"] == "production start"
    assert m["render_attempts"] == 2 and m["corrections"][0]["fix"] == "audio re-muxed"
    assert m["export_sha256"] == "ab" * 32 and m["experiment_id"] == "excerpt-A-" + "ab" * 6


def _confident(lift=0.3):
    return {"decided": True, "lift": lift, "n_yes": 30, "n_no": 31, "interval": [0.2, 0.5]}


def _model(**over):
    from datetime import datetime, timezone
    m = {"version": 2, "platform": "tiktok", "observations": 60,
         "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
         "question": _confident(), "text": {"decided": False},
         "roles": {"gear": _confident(), "car": {"decided": False}}, "length": _confident()}
    m.update(over)
    return m


def test_learning_modes(monkeypatch):
    model = _model()
    monkeypatch.delenv("CARLECOOL_LEARNING", raising=False)
    assert performance.applied_model(model, "r") == ({}, {"mode": "report_only", "applied": []})
    monkeypatch.setenv("CARLECOOL_LEARNING", "controlled_application")
    runs = [performance.applied_model(model, f"r{i}") for i in range(300)]
    explored = sum(1 for _, info in runs if info.get("exploration"))
    assert 0.22 < explored / 300 < 0.38
    applied, info = next((m, i) for m, i in runs if not i.get("exploration"))
    assert set(applied) == {"question", "roles"} and set(applied["roles"]) == {"gear"}
    # audit 15 Dec: eligible is not applied; length is never handed on (choose_length ignores it)
    assert info["applied"] == [] and "length" not in applied and set(info["eligible"]) == {"question", "role:gear"}


def test_learning_gate_rejects_weak_old_or_foreign_models(monkeypatch):
    """Audit 15 Dec: a version-1 model with ONE observation was logged as applied."""
    from datetime import datetime, timedelta, timezone
    monkeypatch.setenv("CARLECOOL_LEARNING", "controlled_application")
    old = (datetime.now(timezone.utc) - timedelta(days=40)).isoformat(timespec="seconds")
    for bad, why in ((_model(version=1, observations=1), "version"), (_model(observations=1), "observations"),
                     (_model(platform="instagram"), "platform"), (_model(built_at=old), "days old"),
                     (_model(built_at=None), "build time")):
        keep, info = performance.applied_model(bad, "r1")
        assert keep == {} and info["applied"] == [] and why in info["blocked"], (why, info)
    # "decided" alone (no evidence fields) is not enough
    keep, info = next((k, i) for k, i in (performance.applied_model(_model(question={"decided": True, "lift": 0.4}),
                                                                     f"x{j}") for j in range(20))
                      if not i.get("exploration"))
    assert "question" not in keep


def test_only_executed_changes_count_as_applied():
    learning = {"mode": "controlled_application", "applied": []}
    performance.note_applied(learning, "roles", ("a", "b"), ("a", "b"))   # model changed nothing
    assert learning["applied"] == []
    performance.note_applied(learning, "roles", ("a", "b"), ("b", "a"))
    performance.note_applied(learning, "roles", ("a", "b"), ("b", "a"))
    assert learning["applied"] == ["roles"]


def test_hook_winner_does_not_steer_in_report_only(monkeypatch):
    """main reads the song's hook winner; only a gated CONTROLLED_APPLICATION may use it."""
    import inspect
    from carlecool import main as main_mod
    src = inspect.getsource(main_mod)
    i = src.index('winner = winner if winner in hook_experiment.STRATEGIES else None')
    gate = src[i:i + 600]
    assert 'learning_mode() != "controlled_application"' in gate and "model_gate(perf_model)" in gate
    assert "winner = None" in gate
    monkeypatch.setenv("CARLECOOL_LEARNING", "report_only")
    assert performance.learning_mode() == "report_only" and performance.model_gate(_model()) is None


def test_mail_shows_measured_values_and_says_what_is_missing():
    meta = {"creative_brief": {"creative_director": "François Rousselet", "creative_partner": "Oscar Hudson",
                               "identity": "VISUAL SAMPLING", "creative_concept": "everything is a sample"},
            "duration": 8.0, "reel_facts": {"length_requested": "very_short", "length_achieved": "very_short",
                                            "bpm": 120, "excerpt": "hook", "excerpt_start": 4.0},
            "v3": {"validation": {"cut_sync_within_80ms": None, "motion_sync_within_80ms": 0.8,
                                  "motion_events_measured": 4, "motion_events_planned": 5,
                                  "loop": {"rendered": True, "measured": False},
                                  "verdict": {"status": "ok", "violations": [], "unmeasured": ["cuts ±80 ms"]}},
                   "twist": {"active": False, "reason": "not drawn (20 % plan)"}}}
    rows = dict(review.v3_rows(meta))
    assert rows["DUO"].startswith("François Rousselet × Oscar Hudson")
    assert "nicht gemessen" in rows["SYNC"] and "4/5 gemessen" in rows["SYNC"]
    assert rows["LOOP"].startswith("gerendert, nicht messbar")
    assert rows["TECHNIK"].startswith("nicht vollständig prüfbar") and "Messlücken: cuts ±80 ms" in rows["TECHNIK"]
    assert rows["KREATIV"].startswith("deine Abnahme")


def test_one_timing_definition_for_frame_differences():
    """Audit: general and sport motion sync differed by ~167 ms; both use look.impulse_time now."""
    from carlecool import look, sport_edit
    src = Path(sport_edit.__file__).read_text()
    assert "impulse_time" in src
    assert look.impulse_time(0, 6) == pytest.approx(1 / 12)  # midpoint of the first frame pair


# ------------------------------------------------------------------ audio timing (V3 audit)

def _clicks(bpm, seconds=20):
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import audio_sweep
    y, truth = audio_sweep.synth(bpm, seconds=seconds)
    return y.astype(np.float32), truth


@pytest.mark.parametrize("bpm", [70, 120, 175])
def test_beats_move_onto_the_audible_attack(bpm):
    pytest.importorskip("librosa")
    from carlecool import analysis
    y, truth = _clicks(bpm)
    late = truth[2:-2] + 0.036  # librosa's lag measured in the sweep
    out, info = analysis.attack_correction(y, 22050, late)
    assert info["applied"] and -40 < info["median_ms"] < -30
    assert np.max(np.abs(out - truth[2:-2])) < 0.003


def test_attack_correction_leaves_scattered_or_silent_material_alone():
    pytest.importorskip("librosa")
    from carlecool import analysis
    noise = np.random.RandomState(0).randn(22050 * 10).astype(np.float32) * 0.01
    beats = np.arange(0.5, 9.5, 0.5)
    out, info = analysis.attack_correction(noise, 22050, beats)
    assert info["applied"] is False and np.array_equal(out, beats)


@pytest.mark.parametrize("scatter_ms, applied", [(16, True), (45, False)])
def test_a_whole_song_with_scattered_hits_gets_its_common_shift(scatter_ms, applied):
    """24 Dec: five of the ten songs scatter by 15-25 ms (IQR) and stayed 40-46 ms late in the daily Reels."""
    pytest.importorskip("librosa")
    from carlecool import analysis
    sr, rng = 22050, np.random.default_rng(3)
    y = (.002 * rng.standard_normal(sr * 90)).astype(np.float32)
    hits, x = np.arange(140) * .6 + 1.0, np.arange(int(.03 * sr)) / sr
    for h in hits + rng.normal(0, scatter_ms / 1000, len(hits)):
        y[int(h * sr):int(h * sr) + len(x)] += (rng.standard_normal(len(x)) * np.exp(-x / .006) * .5).astype(np.float32)
    late = hits + .043
    out, info = analysis.attack_correction(y, sr, late)
    assert info["applied"] is applied
    if applied:
        assert info["snapped"] == 0 and np.allclose(np.diff(out), np.diff(late))      # one shift, no jitter
        assert abs(float(np.median(out - hits))) < .008
        few, short = analysis.attack_correction(y[:sr * 30], sr, late[late < 29])     # too few beats to be sure
        assert short["applied"] is False and np.array_equal(few, late[late < 29])
    else:
        assert np.array_equal(out, late)


def test_random_hits_never_move_the_beats_of_a_long_song():
    pytest.importorskip("librosa")
    from carlecool import analysis
    beats = np.arange(1.0, 88.0, 0.5)
    for seed in range(4):
        noise = np.random.RandomState(seed).randn(22050 * 90).astype(np.float32) * 0.05
        out, info = analysis.attack_correction(noise, 22050, beats)
        assert info["applied"] is False and np.array_equal(out, beats)


def test_grid_length_ignores_a_squeezed_end_beat():
    from carlecool.analysis import grid_length
    beats = [i * 0.75 for i in range(16)] + [11.25 + 0.604, 11.25 + 1.208]  # tracker squeezed the end
    assert grid_length(beats, 0.0, 4, 11.889, 60.0) == pytest.approx(12.0, abs=0.002)


def test_every_v3_key_is_read_by_the_function_the_map_names():
    """No config without effect: each named function exists and its source reads the key."""
    import importlib
    import inspect
    for key, readers in v3.CONSUMERS.items():
        found = False
        for ref in readers.split():
            mod, func = ref.split(".")
            fn = getattr(importlib.import_module(f"carlecool.{mod}"), func)
            src = inspect.getsource(fn)
            found |= key in src or (key in ("creative_director", "creative_partner", "identity", "version")
                                    and mod == "review")
        assert found, f"{key}: none of {readers} reads it"


def test_required_motion_sync_makes_an_unmeasured_reel_limited():
    m = {"cuts_planned": 2, "cuts_checked_against_audio": 2, "cut_measurement_coverage": 1.0,
         "cut_sync_within_80ms": 1.0, "median_sync_error_ms": 10, "motion_sync_within_80ms": None,
         "av_start_offset_ms": 0.0, "av_end_offset_ms": 0.0}
    assert validation.verdict(m, {}, 33.3)["technical"] == "passed"
    v = validation.verdict(m, {}, 33.3, motion_required=True)
    assert v["technical"] == "failed" and "no movement measured" in v["violations"][0]


def test_performance_group_uses_the_duo_dimensions():
    meta = {"reel_facts": {"director": "visual_sampling", "length_achieved": "short"},
            "story_format": {"format": "perfect_sync"},
            "v3": {"sampling": {"effects": [{"kind": "stutter"}]}}}
    g = manifest.performance_group(meta)
    assert list(g) == v3.block("visual_sampling")["performance_memory"]["dimensions"]
    assert g["technique"] == ["stutter"] and g["format"] == "perfect_sync"


def test_live_config_switches_to_v3_on_16_dec_2026():
    """The real data/rotation.json: old plan on 15 Dec, five duos from 16 Dec, sport always at 17:17."""
    old = rotation.plan(date(2026, 12, 15), 1)
    new = rotation.plan(date(2026, 12, 16), 35)
    assert "visual_sampling" not in {s.director for s in old}
    assert all(s.director == "sport" and s.starts.strftime("%H:%M") == "17:17"
               for s in new if s.number == rotation.SPORT_SLOT)
    free = [s.director for s in new if s.number != rotation.SPORT_SLOT]
    assert Counter(free) == {d: 28 for d in rotation.ORDER_V3}


def test_changing_a_v3_value_changes_what_production_does(monkeypatch):
    """Audit 15 Dec: the consumer map was proven only by strings in the source. Here each value
    is changed and the consumer's OUTPUT must change with it."""
    from carlecool import directors
    base = json.loads(json.dumps(directors.get("woodkid")))

    def with_v3(**changes):
        doc = json.loads(json.dumps(base))
        doc["v3"].update(changes)
        monkeypatch.setattr(directors, "get", lambda n, d=doc: d if n == "woodkid" else None)

    with_v3()
    before = {"formats": v3.format_weights("woodkid", sport=True), "tech": v3.techniques("woodkid"),
              "want": v3.wanted_prompts("woodkid"), "neg": v3.negative_prompts("woodkid"),
              "dur": v3.duration("woodkid")}
    nd = dict(base["v3"]["narrative_direction"], formats={"perfect_sync": 1.0})
    eg = dict(base["v3"]["editing_grammar"], techniques=["freeze"])
    with_v3(narrative_direction=nd, editing_grammar=eg, camera_language=["a slow dolly over wet stone"],
            negative_rules=["no neon"], duration=[6, 9])
    assert v3.format_weights("woodkid", sport=True) == {"perfect_sync": 1.0} != before["formats"]
    assert v3.techniques("woodkid") == ["freeze"] != before["tech"]
    assert "a slow dolly over wet stone" in v3.wanted_prompts("woodkid") and v3.wanted_prompts("woodkid") != before["want"]
    assert v3.negative_prompts("woodkid") == ["no neon"] != before["neg"]
    assert v3.duration("woodkid") == (6.0, 9.0) != before["dur"]
    # quality_gate: the same measurement passes a loose gate and fails a strict one
    m = {"cuts_planned": 4, "cuts_checked_against_audio": 4, "cut_measurement_coverage": 1.0,
         "cut_sync_within_80ms": 0.75, "median_sync_error_ms": 30, "av_start_offset_ms": 0.0, "av_end_offset_ms": 0.0}
    assert validation.verdict(m, {"cut_within_80ms": 0.7}, 41.7)["technical"] == "passed"
    assert validation.verdict(m, {"cut_within_80ms": 0.9}, 41.7)["technical"] == "failed"
    # motion_sync.required: the same reel without measured movement passes or fails
    assert validation.verdict(m, {"cut_within_80ms": 0.7}, 41.7, motion_required=True)["technical"] == "failed"
