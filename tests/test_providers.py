"""Coverr's hourly limit across runs (26 Nov: five runs in a row hit HTTP 403)."""
from datetime import datetime, timedelta, timezone

from carlecool import providers

NOW = datetime(2026, 11, 26, 18, 0, tzinfo=timezone.utc)


def _data(*events):
    return {"coverr": {"events": [{"at": (NOW - timedelta(minutes=m)).isoformat(), "requests": r, "blocked": b}
                                  for m, r, b in events]}}


def test_fresh_hour_goes_with_capped_budget():
    plan = providers.coverr_plan(_data((90, 35, None)), NOW)          # older than an hour
    L = providers.HOURLY_LIMIT
    assert plan["action"] == "go" and plan["budget"] == L - 2
    plan = providers.coverr_plan(_data((20, 15, None)), NOW)
    assert plan["action"] == "go" and plan["budget"] == L - 15 - 2


def test_recent_block_or_spent_hour_waits_then_skips():
    plan = providers.coverr_plan(_data((40, 30, 403)), NOW)          # blocked 40 min ago
    assert plan["action"] == "wait" and 20 * 60 <= plan["wait_s"] <= 21 * 60
    plan = providers.coverr_plan(_data((10, 35, None)), NOW)          # 35 used 10 min ago
    assert plan["action"] == "wait" and 50 * 60 <= plan["wait_s"] <= 51 * 60   # ≤ 60 min: wait
    plan = providers.coverr_plan(_data((0, 20, 403)), NOW)            # blocked just now: 60 min
    assert plan["action"] == "wait"
    plan = providers.coverr_plan(_data((50, 35, None)), NOW)
    assert plan["action"] == "wait" and plan["wait_s"] <= 11 * 60


def test_record_keeps_two_days(tmp_path):
    path = tmp_path / "usage.json"
    providers.record(12, None, "1", path, NOW - timedelta(days=3))
    data = providers.record(30, 403, "2", path, NOW)
    assert [e["run"] for e in data["coverr"]["events"]] == ["2"]
    assert providers.coverr_plan(data, NOW + timedelta(minutes=5))["action"] in ("wait", "skip")


def test_main_applies_the_plan(monkeypatch):
    from carlecool import reel_footage, video
    waited = []
    monkeypatch.setattr(providers, "coverr_plan", lambda: {"action": "wait", "budget": 45, "wait_s": 600, "reason": "t"})
    monkeypatch.setattr(video, "COVERR_MAX_REQUESTS", 35)
    reel_footage.apply_coverr_plan(sleep=waited.append)
    assert waited == [600] and video.COVERR_MAX_REQUESTS == 35
    monkeypatch.setattr(providers, "coverr_plan", lambda: {"action": "skip", "budget": 0, "wait_s": 0, "reason": "t"})
    monkeypatch.setitem(video.COVERR_BLOCK, "status", None)
    reel_footage.apply_coverr_plan(sleep=waited.append)
    assert video.coverr_blocked() == 429
    monkeypatch.setitem(video.COVERR_BLOCK, "status", None)


def test_budget_after_waiting_counts_what_is_still_in_the_hour():
    # 30 requests 50 min ago and 30 requests 20 min ago: waiting 10 min frees only the first 30
    plan = providers.coverr_plan(_data((50, 30, None), (20, 30, None)), NOW)
    L = providers.HOURLY_LIMIT
    assert plan["action"] == "wait" and plan["budget"] == L - 2         # waits until both are out
    plan = providers.coverr_plan(_data((50, 30, None), (40, 10, None)), NOW)
    assert plan["action"] == "wait" and plan["budget"] == L - 10 - 2


