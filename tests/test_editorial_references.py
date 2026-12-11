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
