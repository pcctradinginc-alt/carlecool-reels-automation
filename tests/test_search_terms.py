"""Owner's master search list (6 Dec): merged into the themes, rule-checked, mixed lanes."""
import json
from pathlib import Path

from carlecool import search_terms, stylegate, themes
from carlecool.video import Video

DOC = json.loads(Path("data/search-taxonomy.json").read_text(encoding="utf-8"))


def test_every_section_maps_to_an_existing_theme():
    for row in DOC["motifs"]:
        assert row["theme"] is None or row["theme"] in themes.THEMES[row["world"]], row["section"]
    for row in DOC["archive"]:
        assert all(t in themes.THEMES[row["world"]] for t in row["themes"]), row["section"]
    assert set(DOC["weights"]) == {"theme", "emotion", "archive", "broll", "experimental"}


def test_owner_rules_drop_forbidden_terms():
    for term, why in (("couple holding hands", "couple"), ("children running", "child"),
                      ("cigarette smoke", "smoking"), ("tuxedo", "women"), ("jfk sailing", "person"),
                      ("tokyo alley", "world"), ("ferrari testarossa", "ferrari"), ("vintage coca cola sign", "brand")):
        assert search_terms.rejected(term), term
    assert search_terms.rejected("navy homecoming", "warm") is None
    assert search_terms.rejected("navy homecoming", "club")
    assert search_terms.rejected("wooden sailboat") is None


def test_merged_theme_words_stay_searchable():
    for key in ("lana", "night"):
        for name, info in themes.THEMES[key].items():
            for w in info["words"]:
                assert len(w.split()) <= 2 and stylegate.blocked_words(Video("x", "coverr", title=w)) is None, (name, w)
            for p in info.get("phrases") or ():
                assert search_terms.rejected(p, name) is None, (name, p)
            for p in info.get("archive_words") or ():
                assert search_terms.rejected(p, name, archive=True) is None or p in _director_terms(key, name), (name, p)
    assert "mountain creek" in themes.THEMES["lana"]["yosemite"]["words"]
    assert "air cooled porsche" in themes.THEMES["night"]["drive"]["phrases"]
    assert "military homecoming" in themes.THEMES["lana"]["warm"]["archive_words"]


def _director_terms(key, name):
    d = json.loads(Path(f"directors/{key}.json").read_text(encoding="utf-8"))["themes"].get(name, {})
    return set(d.get("archive_words") or ()) | set(d.get("words") or ())


def test_lanes_follow_the_owner_weights():
    assert search_terms.lane_counts(7) == {"theme": 3, "emotion": 2, "broll": 1, "experimental": 1}
    assert search_terms.lane_counts(3)["theme"] >= 2
    w = themes.words("lana", None, "dynasty", "run-a", 7, theme_only=True)
    info = themes.THEMES["lana"]["dynasty"]
    assert len(w) == 7 and len(set(w)) == 7
    assert sum(x in info["words"] for x in w) >= 3
    emotion = search_terms.pool("emotion", "lana")
    assert sum(x in emotion for x in w) >= 1


def test_night_emotion_terms_carry_a_night_cue_and_mix_can_be_switched_off(monkeypatch):
    assert all(any(c in t for c in search_terms.NIGHT_WORDS) for t in search_terms.pool("emotion", "night"))
    monkeypatch.setenv("CARLECOOL_SEARCH_MIX", "off")
    w = themes.words("lana", "night", "drive", "run-b", 7, theme_only=True)
    assert all(x in themes.THEMES["night"]["drive"]["words"] for x in w)


def test_persons_only_in_archive_searches():
    """Owner, 6 Dec: persons unlocked for archive material, never for stock lanes."""
    assert DOC["persons"]["enabled"] is True and DOC["persons"]["scope"] == "archive"
    stock = [t for k in ("lana", "night") for i in themes.THEMES[k].values()
             for t in list(i["words"]) + list(i.get("phrases") or ())]
    assert not any("kennedy" in t or "grace kelly" in t for t in stock)
    dyn = themes.THEMES["lana"]["dynasty"]
    assert "jackie kennedy" in dyn["archive_words"] and "persons" in dyn["archive_allow"]
    assert "grace kelly" in themes.THEMES["lana"]["riviera"]["archive_words"]
    assert search_terms.rejected("jfk sailing", "dynasty", archive=True) is None
    for bad in ("kennedy motorcade", "kennedy inauguration", "kennedy playing with children"):
        assert search_terms.rejected(bad, "dynasty", archive=True), bad
    assert "military homecoming" not in dyn["archive_words"]


def test_cowgirls_are_in():
    road = themes.THEMES["lana"]["roadtrip"]
    assert {"cowgirl", "barrel racing", "cowboy hat"} <= set(road["words"])
    assert "cowgirl" in road["role_queries"]["woman"]


def test_nara_titles_with_persons_only_where_allowed():
    from carlecool.nara import _blocked_title
    assert not _blocked_title("Kennedy family sailing at Hyannis Port", ["persons"])
    assert _blocked_title("Kennedy family sailing at Hyannis Port", [])
    for bad in ("President Kennedy motorcade in Dallas", "Remarks of President Kennedy", "Kennedy funeral"):
        assert _blocked_title(bad, ["persons"]), bad


def test_persons_library_target(tmp_path, monkeypatch):
    from carlecool import library, library_builder, nara, shot_analysis, wikimedia, europeana
    from carlecool.video import Video
    monkeypatch.setenv("CARLECOOL_LIBRARY_TARGET", "persons")
    saved = {}
    monkeypatch.setattr(library, "load", lambda: {"clips": {}})
    monkeypatch.setattr(library, "save", lambda data: saved.update(data))
    monkeypatch.setattr(library, "add", lambda data, v, *a, **k: data["clips"].setdefault(v.id, {"theme": k["theme"]}) or True)
    monkeypatch.setattr("carlecool.semantic.semantic_enabled", lambda: False)
    f = tmp_path / "c.mp4"
    f.write_bytes(b"x")
    seen = []

    def wm(words, known, *a, **k):
        seen.extend(words)
        return [Video(f"wikimedia-{w}", "wikimedia", path=str(f), page_url="https://commons.wikimedia.org/x",
                      creator_name="Wikimedia Commons (public domain)", title=w) for w in words[:1]]
    monkeypatch.setattr(wikimedia, "fetch_theme", wm)
    monkeypatch.setattr(europeana, "fetch_europeana", lambda *a, **k: [])
    monkeypatch.setattr(nara, "api_key", lambda: "")
    monkeypatch.setattr(shot_analysis, "analyze", lambda *a, **k: {"quality": 0.9, "ref_score": 0.5})
    report = library_builder.build(out_dir=tmp_path / "out")
    assert report["target"] == "persons" and report["added"] >= 3
    assert any("kennedy" in w for w in seen) and any("grace kelly" in w or "princess grace" in w for w in seen)
    assert all(e["theme"] in library_builder.PERSON_THEMES for e in saved["clips"].values())
