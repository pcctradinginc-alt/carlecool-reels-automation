"""Hook Intelligence (owner, 1 Dec): four openings, balanced, one factor each."""
import numpy as np

from carlecool import reach
from carlecool.shot_analysis import _b64


def test_balanced_rotation_over_the_four_openings():
    hist, seen = [], []
    for k in range(12):
        s = reach.hook_test(hist, f"r{k}")
        seen.append(s)
        hist.append({"hook_strategy": s})
    assert {seen.count(s) for s in reach.HOOK_TESTS} == {3}


def test_only_motion_keeps_the_opener_untouched_otherwise_same_effects():
    assert reach.picture_strategy("motion") == "motion"
    assert {reach.picture_strategy(s) for s in ("emotion", "music", "unusual")} == {"push"}


def test_music_entry_moves_only_the_first_cut():
    iv = [1.2, 1.6, 2.0, 2.0, 3.0]
    out = reach.music_entry_cut(iv, kicks=[1.75], downbeats=[2.0, 4.0])
    from carlecool.cinematic import CUT_LEAD_FRAMES
    assert abs(out[0] - (1.75 - CUT_LEAD_FRAMES / 24)) < 1e-3   # V3: on the accent (minus the cut lead)
    assert abs(out[0] + out[1] - 2.8) < 1e-6                    # the second cut does not move (audit 15 Dec)
    assert out[2:] == iv[2:]
    assert reach.music_entry_cut(iv, kicks=[], downbeats=[3.0]) == iv     # no accent in range


def _dna(vec, q):
    v = np.asarray(vec, np.float32)
    return {"embedding": _b64(v / np.linalg.norm(v)), "quality": q}


def test_emotion_and_unusual_openers():
    durs = [10.0] * 5
    assert reach.special_opening("emotion", [0, 1, 2, 3], durs, emotion=[0.2, 0.31, 0.25, None]) == 1
    dna = [_dna([1, 0, 0], .7), _dna([1, .1, 0], .7), _dna([.9, .1, 0], .7), _dna([0, 0, 1], .8), _dna([0, 1, 0], .2)]
    assert reach.special_opening("unusual", [0, 1, 2, 3, 4], durs, dna=dna) == 3   # striking AND good quality
    assert reach.special_opening("motion", [0, 1], durs) is None                     # normal rule decides


def test_real_render_with_each_opening(tmp_path, monkeypatch):
    import subprocess
    from carlecool import style
    from carlecool.analysis import AudioFeatures
    from carlecool.render import render_reel
    monkeypatch.setenv("REEL_WIDTH", "270")
    monkeypatch.setenv("REEL_HEIGHT", "480")
    monkeypatch.setenv("CARLECOOL_PIPELINE", "cinematic")
    clips = []
    for k in range(5):
        c = tmp_path / f"c{k}.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                        f"testsrc2=s=360x640:r=30:d=10,hue=h={k * 60}", "-pix_fmt", "yuv420p", str(c)], check=True)
        clips.append(c)
    audio = tmp_path / "a.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=220:d=14", str(audio)], check=True)
    beats = tuple(i * 0.5 for i in range(26))
    f = AudioFeatures(120.0, 1.0, 0.0, "cinematic", 12.0, beats=beats, downbeats=beats[::4],
                      beat_energy=tuple(0.5 for _ in beats), kicks=(1.5,))
    emotion = [0.20, 0.21, 0.33, 0.19, 0.20]
    base = None
    for strategy in ("motion", "emotion", "music"):
        d = render_reel(audio, clips, f, tmp_path / strategy / "r.mp4", 12.0, fit_email=False,
                        look=style.look("lana"), opening_pool=set(range(5)), hook_strategy=strategy,
                        emotion=emotion, hook_base=base)
        assert abs(d["duration"] - 12.0) < 0.1 and d["hook_strategy"] == strategy
        if base is None:
            base = d["edit_plan"]
            continue
        assert d["edit_plan"][2:-2] == base[2:-2]
        assert d["loop_sealed"]
        if strategy == "emotion":
            assert d["opening_clip"] == 2
        else:
            assert abs(d["edit_plan"][0]["duration"] - (1.5 - 1 / 24)) < 0.06
