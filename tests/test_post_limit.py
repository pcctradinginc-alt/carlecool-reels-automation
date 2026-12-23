from datetime import datetime, timedelta, timezone

import pytest

from carlecool import approve, post_limit
from carlecool.publish_notice import describe

NOW = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)


def post(hours, target="tiktok", status="published", **extra):
    names = post_limit.platforms(target)
    return {"at": (NOW - timedelta(hours=hours)).isoformat(), "target": target,
            "platform_status": {n: status for n in names}, **extra}


def test_fourth_post_in_24_hours_is_blocked_until_the_oldest_leaves_the_window():
    state = {"published": [post(23), post(5), post(1)]}
    assert post_limit.blocked(state, "tiktok", NOW) == {"tiktok": NOW + timedelta(hours=1)}
    with pytest.raises(post_limit.PostLimitReached):
        post_limit.check(state, "tiktok", NOW)
    post_limit.check(state, "tiktok", NOW + timedelta(hours=1))
    post_limit.check({"published": [post(25), post(5), post(1)]}, "tiktok", NOW)


def test_platforms_are_counted_apart_and_both_needs_both():
    state = {"published": [post(3, "both"), post(2), post(1)]}
    assert set(post_limit.blocked(state, "both", NOW)) == {"tiktok"}
    assert not post_limit.blocked(state, "instagram", NOW)


def test_test_runs_and_uncertain_posts_count_but_failed_ones_do_not():
    state = {"published": [post(3, reel_facts={"production": "manual_test"}), post(2)], "pending": post(1, status="uploading")}
    assert post_limit.blocked(state, "tiktok", NOW)
    state["pending"] = post(1, status="failed")
    assert not post_limit.blocked(state, "tiktok", NOW)


def test_free_time_with_more_than_three_posts():
    state = {"published": [post(h) for h in (20, 15, 10, 5, 1)]}
    free = post_limit.blocked(state, "tiktok", NOW)["tiktok"]
    assert free == NOW + timedelta(hours=14)
    post_limit.check(state, "tiktok", free)


def test_nothing_is_reserved_or_uploaded_at_the_limit(monkeypatch, tmp_path):
    now = datetime.now(timezone.utc)
    state = {"published": [{"at": now.isoformat(), "target": "both", "sha256": str(i)} for i in range(3)], "pending": None}
    monkeypatch.setattr(approve, "commit_state", lambda *a, **k: pytest.fail("reserved"))
    monkeypatch.setattr(approve, "save_state", lambda *a, **k: pytest.fail("reserved"))
    approval = {"track_id": "1", "sha256": "a" * 64, "video_ids": list("abcde"), "caption": "", "footage_sources": []}
    with pytest.raises(post_limit.PostLimitReached):
        approve.publish_via_zernio(9, approval, approval, tmp_path / "x.mp4", "tiktok", state)
    assert state["pending"] is None


def test_mail_names_the_limit_the_time_and_the_command():
    now = datetime.now(timezone.utc)
    state = {"published": [{"at": now.isoformat(), "target": "tiktok"} for _ in range(3)]}
    title, body = describe(state, 7, "both", {"preflight": "failure"})
    assert "Limit" in title and "/publish both" in body and "#7" in body
    assert "nichts hochgeladen" in body and "/publish instagram" in body
    title, _ = describe({}, 7, "both", {"preflight": "failure"})
    assert title == "Nicht veröffentlicht"


def test_the_limit_cannot_be_switched_off():
    source = open(post_limit.__file__, encoding="utf-8").read()
    assert "getenv" not in source and "environ" not in source and post_limit.MAX_POSTS == 3
