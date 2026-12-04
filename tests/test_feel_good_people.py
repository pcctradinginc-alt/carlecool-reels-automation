"""Owner, 4 Dec: preferably women; men, couples and children only in feel-good moments."""
from carlecool import stylegate
from carlecool.video import Video


def v(title):
    return Video("x", "coverr", title=title)


def test_feel_good_moments_may_show_men_couples_and_children():
    for title in ("Father and daughter hugging", "Couple laughing on the beach",
                  "Kids laughing with grandmother", "Family reunion at the harbor"):
        assert stylegate.blocked_words(v(title)) is None, title
        assert stylegate.is_feel_good(title)


def test_women_stay_preferred_outside_feel_good_moments():
    for title in ("Man walking at night", "Couple getting out of a Land Rover", "Kids playing in a park"):
        assert stylegate.blocked_words(v(title)), title


def test_romance_weddings_and_nudity_stay_out_even_in_feel_good_moments():
    assert stylegate.blocked_words(v("Couple kissing and laughing")) == "kissing"
    assert stylegate.blocked_words(v("Wedding couple hugging"))
    assert stylegate.blocked_words(v("Nude man laughing"))


def test_clip_gate_exemption_covers_the_people_prompts_only():
    assert "a man as the main subject of the picture" in stylegate.PEOPLE_PROMPTS
    assert "a naked or nude person" not in stylegate.PEOPLE_PROMPTS
