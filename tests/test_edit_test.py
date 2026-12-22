from datetime import date, timedelta
import json
import shutil
import subprocess

import pytest

from carlecool import edit_test, rotation

DAY = date(2026, 12, 23)


@pytest.fixture
def live(monkeypatch, tmp_path):
    monkeypatch.delenv("CARLECOOL_EDIT_TEST", raising=False)
    monkeypatch.setattr(edit_test, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(edit_test, "HISTORY", tmp_path / "history.json")
    return tmp_path


def published(n, arm, day="2026-12-23"):
    return [{"at": f"{day}T10:00:00+00:00", "reel_facts": {"edit_arm": arm}} for _ in range(n)]


def test_two_slots_make_one_pair_and_swap_their_time_every_day(live):
    for d in range(4):
        day = DAY + timedelta(days=d)
        slots = rotation.slots(day)
        a, b = (edit_test.assignment(slots[i].key) for i in (1, 2))
        assert {a["arm"], b["arm"]} == set(edit_test.ARMS) and a["pair"] == b["pair"]
        assert slots[1].director == slots[2].director == a["director"]
        assert slots[3].director == "sport"
        assert edit_test.assignment(slots[0].key) is None and edit_test.assignment(slots[3].key) is None
        nxt = edit_test.assignment(rotation.slots(day + timedelta(days=1))[1].key)
        assert nxt["arm"] != a["arm"]


def test_the_test_starts_and_ends_by_itself_never_during_a_day(live):
    assert not edit_test.active(DAY - timedelta(days=1)) and edit_test.active(DAY)
    state = {"published": published(10, "montage") + published(9, "one_scene")}
    edit_test.STATE.write_text(json.dumps(state))
    assert edit_test.active(DAY + timedelta(days=1))
    state["published"] += published(1, "one_scene")
    edit_test.STATE.write_text(json.dumps(state))
    assert edit_test.active(DAY)
    assert not edit_test.active(DAY + timedelta(days=1))
    assert edit_test.assignment(rotation.slots(DAY + timedelta(days=1))[1].key) is None


def test_it_ends_when_every_take_was_used_once(live):
    takes = edit_test.config()["takes"]
    assert len(takes) >= edit_test.config()["target"] and len({t["id"] for t in takes}) == len(takes)
    used = [{"at": "2026-12-23T10:00:00+00:00", "edit_take": t["id"]} for t in takes]
    edit_test.HISTORY.write_text(json.dumps({"version": 1, "previews": used}))
    assert edit_test.active(DAY) and not edit_test.active(DAY + timedelta(days=1))


def test_every_take_fills_at_least_eight_seconds_without_repeated_frames(live):
    for t in edit_test.config()["takes"]:
        assert edit_test.playable(t) >= edit_test.MIN_S, t["id"]
    lo, hi = edit_test.window(edit_test.config()["takes"])
    assert (lo, hi) == (8.0, 12.0)
    pick = edit_test.choose_take(edit_test.config()["takes"], 9.0)
    assert 9.0 <= edit_test.playable(pick) < 9.5
    assert edit_test.choose_take(edit_test.config()["takes"], 14.0) is None


def test_second_reel_of_a_pair_gets_the_same_song():
    previews = [{"track_id": "5", "edit_pair": "2026-12-23"}, {"track_id": "6"}]
    assert edit_test.partner_song(previews, "2026-12-23") == "5"
    assert edit_test.partner_song(previews, "2026-12-24") is None
    assert edit_test.partner_song([{"track_id": "6"}], None) is None


def test_a_manual_trial_has_no_pair_and_never_counts():
    trial = edit_test.manual("one_scene")
    assert trial["pair"] is None and edit_test.manual("") is None


def test_report_compares_watch_time_and_likes():
    def entry(arm, watch, likes):
        return {"facts": {"edit_arm": arm}, "checkpoints": {"d2": {"valid": True, "platforms": {"tiktok": {
            "views": 200, "likes": likes, "igReelsAvgWatchTime": watch, "videoDurationSeconds": 10}}}}}
    data = {"posts": {"a": entry("one_scene", 4500, 6), "b": entry("montage", 1900, 1), "c": {"facts": {}}}}
    result = edit_test.report(data)
    assert result["one_scene"] == {"n": 1, "median_views": 200, "median_watch_s": 4.5, "likes_per_1000": 30.0, "goal": True}
    assert result["montage"]["goal"] is False
    assert "eine Szene 1 Posts, 4,5 s" in edit_test.summary(result)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_a_short_take_is_slowed_to_the_length_without_frozen_frames(tmp_path):
    source = tmp_path / "s.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=90x160:r=30:d=8", str(source)], check=True)
    out = edit_test.cut_take(source, {"start": 0.5, "end": 7.0, "fps": 30}, 8.0, tmp_path / "o.mp4")
    md5 = subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-f", "framemd5", "-"], capture_output=True, text=True).stdout
    frames = [line.split(",")[-1].strip() for line in md5.splitlines() if not line.startswith("#")]
    assert len(frames) >= 8 * 24 and all(a != b for a, b in zip(frames, frames[1:]))
