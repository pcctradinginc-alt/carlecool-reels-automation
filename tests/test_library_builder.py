"""Owner goal 28 Nov: the footage library is filled off-peak, least-covered theme first."""
from datetime import datetime, timezone

from carlecool import library_builder, themes


def test_target_alternates_directors_and_picks_the_least_covered_theme(monkeypatch, tmp_path):
    monkeypatch.setenv("CARLECOOL_DIRECTORS", "lana,night")  # the V1 pair: alternation by day half
    from carlecool import library
    monkeypatch.setattr(library, "CACHE", tmp_path)
    for table in themes.THEMES.values():  # the fewest-usable rule alone (build_focus has its own test)
        for name, info in table.items():
            if info.get("build_focus"):
                monkeypatch.setitem(table, name, {k: v for k, v in info.items() if k != "build_focus"})
    day = datetime(2026, 11, 28, 1, tzinfo=timezone.utc)
    night = datetime(2026, 11, 28, 23, tzinfo=timezone.utc)
    d1, _ = library_builder.pick_target({"clips": {}}, day)
    d2, _ = library_builder.pick_target({"clips": {}}, night)
    assert {d1, d2} == {"lana", "night"}
    # 6 Dec: usable stock counts (file in the cache, licence known), not catalogue entries
    full = {f"c{i}": {"director": d1, "theme": t, "licence": "x", "title": "x", "source": "coverr"}
            for i, t in enumerate(list(themes.THEMES[d1])[:-1])}
    for cid in full:
        (tmp_path / f"{cid}.mp4").write_bytes(b"x")
    _, theme = library_builder.pick_target({"clips": full}, day)
    assert theme == list(themes.THEMES[d1])[-1]


def test_build_without_keys_changes_nothing(monkeypatch, tmp_path):
    monkeypatch.delenv("COVERR_API_KEY", raising=False)
    monkeypatch.delenv("NARA_API_KEY", raising=False)
    monkeypatch.setenv("CARLECOOL_SEMANTIC", "off")
    monkeypatch.setenv("CARLECOOL_WIKIMEDIA", "off")   # no network in tests
    monkeypatch.setenv("CARLECOOL_PEERTUBE", "off")
    monkeypatch.delenv("DVIDS_API_KEY", raising=False)
    monkeypatch.delenv("EUROPEANA_API_KEY", raising=False)
    from carlecool import library
    monkeypatch.setattr(library, "PATH", tmp_path / "lib.json")
    report = library_builder.build(out_dir=tmp_path / "out")
    assert report["added"] == 0 and report["coverr_requests"] == 0


def test_wikimedia_theme_search_only_free_licences(monkeypatch):
    from carlecool import wikimedia

    class R:
        status_code = 200

        def json(self):
            def page(t, lic):
                return {"title": f"File:{t}.webm", "imageinfo": [{
                    "url": "https://upload.wikimedia.org/x.webm", "mime": "video/webm", "height": 1080, "width": 1920,
                    "size": 1000, "descriptionurl": "https://commons.wikimedia.org/wiki/File:x",
                    "extmetadata": {"LicenseShortName": {"value": lic}}}]}
            return {"query": {"pages": {"1": page("Skateboarding at night", "CC BY 4.0"),
                                        "2": page("Skate park", "CC BY-SA 4.0"),
                                        "3": page("Downhill skate", "Public domain"),
                                        "4": page("Kids skateboarding", "CC0")}}}

    class S:
        headers: dict = {}

        def get(self, *a, **k):
            return R()
    monkeypatch.setattr(wikimedia.time, "sleep", lambda s: None)
    got = wikimedia.search_files("skateboarding", session=S())
    assert sorted(i["license"] for i in got) == ["CC BY 4.0", "Public domain"]  # no SA, no children


def test_builder_waits_for_coverr_instead_of_skipping():
    from carlecool.library_builder import MAX_WAIT_S, coverr_go
    slept = []
    plan = coverr_go({"action": "wait", "wait_s": 600, "budget": 30}, sleep=slept.append)
    assert plan["action"] == "go" and slept == [600]
    assert coverr_go({"action": "wait", "wait_s": MAX_WAIT_S + 60, "budget": 30}, sleep=slept.append)["action"] == "wait"
    assert coverr_go({"action": "skip", "budget": 0}, sleep=slept.append)["action"] == "skip" and slept == [600]


def test_library_gate_is_stricter_than_the_reel_gate():
    """30 Nov build: a coffee machine (ref 0.278) and off-motif clips entered the library."""
    import inspect
    from carlecool import curation, library_builder
    assert library_builder.MIN_REF >= 0.30
    assert "strict" in inspect.signature(curation.rank_candidates).parameters
    assert "strict=True" in inspect.getsource(library_builder._build)


def test_ranch_is_built_first_until_its_stock_is_ready(monkeypatch, tmp_path):
    """Owner, 11 Dec: "Bestand für Ranch ausbauen" — the ranch jumps the queue until ready."""
    monkeypatch.delenv("CARLECOOL_LIBRARY_TARGET", raising=False)
    monkeypatch.setenv("CARLECOOL_DIRECTORS", "lana")
    from carlecool import library
    monkeypatch.setattr(library, "CACHE", tmp_path)
    assert themes.THEMES["lana"]["ranch"].get("build_focus") is True
    assert library_builder.pick_target({"clips": {}}) == ("lana", "ranch")
    monkeypatch.setattr(library, "theme_stock", lambda data, d, t: {
        "usable": 30 if t == "ranch" else 0, "ready": t == "ranch"})
    assert library_builder.pick_target({"clips": {}})[1] != "ranch"


def test_the_library_fills_the_ranch_with_its_own_words_only():
    """One world per Reel: the ranch build must not search Yosemite fishing or desert words."""
    merged = themes.get("lana", None, "ranch")["words"]
    assert "fly fishing" in merged
    themes.use_world("lana", None, "ranch", "ranch")
    try:
        own = themes.get("lana", None, "ranch")["words"]
    finally:
        themes.use_world(None, None, None, None)
    assert "fly fishing" not in own and "desert highway" not in own
    assert "cattle drive across wide valley below mountains" in own


def test_yellowstone_look_words_pass_the_gates_and_never_name_the_series():
    from types import SimpleNamespace
    from carlecool import stylegate
    info = themes.THEMES["lana"]["ranch"]
    own = themes.OWN["lana"]["ranch"]["words"]
    assert "Yellowstone" in info["reference"]
    for w in own + themes.THEMES["lana"]["cowgirl"]["words"]:  # 11 Dec: "water tank" hit "tank"
        assert "yellowstone" not in w.lower()
        assert not stylegate.blocked_words(SimpleNamespace(id="t", title=w, tags=[])), w
    for w in ("big sky over open montana rangeland", "mist drifting through evergreen forest above ranch",
              "log ranch lodge with stone chimney"):
        assert w in own
