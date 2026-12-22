from carlecool import theme_gate as g, stylegate as s, curation
from carlecool.video import Video


def _with(director):
    g.TOPIC = g.topic_rule(director, "ballet_dance")


def teardown_function():
    g.TOPIC = None


def test_dance_titles_may_be_elegant_or_posed():
    _with("diamond_visuals")
    assert s.blocked_words(Video("x", "pixabay", title="ballet, dancer, barre, graceful, elegant")) is None
    assert s.blocked_words(Video("x", "pixabay", title="studio, dance, contemporary, posing")) is None
    assert curation._theme_implied("a lone model posing")


def test_owner_rules_stay_and_other_themes_unchanged():
    _with("diamond_visuals")
    assert s.blocked_words(Video("x", "coverr", title="Couple dancing")) == "couple"
    assert s.blocked_words(Video("x", "coverr", title="fashion model posing studio"))
    g.TOPIC = None
    assert s.blocked_words(Video("x", "coverr", title="ballet elegant")) == "elegant"
    assert not curation._theme_implied("a lone model posing")


def test_dance_styles_count_as_dance_and_every_director_searches_widely():
    _with("dexter_navy")
    for t in ("Tango at night", "salsa class", "hip hop crew", "ballerina pirouette"):
        assert g.topic_reason(t, "", g.TOPIC) is None, t
    import json
    for d in ("woodkid", "dexter_navy", "anthony_mandler", "diamond_visuals", "sport"):
        assert len(json.load(open(f"directors/{d}.json"))["themes"]["ballet_dance"]["words"]) >= 40
