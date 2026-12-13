"""Audit, 13 Dec: a reject with "sync" and "scene 3 off theme" arrives once, marks only scene 3
in its theme, and "Songstelle passt nicht" moves the song's next Reel to another part."""
import json

import pytest

from carlecool import decisions, performance, verdicts

PAYLOAD = {"track_id": "t1", "footage_sources": [{"id": "c0"}, {"id": "c1"}, {"id": "c2"}, {"id": "c3"}],
           "reel_facts": {"theme": "ranch", "excerpt": "hook"}}


@pytest.fixture
def store(tmp_path, monkeypatch):
    path = tmp_path / "v.json"
    monkeypatch.setattr(verdicts, "PATH", path)
    monkeypatch.setattr(verdicts, "_load_main", lambda: verdicts.load(path))
    monkeypatch.setattr(verdicts, "_issue_payload", lambda _: PAYLOAD)
    monkeypatch.setattr(verdicts, "previous_issue", lambda issue: issue - 1)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setattr(decisions, "_favourites", lambda: [])
    monkeypatch.setattr(decisions, "published_targets", lambda: {})
    import carlecool.replaced as replaced
    monkeypatch.setattr(replaced, "motif_scores", lambda: {})
    yield path
    decisions.set_theme(None)


def _scores(store, monkeypatch, theme):
    monkeypatch.setattr(verdicts, "load", lambda *a: json.loads(store.read_text()))
    decisions.set_theme(theme)
    return decisions.scores({"decisions": [{"issue": 50, "decision": "discarded",
                                            "video_ids": ["c0", "c1", "c2", "c3"], "motifs": ["horse"]}]})


def test_parse_scene_marks():
    assert verdicts.parse_rejection("/reject sync theme scenes=3,1") == ["picture_and_sound", "off_theme"]
    assert verdicts.parse_scenes("/reject sync theme scenes=3,1") == [1, 3]
    assert verdicts.parse_rejection("/reject scenes=2") == [] and verdicts.parse_scenes("/reject scenes=2") == [2]
    for bad in ("/reject scenes=x", "/reject scenes=1;rm", "/reject sync scenes=1 theme"):
        with pytest.raises(ValueError):
            verdicts.parse_rejection(bad)


def test_marked_scene_loses_once_and_only_in_its_theme(store, monkeypatch):
    for _ in range(2):  # sent twice: still one verdict
        assert verdicts.main(["verdicts", "reject", "50", "/reject sync theme scenes=3"]) == 0
    rows = json.loads(store.read_text())["verdicts"]
    assert len(rows) == 1 and rows[0]["scene_clips"] == ["c3"] and rows[0]["track_id"] == "t1"
    assert _scores(store, monkeypatch, "ranch") == ({"c3": -2}, {})
    assert _scores(store, monkeypatch, "hamptons") == ({}, {})


def test_scene_marks_without_reason_and_with_edit_reasons(store, monkeypatch):
    verdicts.main(["verdicts", "reject", "50", "/reject scenes=1"])
    assert _scores(store, monkeypatch, "ranch") == ({"c1": -1}, {})
    verdicts.main(["verdicts", "reject", "50", "/reject fast scenes=1"])
    assert _scores(store, monkeypatch, "ranch") == ({}, {})


def test_song_part_feedback_moves_the_next_reel(store):
    verdicts.main(["verdicts", "reject", "50", "/reject songpart"])
    rows = json.loads(store.read_text())["verdicts"]
    assert verdicts.avoid_excerpt("t1", rows) == "hook" and verdicts.avoid_excerpt("t2", rows) is None
    for key in "abcde":
        assert performance.choose_excerpt("t1", [], key, avoid="hook")["excerpt"] != "hook"