def test_retry_never_waits_beyond_its_cap(monkeypatch):
    """Run 46241194804: two Coverr waits (attempt + theme retry) hit the 90-min job limit."""
    from carlecool import reel_footage, video
    waited = []
    monkeypatch.setenv("CARLECOOL_COVERR_MAX_WAIT_S", "1200")
    monkeypatch.setattr(providers, "coverr_plan", lambda: {"action": "wait", "budget": 30, "wait_s": 2400, "reason": "t"})
    monkeypatch.setitem(video.COVERR_BLOCK, "status", None)
    plan = reel_footage.apply_coverr_plan(sleep=waited.append)
    assert waited == [] and plan["action"] == "skip" and video.coverr_blocked() == 429
    monkeypatch.setitem(video.COVERR_BLOCK, "status", None)
    monkeypatch.setattr(providers, "coverr_plan", lambda: {"action": "wait", "budget": 30, "wait_s": 600, "reason": "t"})
    reel_footage.apply_coverr_plan(sleep=waited.append)
    assert waited == [600]


def test_reel_job_has_live_logs_and_room_for_the_retry():
    text = open(".github/workflows/daily-reel.yml", encoding="utf-8").read()
    assert "PYTHONUNBUFFERED: '1'" in text and "timeout-minutes: 140" in text


def test_retry_uses_what_is_left_of_the_hour(monkeypatch):
    """1 Dec (run 46587102693): both retries skipped Coverr with 18 requests left → 1 clip."""
    from carlecool import reel_footage, video
    monkeypatch.setenv("CARLECOOL_COVERR_MAX_WAIT_S", "1200")
    monkeypatch.setattr(providers, "coverr_plan",
                        lambda: {"action": "wait", "budget": 38, "wait_s": 3600, "reason": "t", "remaining": 18})
    monkeypatch.setitem(video.COVERR_BLOCK, "status", 429)
    monkeypatch.setattr(video, "COVERR_MAX_REQUESTS", 35)
    plan = reel_footage.apply_coverr_plan(sleep=lambda s: None)
    assert plan["action"] == "go" and plan["budget"] == 16 and video.COVERR_MAX_REQUESTS == 16
    assert video.coverr_blocked() is None
    monkeypatch.setattr(providers, "coverr_plan",
                        lambda: {"action": "skip", "budget": 0, "wait_s": 0, "reason": "t", "remaining": 5})
    assert reel_footage.apply_coverr_plan(sleep=lambda s: None)["action"] == "skip"
    monkeypatch.setitem(video.COVERR_BLOCK, "status", None)


def test_plan_reports_what_is_left():
    from datetime import datetime, timedelta, timezone
    now = datetime(2026, 12, 1, 6, 5, tzinfo=timezone.utc)
    data = {"coverr": {"events": [{"at": (now - timedelta(minutes=3)).isoformat(), "requests": 22}]}}
    plan = providers.coverr_plan(data, now)
    assert plan["action"] in ("wait", "skip") and plan["remaining"] == 18


def test_first_attempt_leaves_a_reserve_for_the_retry(monkeypatch):
    """2 Dec (run 46934533504): the first attempt used 22 of 29; retries had 7 left."""
    from carlecool import reel_footage, video
    monkeypatch.delenv("CARLECOOL_COVERR_MAX_WAIT_S", raising=False)
    monkeypatch.setattr(providers, "coverr_plan", lambda: {"action": "go", "budget": 27, "wait_s": 0, "reason": "t"})
    monkeypatch.setattr(video, "COVERR_MAX_REQUESTS", 40)
    reel_footage.apply_coverr_plan(sleep=lambda s: None)
    assert video.COVERR_MAX_REQUESTS == 17
    monkeypatch.setattr(providers, "coverr_plan", lambda: {"action": "go", "budget": 20, "wait_s": 0, "reason": "t"})
    monkeypatch.setattr(video, "COVERR_MAX_REQUESTS", 40)
    reel_footage.apply_coverr_plan(sleep=lambda s: None)
    assert video.COVERR_MAX_REQUESTS == 20        # too little for a reserve: the first attempt gets all
