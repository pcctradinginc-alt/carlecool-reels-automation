"""Which scores may decide (owner, 27 Dec: "Nicht ausreichend validierte Scores bleiben im Report-only-Modus")."""
import json
import random
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from carlecool import critic, director_scoring, replaced, score_audit, source_order
from carlecool.video import Video


def _report(kind, name, source, status, days=0):
    at = datetime.now(timezone.utc) - timedelta(days=days)
    return {"at": at.isoformat(), kind: {name: {source: {"status": status}}}}


def _use(monkeypatch, report):
    monkeypatch.setattr(score_audit, "load", lambda: report)


# ---------------------------------------------------------------- the test itself
def test_a_score_must_also_hold_on_the_newer_reels():
    good_then_noise = [(0.9, 1), (0.1, 0)] * 14 + [(0.5, 1), (0.5, 0)] * 30
    assert score_audit.auc([v for v, y in good_then_noise if y], [v for v, y in good_then_noise if not y]) > 0.6
    out = score_audit.judge_reels(good_then_noise)
    assert out["status"] == "not predictive" and out["older"] > 0.9 and out["newer"] < 0.6
    turned = [(0.9, 1), (0.1, 0)] * 14 + [(0.1, 1), (0.9, 0)] * 30
    assert score_audit.judge_reels(turned)["status"] == "not predictive"  # neither proven nor reliably wrong
    assert score_audit.judge_reels([(0.9, 1), (0.1, 0)] * 40)["status"] == "validated"
    assert score_audit.judge_reels([(0.1, 1), (0.9, 0)] * 40)["status"] == "misleading"


def test_too_few_reels_prove_nothing_even_when_they_fit_perfectly():
    assert score_audit.judge_reels([(0.9, 1), (0.1, 0)] * 25)["status"] == "insufficient"
    one_sided = [(0.9, 1), (0.1, 0)] * 10 + [(0.9, 1)] * 45 + [(0.1, 0)] * 5
    assert score_audit.judge_reels(one_sided)["status"] == "insufficient"  # 5 discarded are no evidence


def test_chance_is_almost_never_taken_for_proof():
    rng, found = random.Random(3), 0
    for _ in range(40):
        rows = [(rng.random(), rng.randint(0, 1)) for _ in range(90)]
        found += score_audit.judge_reels(rows, tests=12)["status"] in ("validated", "misleading")
    assert found <= 1


def test_the_older_part_has_to_point_the_same_way():
    noise_then_good = [(0.1, 1), (0.9, 0)] * 15 + [(0.9, 1), (0.1, 0)] * 40
    out = score_audit.judge_reels(noise_then_good)
    assert out["newer"] > 0.8 and out["newer_bounds"][0] > 0.5 and out["status"] == "not predictive"


def test_more_scores_and_more_looks_ask_for_stronger_proof(monkeypatch):
    rng = random.Random(5)
    rows = [(rng.gauss(0.62 * lab, 1), lab) for lab in [1, 0] * 60]
    single = score_audit.judge_reels(rows, tests=1)
    many = score_audit.judge_reels(rows, tests=12)
    assert single["newer_bounds"][0] > many["newer_bounds"][0]
    looks = score_audit.LOOKS
    monkeypatch.setattr(score_audit, "LOOKS", 1)
    once = score_audit.judge_reels(rows, tests=12)
    assert looks >= 10 and once["newer_bounds"][0] > many["newer_bounds"][0]
    # both corrections reach the audit itself: every score is judged with the number of all scores
    seen = []
    monkeypatch.setattr(score_audit, "judge_reels", lambda rows, tests=1: seen.append(tests) or {"status": "x"})
    monkeypatch.setattr(score_audit, "judge_clips", lambda rows, tests=1: seen.append(tests) or {"status": "x"})
    score_audit.audit({}, {})
    assert set(seen) == {len(score_audit.REEL_SCORES), len(score_audit.CLIP_SCORES)}


