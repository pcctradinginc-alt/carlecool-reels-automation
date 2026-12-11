"""Owner, 11 Dec: one world per Reel — a merged theme is the roof, each Reel uses one world."""
from carlecool import library, review, themes


def _stock(counts):
    return lambda data, director, theme: {"usable": counts.get(theme, 0)}


def test_worlds_of_a_roof_theme():
    assert themes.worlds("lana", None, "hamptons") == ["hamptons", "hamptons_modern", "newengland", "dynasty", "royals",
                                                 "club", "california", "summer", "riviera", "hollywood"]
    assert themes.worlds("lana", None, "ranch") == ["ranch", "cowgirl", "roadtrip", "yosemite"]
    assert themes.worlds("lana", None, "sportsday") == ["sportsday"]
    assert themes.roof("lana", None, "dynasty") == "hamptons" and themes.roof("lana", None, "hamptons") == "hamptons"


def test_own_part_keeps_only_the_parents_words():
    merged = themes.THEMES["lana"]["hamptons"]
    own = themes.OWN["lana"]["hamptons"]
    dynasty_only = set(themes.THEMES["lana"]["dynasty"]["words"]) - set(own["words"])
    assert dynasty_only and dynasty_only <= set(merged["words"])
    assert dynasty_only.isdisjoint(own["words"]) and "merge" not in own
    try:
        themes.use_world("lana", None, "hamptons", "hamptons")
        assert themes.get("lana", None, "hamptons") is own
        themes.use_world("lana", None, "hamptons", "dynasty")
        assert themes.get("lana", None, "hamptons") is merged
        assert themes.get("lana", None, "dynasty")["years"] == [1958, 1975]  # the world keeps its period
    finally:
        themes.use_world("lana", None, None, None)
    assert themes.get("lana", None, "hamptons") is merged


def test_pick_world_needs_stock_and_rotates(monkeypatch):
    monkeypatch.delenv("CARLECOOL_WORLD", raising=False)
    monkeypatch.setattr(library, "theme_stock", _stock({"hamptons": 20, "dynasty": 9, "royals": 2, "club": 7}))
    seen = []
    hist = []
    for k in range(6):
        w = themes.pick_world("lana", None, "hamptons", hist, f"r{k}", data={})
        seen.append(w)
        hist.append({"style": "lana", "theme": w})
    assert "royals" not in seen                                   # too little material
    assert {seen.count(w) for w in ("hamptons", "dynasty", "club")} == {2}  # even turns


def test_pick_world_without_stock_takes_the_richest(monkeypatch):
    monkeypatch.delenv("CARLECOOL_WORLD", raising=False)
    monkeypatch.setattr(library, "theme_stock", _stock({"cowgirl": 3, "yosemite": 1}))
    assert themes.pick_world("lana", None, "ranch", [], "x", data={}) == "cowgirl"


def test_forced_world_and_plain_themes(monkeypatch):
    monkeypatch.setenv("CARLECOOL_WORLD", "yosemite")
    monkeypatch.setattr(library, "theme_stock", _stock({}))
    assert themes.pick_world("lana", None, "ranch", [], "x", data={}) == "yosemite"
    assert themes.pick_world("lana", None, "sportsday", [], "x", data={}) == "sportsday"


def test_world_history_counts_for_the_roof():
    hist = [{"style": "lana", "theme": "dynasty", "kind": "daily"}] * 5
    assert themes.choose("lana", None, hist, "x") != "hamptons"


def test_review_label_names_roof_and_world():
    label = review.lineup({"reel_facts": {"director": "lana", "theme": "dynasty"}})
    assert label == "LANA | Coastal · Kennedy & Onassis", label
    assert review.lineup({"reel_facts": {"director": "lana", "theme": "sportsday"}}).endswith("Sport")
