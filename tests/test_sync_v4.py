"""Sync V4 phase 1: placed movements stay on the music until the export (docs/sync-v4.md)."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from carlecool import edit, edit_sync, framing, look, render, sync_v4, validation
from carlecool.analysis import AudioFeatures
from carlecool.cinematic import Shot

FFMPEG = shutil.which("ffmpeg")
needs_ffmpeg = pytest.mark.skipif(not FFMPEG, reason="ffmpeg missing")
FPS_SRC, W, H = 60, 180, 320


def _clip(path, jump_s, seed, seconds=9.0, takes=0.0):
    """60 fps clip in which a bright body changes its place once, exactly at `jump_s` (`takes` > 0: as a
    real movement of that many seconds, fastest at `jump_s`; one step is a jump cut, not a movement)."""
    rng = np.random.RandomState(seed)
    bg = (rng.rand(H // 10, W // 10) * 90 + 40).repeat(10, 0).repeat(10, 1).astype(np.uint8)
    frames = []
    for i in range(int(seconds * FPS_SRC)):
        f = bg.copy()
        x = 100 if i >= round(jump_s * FPS_SRC) else 20
        if takes:
            u = min(1.0, max(0.0, (i / FPS_SRC - jump_s) / takes + 0.5))
            x = 20 + round(80 * (3 * u * u - 2 * u ** 3))
        f[110:210, x:x + 60] = 245
        frames.append(f.tobytes())
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{W}x{H}",
                    "-r", str(FPS_SRC), "-i", "-", "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast",
                    "-crf", "12", str(path)], input=b"".join(frames), check=True)
    return path


# ---- slow motion and speed ramp
@pytest.mark.parametrize("tempo", [(1.5, False), (1.3, False), sync_v4.RAMP])
def test_the_time_maps_are_inverse(tempo):
    for t in np.linspace(0, 3, 31):
        assert sync_v4.to_source(sync_v4.to_output(t, tempo), tempo) == pytest.approx(t)


@needs_ffmpeg
@pytest.mark.parametrize("tempo", [(1.5, False), (1.3, False), sync_v4.RAMP])
def test_a_slowed_movement_is_back_on_the_accent_in_the_rendered_shot(tmp_path, tempo):
    src = _clip(tmp_path / "s.mp4", 4.0, 1)
    moment = look.refine_impulse(src, 4.0)
    shot, accent = Shot(0, round(moment - 0.9, 4), 2.0), 0.9   # aligned in real time

    def shown(s, around=accent):
        out = tmp_path / "o.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{s.source_offset:.3f}", "-i", str(src), "-vf",
                        f"{sync_v4.tempo_filter(tempo)},fps=24", "-frames:v", "48", str(out)], check=True)
        return look.refine_impulse(out, around, lo=0.0, hi=2.0)
    # 1.5× puts it 450 ms late: outside the ±300 ms the render check searches ("unmeasured")
    late = shown(shot, sync_v4.to_output(accent, tempo))
    assert late is not None and late - accent > 0.15          # the fault: setpts moves the movement
    fixed, kept = sync_v4.retime(shot, 0.0, [accent], {0.9: (0, moment)}, tempo, 9.0)
    assert kept == tempo                                       # still slow motion
    assert shown(fixed) == pytest.approx(accent, abs=1 / 24)
    # only footage of the real-time window is used
    assert shot.source_offset <= fixed.source_offset
    assert fixed.source_offset + sync_v4.to_source(2.0, tempo) <= shot.source_offset + 2.0 + 1e-3


def test_real_time_when_the_movement_cannot_be_placed():
    shot, slow = Shot(0, 1.0, 2.0), (1.5, False)
    assert sync_v4.retime(shot, 4.0, [], {}, slow, 9.0) == (shot, slow)                      # not synced
    two = {5.0: (0, 2.0), 5.6: (0, 2.6)}
    assert sync_v4.retime(shot, 4.0, [5.0, 5.6], two, slow, 9.0) == (shot, sync_v4.REAL_TIME)
    assert sync_v4.retime(shot, 4.0, [5.0], {5.0: (0, 0.2)}, slow, 9.0) == (shot, sync_v4.REAL_TIME)   # before 0
    assert sync_v4.retime(shot, 4.0, [5.0], {5.0: (0, 2.0)}, slow, 2.0) == (shot, sync_v4.REAL_TIME)   # clip too short


def _song(tmp_path):
    """Kick on every half second, 120 BPM, bars of four."""
    audio = tmp_path / "a.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    "aevalsrc='0.8*sin(2*PI*55*t)*exp(-25*mod(t,0.5))':s=44100:d=14", str(audio)], check=True)
    beats = tuple(i * 0.5 for i in range(20))
    f = AudioFeatures(120.0, 1.0, 0.0, "cinematic", 14.0, beats=beats, downbeats=beats[::4], kicks=beats,
                      beat_energy=tuple(0.4 + 0.02 * (i % 7) for i in range(20)))
    return audio, f


def _reel(tmp_path, monkeypatch, mode):
    monkeypatch.setenv("CARLECOOL_SYNC_V4", mode)
    monkeypatch.setenv("REEL_WIDTH", "270")
    monkeypatch.setenv("REEL_HEIGHT", "480")
    monkeypatch.setenv("CARLECOOL_TEXT_AVOID", "off")
    clips = [_clip(tmp_path / f"{i}.mp4", 4.0 + 0.37 * i, i + 1, takes=0.3) for i in range(5)]
    audio, f = _song(tmp_path)
    rules = {"min": 1.0, "avg": [1.8, 2.2], "max": 2.2, "sync": "downbeat"}
    style = {"slowmo": 1.5, "slowmo_share": [0.5, 0.6], "cut_rules": rules}
    out = tmp_path / mode / "r.mp4"
    return out, render.render_reel(audio, clips, f, out, 10.0, fit_email=False, look=style, dna=[{}] * 5,
                                   v3_director="anthony_mandler")


@needs_ffmpeg
def test_a_whole_reel_with_slow_motion_keeps_its_movements_on_the_music(tmp_path, monkeypatch):
    out, d = _reel(tmp_path, monkeypatch, "on")
    # Cuts stay on the One, movements are placed inside the shots
    assert all(min(abs(c - 2.0 * k) for k in range(6)) <= 1 / 24 for c in d["cut_times"])
    assert d["sync_points"] and all(min(abs(p - c) for c in [0, *d["cut_times"], 10]) > 0.09 for p in d["sync_points"])
    assert d["sync_engine"]["retimed_shots"] and d["slowmo_shots"] >= 1
    # measured in the finished file
    assert d["motion_sync"]["points"] == len(d["sync_points"])
    assert max(abs(e) for e in d["motion_sync"]["errors_ms"]) <= 43
    facts = validation.sync_facts(d)
    assert facts["engine"] == "v4" and facts["motion_within_80ms"] == 1.0 and facts["motion_coverage"] == 1.0
    json.dumps(facts)


@needs_ffmpeg
def test_switched_off_a_downbeat_director_still_gets_no_movement_inside_the_bar(tmp_path, monkeypatch):
    """The V3 path is unchanged (off is the default): the same Reel, no new behaviour."""
    out, d = _reel(tmp_path, monkeypatch, "off")
    assert d["sync_points"] == [] and d["sync_engine"] == {"version": "v3", "dropped": [], "retimed_shots": [],
                                                           "realtime_shots": []}


# ---- later storyboard changes
BOARD = [Shot(0, 1.0, 2.0), Shot(1, 1.0, 2.0), Shot(2, 1.0, 2.0), Shot(3, 1.0, 2.0)]
IMPULSES = {2.5: (1, 1.5), 4.5: (2, 1.5)}


@pytest.mark.parametrize("change,kept,why", [
    (lambda b: b, [2.5, 4.5], None),
    (lambda b: [b[0], b[3], b[2], b[1]], [4.5], "another clip"),                         # ending / mix balance
    (lambda b: [b[0], Shot(1, 3.0, 2.0), *b[2:]], [4.5], "off the accent"),              # another take
    (lambda b: [Shot(0, 1.0, 1.5), *b[1:]], [], "off the accent"),                       # moved cut
    (lambda b: b[:2], [2.5], "outside the edit"),
])
def test_every_later_change_is_checked_and_stale_points_are_removed_with_a_reason(change, kept, why):
    dropped = []
    out = sync_v4.recheck([2.5, 4.5], IMPULSES, change(BOARD), "ending", dropped)
    assert out == kept and len(dropped) == 2 - len(kept)
    if why:
        assert why in dropped[0]["why"] and dropped[0]["stage"] == "ending"


def test_a_point_without_a_clear_impulse_is_never_counted():
    dropped = []
    assert sync_v4.recheck([2.5], {}, BOARD, "story format", dropped) == []
    assert dropped[0]["why"] == "no clear movement impulse"


def test_a_movement_cut_off_at_the_end_of_the_clip_is_not_a_point():
    """_refine_sync clips the offset to the clip; the movement then misses its accent."""
    impulses, dropped = {}, []
    refine, look.refine_impulse = look.refine_impulse, lambda *a, **k: 3.2
    try:
        shots, points = edit_sync.refine_sync([Shot(0, 2.0, 2.0)], [None], [1.0], ["x"], [4.0], impulses=impulses)
    finally:
        look.refine_impulse = refine
    assert points == [1.0] and shots[0].source_offset == 2.0
    assert sync_v4.recheck(points, impulses, shots, "alignment", dropped) == []
    assert "200 ms" in dropped[0]["why"]


def test_the_renderer_checks_after_every_stage():
    text = "".join(Path(m.__file__).read_text(encoding="utf-8") for m in (edit, edit_sync))
    for stage in ("alignment", "hook comparison", "story format", "ending", "loop seam", "mix balance"):
        assert f'recheck("{stage}", ' in text, stage
    assert 'recheck_shot(' in (framed := Path(framing.__file__).read_text(encoding="utf-8")) and '"text avoidance"' in framed


# ---- two grids
def test_movement_grid_uses_hits_inside_the_shot():
    f = AudioFeatures(120.0, 1.0, 0.0, "x", 8.0, beats=(0, .5, 1, 1.5, 2, 2.5, 3, 3.5, 4, 4.5, 5, 5.5),
                      kicks=(0, .25, 1.01, 2, 2.75, 4.0), snares=(1.6,))
    grid = sync_v4.motion_grid(f, [Shot(0, 0, 2), Shot(1, 0, 2), Shot(2, 0, 2)])
    assert grid == [1.01, 1.6,       # shot 1: onset on a beat and snare, not the off-beat onset at 0.25
                    2.75,            # shot 2: only an off-beat onset is audible
                    4.5, 5.0, 5.5]   # shot 3: nothing audible inside → the beats


# ---- permanent sync values
def test_sync_facts_are_compact_complete_and_carry_no_sources():
    d = {"sync_engine": {"version": "v4", "dropped": [{"at_s": 1.0, "stage": "ending", "why": "another clip in this shot"}] * 2},
         "edit_plan": [{"source_index": 0}],
         "v3": {"validation": {"cut_sync_within_80ms": .9, "cut_sync_median_abs_ms": 11, "cut_measurement_coverage": 1.0,
                               "motion_sync_within_80ms": .5, "motion_sync_median_abs_ms": 70,
                               "motion_unmeasurable_share": .333, "motion_events_planned": 3, "motion_events_measured": 2,
                               "median_sync_error_ms": 20,
                               "verdict": {"technical": "failed", "violations": ["motion ±80 ms: 0.5"], "unmeasured": ["x"]}}}}
    assert validation.sync_facts(d) == {
        "structure": None, "engine": "v4", "cut_within_80ms": .9, "cut_median_ms": 11, "cut_coverage": 1.0, "motion_within_80ms": .5,
        "motion_median_ms": 70, "motion_coverage": .667, "motion_planned": 3, "motion_measured": 2,
        "motion_dropped": {"ending": 2}, "median_ms": 20, "technical": "failed",
        "violations": ["motion ±80 ms: 0.5"], "unmeasured": ["x"]}
    assert validation.sync_facts({}) is None


def test_every_variant_stores_its_own_sync_values():
    from carlecool import reel_delivery
    a = reel_delivery.edit_facts({"v3": {"validation": {"cut_sync_within_80ms": 1.0}}}, [])
    b = reel_delivery.edit_facts({"v3": {"validation": {"cut_sync_within_80ms": .5}}}, [])
    assert (a["sync"]["cut_within_80ms"], b["sync"]["cut_within_80ms"]) == (1.0, .5)


# ---- audio sweep
def test_the_sweep_does_not_count_the_first_beat_of_the_next_repeat():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import audio_sweep
    pytest.importorskip("librosa")
    y, truth = audio_sweep.synth(96)
    row = audio_sweep.measure("straight 96", y, truth, 96)
    assert row["beat_max_ms"] < 5 and row["loop_error_ms"] < 5    # was 624 ms: exactly one beat


def test_off_is_the_default_everywhere(monkeypatch):
    monkeypatch.delenv("CARLECOOL_SYNC_V4", raising=False)
    assert not sync_v4.enabled()
    for name in ("daily-reel.yml", "revise-reel.yml"):
        assert "CARLECOOL_SYNC_V4: ${{ vars.CARLECOOL_SYNC_V4 || 'off' }}" in \
            Path(".github/workflows", name).read_text(encoding="utf-8")
