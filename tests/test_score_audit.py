"""Which scores may decide (owner, 27 Dec: "Nicht ausreichend validierte Scores bleiben im Report-only-Modus")."""
import json
import random
from pathlib import Path

import pytest

from carlecool import critic, director_scoring, replaced, score_audit, source_order
from carlecool.video import Video


def _report(kind, name, source, status):
    return {kind: {name: {source: {"status": status}}}}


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


def test_clips_are_compared_inside_their_own_reel():
    # Reel by Reel the kept clip is higher; across all Reels the values say nothing
    reels = [([base + 0.1], [base]) for base in [i / 10 for i in range(30)]]
    out = score_audit.judge_clips(reels)
    assert out["right"] == 1.0 and out["status"] == "validated"
    assert score_audit.judge_clips([(x, k) for k, x in reels])["status"] == "misleading"
    assert score_audit.judge_clips(reels[:12])["status"] == "insufficient"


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
    old_mix = {"plan": {"director_total": 0.7 * 0.6 + 0.3 * 0.2, "narrative_total": 0.2}}
    assert scores["clip_fit"](old_mix) == pytest.approx(0.6) and scores["clip_fit"]({"plan": {"clip_fit": 0.3}}) == 0.3


def test_learned_traits_are_tested_on_exchanges_they_were_not_learned_from(monkeypatch):
    seen = []
    monkeypatch.setattr(replaced, "learned_floors", lambda clips=None: seen.append(sorted(c["issue"] for c in clips)) or {})
    clips = [{"issue": i, "id": f"x{i}", "kept_ids": [f"k{i}"]} for i in range(1, 31)]
    score_audit.audit({}, {}, {"clips": clips}, {})
    assert seen == [list(range(1, 11))]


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


def _clip(cid="1", source="pixabay", moment=0.03, quality=0.6):
    return Video(cid, source), {"motion": 20.0, "subject_x": 0.5, "subject_y": 0.5, "contrast": 0.6, "quality": quality,
                                "sharpness": 2000.0, "noise": 4.0, "lab": [60, 5, 5], "moment": moment}


def test_a_misleading_moment_does_not_rank_and_never_opens_the_stock_bar(monkeypatch):
    weights, plan = {"motion": 20, "emotion": 40, "composition": 20}, {"director": "sport"}
    plain = {m: director_scoring.score(weights, director_scoring.features(*_clip(moment=m), plan))["score"] for m in (-0.08, 0.03)}
    assert plain[0.03] > plain[-0.08]
    _use(monkeypatch, _report("clips", "moment", "stock", "misleading"))
    rated = {m: director_scoring.rated(weights, *_clip(moment=m), plan)[1] for m in (-0.08, 0.03)}
    assert rated[0.03]["score"] == rated[-0.08]["score"]
    for m in rated:  # a clip that was under the bar with its moment stays under it
        assert rated[m]["bar"] <= plain[m] and rated[m]["bar"] <= rated[m]["score"]
    fit = {"director_fit": {"sport": {"score": 0.9, "bar": 0.3}}, "dna": {"quality": 0.9}}
    assert not source_order.good_entry(fit, "sport")
    # the owner's own scenes: nothing is proven against it there, so nothing changes
    scene = director_scoring.rated(weights, *_clip(cid="scene-0123456789abcdef", source="owned", moment=-0.08), plan)[1]
    assert scene["score"] == plain[-0.08] == scene["bar"]


def test_learned_weaknesses_rank_only_when_proven_but_stay_in_the_stock_bar(monkeypatch, tmp_path):
    from carlecool import main, shot_analysis
    monkeypatch.setattr(shot_analysis, "cached_analyze", lambda *a, **k: {"quality": 0.6})
    monkeypatch.setattr(shot_analysis, "cut_to_window", lambda path, *a: path)
    monkeypatch.setattr(replaced, "trait_penalty", lambda dna, floors=None: 0.15)
    monkeypatch.setattr("carlecool.semantic.semantic_enabled", lambda: False)
    clips = [Video("1", "pixabay")]
    _use(monkeypatch, {})
    dna = main.analyse_shots(clips, [tmp_path / "a.mp4"], tmp_path, None)[0]
    assert dna["quality"] == 0.6 and dna["learned_penalty"] == 0.15
    assert not source_order.good(dna["quality"] - dna["learned_penalty"], 0.9) and source_order.good(dna["quality"], 0.9)
    _use(monkeypatch, _report("clips", "learned_traits", "stock", "validated"))
    assert main.analyse_shots(clips, [tmp_path / "a.mp4"], tmp_path, None)[0]["quality"] == 0.45
    src = Path("carlecool/main.py").read_text(encoding="utf-8")
    assert "return q - (dna.get(\"learned_penalty\") or 0.0)" in src and "source_order.good(quality(i), scores[i][\"bar\"])" in src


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
