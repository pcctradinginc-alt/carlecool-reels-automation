"""The binding hand-over from the edit to the renderer (edit_plan.py)."""
import ast
import shutil
import subprocess
from pathlib import Path

import pytest

from carlecool import edit_plan, render, sync_v4
from carlecool.analysis import AudioFeatures
from carlecool.cinematic import FPS, Shot
from carlecool.edit_plan import Brief, EditPlan, Framing, Locked

LOOK = {"dissolve_in": 0.0, "slowmo": 1.0, "bw": False, "punch_in": False, "leak": False, "brightness": 0.0}
needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg missing")


def _brief(tmp_path, clips=3, seconds=4.0, **wishes):
    features = AudioFeatures(120.0, 1.0, 0.0, "x", 8.0)
    return Brief.of(tmp_path / "a.wav", [tmp_path / f"{i}.mp4" for i in range(clips)], features, tmp_path / "o/r.mp4",
                    seconds, **wishes)


def _plan(shots, **values):
    n = len(shots)
    frames = values.pop("frames", round(sum(s.duration for s in shots) * FPS))
    return EditPlan(frames, shots=list(shots), **{
        "tempo": [sync_v4.REAL_TIME] * n, "framing": [Framing()] * n, "look": [dict(LOOK) for _ in shots],
        "moves": [{"zoom": None, "flash": 0.0} for _ in shots], "functions": [],
        "facts": {"matches": [], "effects_skipped": {}, "song_events": (), "structure_notes": [], "motion_matched": False},
        **values})


SHOTS = [Shot(2, 0.5, 1.5), Shot(0, 1.0, 1.0), Shot(1, 0.0, 1.5)]


def test_a_plan_that_cannot_be_rendered_stops_before_anything_is_rendered(tmp_path):
    brief = _brief(tmp_path, exclude_sources={1})
    for shots, why in (([], "no shots"), (SHOTS, "not permitted"), ([Shot(7, 0, 4)], "not permitted"),
                       ([Shot(0, -.5, 4)], "no valid time"), ([Shot(0, 0, 0)], "no valid time")):
        with pytest.raises(ValueError, match=why):
            _plan(shots).hand_over(brief, [9.0] * 3)
    with pytest.raises(ValueError, match="look has 1 entries for 2 shots"):
        _plan([Shot(0, 0, 2), Shot(2, 0, 2)], look=[LOOK]).hand_over(brief, [9.0] * 3)
    with pytest.raises(ValueError, match="footage that is not in this Reel"):       # the second half of a split screen
        _plan([Shot(0, 0, 4)], effects={0: {"kind": "split_screen", "partner": 1}}).hand_over(brief, [9.0] * 3)
    # audit of 27 Dec: a lost shot or a start behind the end of the clip was only noted, and rendered
    for shots, frames, why in (([Shot(0, 0, 4)], 96 + edit_plan.BRIDGED + 1, "the shots fill 96 of 103 frames"),
                               ([Shot(0, 0, 4)], 96 - edit_plan.BRIDGED - 1, "the shots fill 96 of 89 frames"),
                               ([Shot(0, 0, 2), Shot(2, 9.0, 2)], None, "shot 2 has no valid time")):
        with pytest.raises(edit_plan.PlanError, match=why):
            _plan(shots, **({"frames": frames} if frames else {})).hand_over(brief, [9.0] * 3)
    assert not brief.work.exists()


def test_weaknesses_the_renderer_can_bridge_are_named(tmp_path):
    plan = _plan([Shot(0, 1.0, 2.0), Shot(2, 0.0, 2.0)], points=[1.0, 4.5], frames=97)
    plan.hand_over(_brief(tmp_path), [2.5, 9.0, 9.0])
    assert plan.notes == ["shot 1: clip 0.50 s too short, it is repeated", "shots add up to 96 of 97 frames",
                          "movements outside the Reel: [4.5]"]
    slow = _plan([Shot(0, 0.0, 3.0)], tempo=[(1.5, False)])     # 3 s in slow motion need 2 s of the clip
    slow.hand_over(_brief(tmp_path), [2.0, 9.0, 9.0])
    assert slow.notes == []


