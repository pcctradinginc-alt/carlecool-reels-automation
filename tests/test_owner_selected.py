"""What the owner delivered in person does not fail at taste words; protection, rights and every other source are unchanged."""
import pytest

from carlecool import library, owner_footage, stylegate

SNOW = "Dancer in a checked winter coat in the snow, hip hop street dance on a night street"
OWNER = {"rights": "licensed", "licence": "Owner confirmed release for the private archive"}


def video(title, provenance=OWNER, **more):
    return library.to_video({"id": "scene-" + "a" * 32, "source": "upload", "title": title, "private_scene": True,
                             "provenance": provenance, **more})


@pytest.mark.parametrize("title", [SNOW, "Dancer in front of a glass facade at night", "Person beside a car on a snowy car park",
                                   "Woman on a balcony", "Dancer in a dark winter forest"])
def test_the_owners_own_choice_passes(title):
    assert stylegate.blocked_words(video(title)) is None
    assert stylegate.blocked_words(video(title, {"rights": "own-recording"})) is None


@pytest.mark.parametrize("title", ["Nude dancer", "Kids dancing in the street", "Animated dancer", "AI generated dancer",
                                   "Police at a riot", "Man with a gun", "Drew Barrymore 1987 photo"])
def test_protection_stays_for_the_owner_too(title):
    assert stylegate.blocked_words(video(title))


def test_other_sources_keep_every_rule(monkeypatch):
    assert stylegate.blocked_words(video(SNOW, {"rights": "licensed", "licence": "Creative Commons Attribution 3.0"}))
    assert stylegate.blocked_words(video(SNOW, private_scene=False))        # a public entry cannot claim it
    assert stylegate.blocked_words(video(SNOW, None))
    assert not owner_footage.selected("licensed", "") and not owner_footage.selected(None, "Owner confirmed release")
    monkeypatch.setattr(stylegate, "_BLOCKED_CLIPS", {"scene-" + "a" * 32: "owner"})
    assert stylegate.blocked_words(video(SNOW)) == "rejected by the owner"