def test_the_reels_are_judged_in_the_order_of_time(monkeypatch):
    seen = []
    monkeypatch.setattr(score_audit, "judge_reels", lambda rows, tests=1: seen.append([v for v, _ in rows]) or {"status": "x"})
    rows = [{"issue": i, "decision": "published", "critic": i / 100, "video_ids": ["1"]} for i in (7, 3, 9, 1)]
    score_audit.audit({"decisions": rows}, {"verdicts": []})
    assert [0.01, 0.03, 0.07, 0.09] in seen


def test_clips_are_compared_inside_their_own_reel():
    # Reel by Reel the kept clip is higher; across all Reels the values say nothing
    reels = [([base + 0.1], [base]) for base in [i / 10 for i in range(30)]]
    out = score_audit.judge_clips(reels)
    assert out["right"] == 1.0 and out["status"] == "validated"
    assert score_audit.judge_clips([(x, k) for k, x in reels])["status"] == "misleading"
    enough = score_audit.MIN_FIRST_REELS + score_audit.MIN_TEST_REELS
    assert enough == 25 and score_audit.judge_clips(reels[:enough])["status"] == "validated"
    assert score_audit.judge_clips(reels[:enough - 1])["status"] == "insufficient"


def test_stock_and_private_reels_are_judged_apart():
    private, stock = ["scene-a", "scene-b", "1"], ["1", "2", "scene-a"]
    assert score_audit.source_of(private) == "private" and score_audit.source_of(stock) == "stock"
    assert score_audit.source_of([]) == "stock"
    rows = [{"issue": i, "decision": "published" if i % 2 else "discarded", "critic": 0.9 if i % 2 else 0.1,
             "video_ids": private if i > 80 else stock} for i in range(1, 91)]
    out = score_audit.audit({"decisions": rows}, {"verdicts": []})["reels"]["critic"]
    assert out["stock"]["status"] == "validated" and out["private"]["status"] == "insufficient"
    assert out["private"]["n_good"] + out["private"]["n_bad"] == 10


def test_values_whose_meaning_changed_are_not_mixed():
    before, since = {"plan": {"opening": 0.4, "total": 0.6}}, {"plan": {"opening": 0.7, "before_opening": 0.5, "total": 0.6}}
    new = {"plan": {"opening": 0.5, "first_frame": 0.8, "total": 0.6, "picked": "first edit"}}
    scores = score_audit.REEL_SCORES
    assert [scores["opening"](d) for d in (before, since, new)] == [0.4, None, 0.5]
    assert [scores["first_frame"](d) for d in (before, since, new)] == [None, 0.7, 0.8]
    assert [scores["storyboard"](d) for d in (before, since, new)] == [None, None, 0.6]
    old_mix = {"plan": {"director_total": 0.48, "narrative_total": 0.2}}     # with `moment` and scene functions in it
    assert scores["clip_fit"](old_mix) is None and scores["clip_fit"]({"plan": {"clip_fit": 0.3}}) == 0.3


def test_learned_traits_are_tested_on_exchanges_they_were_not_learned_from(monkeypatch):
    seen = []
    monkeypatch.setattr(replaced, "learned_floors", lambda clips=None: seen.append(sorted(c["issue"] for c in clips)) or {})
    clips = [{"issue": i, "id": f"x{i}", "kept_ids": [f"k{i}"]} for i in range(1, 31)]
    library = {f"{side}{i}": {"dna": {"quality": 0.5}} for i in range(1, 31) for side in "xk"}
    score_audit.audit({}, {}, {"clips": clips}, library)
    assert seen[0] == list(range(1, 11))                       # stock: tested on 11 to 30
    # some exchanged clips are not in the library: the part they are tested on moves, what is learned moves with it
    seen.clear()
    for i in range(5, 10):
        del library[f"x{i}"]
    score_audit.audit({}, {}, {"clips": clips}, library)
    assert seen[0] == list(range(1, 16))                       # 25 usable Reels, the 11th of them is number 16


