from pathlib import Path

from carlecool import directors, themes


def test_reference_controls_follow_one_selected_world(monkeypatch):
    monkeypatch.setattr(directors, "_CURRENT", "lana")
    monkeypatch.setattr(themes, "ACTIVE_WORLD", None)
    root = Path(__file__).resolve().parents[1]
    cases = (
        ("lana", None, "hamptons", "hamptons", "rigging", 0.35),
        ("lana", None, "hamptons", "dynasty", "historic coastal estate", 0.3),
        ("lana", None, "ranch", "ranch", "overcast mountain ranch", 0),
        ("lana", None, "ranch", "cowgirl", "wooden pasture gate", 0.35),
        ("night", "night", "projects", "projects", "brick courtyard", 0),
        ("night", "night", "projects", "drive", "windshield", 0.25),
        ("night", "night", "projects", "studio", "recording studio", 0),
    )
    for director, variant, parent, world, motif, dissolve in cases:
        directors.use(director)
        themes.use_world("lana", variant, parent, world)
        scene = themes.get("lana", variant, world)
        assert any(motif in term for term in scene["words"])
        assert scene["look"]["dissolve"] == dissolve
        assert scene["storytelling"]["payoff_prompts"]
        assert scene["storytelling"]["anchor"]
        assert scene["grade"]
        assert (root / scene["editorial_reference"]).is_file()


def test_grades_and_looks_follow_the_briefs(monkeypatch):
    """Owner, 11 Dec: check the references were taken over exactly — colour, texture, cuts."""
    from carlecool.trend_compatibility import safe_grade
    monkeypatch.setattr(themes, "ACTIVE_WORLD", None)
    lana = themes.THEMES["lana"]
    ranch = themes.OWN["lana"]["ranch"]
    # every grade passes the render's filter whitelist unchanged
    for scene in (ranch, lana["cowgirl"], lana["dynasty"], themes.OWN["lana"]["hamptons"],
                  themes.THEMES["night"]["drive"]):
        assert safe_grade(scene["grade"]) == scene["grade"]
    # modern mountain ranch: cool shadows / warm highlights, hard cuts only
    assert any(g.startswith("colorbalance=") and "bs=0.03" in g and "rh=0.03" in g for g in ranch["grade"])
    assert ranch["look"]["dissolve"] == 0 and ranch["look"]["dissolve_below"] == 0
    # Rural Americana: occasional flare, rare dissolves, fine grain
    cow = lana["cowgirl"]["look"]
    assert cow["light_leaks"] and cow["leak_every"] >= 4 and cow["dissolve_below"] <= 0.3 and cow["grain_boost"] == 1
    # sailing diary: modern promo — no Super 8 gate or flicker, blue-green and lightly faded
    sail = themes.OWN["lana"]["hamptons"]
    assert sail["look"]["film_gate_share"] == 0 and not sail["look"]["home_movie_flicker"]
    assert any(g.startswith("curves=all='0/0.04") for g in sail["grade"])
    # estate: one brief flare (only shot 1), near-square home-movie frame on most Reels
    est = lana["dynasty"]["look"]
    assert est["light_leaks"] and est["leak_every"] > 20 and est["film_gate_share"] >= 0.5
