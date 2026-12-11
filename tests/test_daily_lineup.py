"""Owner, 10 Dec: four Reels a day (LANA + Sport, LANA, NIGHT, LANA GOODVIBES). Every mail names
style and theme so the results can be compared, and says "Video" instead of "Variante B"."""
from carlecool import directors, library, review, style, themes


def test_goodvibes_extends_lana():
    gv, lana = directors.get("lana_goodvibes"), directors.get("lana")
    assert gv and gv["world"] == "lana" and gv["variant"] is None and gv["active"] is False
    assert set(gv["themes"]) == set(lana["themes"]) and gv["themes"] is not lana["themes"]
    assert gv["label"].startswith("Lana × Good Vibes") and gv["storytelling"]["payoff_prompts"]
    assert gv["look"] == lana["look"]
    assert directors.for_style("lana", None) == "lana"
    assert "lana_goodvibes" not in directors.active()
    assert library.shelf("lana_goodvibes") == "lana" and library.shelf("night") == "night"
    d = style.analyze(None, override="lana_goodvibes")
    assert d["director"] == "lana_goodvibes" and d["style"] == "lana"
    assert set(themes.THEMES["lana_goodvibes"]) == set(themes.THEMES["lana"])


def test_mail_names_style_and_theme():
    md = {"reel_facts": {"director": "lana", "theme": "sportsday", "trend_variant": "B"}}
    assert review.lineup(md) == "LANA | Sport"
    assert review.lineup({"reel_facts": {"director": "night", "theme": "projects"}}) == \
        "NIGHT | Harlem / Brooklyn by Night / Ghetto"
    assert review.lineup({"reel_facts": {"director": "night", "theme": "stadium"}}) == \
        "NIGHT | Sport / Stadium by Night"
    assert review.lineup({"reel_facts": {"director": "lana_goodvibes", "theme": "warm"}}) == \
        "LANA GOODVIBES | Summer Vibes · Good Vibes"  # owner, 11 Dec: roof theme · world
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
