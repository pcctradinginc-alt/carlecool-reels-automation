"""Owner, 6 Dec: East Coast terms for dynasty, period filter, modern Hamptons / ranch pools."""
from carlecool import archives, search_terms as st, themes
from carlecool.stylegate import blocked_words
from carlecool.video import Video, core_query, query_ladder


def test_period_filter_keeps_undated_films():
    assert archives.in_years("1962", (1958, 1975))
    assert archives.in_years(None, (1958, 1975))
    assert archives.in_years(["c. 1970-01-01"], (1958, 1975))
    assert not archives.in_years("1941", (1958, 1975))
    assert archives.in_years("1941", ())


def test_dynasty_terms_reach_every_archive_source_without_yacht():
    info = themes.get("lana", None, "dynasty")
    assert info["years"] == [1958, 1975]
    for source in ("nara", "europeana", "newsreels", "prelinger_titles", "wikimedia", "peertube"):
        queries = st.source_queries(info, source, "run", info.get("archive_words"))
        assert queries, source
        assert not any("yacht" in q.lower() for q in queries), source
    assert "Nantucket" in info["source_queries"]["nara"]
    assert "Caroline Kennedy" not in info["source_queries"]["newsreels"]  # no minors


def test_dynasty_stock_phrases_are_theme_words_and_women_only():
    words = themes.get("lana", None, "dynasty")["words"]
    assert "woman waxing surfboard on car roof" in words
    assert not any(w.startswith(("surfer ", "two surfers")) for w in words)
    assert not any("speedboat" in w for w in words)


def test_water_skiing_is_summer_not_snow():
    assert blocked_words(Video("a", "coverr", title="First Lady At Play She Joins Glenn At Water Skiing")) is None
    assert blocked_words(Video("b", "coverr", title="Waterskiing on the lake")) is None
    assert blocked_words(Video("c", "coverr", title="Skiing in the Alps")) == "skiing"


def test_core_query_keeps_the_motif():
    assert core_query("woman waxing surfboard on car roof") == "woman waxing surfboard"
    assert core_query("faded Super 8 summer film") is None
    assert query_ladder("woman saddling horse before sunrise", broad=False)[:2] == [
        "woman saddling horse before sunrise", "woman saddling horse"]


def test_modern_pools_are_strict_women_only_and_without_archive():
    for name in ("hamptons_modern",):  # owner, 11 Dec: Hamptons MODERN merges New England (archive 1)
        info = themes.get("lana", None, name)
        assert info["prelinger"] is False and info["look"]["home_movie_flicker"] is False
        assert themes.words("lana", None, name, "r", 7, theme_only=True)[0] in info["words"]
        for w in info["words"]:
            assert st.rejected(w, name) is None, w
            assert not w.startswith(("rancher", "ranch hands", "surfer ")), w
        assert "yellowstone" not in " ".join(info["words"]).lower()


def test_retro_cowgirl_theme():
    info = themes.get("lana", None, "cowgirl")
    assert info["years"] == [1960, 1983] and info["archive"] > 0
    for w in info["words"]:
        assert st.rejected(w, "cowgirl") is None, w
        assert not any(x in w for x in ("two step", "rancher", "ranch hands", " band ")), w
    for source in ("nara", "prelinger_titles", "wikimedia", "europeana"):
        queries = st.source_queries(info, source, "r", info.get("archive_words"))
        assert queries and not any(q.lower().strip() == "yellowstone" for q in queries), source


def test_commons_refuses_political_person_footage():
    from carlecool.archives import _blocked
    from carlecool.wikimedia import SENSITIVE
    for title in ("President Biden delivers a eulogy for Ethel Kennedy.webm", "Fifth Session Opening Ceremony- The Queen's speech",
                  "Prime Minister Trudeau pays tribute to Her Majesty Queen Elizabeth"):
        assert _blocked(title.lower(), SENSITIVE), title
    assert blocked_words(Video("wm-d3f8e7656e82", "wikimedia", title="x")) == "rejected by the owner"


def test_new_themes_wait_for_stock(monkeypatch, tmp_path):
    from carlecool import library
    monkeypatch.setattr(library, "CACHE", tmp_path)
    monkeypatch.delenv("CARLECOOL_THEME", raising=False)
    clips = {}
    for i in range(12):
        cid = f"c{i}"
        (tmp_path / f"{cid}.mp4").write_bytes(b"x")
        clips[cid] = {"director": "lana", "theme": "ranch", "source": "coverr", "title": "horse",
                      "licence": "Coverr licence", "page_url": f"https://example.org/v{i % 6}", "query": f"m{i % 4}"}
    stock = library.theme_stock({"clips": clips}, "lana", "ranch")
    assert stock["ready"] and stock["origins"] == 6 and stock["motifs"] == 4
    monkeypatch.setattr(library, "load", lambda path=None: {"clips": {}})
    for run in ("a", "b", "c", "d"):
        # 8 Dec: ranch merged cowgirl + roadtrip and joined the rotation; 10 Dec: cabin is out
        assert themes.choose("lana", None, [], run) not in ("cowgirl", "hamptons_modern", "cabin")
    monkeypatch.setenv("CARLECOOL_THEME", "ranch")
    assert themes.choose("lana", None, [], "a") == "ranch"  # manual test run


def test_builder_targets_missing_motifs_and_usable_stock(monkeypatch, tmp_path):
    from carlecool import library, library_builder
    monkeypatch.setattr(library, "CACHE", tmp_path)
    clips = {}
    for i in range(5):
        (tmp_path / f"d{i}.mp4").write_bytes(b"x")
        clips[f"d{i}"] = {"director": "lana", "theme": "hamptons", "query": "sand dunes", "licence": "x",
                          "page_url": f"https://e.org/{i}", "source": "coverr", "title": "dunes"}
    data = {"clips": clips}
    words = library_builder.gap_words(data, "lana", "hamptons", ["sand dunes", "tennis", "ferry"], "r1", n=3)
    assert words[-1] == "sand dunes" and set(words[:2]) == {"tennis", "ferry"}
    monkeypatch.delenv("CARLECOOL_LIBRARY_TARGET", raising=False)
    from datetime import datetime, timezone
    director, theme = library_builder.pick_target(data, datetime(2026, 12, 6, 1, tzinfo=timezone.utc))
    assert theme != "hamptons" or director != "lana"
