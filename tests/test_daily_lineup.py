"""Owner, 10 Dec: four Reels a day (LANA + Sport, LANA, NIGHT, LANA; 11 Dec: no GOODVIBES slot). Every mail names
style and theme so the results can be compared, and says "Video" instead of "Variante B"."""
from carlecool import directors, library, review, style, themes


def test_goodvibes_is_a_climax_turn_of_lana():
    """Owner, 11 Dec: no LANA GOODVIBES profile or slot — a Lana Reel may turn warm on the climax."""
    from types import SimpleNamespace
    from carlecool import storytelling
    lana = directors.get("lana")
    assert directors.get("lana_goodvibes") is None and "lana_goodvibes" not in themes.THEMES
    assert len(lana["goodvibes_turn"]["payoff_prompts"]) >= 5
    assert library.shelf("night") == "night"
    warm = SimpleNamespace(bpm=104, timbre_hz=2100, energy=0.5, percussive=0.2, dynamics=0.3)
    dark = SimpleNamespace(bpm=70, timbre_hz=1200, energy=0.3, percussive=0.1, dynamics=0.2)
    classes = themes.music_classes(warm)
    expected = classes.get("sound") in ("warm", "bright") and classes.get("tempo") in ("mid", "fast")
    assert storytelling.goodvibes_turn(lana, warm) is expected
    assert storytelling.goodvibes_turn(lana, dark) is False
    assert storytelling.goodvibes_turn(directors.get("night"), warm) is False


def test_mail_names_style_and_theme():
    md = {"reel_facts": {"director": "lana", "theme": "sportsday", "trend_variant": "B"}}
    assert review.lineup(md) == "LANA | Sport"
    assert review.lineup({"reel_facts": {"director": "night", "theme": "projects"}}) == "NIGHT | Urban"
    assert review.lineup({"reel_facts": {"director": "night", "theme": "drive"}}) == "NIGHT | Urban · Nachtfahrt"
    assert review.lineup({"reel_facts": {"director": "night", "theme": "stadium"}}) == "NIGHT | Sport"
    assert review.lineup({"reel_facts": {"director": "lana", "theme": "dynasty", "goodvibes_turn": True}}) == \
        "LANA | Coastal · Kennedy & Onassis + Good Vibes"  # owner, 11 Dec: roof · world + climax turn
    assert review.lineup({}) == ""
    md.update(title="donkey", song_label="carl e cool - donkey", duration=25, caption="c", footage_sources=[],
              sha256="a" * 64, track_id="1")
    b = dict(md, creative_plan={"trend_variant": {"name": "Nostalgic Memory Edit"}})
    assert review.variant_label(b).startswith("Video – ") and "Variante" not in review.variant_label(b)
    text = review.review_plain_text("", b)
    assert "STIL | THEMA: LANA | Sport" in text


def test_mail_facts_block_is_short():
    """Owner, 10 Dec: "gestalte übersichtlicher" — one short line per point, no LOOK / ANALOG."""
    md = {"reel_facts": {"director": "lana", "theme": "sportsday", "trend_id": "satisfying-analog-loop"},
          "duration": 22, "signature": {"woman": 1},
          "footage_sources": [{"provider": "pixabay"}] * 5 + [{"provider": "coverr"}] * 2,
          "final_quality": {"errors": [], "distinct_sources": 5, "shots": 7,
                            "warnings": ["actual montage has repeated sources"]}}
    rows = dict(review.facts_rows(md))
    assert rows["STIL"] == "LANA" and rows["THEMA"] == "Sport" and rows["IM BILD"] == "Frau"
    assert rows["BILDER"] == "Pixabay 5 · Coverr 2" and rows["TREND"] == "Satisfying Analog Loop"
    assert rows["QUALITÄT"] == "Technik ✓ · 5 verschiedene Clips in 7 Einstellungen · Hinweis: Clips wiederholen sich"
    assert "LOOK" not in rows and "ANALOG" not in rows
    md.update(title="x", song_label="x", caption="c", sha256="a" * 64, track_id="1")
    assert "Pixabay 5" in review.review_html("", md) and "ANALOG" not in review.review_html("", md)
