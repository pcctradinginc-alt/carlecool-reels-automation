from carlecool import captions, library, performance


def test_scene_catalogue_motifs_become_hashtags_most_frequent_first():
    keys = ["leap in the air", "ballerina on pointe", "fast spin", "melancholy", "a crowd"]
    assert captions.scene_tags(keys) == ["#dance", "#ballet"]
    assert captions.scene_tags([]) == []


def test_control_set_is_unchanged_and_ignores_the_scene_catalogue():
    plain = captions.variant("lana", None, "run-7", topics=["running"])
    control = captions.variant("lana", None, "run-7", topics=["running"],
                               scene_keywords=["ballerina on pointe"], arm="control")
    assert control["hashtags"] == plain["hashtags"]
    assert control["hashtags"][:2] == ["#carlecool", "#running"]
    assert len(control["hashtags"]) == 1 + captions.TAGS_PER_POST
    assert control["arm"] == "control"


def test_content_set_names_what_the_clips_show_and_one_music_tag():
    copy = captions.variant("lana", None, "run-7", topics=["ballet_dance stage film"],
                            scene_keywords=["ballerina on pointe", "ballerina on pointe", "leap in the air"],
                            arm="content")
    tags = copy["hashtags"]
    assert tags[0] == "#carlecool" and tags[1] == "#ballet" and "#dance" in tags
    music = [t for t in tags if t in captions.HASHTAGS["lana"]]
    assert len(music) == 1 and copy["content_tags"] == tags[1:-1]
    assert copy["arm"] == "content"


def test_content_set_without_content_still_has_enough_tags():
    tags = captions.variant("rubin", None, "run-3", arm="content")["hashtags"]
    assert len(tags) == 1 + captions.TAGS_MIN


def test_arm_is_half_and_half_by_run_and_can_be_forced(monkeypatch):
    monkeypatch.delenv("CARLECOOL_HASHTAG_ARM", raising=False)
    arms = [captions.hashtag_arm(f"edition-{i}") for i in range(400)]
    assert 160 < arms.count("content") < 240
    assert captions.hashtag_arm("edition-1") == captions.hashtag_arm("edition-1")
    monkeypatch.setenv("CARLECOOL_HASHTAG_ARM", "content")
    assert captions.hashtag_arm("edition-1") == "content"


def test_private_scene_carries_its_catalogue_keywords():
    entry = {"id": "abc", "source": "upload", "title": "ballet",
             "catalog": {"keywords": ["ballerina on pointe", "joy"], "emotion": "joy"}}
    assert library.to_video(entry).scene_keywords == ("ballerina on pointe", "joy")
    assert library.to_video({"id": "x", "source": "coverr"}).scene_keywords == ()


def _row(arm, tags, views, relative):
    facts = {"hashtags": ["#carlecool", *tags]}
    if arm:
        facts["hashtag_arm"] = arm
    return {"facts": facts, "parts": {"reach": views}, "relative": relative, "track_id": None}


def test_report_compares_sets_and_single_tags_of_test_reels_only():
    rows = ([_row("content", ["#ballet", "#dance"], 300, 1.4) for _ in range(5)]
            + [_row("control", ["#vinyl"], 200, 0.9) for _ in range(6)]
            + [_row(None, ["#ballet"], 10, 0.1) for _ in range(9)])  # before the test
    rep = performance.hashtag_report(rows)
    assert rep["hashtag_arm"]["content"] == {"n": 5, "median_relative": 1.4, "median_views": 300, "enough": False}
    assert rep["hashtag_arm"]["control"]["n"] == 6
    assert list(rep["hashtag"]) == ["#ballet", "#dance", "#vinyl"] and rep["hashtag"]["#ballet"]["n"] == 5
    assert performance.hashtag_report([_row(None, ["#vinyl"], 5, 1.0)]) == {}
    line = performance.summary({"observations": 11, "report": rep})
    assert "Hashtag-Test: Inhalt 5 Posts, Median 300 Views / Kontrolle 6 Posts, Median 200 Views" in line