def test_exchanged_private_scenes_can_be_judged_without_the_archive(monkeypatch, tmp_path):
    """The public library does not hold the owner's scenes: their numbers are kept with the exchange."""
    from carlecool import scene_store
    archive = {f"scene-{n:032x}": {"title": "secret", "dna": {"moment": 0.1 * (n % 2), "quality": 0.5, "embedding": "x"}}
               for n in range(80)}
    monkeypatch.setattr(scene_store, "configured", lambda: True)
    monkeypatch.setattr(scene_store, "runtime", lambda: (None, "", archive))
    monkeypatch.setattr(replaced, "PATH", tmp_path / "replaced.json")
    ids = list(archive)
    for issue in range(30):
        pair = ids[2 * issue:2 * issue + 2]                    # the first one has the lower moment and is exchanged
        replaced.record({"footage_sources": [{"id": c} for c in pair]}, pair[:1], issue + 1)
    text = replaced.PATH.read_text()
    assert "secret" not in text and '"embedding": "x"' not in text
    out = score_audit.audit({}, {}, json.loads(text), {})["clips"]["moment"]
    assert out["private"]["status"] == "validated" and out["private"]["reels"] == 30 and out["stock"]["reels"] == 0
    # without access the exchange is still recorded, only without the numbers
    monkeypatch.setattr(scene_store, "configured", lambda: False)
    data = replaced.record({"footage_sources": [{"id": ids[70]}, {"id": ids[71]}]}, [ids[70]], 99)
    assert data["clips"][-1]["id"] == ids[70] and "values" not in data["clips"][-1]


# ---------------------------------------------------------------- what follows from it
def test_the_owner_and_the_directors_minimums_choose_without_any_proof():
    a = {"fresh": 0.2, "opening": 0.9, "first_frame": 0.1, "steered": 0.0, "total": 0.9}
    b = {"fresh": 0.8, "opening": 0.1, "first_frame": 0.6, "steered": 0.5, "total": 0.1}
    assert critic.choose([a, b], boost={"fresh": 1.12, "variety": 1.0}, report={})[0] == [1, 0]
    order, why = critic.choose([a, b], report={})
    assert order == [1, 0] and why == "director's minimum shares"
    # "schwacher Einstieg" is held against the measured first frame, where there is one
    plain = [{k: v for k, v in x.items() if k != "steered"} for x in (a, b)]
    assert critic.choose(plain, boost={"opening": 1.24}, report={})[0] == [1, 0]
    unmeasured = [{k: v for k, v in x.items() if k != "first_frame"} for x in plain]
    assert critic.choose(unmeasured, boost={"opening": 1.24}, report={})[0] == [0, 1]


def test_a_proven_score_decides_only_for_its_own_material():
    boards = [{"coherence": 0.4}, {"coherence": 0.6}, {"coherence": 0.6}]
    report = _report("reels", "coherence", "stock", "validated")
    assert critic.choose(boards, source="stock", report=report) == ([1, 2, 0], "proven: coherence")
    assert critic.choose(boards, source="private", report=report) == ([0, 1, 2], "first edit")


def test_an_old_report_proves_nothing(monkeypatch):
    boards = [{"coherence": 0.4}, {"coherence": 0.6}]
    for days, order in ((1, [1, 0]), (score_audit.MAX_AGE_DAYS + 1, [0, 1])):
        assert critic.choose(boards, report=_report("reels", "coherence", "stock", "validated", days))[0] == order
    undated = {k: v for k, v in _report("reels", "coherence", "stock", "validated").items() if k != "at"}
    assert not score_audit.decides("reels", "coherence", "stock", undated)


def test_a_reject_reason_never_pulls_with_a_value_that_points_the_wrong_way():
    boards = [{"moment": 0.1, "fresh": 0.1}, {"moment": 0.9, "fresh": 0.1}]
    boost = {"moment": 1.36}
    assert critic.choose(boards, boost=boost, report={}) == ([1, 0], "owner: moment")
    for kind in ("reels", "clips"):
        report = _report(kind, "moment", "stock", "misleading")
        assert critic.choose(boards, boost=boost, report=report) == ([0, 1], "not followed, misleading here: moment")
        assert critic.choose(boards, boost=boost, source="private", report=report)[0] == [1, 0]


