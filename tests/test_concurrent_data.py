"""Audit 13 Dec: no data file may be overwritten blindly by a concurrent run."""
import re
from pathlib import Path

import pytest

from carlecool import clicks, performance, replaced, verdicts


def test_every_write_declares_merge_or_full_replace():
    root = Path(performance.__file__).resolve().parent
    for f in root.glob("*.py"):
        src = f.read_text(encoding="utf-8")
        for call in re.findall(r"commit_json\((.*?)\)\n", src, flags=re.S):
            if call.startswith("path: Path"):
                continue  # the definition
            assert "merge_remote=" in call or "replace=True" in call, f"{f.name}: commit_json({call[:60]}…)"


def test_write_without_policy_is_refused(tmp_path):
    root = Path(performance.__file__).resolve().parent.parent
    f = root / "data" / "_policy_probe.json"
    f.write_text("{}\n")
    try:
        with pytest.raises(ValueError, match="merge_remote or replace"):
            performance.commit_json(f, "x", request=lambda *a, **k: {})
    finally:
        f.unlink()


def test_performance_snapshots_of_both_runs_survive():
    remote = {"version": 1, "posts": {"a": {"checkpoints": {"d1": {"v": 1}}}, "b": {"checkpoints": {"d2": {"v": 2}}}}}
    local = {"version": 1, "posts": {"a": {"track_id": "t", "checkpoints": {"d2": {"v": 3}}}}}
    out = performance.merge_data(remote, local)
    assert out["posts"]["a"]["checkpoints"] == {"d1": {"v": 1}, "d2": {"v": 3}}
    assert out["posts"]["a"]["track_id"] == "t" and out["posts"]["b"]["checkpoints"]["d2"] == {"v": 2}


def test_click_files_keep_the_larger_count_and_the_measurement_span():
    a = {"days": {"2026-12-12": {"tiktok": {"all": 3}}}, "measured_since": "2026-12-10T00:00:00+00:00",
         "measured_at": "2026-12-12T00:00:00+00:00"}
    b = {"days": {"2026-12-12": {"tiktok": {"all": 2}}, "2026-12-13": {"instagram": {"all": 1}}},
         "measured_since": "2026-12-11T00:00:00+00:00", "measured_at": "2026-12-13T00:00:00+00:00"}
    out = clicks.merge_files(a, b)
    assert out["days"]["2026-12-12"]["tiktok"]["all"] == 3 and out["days"]["2026-12-13"]["instagram"]["all"] == 1
    assert out["measured_since"].startswith("2026-12-10") and out["measured_at"].startswith("2026-12-13")


def test_verdict_choice_keeps_a_concurrent_rejection():
    remote = {"verdicts": [{"issue": 7, "verdict": "rejected"}], "trend_choices": [{"issue": 5, "platform": "tiktok"}]}
    local = {"verdicts": [], "trend_choices": [{"issue": 5, "platform": "tiktok"}, {"issue": 6, "platform": "both"}]}
    out = verdicts.merge_files(remote, local)
    assert [v["issue"] for v in out["verdicts"]] == [7] and len(out["trend_choices"]) == 2


def test_replaced_clips_of_both_revisions_survive():
    remote = {"version": 1, "clips": [{"id": "a"}], "kept": [{"id": "k", "issue": 1}]}
    local = {"version": 1, "clips": [{"id": "b"}], "kept": [{"id": "k", "issue": 2}]}
    out = replaced.merge(remote, local)
    assert {c["id"] for c in out["clips"]} == {"a", "b"} and len(out["kept"]) == 2
