"""Owner, 22 Dec: Anthony Mandler takes over the warm themes of the former director The Blaze."""
from pathlib import Path

import pytest

from carlecool import direction, directors, human_moments, scene_store, theme_gate, themes, v3

WARM = ("family_homecoming", "kindness", "friendship", "surf_friends", "road_trip_friends", "running")


@pytest.fixture(autouse=True)
def _reset():
    yield
    theme_gate.TOPIC = None


@pytest.mark.parametrize("theme", WARM)
def test_theme_is_in_the_daily_choice_with_a_binding_rule(theme):
    info = directors.get("anthony_mandler")["themes"][theme]
    assert info.get("rotation") != "off"
    assert directors.theme_group("anthony_mandler", theme)["id"] == "memories"
    assert set(info["bildwelten"]) <= set(directors.get("anthony_mandler")["v2"]["bildwelten"])
    rule = theme_gate.topic_rule("anthony_mandler", theme)
    assert theme_gate.topic_reason("Horses in the mountains", "", rule)
    for word in info["words"]:
        assert theme_gate.topic_reason(word, word, rule) is None, word
    assert direction.reel_plan("anthony_mandler", theme, [], "x")


def test_profile_stays_valid():
    assert direction.validate("anthony_mandler") == [] and v3.validate("anthony_mandler") == []


def entry(director, theme, **extra):
    return dict(private_scene=True, consent=True, source="upload", director=director, theme=theme, sha256="0",
                dna={"quality": 0.6}, source_hash=director + theme, **extra)


def test_private_scenes_of_the_warm_themes_follow_to_mandler_only(monkeypatch):
    clips = {"scene-" + f"{n:032x}": e for n, e in enumerate([
        entry("the_blaze", "surf_friends"), entry("the_blaze", "motorsport_team"),
        dict(entry("the_blaze", "surf_friends"), consent=False)])}
    monkeypatch.setattr(scene_store, "runtime", lambda: (None, "b", clips))
    monkeypatch.setattr(scene_store, "fetch", lambda *a: None)

    def got(director, theme):
        data = {}
        scene_store.hydrate(data, director, theme, set(), set(), set(), 5)
        return list(data.get("clips", {}))
    assert got("anthony_mandler", "surf_friends") == [list(clips)[0]]
    assert got("woodkid", "surf_friends") == [] and got("anthony_mandler", "motorsport_team") == []


@pytest.mark.parametrize("theme", ("kindness", "family_homecoming"))
def test_own_clips_are_offered_first(theme):
    theme_gate.use_topic("anthony_mandler", theme)
    found = human_moments.owner_stock(theme, "x", set())
    assert len(found) >= 20 and {v.source for v in found} == {"owned"}
    source = Path(themes.__file__).with_name("main.py").read_text()
    assert "owner_stock(theme, edition, excluded) + candidates" in source