def test_the_renderer_asks_with_everything_the_choice_needs_and_renders_the_answer(monkeypatch, tmp_path):
    """The wiring between the modules, the renderer and critic.choose, on a small film."""
    from carlecool import opening, render
    from tests.test_sync_v4 import _clip as film, _song
    for k, v in {"CARLECOOL_SYNC_V4": "off", "REEL_WIDTH": "270", "REEL_HEIGHT": "480", "CARLECOOL_TEXT_AVOID": "off"}.items():
        monkeypatch.setenv(k, v)
    clips = [film(tmp_path / f"{i}.mp4", 4.0 + 0.37 * i, i + 1, takes=0.3) for i in range(5)]
    audio, features = _song(tmp_path)
    monkeypatch.setattr(opening, "candidate_score", lambda path, *a: {"score": 0.1 * (clips.index(path) + 1)})
    asked = {}

    def choose(boards, **how):
        asked.update(how, boards=boards)
        return [2, 0, 1], "test"
    monkeypatch.setattr(critic, "choose", choose)
    details = render.render_reel(audio, clips, features, tmp_path / "out/r.mp4", 10.0, fit_email=False, dna=[{"quality": .5}] * 5,
                                 v3_director="anthony_mandler", look={"cut_rules": {"min": 1.0, "avg": [1.8, 2.2], "max": 2.2, "sync": "downbeat"}},
                                 story={"material": "private", "steer": {1: 0.2}, "clip_scores": {i: .1 * i for i in range(5)},
                                        "feedback": {"boost": {"fresh": 1.2}}})
    assert asked["source"] == "private" and asked["boost"] == {"fresh": 1.2} and len(asked["boards"]) == 3
    for b in asked["boards"]:
        assert b["first_frame"] is not None and b["steered"] is not None and b["clip_fit"] is not None
    assert [b["variant"] for b in details["storyboards"]] == [2, 0, 1] and details["storyboards"][0]["picked"] == "test"
    first = details["edit_plan"][0]["source_index"]
    assert details["storyboards"][0]["first_frame"] == pytest.approx(0.1 * (first + 1))     # the chosen edit is the rendered one


def _clip(cid="1", source="pixabay", moment=0.03, quality=0.6):
    return Video(cid, source), {"motion": 20.0, "subject_x": 0.5, "subject_y": 0.5, "contrast": 0.6, "quality": quality,
                                "sharpness": 2000.0, "noise": 4.0, "lab": [60, 5, 5], "moment": moment}


def test_an_unproven_moment_does_not_rank_stock_and_never_opens_the_stock_bar(monkeypatch):
    weights, plan = {"motion": 20, "emotion": 40, "composition": 20}, {"director": "sport"}
    plain = {m: director_scoring.score(weights, director_scoring.features(*_clip(moment=m), plan))["score"] for m in (-0.08, 0.03)}
    assert plain[0.03] > plain[-0.08]
    for status in ("misleading", "not predictive", "insufficient"):      # only a proof lets it rank
        _use(monkeypatch, _report("clips", "moment", "stock", status))
        rated = {m: director_scoring.rated(weights, *_clip(moment=m), plan)[1] for m in (-0.08, 0.03)}
        assert rated[0.03]["score"] == rated[-0.08]["score"], status
        for m in rated:  # a clip that was under the bar with its moment stays under it
            assert rated[m]["bar"] <= plain[m] and rated[m]["bar"] <= rated[m]["score"]
    _use(monkeypatch, _report("clips", "moment", "stock", "validated"))
    assert {m: director_scoring.rated(weights, *_clip(moment=m), plan)[1]["score"] for m in plain} == plain
    fit = {"director_fit": {"sport": {"score": 0.9, "bar": 0.3}}, "dna": {"quality": 0.9}}
    assert not source_order.good_entry(fit, "sport")
    # the owner's own scenes: part of the director's profile, nothing is proven against it there
    _use(monkeypatch, _report("clips", "moment", "stock", "misleading"))
    scene = director_scoring.rated(weights, *_clip(cid="scene-0123456789abcdef", source="owned", moment=-0.08), plan)[1]
    assert scene["score"] == plain[-0.08] == scene["bar"]


