"""Audit 13 Dec: learning signals must say what the owner actually said."""
from carlecool import decisions


def test_rejection_without_reason_does_not_cost_every_clip(monkeypatch):
    monkeypatch.setattr("carlecool.verdicts.load", lambda *a, **k: {"verdicts": [
        {"issue": 1, "verdict": "rejected"},
        {"issue": 2, "verdict": "rejected", "reasons": ["footage_or_theme"]},
        {"issue": 3, "verdict": "rejected", "scene_clips": ["c"], "theme": None}]})
    monkeypatch.setattr(decisions, "_favourites", lambda: [])
    monkeypatch.setattr(decisions, "published_targets", lambda: {})
    clips, motifs = decisions.scores({"decisions": [
        {"issue": 1, "decision": "discarded", "video_ids": ["a1", "a2"], "motifs": ["beach"]},
        {"issue": 2, "decision": "discarded", "video_ids": ["b"]},
        {"issue": 3, "decision": "discarded", "video_ids": ["c", "d"]}]})
    assert clips.get("a1", 0) == 0 and clips.get("a2", 0) == 0 and motifs.get("beach", 0) == 0
    assert clips["b"] == -2                                   # "Bildmaterial / Thema" blames pictures
    assert clips["c"] == -1 and clips.get("d", 0) == 0        # marked scene only


def test_revision_requests_are_not_counted_as_rejections():
    data = {"decisions": [{"decision": "published"}] * 2 + [{"decision": "discarded"}]
            + [{"decision": "revision"}] * 3}
    assert decisions.summary(data) == "2 published, 1 discarded, 3 revision requests"
