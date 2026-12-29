"""One area, one place that decides (docs/architecture.md): seen in what the stages of a Reel import."""
import ast
from pathlib import Path
from types import SimpleNamespace as Some

import carlecool
import pytest

from carlecool import edit, edit_plan, edit_sync, framing, main, reel_check, reel_delivery, reel_run, sync_v4
from carlecool.cinematic import Shot
from carlecool.video import Video

FOLDER = Path(carlecool.__file__).parent
STAGES = ("reel_direction", "reel_footage", "reel_delivery")


def used(name: str) -> set[str]:
    out = set()
    for node in ast.walk(ast.parse((FOLDER / f"{name}.py").read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.level:
            out |= {node.module.split(".")[0]} if node.module else {a.name for a in node.names}
    return out


def test_main_only_orders_the_stages():
    assert used("main") & {"render", "edit", "video", "library", "themes", "stylegate", "critic"} == set()
    assert len((FOLDER / "main.py").read_text(encoding="utf-8").splitlines()) < 250


def test_no_stage_calls_another_or_the_main_program():
    for name in (*STAGES, "reel_run"):
        assert not used(name) & {"main", *STAGES}, name


def callers(name: str) -> set[str]:
    return {p.stem for p in FOLDER.glob("*.py") if name in used(p.stem)}


def test_only_delivery_orders_an_edit_and_only_the_edit_decides_it():
    assert callers("render") == {"reel_delivery", "variant_compare"}     # the second one: local previews by hand
    assert callers("edit") == {"render", "reel_footage"}                 # footage asks how many shots are planned
    assert callers("edit_sync") == callers("framing") == {"edit"}
    assert callers("reel_check") == {"render"}


# ---------------------------------------------------------------- what is handed over (audit of 27 Dec: no test noticed its loss)
def order(monkeypatch, tmp_path, render_reel, left_out=frozenset({1, 3}), **more):
    """One order of the delivery stage, up to the renderer."""
    monkeypatch.setattr(reel_delivery, "render_reel", render_reel)
    monkeypatch.setattr("carlecool.style.look", lambda *a: {})
    monkeypatch.setattr("carlecool.style.grade_filters", lambda *a: [])
    known = dict(selected=[Video(str(n), "pixabay") for n in range(5)], left_out=set(left_out), shot_dna=[{}] * 5, paths=[], previews=[],
                 story_cfg={"hold": 2.0}, director_v2="sport", direction_plan={"cut": {"max": 2.0}}, sporty=False,
                 format_choice={"format": "x", "reason": ""}, twist_choice=None, profile={"pace": 1, "analog": 0}, scene={},
                 signature_slots={}, reel_length=10.0, output_dir=tmp_path, out=tmp_path / "r.mp4", style_name="cinematic")
    known.update(more)
    run = reel_run.ReelRun(**known)
    monkeypatch.setattr(run, "take", lambda *names: tuple(map(known.get, names)) if len(names) > 1 else known.get(names[0]))
    reel_delivery._render(run)


def test_running_comparisons_are_not_decided_by_the_zoom_on_the_beat(monkeypatch, tmp_path):
    class Stop(Exception):
        pass

    def ordered(**known):
        seen = {}

        def render_reel(*args, beat_zoom=None, **kw):
            seen["zoom"] = beat_zoom
            raise Stop
        with pytest.raises(Stop):
            order(monkeypatch, tmp_path, render_reel, **known)
        return seen["zoom"]
    assert ordered() == "on"
    assert ordered(opening_arm="usual") == ordered(opening_arm="peak") == "after_opening"
    assert ordered(edit={"arm": "montage"}) == ordered(hook_batch=True) == "off"


def test_clips_that_were_left_out_never_reach_the_edit(monkeypatch, tmp_path):
    class Stop(Exception):
        pass

    def render_reel(*args, exclude_sources=None, **kw):
        assert exclude_sources == {1, 3}
        raise Stop
    with pytest.raises(Stop):
        order(monkeypatch, tmp_path, render_reel)


def test_a_clip_of_neither_world_cannot_become_the_payoff_of_a_mix(monkeypatch, tmp_path):
    class Stop(Exception):
        pass
    worlds = {"0": "a", "1": "a", "2": "b", "3": None, "4": "b", "5": "a", "6": "b"}
    monkeypatch.setattr("carlecool.mixes.of", lambda theme: Some(GROUPS=("a", "b"), THEME="mix", LABEL="Mix", group=lambda clip: clip["world"]))

    def render_reel(*args, exclude_sources=None, emotion=None, **kw):
        assert exclude_sources == {1, 3} and emotion == [.1, None, .3, None, .5, .6, .7]
        raise Stop
    with pytest.raises(Stop):
        order(monkeypatch, tmp_path, render_reel, {1}, theme="mix", selected=[Video(n, "pixabay") for n in worlds], shot_dna=[{}] * 7,
              emotion=[.1, .2, .3, .9, .5, .6, .7], footage_library={"clips": {n: {"world": w} for n, w in worlds.items()}})


def test_a_refused_plan_leads_to_a_clean_new_attempt(monkeypatch, tmp_path):
    """Not to a slot without a Reel: main.py starts again only after QualityTooLow."""
    def refused(*args, **kw):
        raise edit_plan.PlanError("Edit plan: no shots")
    with pytest.raises(reel_run.QualityTooLow, match="no shots"):
        order(monkeypatch, tmp_path, refused)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "output/parts").mkdir(parents=True)
    (tmp_path / "output/old.mp4").write_text("clip of the failed attempt")
    seen = []

    def process(publish):
        seen.append((reel_run.ATTEMPT, (tmp_path / "output/old.mp4").exists()))
        if len(seen) == 1:
            raise reel_run.QualityTooLow("Edit plan: no shots")
    monkeypatch.setattr("sys.argv", ["main"])
    monkeypatch.setattr(reel_run, "ATTEMPT", 1)
    for name, value in (("process", process), ("journal_note", lambda **k: None), ("record_provider_usage", lambda: None),
                        ("retry_same_theme_shorter", lambda exc: True)):
        monkeypatch.setattr(main, name, value)
    main.main()
    assert seen == [(1, True), (2, False)]


def test_the_processing_time_starts_with_the_production(monkeypatch):
    for name in [n for n in vars(main) if n.startswith("_") and getattr(vars(main)[n], "__module__", "").startswith("carlecool.reel_")]:
        monkeypatch.setattr(main, name, lambda run: None)
    monkeypatch.setattr(reel_run, "PRODUCTION_STARTED", None)
    main.process(False)
    assert reel_run.PRODUCTION_STARTED
    text = (FOLDER / "reel_delivery.py").read_text(encoding="utf-8")
    calls = [node for node in ast.walk(ast.parse(text)) if isinstance(node, ast.Call) for k in node.keywords
             if k.arg == "started" and ast.unparse(k.value) == "reel_run.PRODUCTION_STARTED"]
    assert len(calls) == 1


def test_the_sound_is_moved_only_by_a_measurement_against_the_song(capsys):
    def look(method, *found):
        found = iter(found)
        return lambda: {"audio_offset_method": method, "audio_offset_vs_plan_ms": (ms := next(found)),
                        "verdict": {"violations": [f"audio offset vs plan: {ms}"] if abs(ms) > 20 else [], "technical": "ok"}}
    moved, notes = [], []
    after = reel_check._sound_in_place(look("song", 60, 0), moved.append, 30.0, notes)
    assert [round(m, 3) for m in moved] == [30.06] and after["audio_offset_vs_plan_ms"] == 0 and len(notes) == 1
    moved.clear()
    after = reel_check._sound_in_place(look("heard", 60, 0), moved.append, 30.0, notes)      # an estimate: reported, not corrected
    assert not moved and after["audio_offset_vs_plan_ms"] == 60 and len(notes) == 1


def test_a_shot_moved_away_from_text_loses_its_tempo_and_its_movement(monkeypatch, tmp_path):
    asked = []
    sync = Some(records=None, speeds={Shot(0, 1.0, 1.5): 1.05}, dropped=[], report={},
                recheck_shot=lambda i, board, tempo, stage: asked.append((i, board[i].source_offset, tempo)) or [])
    brief = Some(videos=[tmp_path / "a.mp4"], look=None, height=1920, width=1080, cinematic=False)
    plan = Some(loop_sealed=False, functions=[], real_time=lambda i: False, tail=lambda i: 0.0)
    framer = framing.Framer(brief, [9.0], plan, sync, {})
    monkeypatch.setattr(framing, "probe_dimensions", lambda p: (1920, 1080))
    monkeypatch.setattr(framing.reframe, "FrameSamples", Some(decode=lambda *a: None))
    monkeypatch.setattr(framing.reframe, "plan_crop", lambda *a, **k: framing.reframe.Crop(608, 0, 0))
    monkeypatch.setattr(framing.Framer, "_without_text", lambda self, i, crop, *a: self.text.update({i: {"action": "unresolved"}}) or crop)
    monkeypatch.setattr(framing, "text_free_moment", lambda *a: (Shot(0, 5.0, 1.5), framing.reframe.Crop(608, 9, 9)))
    assert framer._tempo(0, [Shot(0, 1.0, 1.5)], 1.0)[1] != sync_v4.REAL_TIME
    shot, tempo, _ = framer.place(0, [Shot(0, 1.0, 1.5)], 1.0)
    assert shot.source_offset == 5.0 and tempo == sync_v4.REAL_TIME and asked == [(0, 5.0, sync_v4.REAL_TIME)]


def test_a_synced_shot_gets_no_push_that_pulls_its_movement_forward(monkeypatch):
    from carlecool import look, reach
    shots = [Shot(0, 0.0, 1.0), Shot(1, 0.0, 1.0), Shot(2, 0.0, 1.0)]
    monkeypatch.setattr(look, "plan_look", lambda *a, **k: [{"dissolve_in": 0.0, "slowmo": 1.0} for _ in shots])
    monkeypatch.setattr(reach, "plan", lambda *a, **k: [{"zoom": ("push", .1), "flash": 0.0} for _ in shots])
    monkeypatch.setattr(edit, "_hard_cuts", lambda *a: None)
    brief = Some(look=None, dna=None, features=Some(excerpt_start=0.0), videos=[], ref_world=None, hook_strategy="push", story={})
    plan = Some(shots=shots, starts=[0.0, 1.0, 2.0], loop_sealed=False)
    edit._look(brief, Some(motion=[1.0] * 3), plan, Some(report={"on": 1}, points=[1.5], slots=lambda board: {1}))
    assert [m["zoom"][0] for m in plan.moves] == ["push", "in", "push"]


def test_a_mix_is_balanced_again_after_format_and_loop(monkeypatch):
    balanced = []
    monkeypatch.setattr(edit, "_balance_again", lambda *a: balanced.append(a))
    monkeypatch.setattr(edit.look_mod, "seal_loop", lambda shots, durations: (shots, False))
    for groups, base, n in (({0: "a"}, None, 1), (None, None, 1), ({0: "a"}, [{}], 1)):       # not in a plain Reel or a hook comparison
        brief = Some(story={"mix_groups": groups}, has_dna=False, story_format=None, hook_base=base, hook_strategy="music")
        edit._story(brief, Some(durations=[9.0]), Some(shots=[Shot(0, 0, 1.0)], format=None), Some(recheck=lambda *a: None))
        assert len(balanced) == n


def test_the_second_pass_keeps_the_tempo_it_planned():
    sync = object.__new__(edit_sync.MusicSync)
    slower, board = Shot(1, 2.0, 1.0), [Shot(0, 0.0, 1.0), Shot(1, 2.0, 1.0), Shot(2, 0.0, 1.0)]
    sync.points, sync.impulses, sync.speeds, sync.report, sync.v4 = [0.5], {}, {}, {}, False
    sync._plan = lambda board, **how: {"points": [1.5], "impulses": {}, "speeds": {slower: 0.95}, "report": {"synced": 1}, "board": board}
    sync.second_pass(board, set())
    assert sync.points == [0.5, 1.5] and sync._tempos(board)[1] != sync_v4.REAL_TIME == sync._tempos(board)[0]
