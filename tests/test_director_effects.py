"""Effects per director (24 Dec 2026): freeze on a strong hit, step printing, speed change at the impact."""
import shutil
import subprocess

import numpy as np
import pytest

from carlecool import directors, sampling, v3, vision
from carlecool.analysis import AudioFeatures
from carlecool.cinematic import Shot

FFMPEG = shutil.which("ffmpeg") is not None
MOVING = np.r_[np.zeros(30), np.full(30, 9.0), np.zeros(60)]
STEADY = np.full(120, 5.0) + np.tile([0, 1], 60)


def feats(loud=(), snares=(), pause=None, n=40):
    energy = [0.8] * n
    for k in loud:
        energy[k] = 1.0
    if pause is not None:
        energy[pause] = 0.2
    beats = tuple(i * 0.5 for i in range(n))
    return AudioFeatures(bpm=120, energy=.5, excerpt_start=0, mood="x", seconds=60, beats=beats,
                         beat_energy=tuple(energy), downbeats=beats[::4], snares=tuple(snares))


def board(n=6, seconds=2.0):
    return [Shot(i % 3, 1.0, seconds) for i in range(n)]


def plan(tech, f, **kw):
    timelines = kw.pop("timelines", {0: STEADY, 1: STEADY, 2: STEADY})
    return sampling.plan(board(), f, timelines, [12.0] * 3, tech, fps=24, **kw)


# ---- the rules

def test_freeze_may_sit_on_a_strong_hit_but_prefers_the_pause():
    on_hit = plan(["freeze"], feats(loud=[7]))["effects"]          # 3.5 s, half a second before the end of shot 2
    assert on_hit[1]["hit_s"] == 3.5 and on_hit[1]["hold_from_frame"] == 36
    snare = plan(["freeze"], feats(snares=[3.5]))["effects"]
    assert snare[1]["hit_s"] == 3.5
    both = plan(["freeze"], feats(loud=[7], pause=7))["effects"]
    assert "pause_s" in both[1] and "hit_s" not in both[1]
    assert plan(["freeze"], feats())["effects"] == {}               # every beat alike: no hit, no freeze


def test_freeze_on_a_hit_never_stops_the_climax_or_a_movement_on_the_music():
    f = feats(loud=[7])
    assert plan(["freeze"], f, no_freeze={1})["effects"] == {}
    assert plan(["freeze"], f, anchors={1: 2.5})["effects"] == {}
    assert plan(["freeze"], f, locked={1})["effects"] == {}


def test_step_printing_only_in_dark_moving_shots():
    dark = {0: .2, 1: .2, 2: .2}
    assert plan(["step_print"], feats(), luma=dark)["effects"][1]["kind"] == "step_print"
    assert "no dark picture" in plan(["step_print"], feats(), luma={0: .6, 1: .6, 2: .6})["skipped"]["step_print"]
    assert "no dark picture" in plan(["step_print"], feats())["skipped"]["step_print"]     # brightness unknown
    still = {k: np.zeros(120) for k in range(3)}
    assert "no movement" in plan(["step_print"], feats(), luma=dark, timelines=still)["skipped"]["step_print"]
    synced = plan(["step_print"], feats(), luma=dark, anchors={1: 3.0, 2: 5.0, 3: 7.0, 4: 9.0})
    assert synced["effects"] == {} and "on the music" in synced["skipped"]["step_print"]


def test_speed_change_needs_a_hit_and_real_frames():
    f, fast = feats(loud=[6]), lambda *a: 60.0                        # 3.0 s = one second into shot 2
    got = plan(["impact_ramp"], f, source_fps=fast)["effects"][1]
    assert got["ramp_at_s"] == 1.0
    assert sampling.source_time(got, 0.5) == 0.5 and sampling.source_time(got, 2.0) == 1.5
    assert "high-frame-rate" in plan(["impact_ramp"], f, source_fps=lambda *a: 30.0)["skipped"]["impact_ramp"]
    assert "no strong hit" in plan(["impact_ramp"], feats(), source_fps=fast)["skipped"]["impact_ramp"]
    after = plan(["impact_ramp"], feats(), source_fps=fast, anchors={1: 3.0})["effects"][1]
    assert after["hit_s"] == pytest.approx(3.0 + 1 / 24, abs=1e-3)    # the movement itself stays on its accent


def test_the_techniques_take_turns_and_the_budget_holds():
    f = feats(loud=[7], pause=11)
    first = {next(iter(plan(["freeze", "reverse", "stutter"], f, max_share=0.17, turn=t)["effects"].values()))["kind"]
             for t in range(3)}
    assert first == {"freeze", "reverse", "stutter"}
    for t in range(3):
        assert len(plan(["freeze", "reverse", "stutter"], f, max_share=0.17, turn=t)["effects"]) == 1
    assert plan(["freeze", "stutter"], f, turn=1)["effects"] == plan(["freeze", "stutter"], f, turn=1)["effects"]


