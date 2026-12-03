"""Emotional visual storytelling (owner, 30 Nov)."""
import json
from pathlib import Path

import numpy as np

from carlecool import storytelling as st
from carlecool.cinematic import Shot


def test_both_directors_have_the_arc_and_keep_their_old_fields():
    for name in ("lana", "night"):
        d = json.loads(Path(f"directors/{name}.json").read_text(encoding="utf-8"))
        cfg = st.config(d)
        assert cfg["prompts"] and cfg["payoff"] == (0.40, 0.73) and cfg["hold"] >= 2.0
        assert d["emotion"] and d["themes"] and d["storytelling"]["emotion_dna"]   # nothing overwritten


def test_payoff_slot_sits_on_the_hook_inside_the_window_and_is_held():
    iv = [1.5, 1.5, 1.5, 1.5, 1.5, 1.5, 1.5, 1.5, 1.5, 1.5]          # 15 s
    assert st.payoff_index(iv, hook_at=7.6) == 5                   # 7.5–9.0 s
    assert st.payoff_index(iv, hook_at=0.0, energies=[0.1] * 6 + [0.9] + [0.1] * 3) == 6
    held, i = st.hold_payoff(iv, 5, 2.4)
    assert held[i] >= 2.4 and abs(sum(held) - 15.0) < 1e-6 and held[-1] == 1.5


def test_most_emotional_clip_moves_to_the_payoff():
    shots = [Shot(0, 0, 1.5), Shot(1, 0, 1.5), Shot(2, 0, 1.5), Shot(3, 0, 1.5), Shot(4, 0, 1.5), Shot(0, 2, 1.5)]
    scores = [0.20, 0.21, 0.30, 0.20, 0.19]
    out, best = st.place_payoff(shots, 3, scores, [8.0] * 5, {0, 5})
    assert best == 2 and out[3].source_index == 2 and out[2].source_index == 3
    assert [s.duration for s in out] == [s.duration for s in shots]
    flat = [0.2] * 5                                               # nobody stands out → unchanged
    assert st.place_payoff(shots, 3, flat, [8.0] * 5, {0, 5})[1] is None


def test_emotion_scores_without_clip_are_unknown():
    assert st.emotion_scores([{"embedding": "x"}], None, ("a hug",)) == [None]


def test_render_with_a_payoff_scene(tmp_path, monkeypatch):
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
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=220:d=16", str(audio)], check=True)
    beats = tuple(i * 0.5 for i in range(30))
    f = AudioFeatures(120.0, 1.0, 0.0, "cinematic", 14.0, beats=beats, downbeats=beats[::4],
                      beat_energy=tuple(0.5 for _ in beats), hook_at=6.0)
    d = render_reel(audio, clips, f, tmp_path / "o/r.mp4", 14.0, fit_email=False, look=style.look("lana"),
                    emotion=[0.20, 0.21, 0.33, 0.19, 0.20], story={"payoff": (0.40, 0.73), "hold": 2.4})
    assert abs(d["duration"] - 14.0) < 0.1
    assert d["payoff"] and d["payoff"]["clip"] == 2
    plan = d["edit_plan"]
    assert plan[d["payoff"]["slot"]]["source_index"] == 2 and plan[d["payoff"]["slot"]]["duration"] >= 2.3


def test_scene_rejects_clear_contradictions_but_keeps_unknown_scores(monkeypatch):
    scores = iter(([0.27, 0.21, None, 0.23], [0.19, 0.28, 0.30, 0.235]))
    monkeypatch.setattr(st, "emotion_scores", lambda *args: next(scores))
    assert st.scene_outliers([None] * 4, None, ["quiet lake"], ["street flag"]) == {1}


def test_one_confirmed_reunion_can_be_placed_without_three_scored_clips():
    shots = [Shot(i, 0, 3) for i in range(4)]
    scores = [None, None, None, None, 1.0]
    edited, clip = st.place_human_moment(shots, 2, scores, [9] * 5, {0, 3})
    assert clip == 4
    assert [shot.source_index for shot in edited] == [0, 1, 4, 3]
    assert sum(shot.duration for shot in edited) == sum(shot.duration for shot in shots)
    assert st.place_human_moment(shots, 2, scores, [9, 9, 9, 9, 2], {0, 3}) == (shots, None)


def test_documentary_candidates_require_checked_family_id_and_source():
    from types import SimpleNamespace

    clips = [SimpleNamespace(id="dvids-family-1", source="dvids"),
             SimpleNamespace(id="dvids-family-2", source="dvids"),
             SimpleNamespace(id="dvids-family-3", source="coverr"),
             SimpleNamespace(id="dvids-4", source="dvids")]
    assert st.documentary_scores(clips, {1}) == [1.0, None, None, None]