def test_every_quality_check_keeps_the_learned_penalty_and_only_the_ranking_leaves_it_out(monkeypatch, tmp_path):
    """Audit of 27 Dec: the penalty was taken out of `quality` itself, and three checks became weaker."""
    from carlecool import library, reel_footage, shot_analysis
    monkeypatch.setattr(shot_analysis, "cached_analyze", lambda *a, **k: {"quality": 0.38})
    monkeypatch.setattr(shot_analysis, "cut_to_window", lambda path, *a: path)
    monkeypatch.setattr(replaced, "trait_penalty", lambda dna, floors=None: 0.08)
    monkeypatch.setattr("carlecool.semantic.semantic_enabled", lambda: False)
    _use(monkeypatch, {})
    dna = reel_footage.analyse_shots([Video("1", "pixabay")], [tmp_path / "a.mp4"], tmp_path, None)[0]
    assert dna["quality"] == 0.3 and dna["learned_penalty"] == 0.08
    data = {"clips": {}}
    assert not library.add(data, Video("1", "pixabay"), tmp_path / "a.mp4", dna, director="sport", theme="running", run_id=None)
    weights, plan = {"technical": 10}, {"director": "sport"}
    video, measured = _clip(quality=0.52)
    raw = director_scoring.rated(weights, video, measured, plan)[1]
    ranked, result, checked = director_scoring.rated(weights, video, dict(measured, quality=0.44, learned_penalty=0.08), plan)
    assert result["score"] == raw["score"] and ranked["technical"] > checked["technical"]       # ranks as without it
    assert result["bar"] < result["score"] and result["parts"]["technical"] == round(checked["technical"], 3)
    assert library.below_floor(result, {"quality_floor": {"technical": checked["technical"] + 0.005}})
    _use(monkeypatch, _report("clips", "learned_traits", "stock", "validated"))
    proven = director_scoring.rated(weights, video, dict(measured, quality=0.44, learned_penalty=0.08), plan)[1]
    assert proven["score"] == proven["bar"] == result["bar"]


def test_the_directors_quality_floor_is_held_against_the_stricter_value(monkeypatch, tmp_path):
    from carlecool import reel_run
    from tests import test_source_order as so
    real = director_scoring.rated
    monkeypatch.setattr(director_scoring, "rated", lambda *a, **k: (dict(real(*a, **k)[0], technical=.9), real(*a, **k)[1],
                                                                    dict(real(*a, **k)[2], technical=.1 if a[1].id == clip else .9)))
    clips = [("own", .6, .8)] * 9
    clip = so.v("own", 4).id
    _, run, _ = so.direct(monkeypatch, tmp_path, clips, plan={"cut": {"archive": [0, 1]}, "quality_floor": {"technical": .45}}, planned=9)
    assert run.take("director_left_out") == {4} and reel_run.needed_distinct(9, 16.0) < 9


def test_learned_weaknesses_move_library_clips_only_when_proven(monkeypatch):
    from carlecool import library, quarantine
    asked = []
    monkeypatch.setattr(quarantine, "enabled", lambda: False)
    monkeypatch.setattr(library, "enabled", lambda: True)
    monkeypatch.setattr(replaced, "learned_floors", lambda clips=None: {"weak": 0.5})
    monkeypatch.setattr(replaced, "trait_penalty", lambda dna, floors=None: asked.append(floors) or 0.0)
    monkeypatch.setattr(library, "file_for", lambda cid: Path(__file__))
    entry = {"id": "1", "source": "pixabay", "title": "runner on a track", "query": "running", "dna": {"quality": 0.6}, "theme": "running"}
    for status, floors in (("not predictive", {}), ("validated", {"weak": 0.5})):
        asked.clear()
        _use(monkeypatch, _report("clips", "learned_traits", "stock", status))
        library.candidates({"clips": {"1": dict(entry)}}, director="sport", theme="running", exclude=set(), limit=5)
        assert asked == [floors], status


