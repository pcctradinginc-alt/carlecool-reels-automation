"""Audit 13 Dec: one test factor per Reel, the others at control."""
from pathlib import Path

from carlecool import experiments, main, performance


def test_factor_rotates_and_can_be_forced(monkeypatch):
    monkeypatch.delenv("CARLECOOL_EXPERIMENT", raising=False)
    seen = {experiments.choose(str(run)) for run in range(200)}
    assert seen == set(experiments.FACTORS)
    assert experiments.choose("1", hook_batch=True) == "hook_strategy"
    monkeypatch.setenv("CARLECOOL_EXPERIMENT", "excerpt")
    assert experiments.choose("1") == "excerpt"


def test_only_single_factor_reels_judge_a_factor():
    rows = [{"facts": {"experiment": "length", "length_bucket": "short"}},
            {"facts": {"experiment": "text_hook", "length_bucket": "short"}},
            {"facts": {"length_bucket": "short"}},                                # old multi-factor Reel
            {"facts": {"experiment": "length", "experiment_overrides": ["length"]}}]  # manual length
    assert experiments.rows_for(rows, "length") == rows[:1]


def test_multi_factor_reels_do_not_decide_the_length():
    def post(bucket, shares, experiment):
        return {"facts": {"length_bucket": bucket, "experiment": experiment},
                "checkpoints": {"d2": {"platforms": {"tiktok": {"views": 1000, "shares": shares, "likes": 50}}}}}
    posts = {f"s{i}": post("short", 30, "text_hook") for i in range(30)}
    posts |= {f"l{i}": post("long", 10, "text_hook") for i in range(30)}
    posts |= {"d1": post("short", 30, "length")}
    model = performance.build_model({"posts": posts})
    assert not (model.get("length") or {}).get("decided")


def test_main_holds_the_other_factors_at_control():
    src = Path(main.__file__).read_text()
    assert "experiments.choose(edition, hook_batch=hook_batch)" in src
    assert 'experiments.CONTROL["length"]' in src and 'experiments.CONTROL["excerpt"]' in src
    assert 'experiments.CONTROL["hook_strategy"]' in src and 'hook_line = ""  # control' in src
    assert '"experiment": experiment, "experiment_overrides"' in src