def test_after_the_hand_over_only_another_moment_of_the_same_clip_is_possible(tmp_path):
    plan = _plan(SHOTS, points=[0.7, 1.9, 3.0], payoff={"slot": 1, "motion_accent_s": 1.9}, effects={2: {"kind": "freeze"}},
                 format={"format": "perfect_sync"})
    plan.hand_over(_brief(tmp_path), [9.0] * 3)
    for name, value in (("shots", []), ("points", []), ("effects", {}), ("anything", 1)):
        with pytest.raises(Locked):
            setattr(plan, name, value)
    with pytest.raises(TypeError):
        plan.shots[0] = Shot(0, 0, 1.5)
    for inner in (plan.look[0], plan.moves[0], plan.effects, plan.effects[2], plan.pans, plan.payoff, plan.format):    # not only the outside
        with pytest.raises(TypeError):
            inner["slowmo"] = 2.0
    how = dict(tempo=sync_v4.REAL_TIME, framing=Framing("whole"), slowmo=1.0, points=[2.1], accent=2.1, why="hidden")
    for other in (Shot(1, 3.0, 1.0), Shot(0, 3.0, 1.2)):        # another clip, another length
        with pytest.raises(Locked):
            plan.replace(1, shot=other, **how)
    plan.replace(1, shot=Shot(0, 3.0, 1.0), **how)
    assert [s.source_offset for s in plan.shots] == [0.5, 3.0, 0.0] and plan.points == (0.7, 2.1, 3.0)
    assert plan.payoff["motion_accent_s"] == 2.1 and plan.framing[1].kind == "whole"
    assert plan.changes == [{"shot": 2, "from_s": 1.0, "to_s": 3.0, "why": "hidden"}]


def test_every_stage_has_one_place_and_knows_only_the_one_before():
    """edit*.py decide, render.py renders, reel_check.py measures: seen in what each of them imports."""
    def used(name):
        tree = ast.parse((Path(edit_plan.__file__).with_name(name + ".py")).read_text(encoding="utf-8"))
        out = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.level:
                out |= {node.module.split(".")[0]} if node.module else {a.name for a in node.names}
        return out
    deciding = {"critic", "coherence", "storytelling", "formats", "mixes", "sync_plan", "clip_windows", "clip_motion",
                "song_structure", "signature", "sport_edit", "framing", "edit_sync", "score_audit"}
    assert not used("render") & deciding
    for name in ("edit", "edit_sync", "framing", "edit_plan", "media", "reel_check"):
        assert not used(name) & {"render", "main"}, name
    assert not used("reel_check") & {"edit", "edit_sync", "framing", "critic"}
    assert used("media") == set()       # clips are measured without any of them


@needs_ffmpeg
def test_the_renderer_shows_exactly_the_plan(tmp_path, monkeypatch):
    """Three plain colours in a planned order; the edit is replaced by this plan, nothing else may choose."""
    for k, v in {"REEL_WIDTH": "270", "REEL_HEIGHT": "480", "CARLECOOL_FILM_TEXTURE": "off"}.items():
        monkeypatch.setenv(k, v)
    for i, colour in enumerate(("red", "lime", "blue")):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color={colour}:s=270x480:r=24:d=4",
                        "-pix_fmt", "yuv420p", str(tmp_path / f"{i}.mp4")], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=220:d=8", str(tmp_path / "a.wav")], check=True)

    class Retake:
        """One shot is asked for again, with another moment of its clip."""
        takes, asked = {}, []
        sync = type("S", (), dict(windows={}, report=None, speeds={}, v4=False, dropped=[], retimed={}, shifted=None,
                                  heard=None))()
        framer = type("F", (), dict(text_report=staticmethod(lambda: [])))()

        def __call__(self, i, part):
            self.asked.append(i)
            if self.asked.count(1) == 1 and i == 1:
                plan.replace(1, shot=Shot(0, 2.0, 1.0), tempo=sync_v4.REAL_TIME, framing=Framing(), slowmo=1.0, points=[],
                             accent=0.0, why="test")
                return True
            return False

    def edit(brief):
        brief.work.mkdir(parents=True)
        plan.hand_over(brief, [4.0] * 3)
        return plan, retake
    plan, retake = _plan(SHOTS), Retake()
    monkeypatch.setattr(render, "plan_edit", edit)
    features = AudioFeatures(120.0, 1.0, 0.0, "x", 8.0)
    out = tmp_path / "o/r.mp4"
    d = render.render_reel(tmp_path / "a.wav", [tmp_path / f"{i}.mp4" for i in range(3)], features, out, 4.0,
                           fit_email=False, analog=0, v3_director="lana")
    assert retake.asked == [0, 1, 1, 2] and d["scenes"] == 3 and d["used_sources"] == [0, 1, 2]
    assert d["edit_plan"] == [{"source_index": s.source_index, "source_offset": s.source_offset, "duration": s.duration}
                              for s in plan.shots] and d["edit_plan_changes"][0]["shot"] == 2
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-vf", "scale=1:1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         capture_output=True, check=True).stdout
    main = ["RGB"[max(range(3), key=lambda c: raw[3 * f + c])] for f in range(len(raw) // 3)]
    assert main == ["B"] * 36 + ["R"] * 24 + ["G"] * 36
