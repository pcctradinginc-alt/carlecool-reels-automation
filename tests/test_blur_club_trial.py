"""BLUR CLUB trial of chosen recordings (form of the daily Reel, field `footage`): these and nothing else."""
import json

import pytest

from carlecool import blur_club, mixes


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.delenv("CARLECOOL_FOOTAGE", raising=False)
    blur_club.reset()
    yield
    blur_club.reset()


def scene(camera, theme="hiphop_archive", **k):
    return {"private_scene": True, "consent": True, "camera_id": camera, "theme": theme, "title": "Dancer at night, street dance",
            "shared_archive_routes": [["visual_sampling", "hiphop_archive"]], **k}


def test_only_the_named_recordings_count(monkeypatch):
    assert blur_club.chosen() == frozenset() and blur_club.group(scene("CEC-HIP-001")) == "dance"
    monkeypatch.setenv("CARLECOOL_FOOTAGE", "CEC-HIP-056:058, cec-hip-061")
    assert blur_club.chosen() == {"CEC-HIP-056", "CEC-HIP-057", "CEC-HIP-058", "CEC-HIP-061"}
    assert blur_club.group(scene("CEC-HIP-057")) == "dance"
    assert blur_club.group(scene("CEC-HIP-001")) is None and blur_club.group(scene(None)) is None
    assert blur_club.group(scene("CEC-HIP-057", consent=False)) is None         # the locks stay what they are


@pytest.mark.parametrize("text", ["everything", "CEC-HIP-60", "CEC-HIP-060:056", "CEC-HIP-056;rm"])
def test_an_unclear_choice_stops_instead_of_taking_everything(monkeypatch, text):
    monkeypatch.setenv("CARLECOOL_FOOTAGE", text)
    with pytest.raises(ValueError):
        blur_club.chosen()


def test_the_other_worlds_are_not_missed(monkeypatch):
    groups = {i: "dance" for i in range(5)}
    assert set(mixes.missing(blur_club, groups)) == {"ballet", "club"}           # a regular Reel needs its mix
    monkeypatch.setenv("CARLECOOL_FOOTAGE", "CEC-HIP-056:075")
    blur_club.use("2461963977", "A")
    blur_club.REEL["shares"] = {"ballet": 0.0, "dance": 1.0, "club": 0.0, "light": 0.0}
    assert mixes.missing(blur_club, groups) == [] and mixes.missing(blur_club, {0: "dance"}) == ["dance"]
    assert blur_club.counts(12, blur_club.REEL["shares"]) == {"ballet": 0, "dance": 12, "club": 0, "light": 0}
    assert blur_club.keeps_mix(0, groups, range(4), 4) is False                  # the last four stay


def test_the_field_reaches_manual_runs_only():
    import yaml
    text = (blur_club.CONFIG.parent.parent / ".github/workflows/daily-reel.yml").read_text(encoding="utf-8")
    line = next(x for x in text.splitlines() if "CARLECOOL_FOOTAGE:" in x)
    assert "github.event_name == 'schedule' || inputs.slot_run == true) && inputs.footage || ''" in line and "!(" in line
    assert yaml.safe_load(text)[True]["workflow_dispatch"]["inputs"]["footage"]["default"] == ""


def test_a_hashtag_only_names_what_is_shown():
    both = blur_club.caption("0x", {"ballet": 0.4, "dance": 0.6})["hashtags"]
    assert both == blur_club.caption("0x")["hashtags"] == ["#carlecool", "#jerseyclub", "#ballet", "#streetdance", "#drill"]
    assert blur_club.caption("0x", {"ballet": 0.0, "dance": 1.0})["hashtags"] == [
        "#carlecool", "#jerseyclub", "#streetdance", "#drill"]
    assert blur_club.caption("ff", {"ballet": 1.0, "dance": 0.0})["hashtags"] == ["#carlecool", "#jerseyclub", "#ballet", "#drill"]


def test_no_more_hashtags_than_the_platforms_take():
    doc = json.loads(blur_club.CONFIG.read_text(encoding="utf-8"))
    assert all(len(blur_club.caption(code)["hashtags"]) <= 5 for code in doc["chapters"])
    doc["hashtags"] = ["#jerseyclub", "#one"]         # every song has one of its own: six
    with pytest.raises(ValueError, match="hashtags"):
        blur_club.check(doc)
