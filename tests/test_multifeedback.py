import json
from pathlib import Path

import pytest

from carlecool import critic, decisions, render, shot_analysis, themes, verdicts, wikimedia
from carlecool.cinematic import Shot
from carlecool.video import Video


def test_worker_and_workflow_contract(tmp_path, monkeypatch):
    worker = Path("approval-worker/src/index.js").read_text()
    for code in verdicts.REASONS:
        assert f'  {code}: "' in worker
    workflow = Path(".github/workflows/approve-reel.yml").read_text().split("  reject:")[1]
    assert workflow.index("carlecool.verdicts reject") < workflow.index("gh issue close")
    assert "continue-on-error" not in workflow
    monkeypatch.setattr(verdicts, "PATH", tmp_path / "feedback.json")
    monkeypatch.setattr(verdicts, "_load_main", lambda: {})
    monkeypatch.setattr(verdicts, "_issue_payload", lambda _: {"reel_facts": {"theme": "stadium"}})
    monkeypatch.setattr(verdicts, "previous_issue", lambda _: 10)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    def commit(path, message, merge_remote):
        remote = {"verdicts": [{"issue": 8}], "trend_choices": [{"issue": 7}]}
        result = merge_remote(remote, json.loads(path.read_text()))
        assert result["trend_choices"] == remote["trend_choices"]
        assert [x["issue"] for x in result["verdicts"]] == [8, 15]
    monkeypatch.setattr("carlecool.performance.commit_json", commit)
    args = ["verdicts", "reject", "15", "/reject sync coherence theme"]
    assert verdicts.main(args) == 0
    data = json.loads(verdicts.PATH.read_text())
    assert data["verdicts"][0]["reasons"] == ["picture_and_sound", "coherence", "off_theme"]
    monkeypatch.setattr(verdicts, "load", lambda: data)
    assert verdicts.feedback("stadium")["sync"] == 1
    assert verdicts.feedback("stadium")["boost"]["coherence"] == 1.12
    assert not verdicts.feedback("ranch")["boost"]
    monkeypatch.setattr(decisions, "_favourites", lambda: [])
    clips, _ = decisions.scores({"decisions": [{"issue": 15, "decision": "discarded", "video_ids": ["b"]}]})
    assert clips["b"] == -2


@pytest.mark.parametrize("bad", ["/reject sync\n/publish", "/reject fast slow", "/reject blah", "/publish"])
def test_invalid_feedback(bad):
    with pytest.raises(ValueError):
        verdicts.parse_rejection(bad)


def test_timing():
    times = render.closer_to_beats([.875, 1.125, 1], [1, 2], 1)
    assert times == [1, 1, 1]
    assert verdicts.parse_rejection("/reject") == []


@pytest.mark.parametrize("sport,pair", [("NBA", {"Magic Johnson", "Michael Jordan"}),
                                        ("Formel 1", {"Michael Schumacher", "Ayrton Senna"}),
                                        ("tennis", {"Andre Agassi", "Steffi Graf"})])
def test_sport_pairs(monkeypatch, sport, pair):
    monkeypatch.delenv("CARLECOOL_FOCUS", raising=False)
    for seed in range(8):
        assert set(themes.footage_legends([Video("1", "owned", title=sport)], str(seed))[:2]) == pair
    assert themes.footage_legends([Video("2", "owned", title="training")], "") == []
    monkeypatch.setenv("CARLECOOL_FOCUS", sport)
    assert set(themes.focus_plan("run")[1][:2]) == pair
    monkeypatch.setenv("CARLECOOL_FOCUS", "Schumacher")
    assert themes.focus_plan() == ("motorsport", ["Michael Schumacher"])
    assert wikimedia.prefer_nineties([{}, {"title": "Monaco 1994"}])[0]["title"] == "Monaco 1994"


def test_person_insert_keeps_roles_and_durations():
    shots = [Shot(i, 0, 1) for i in range(5)]
    out, src = render.include_person(shots, [5], [2]*6, {1, 3})
    assert src == 5 and [s.source_index for s in out] == [0, 1, 5, 3, 4]
    assert render.include_person(out, [5], [2]*6, set())[1] is None
    assert render.include_person(shots, [5], [2]*5+[.4], set())[1] is None


def test_reference_cache_and_opening(tmp_path, monkeypatch):
    path = tmp_path / "clip"
    path.write_bytes(b"clip")
    monkeypatch.setattr(shot_analysis, "analyze", lambda path, clip, references: {"ref_score": references[0][0]})
    dna = [shot_analysis.cached_analyze(path, references=[[x]], cache_dir=tmp_path) for x in (.7, .4)] + [None]
    fit = critic.reference_fit(dna, [0, 1, 2])
    assert fit[0] > fit[2] == .5 > fit[1]
    a = [Shot(i, 0, 2) for i in range(3)]
    assert critic.plan_score(a, dna, fit=fit)["total"] > critic.plan_score(a[::-1], dna, fit=fit)["total"]
