"""JFK Library by legal routes (owner, 6 Dec): owner imports, Universal Newsreels, no off-style fallbacks."""
from carlecool import archives, imports
from carlecool.video import query_ladder


GOOD = {"file": "JFKWHF-1-sailing.mp4", "title": "President and Mrs. Kennedy sailing off Hyannis Port",
        "page": "https://www.jfklibrary.org/asset-viewer/archives/jfkwhf-1", "rights": "us-government-work",
        "theme": "dynasty"}


def test_import_entry_accepted():
    assert imports.problems(GOOD) == []


def test_import_entry_refused_for_rights_host_and_politics():
    assert imports.problems(dict(GOOD, rights="kennedy-family-home-movie"))
    assert imports.problems(dict(GOOD, page="https://example.com/film"))
    assert imports.problems(dict(GOOD, file="../secret.mp4"))
    assert imports.problems(dict(GOOD, title="Motorcade in Dallas"))
    assert imports.problems(dict(GOOD, title="Inauguration of President Kennedy"))
    assert imports.problems(dict(GOOD, title="President Kennedy press conference"))


def test_import_segments_skip_titles_and_end():
    s = imports.starts(300.0, 4)
    assert len(s) == 4 and s[0] >= 24 and s[-1] + imports.SEGMENT <= 300 * 0.92 + 0.01
    assert imports.starts(5.0, 4) == []


def test_jfklibrary_is_a_registered_source():
    from carlecool.approve import REQUIRED_CREDITS
    from carlecool.licences import DEFAULTS
    from carlecool.main import footage_credits
    from carlecool.video import Video
    assert "jfklibrary" in REQUIRED_CREDITS and "jfklibrary" in DEFAULTS
    credits = footage_credits([Video("jfk-a-0", "jfklibrary", title="x")])
    assert all(c in credits for c in REQUIRED_CREDITS["jfklibrary"])


class _Resp:
    def __init__(self, docs):
        self._docs = docs

    def raise_for_status(self):
        pass

    def json(self):
        return {"response": {"docs": self._docs}}


class _Session:
    def __init__(self, docs):
        self.docs, self.params = docs, None

    def get(self, url, timeout=None, params=None):
        self.params = params
        return _Resp(self.docs)


def test_newsreels_keep_only_leisure_first_stories():
    pd = "http://creativecommons.org/licenses/publicdomain/"
    docs = [
        {"identifier": "1962-07-23_First_Lady_At_Play", "title": "First Lady At Play. She Joins Glenn At Water Skiing",
         "description": "(1) Hyannisport boat outing (2) Missile test", "licenseurl": pd},
        {"identifier": "1961-01-23_Inauguration", "title": "Inauguration. Kennedy Sworn In", "licenseurl": pd},
        {"identifier": "1962-12-10_President_Tours", "title": "President Tours. Kennedy Inspects Nuclear Bases",
         "licenseurl": pd},
        {"identifier": "x_play", "title": "Kennedy at play", "licenseurl": None},
    ]
    s = _Session(docs)
    items = archives.search_newsreels(["Kennedy"], set(), session=s)
    assert [i["identifier"] for i in items] == ["1962-07-23_First_Lady_At_Play"]
    assert items[0]["window"] == archives.NEWSREEL_WINDOW and items[0]["gate"] == "newsreel"
    assert "universal_newsreels" in s.params["q"]


def test_big_catalogues_get_no_broad_category_fallback():
    assert query_ladder("riva") == ["riva"]  # 6 Dec: was ["riva", "nature"]
    assert query_ladder("riva", broad=False) == ["riva"]
    assert query_ladder("faded Super 8 summer film")[-1] == "sunset"  # named category still used for Coverr
    assert "sunset" not in query_ladder("faded Super 8 summer film", broad=False)


def test_archive_queries_skip_style_block_words():
    from carlecool import search_terms as st
    q = st.source_queries({}, "nara", "", ["yacht", "sailing"])
    assert q == ["sailing"]


def test_run_207_off_brief_titles_are_blocked():
    from carlecool import stylegate, wikimedia
    from carlecool.video import Video
    assert archives._blocked("h.b. oil spill beach clean up, birds etc.", archives.PRELINGER_EXCLUDE)
    assert archives._blocked("how sony's betamax lost to jvc's vhs cassette recorder.webm",
                              archives.PRELINGER_EXCLUDE + wikimedia.SENSITIVE)
    assert not archives._blocked("a show at the beach", wikimedia.SENSITIVE)
    assert stylegate.blocked_words(Video("x", "pixabay", title="ship, sailing ship, nippon maru"))


def test_registered_archive_downloads_match_valid_imports(tmp_path, monkeypatch):
    items = imports.load()["items"]
    assert items
    for item in items:
        assert imports.problems(item) == []
        assert (item["file"], item["page"]) in imports.ARCHIVE_DOWNLOADS

    def fake_download(args, **kwargs):
        from pathlib import Path
        Path(args[args.index("--output") + 1]).write_bytes(b"\0\0\0\x18ftypisom")

    monkeypatch.setattr(imports.subprocess, "run", fake_download)
    item = items[0]
    target = tmp_path / item["file"]
    assert not imports.fetch_archive_download(target, dict(item, page=GOOD["page"]))
    assert imports.fetch_archive_download(target, item)
    assert target.read_bytes()[4:8] == b"ftyp"
    assert not target.with_suffix(".mp4.part").exists()
