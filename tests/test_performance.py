"""Captions, length A/B test, analytics collection and the learned model."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from carlecool import captions, performance
from carlecool.approve import validate_footage_rights
from carlecool.reel_delivery import caption_for
from carlecool.video import Video


def test_caption_has_search_line_niche_tags_and_keeps_every_credit():
    track = SimpleNamespace(title="chronocyte horizon")
    clips = [Video("a", "coverr", creator_name="Jane", creator_url="https://coverr.co/jane"),
             Video("pl-x", "prelinger")]
    copy = captions.variant("rubin", None, "run-1")
    text = caption_for(track, clips, copy)
    lines = text.splitlines()
    assert lines[0] == "🟢 on Spotify: carl e cool - chronocyte horizon"
    assert lines[1] in captions.SEARCH_LINES["rubin"]
    tag_line = lines[-3]  # hashtags, blank line, one compact credits line
    assert lines[-1].startswith("🎬 ") and " · " in lines[-1]
    assert tag_line.split()[0] == "#carlecool" and 4 <= len(tag_line.split()) <= 5
    assert "#rap" not in text
    validate_footage_rights({"caption": text, "footage_sources": [{"provider": "coverr"}, {"provider": "prelinger"}]})


def test_question_appears_on_about_every_third_reel():
    asked = sum(bool(captions.variant("lana", None, f"run-{i}")["question"]) for i in range(300))
    assert 70 < asked < 130


def test_length_windows_follow_the_40_40_20_plan_per_song(monkeypatch):
    """Creative Engine V3: 6–9 / over 9–13 / over 13–20 s, the window furthest below its share comes next."""
    monkeypatch.delenv("CARLECOOL_LENGTH_TEST", raising=False)
    monkeypatch.delenv("CARLECOOL_LENGTH", raising=False)
    prev = []
    for i in range(10):
        c = performance.choose_length("1", prev, 30, f"r{i}")
        assert c["min"] <= c["target"] <= c["max"]
        prev.append({"track_id": "1", "length_bucket": c["bucket"]})
    used = [p["length_bucket"] for p in prev]
    assert (used.count("very_short"), used.count("short"), used.count("narrative")) == (4, 4, 2)
    assert performance.choose_length("1", [], 30, "r")["bucket"] in ("very_short", "short")
    monkeypatch.setenv("CARLECOOL_LENGTH", "long")  # old workflow value → the narrative window
    assert performance.choose_length("1", prev, 30, "r")["bucket"] == "narrative"
    monkeypatch.setenv("CARLECOOL_LENGTH", "")
    monkeypatch.setenv("CARLECOOL_LENGTH_TEST", "off")
    assert performance.choose_length("1", prev, 30, "r")["bucket"] == "short"
    assert [performance.bucket(x) for x in (7.8, 10.4, 15.7, 25)] == ["very_short", "short", "narrative", "long"]


def test_model_needs_enough_posts_before_deciding():
    def post(bucket, shares, roles=("gear",)):
        return {"facts": {"length_bucket": bucket, "roles": list(roles), "question": False, "style": "lana",
                          "experiment": "length"},
                "checkpoints": {"d2": {"platforms": {"tiktok": {"views": 1000, "shares": shares, "likes": 50}}}}}
    data = {"posts": {f"s{i}": post("short", 30) for i in range(29)} | {f"l{i}": post("long", 10, ()) for i in range(30)}}
    model = performance.build_model(data)
    assert model["length"] is None  # audit 16 Dec: length is judged per song only
    assert not (model["roles"].get("gear") or {}).get("decided")  # only 29 with gear
    data["posts"]["s29"] = post("short", 30)
    model = performance.build_model(data)
    assert model["roles"]["gear"]["decided"]
    assert performance.role_priority(("skater", "friends", "gear"), model)[0] == "gear"
    assert "Länge: Plan 6–9 / 9–13 / 13–20 s" in performance.summary(model)  # V3: narrative is over 13–20 s
    assert performance.role_priority(("skater", "gear"), {}) == ("skater", "gear")


def test_tiny_or_missing_numbers_are_ignored():
    assert performance.post_score({"views": 5, "shares": 3}) is None
    assert performance.parse_analytics({}) == {}
    assert performance.due_checkpoints("not a date", {}) == []


def test_checkpoints_on_time_include_the_24h_indicator():
    at = datetime(2026, 12, 1, tzinfo=timezone.utc)
    assert performance.due_checkpoints(at.isoformat(), {}, at + timedelta(hours=26)) == ["d1"]
    assert performance.due_checkpoints(at.isoformat(), {"d1": {}}, at + timedelta(days=2, hours=3)) == ["d2"]


def test_score_parts_units_and_missing_values():
    # Zernio TikTok: watch time in ms, completion as a fraction (stored data, 19 Nov)
    m = {"views": 222.0, "likes": 2.0, "comments": 0.0, "shares": 0.0, "saves": 0.0, "reposts": 0.0,
         "igReelsAvgWatchTime": 2480.0, "completionRate": 0.0319, "videoDurationSeconds": 12.625}
    parts = performance.components(m)
    assert abs(parts["watch"] - 2.48 / 12.625) < 1e-6 and parts["completion"] == 0.0319
    assert parts["reach"] == 222.0
    # completion 0 % is a real value, a missing completion rate is not zero
    assert performance.components(dict(m, completionRate=0.0))["completion"] == 0.0
    assert "completion" not in performance.components({k: v for k, v in m.items() if k != "completionRate"})
    # seconds stay seconds, percent becomes a fraction
    assert performance.watch_seconds({"igReelsAvgWatchTime": 4.2, "videoDurationSeconds": 18}) == 4.2
    assert performance.components(dict(m, completionRate=12.5))["completion"] == 0.125


def test_reach_counts_and_platforms_learn_separately():
    def post(views, text, platform="tiktok"):
        return {"facts": {"text_hook": text, "experiment": "text_hook"},
                "checkpoints": {"d2": {"platforms": {platform: {
                    "views": views, "likes": 5, "shares": 0, "igReelsAvgWatchTime": 2500,
                    "completionRate": 0.03, "videoDurationSeconds": 18}}}}}
    posts = {f"t{i}": post(2000, True) for i in range(30)} | {f"n{i}": post(220, False) for i in range(30)}
    posts |= {f"ig{i}": post(50, False, "instagram") for i in range(3)}
    model = performance.build_model({"posts": posts})
    assert model["platform"] == "tiktok" and model["observations"] == 60
    assert set(model["platforms"]) == {"tiktok", "instagram"}
    assert model["text"]["prefer"] == "text"        # 10x the views wins, same watch/completion
    assert performance.preferred(model, "text") == "text"
    assert performance.preferred({}, "text") is None
