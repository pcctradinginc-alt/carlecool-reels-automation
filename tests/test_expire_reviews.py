from datetime import datetime, timedelta, timezone

from carlecool.expire_reviews import plan
from carlecool import decisions

NOW = datetime(2026, 11, 28, 21, 0, tzinfo=timezone.utc)


def issue(n, hours, state="open", label="carlecool-review"):
    return {"number": n, "state": state, "labels": [{"name": label}],
            "created_at": (NOW - timedelta(hours=hours)).isoformat().replace("+00:00", "Z")}


def test_old_undecided_drafts_expire_young_ones_stay():
    issues = [issue(116, 1), issue(92, 12), issue(67, 71), issue(55, 74), issue(22, 200),
              issue(5, 300, state="closed"), issue(6, 300, label="other")]
    state = {"published": [{"approval_issue": 22}, {"approval_issue": 116}], "pending": None}
    assert plan(issues, state, NOW) == [(116, "published"), (55, "expired"), (22, "published")]


def test_a_pending_publication_is_never_touched():
    state = {"published": [], "pending": {"issue_number": 55}}
    assert plan([issue(55, 300)], state, NOW) == []


def test_expired_note_is_neutral_for_the_learning():
    from carlecool.expire_reviews import EXPIRED_NOTE
    assert "Reel verworfen" not in EXPIRED_NOTE  # decisions.py counts only that as a discard
