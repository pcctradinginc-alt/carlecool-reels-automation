"""Owner's master search list (6 Dec): merged into the themes, rule-checked, mixed lanes."""
import json
from pathlib import Path

from carlecool import search_terms, stylegate, themes
from carlecool import search_terms as st
from carlecool.video import Video

DOC = json.loads(Path("data/search-taxonomy.json").read_text(encoding="utf-8"))


def test_every_section_maps_to_an_existing_theme():
    for row in DOC["motifs"]:
        names = [row["theme"]] if row.get("theme") else row.get("themes") or []
        assert all(t in themes.THEMES[row["world"]] for t in names), row["section"]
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
                from carlecool.video import query_ladder  # 6 Dec: long visual phrases shorten to their motif
                assert (len(w.split()) <= 2 or len(query_ladder(w, broad=False)[1].split()) <= 4) and \
                    stylegate.blocked_words(Video("x", "coverr", title=w)) is None, (name, w)
            for p in info.get("phrases") or ():
                assert search_terms.rejected(p, name) is None, (name, p)
            for p in info.get("archive_words") or ():
                assert search_terms.rejected(p, name, archive=True) is None or p in _director_terms(key, name) \
                    or any(p in _director_terms(key, k) or search_terms.rejected(p, k, archive=True) is None
                           for k, parent in themes.ALIASES.get(key, {}).items() if parent == name), (name, p)
    assert "mountain creek" in themes.THEMES["lana"]["yosemite"]["words"]
    assert "air cooled porsche" in themes.THEMES["night"]["drive"]["phrases"]
    assert "military homecoming" in themes.THEMES["lana"]["warm"]["archive_words"]


def _director_terms(key, name):
    d = json.loads(Path(f"directors/{key}.json").read_text(encoding="utf-8"))["themes"].get(name, {})
    return set(d.get("archive_words") or ()) | set(d.get("words") or ())


def test_lanes_follow_the_owner_weights():
    assert search_terms.lane_counts(7) == {"theme": 3, "emotion": 2, "broll": 1, "experimental": 1}
    assert search_terms.lane_counts(3)["theme"] >= 2
    w = themes.words("lana", None, "summer", "run-a", 7, theme_only=True)
    info = themes.THEMES["lana"]["summer"]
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
    assert any("kennedy" in w for w in seen) and any("grace kelly" in w.lower() or "princess grace" in w.lower() for w in seen)
    assert all(e["theme"] in library_builder.PERSON_THEMES for e in saved["clips"].values())


def test_archive_source_queries_are_short_and_rotate():
    from carlecool import themes
    from carlecool import search_terms as st
    info = themes.THEMES["lana"]["riviera"]
    a = st.source_queries(info, "europeana", "run-1", info.get("archive_words"))
    b = st.source_queries(info, "europeana", "run-2", info.get("archive_words"))
    curated = info["source_queries"]["europeana"]
    assert set(a[:len(curated)]) == set(curated) and a != b  # owner's list first, rotated per run
    assert st.shaped("archival traffic footage", "nara") == "traffic"
    assert st.shaped("vintage new york traffic at night", "peertube") is None
    pt = st.source_queries(themes.THEMES["night"]["studio"], "peertube", "r", ["vintage analog synthesizer close up"])
    assert all(len(q.split()) <= 2 for q in pt)
    assert "synthesizer" in pt


def test_peertube_queries_never_name_real_persons():
    from carlecool import themes
    for world in themes.THEMES.values():
        for info in world.values():
            for q in (info.get("source_queries") or {}).get("peertube") or ():
                assert st.rejected(q, None, archive=False) is None


def test_studio_terms_and_device_models():
    from carlecool import themes
    lana, night = themes.THEMES["lana"]["studio"], themes.THEMES["night"]["studio"]
    assert {"mixing console", "reel to reel"} <= set(lana["words"]) | set(lana.get("phrases") or [])
    assert "tape machine" in night["words"]
    assert "roland tr-808" in lana["archive_words"] and "akai mpc" in lana["archive_words"]
    assert "roland tr-808" not in lana["words"]  # model names: archive sources only
    assert "spinning tape reels" in st.pool("broll", "lana", "studio")
    assert "spinning tape reels" not in st.pool("broll", "lana", "summer")
    assert "sound engineer hands" not in st.pool("broll", "night", "studio")  # women only


def test_person_words_prefer_short_catalogue_terms():
    from carlecool import library_builder as lb, themes
    words = lb.person_words(themes.get("lana", None, "dynasty") or {}, "x")
    short = [w for w in words if len(w.split()) <= 2]
    assert words[:len(short)] == short and "Kennedy" in words


def test_strict_scene_themes_search_only_their_own_words():
    for theme in ("dynasty", "yosemite"):
        info = themes.THEMES["lana"][theme]
        w = themes.words("lana", None, theme, "r", 7, theme_only=True)
        assert w and all(x in info["words"] for x in w), theme


def test_shared_aesthetic_block_reaches_every_listed_theme():
    """Owner, 7 Dec: one Americana-preppy block (Ralph Lauren look, no brand) for several themes."""
    row = next(r for r in DOC["motifs"] if r["section"].startswith("Americana"))
    for name in row["themes"]:
        info = themes.THEMES["lana"][name]
        assert "stone stable" in info["words"], name
        assert "woman riding boots stable" in (info.get("phrases") or []), name
    assert not any("ralph" in t.lower() or "lauren" in t.lower() for t in row["terms"])