def test_the_production_hands_the_material_and_the_minimum_shares_to_the_renderer(monkeypatch, tmp_path):
    from carlecool import reel_delivery, reel_run

    class Stop(Exception):
        pass
    got = {}

    def render_reel(*args, story=None, **kw):
        got.update(story)
        raise Stop
    monkeypatch.setattr(reel_delivery, "render_reel", render_reel)
    monkeypatch.setattr("carlecool.style.look", lambda *a: {})
    monkeypatch.setattr("carlecool.style.grade_filters", lambda *a: [])
    own, stock = [Video(f"scene-{n:032x}", "owned") for n in range(4)], [Video(str(n), "pixabay") for n in range(4)]
    for selected, left_out, material in ((own[:3] + stock[:1], set(), "private"), (own[:1] + stock[:3], set(), "stock"),
                                         (own[:3] + stock[:4], {0, 1}, "stock")):       # left out clips do not count
        known = dict(selected=selected, left_out=left_out, shot_dna=[{}] * len(selected), paths=[], previews=[], story_cfg={"hold": 2.0},
                     director_v2="sport", direction_plan={"cut": {"max": 2.0}}, sporty=False, format_choice={"format": "x", "reason": ""},
                     twist_choice=None, profile={"pace": 1, "analog": 0}, scene={}, signature_slots={}, reel_length=10.0,
                     output_dir=tmp_path, out=tmp_path / "r.mp4", style_name="cinematic",
                     director_scores={selected[1].id: {"score": 0.5, "steer": 0.08}})
        run = reel_run.ReelRun(**known)
        monkeypatch.setattr(run, "take", lambda *names: tuple(known.get(n) for n in names) if len(names) > 1 else known.get(names[0]))
        got.clear()
        with pytest.raises(Stop):
            reel_delivery._render(run)
        assert got["material"] == material
        assert got["steer"] == {i: 0.08 if i == 1 else 0.0 for i in range(len(selected))}


# ---------------------------------------------------------------- the daily job
def test_the_performance_job_installs_what_the_audit_needs():
    """Audit of 27 Dec: the job installed only requests, the new audit needs numpy, every run would have failed."""
    text = Path(".github/workflows/performance.yml").read_text(encoding="utf-8")
    allowed = set(re.search(r"run: pip install (.+)", text)[1].split()) | {"certifi", "charset_normalizer", "idna", "urllib3"}
    assert "python -m carlecool.performance" in text and "requests" in allowed
    code = f"""
import importlib.metadata as meta, sys
allowed = {sorted(allowed)!r}
installed = set(meta.packages_distributions())
class Only:
    def find_spec(self, name, path=None, target=None):
        top = name.split(".")[0]
        if top in installed and top not in allowed and top not in sys.stdlib_module_names:
            raise ModuleNotFoundError("not installed in this job: " + top)
sys.meta_path.insert(0, Only())
from carlecool import decisions, performance, score_audit
import json, pathlib
commits = []
performance.commit_json = lambda path, message, **kw: commits.append(pathlib.Path(path).name)
performance.collect = lambda state, data, **kw: 0          # no key in a test
decisions.refresh = decisions.load
import tempfile
folder = pathlib.Path(tempfile.mkdtemp())
score_audit.PATH = folder / "score-audit.json"
performance.DATA_PATH, performance.MODEL_PATH = folder / "p.json", folder / "m.json"
from carlecool import clicks
clicks.PATH, clicks.fetch = folder / "c.json", lambda *a, **k: None
assert performance.main() == 0, commits
assert "score-audit.json" in commits and json.loads(score_audit.PATH.read_text())["reels"], commits
"""
    import os
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ZERNIO", "APPROVAL", "GH_", "GITHUB_"))}
    done = subprocess.run([sys.executable, "-c", code], env={**env, "GITHUB_ACTIONS": "true", "PYTHONPATH": "."},
                          capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stdout[-1500:] + done.stderr[-1500:]


# ---------------------------------------------------------------- the stored report
def test_the_stored_report_is_complete_and_nothing_decides_without_proof():
    report = json.loads(score_audit.PATH.read_text(encoding="utf-8"))
    assert set(report["reels"]) == set(score_audit.REEL_SCORES) and set(report["clips"]) == set(score_audit.CLIP_SCORES)
    for kind in ("reels", "clips"):
        for by in report[kind].values():
            assert set(by) == {"stock", "private"}
            for row in by.values():
                if row["status"] == "validated":
                    assert row["older"] > 0.5 and row["newer_bounds"][0] > 0.5


def test_there_is_one_place_that_decides():
    assert not Path("carlecool/calibration.py").exists() and not Path("carlecool/critic_audit.py").exists()
    for path in Path("carlecool").glob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "plan_multipliers" not in text and "retry_threshold" not in text and "critic_weight" not in text, path