def test_each_duo_uses_only_its_own_effects():
    tech = {n: set(v3.techniques(n)) for n in ("dexter_navy", "woodkid", "anthony_mandler", "diamond_visuals",
                                              "sport", "visual_sampling")}
    assert {n for n, t in tech.items() if "step_print" in t} == {"dexter_navy"}
    assert {n for n, t in tech.items() if "impact_ramp" in t} == {"sport"}
    assert {n for n, t in tech.items() if "stutter" in t} == {"diamond_visuals", "visual_sampling"}
    flash = {n for n in tech if (v3.block(n)["editing_grammar"]).get("freeze_flash")}
    assert flash == {"dexter_navy"} and "flash" in directors.get("dexter_navy")["v2"]["transitions"]["allowed"]
    for n, t in tech.items():
        assert v3.validate(n) == [] and t <= set(sampling.IMPLEMENTED)


# ---- rendered pictures

def ff(*args):
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


def render(tmp_path, effect, frames=48):
    src, out = tmp_path / "src.mp4", tmp_path / "out.mp4"
    ff("-f", "lavfi", "-i", "testsrc2=size=640x256:rate=60:d=4", "-vf", "crop=144:256:x='t*60':y=0",
       "-pix_fmt", "yuv420p", str(src))
    before = [sampling.time_filter(effect)] if sampling.time_filter(effect) else []
    chain = before + ["fps=24"] + sampling.filters(effect, 24, frames, 144, 256)
    ff("-ss", "0.5", "-i", str(src), "-frames:v", str(frames), "-vf", ",".join(chain), "-c:v", "libx264", "-qp", "0",
       "-pix_fmt", "yuv444p", str(out))
    return src, vision.frames(out, 0.0, frames, 24)


@pytest.mark.skipif(not FFMPEG, reason="ffmpeg missing")
def test_rendered_effects_are_proven_on_the_pictures(tmp_path):
    for frames in (45, 46, 47, 48):     # a shot is no multiple of three pictures: none may be missing
        _, steps = render(tmp_path, {"kind": "step_print", "hold": 3}, frames)
        assert len(steps) == frames
        assert sampling.verify({"kind": "step_print", "hold": 3}, steps, 24)["verified"] is True
    _, plain = render(tmp_path, {"kind": "none"})
    assert sampling.verify({"kind": "step_print", "hold": 3}, plain, 24)["verified"] is False

    photo = {"kind": "freeze", "hold_from_frame": 30, "flash": 0.16}
    _, got = render(tmp_path, photo)
    assert len(got) == 48 and sampling.verify(photo, got, 24)["verified"] is True
    assert got[30].mean() > got[29].mean() + 20 and abs(got[40].mean() - got[29].mean()) < 2

    ramp = {"kind": "impact_ramp", "ramp_at_s": 0.75}
    src, slow = render(tmp_path, ramp)
    real_time = vision.frames(src, 0.5, 96, 48)
    assert len(slow) == 48 and sampling.verify_ramp(ramp, slow, real_time, 24)["verified"] is True
    assert sampling.verify_ramp(ramp, plain, real_time, 24)["verified"] is False


def test_a_split_just_after_a_frame_is_checked_on_the_next_frame():
    # 0.501 s at 24 fps: frame 12 (0.500 s) still shows one picture, the split is on frame 13
    one = np.full((128, 72, 3), 90, np.uint8)
    two = one.copy()
    two[64:] = 200
    effect = {"kind": "split_screen", "split_at_s": 0.501}
    assert sampling.verify(effect, [one] * 13 + [two] * 10, 24)["verified"] is True
    assert sampling.verify(effect, [one] * 23, 24)["verified"] is False


@pytest.mark.skipif(not FFMPEG, reason="ffmpeg missing")
def test_repeated_pictures_are_no_high_frame_rate(tmp_path):
    from carlecool import look
    real, padded = tmp_path / "real.mp4", tmp_path / "padded.mp4"
    for rate, out in ((60, real), (30, padded)):
        ff("-f", "lavfi", "-i", f"testsrc2=size=320x256:rate={rate}:d=2", "-vf", "crop=144:256:x='t*120':y=0,fps=60",   # 2 px a frame
           "-crf", "23", "-pix_fmt", "yuv420p", str(out))
        assert look.probe_fps(out) == pytest.approx(60)
    assert look.distinct_fps(real, 0.5, 1.0) > 55
    assert look.distinct_fps(padded, 0.5, 1.0) < 35


@pytest.mark.skipif(not FFMPEG, reason="ffmpeg missing")
@pytest.mark.parametrize("effect", [{"kind": "freeze", "hold_from_frame": 30}, {"kind": "reverse"},
                                    {"kind": "stutter", "start_frame": 10, "size": 6, "repeats": 2},
                                    {"kind": "step_print", "hold": 3}, {"kind": "impact_ramp", "ramp_at_s": 0.75}])
def test_no_effect_changes_the_number_of_pictures(tmp_path, effect):
    for frames in (45, 46, 47, 48):
        assert len(render(tmp_path, effect, frames)[1]) == frames
