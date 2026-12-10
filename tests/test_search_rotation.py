"""Owner, 10 Dec: longest-unsearched terms first, dead terms last; 45 terms per run."""
import json

from carlecool import search_rotation as rot, style


def test_rotation_order_and_update(tmp_path, monkeypatch):
    monkeypatch.setattr(rot, "PATH", tmp_path / "r.json")
    monkeypatch.setenv("CARLECOOL_SEARCH_ROTATION", "on")
    rot.PATH.write_text(json.dumps({"version": 1, "terms": {
        "lana/x|a": {"last": "2026-12-09T00:00:00", "zero": 0},
        "lana/x|b": {"last": "2026-12-01T00:00:00", "zero": 3},
        "lana/x|c": {"last": "2026-12-05T00:00:00", "zero": 0}}}))
    assert rot.order("lana/x", ["a", "b", "c", "d"]) == ["d", "c", "a", "b"]
    monkeypatch.setattr(rot, "_RUN", {}); monkeypatch.setattr(rot, "_SELECTED", {})
    monkeypatch.setattr(rot, "THEME_KEY", "lana/x")
    rot.note_hits("d", 0, "coverr", 0); rot.note_hits("c", 4, "pixabay", 3)

    class V:
        query, source = "c", "pixabay"
    rot.note_selected([V()])
    out = rot.updated(rot.load(), now="2026-12-10T00:00:00")["terms"]
    assert out["lana/x|d"]["zero"] == 1 and out["lana/x|d"]["last"] == "2026-12-10T00:00:00"
    m = rot.metrics(out["lana/x|c"])
    assert m["searches"] == 1 and m["unique_results"] == 3 and m["selected"] == 1
    assert m["duplicate_rate"] == 0.25 and m["search_yield"] == 1.0
    assert out["lana/x|a"]["last"] == "2026-12-09T00:00:00"


def test_rotation_off_keeps_order(monkeypatch):
    monkeypatch.delenv("CARLECOOL_SEARCH_ROTATION", raising=False)
    assert rot.order("lana/x", ["b", "a"]) == ["b", "a"]


def test_merge_keeps_newest():
    m = rot.merge({"terms": {"k": {"last": "2026-12-10"}}}, {"terms": {"k": {"last": "2026-12-09"}, "j": {"last": "1"}}})
    assert m["terms"]["k"]["last"] == "2026-12-10" and "j" in m["terms"]


def test_45_terms_per_run():
    assert style.SEARCH_LANES == 45


def test_pick_prefers_yield_inside_the_oldest_window(tmp_path, monkeypatch):
    monkeypatch.setattr(rot, "PATH", tmp_path / "r.json")
    monkeypatch.setenv("CARLECOOL_SEARCH_ROTATION", "on")
    good = {"providers": {"coverr": {"searches": 1, "total_results": 5, "unique_results": 5, "selected": 3}}}
    bad = {"providers": {"coverr": {"searches": 1, "total_results": 5, "unique_results": 5, "selected": 0}}}
    rot.PATH.write_text(json.dumps({"terms": {"k|a": dict(bad, last="1"), "k|b": dict(good, last="1"),
                                              "k|c": dict(good, last="9")}}))
    assert rot.pick("k", ["a", "b", "c"], 1) == ["b"]


def test_sports_dimensions_and_rules():
    from carlecool import themes
    got = themes.words("lana", None, "sportsday", "r1", 45, True)
    assert len(got) == 45 and set(got) <= set(themes.BARE_SPORTS)
    assert sum(themes._shares(45).values()) == 45
    for bad in ("little league", "cheerleaders", "high school football", "swimming", "skiing", "film grain"):
        assert bad not in themes.BARE_SPORTS
    night = themes.words("night", None, "stadium", "r1", 45, True)
    assert not any("sunset" in w or "sunrise" in w for w in night)
    assert themes.sports_title_ok("Woman tying her shoelaces", "tying shoelaces")
    assert not themes.sports_title_ok("Woman on a street", "tying shoelaces")


def test_theme_profiles_and_provider_queries():
    from carlecool import themes
    from carlecool.video import provider_query
    night = themes.words("night", None, "stadium", "r2", 45, True)
    day = themes.words("lana", None, "sportsday", "r2", 45, True)
    assert not any(x in w for w in night for x in ("golden hour", "sunset", "sail", "country club"))
    assert not any("neon" in w for w in day)
    assert provider_query("boxing slow motion", "coverr") == "boxing"
    assert provider_query("vintage tennis", "pexels") == "vintage tennis"
    assert provider_query("boxing gym", "coverr") == "boxing gym"


def test_value_uses_library_quality_and_verdicts(monkeypatch):
    monkeypatch.setattr(rot, "_QUALITY", {"good": {"clips": 3, "quality": 0.8, "relevance": 0.35, "published": 2},
                                          "bad": {"clips": 3, "quality": 0.3, "relevance": 0.2, "published": -2}})
    assert rot._value({}, "good") > rot._value({}, "new") > rot._value({}, "bad")
