"""Owner analysis, 13 Dec: search bookkeeping reached main never (422), the rotation credited
the preselection, Coverr wasted requests on long phrases, archives searched shot descriptions."""
from pathlib import Path

from carlecool import performance, search_terms, themes, video


def test_commit_json_sends_the_repository_path_not_the_runner_path(tmp_path):
    root = Path(performance.__file__).resolve().parent.parent
    f = root / "data" / "_commit_probe.json"
    f.write_text("{}\n")
    seen = []

    def request(method, url, json_body=None):
        seen.append(url)
        if method == "GET":
            import requests
            err = requests.HTTPError("404")
            err.response = type("R", (), {"status_code": 404})()
            raise err
        return {}
    try:
        performance.commit_json(f, "probe", request=request, replace=True)
    finally:
        f.unlink()
    assert seen == ["contents/data/_commit_probe.json?ref=main", "contents/data/_commit_probe.json"]


def test_rotation_credits_only_clips_in_the_final_edit():
    src = (Path(performance.__file__).resolve().parent / "main.py").read_text()
    assert "search_rotation.note_selected(selected)" not in src
    assert "search_rotation.note_selected(used_clips)" in src


def test_coverr_skips_long_phrases():
    assert video.COVERR_MAX_WORDS == 3
    src = Path(video.__file__).read_text()
    assert "len(q.split()) <= COVERR_MAX_WORDS" in src


def test_focus_reels_search_archives_in_their_catalogue_wording(monkeypatch):
    info = themes.get("lana", None, "sportsday")
    monkeypatch.setenv("CARLECOOL_FOCUS", "Formula 1")
    nara = search_terms.source_queries(info, "nara", "", info.get("archive_words"))
    assert set(nara) == {"auto racing", "race cars", "speedway", "automobile race"}
    assert "Grand Prix Zandvoort" in search_terms.source_queries(info, "europeana", "", [])
    monkeypatch.setenv("CARLECOOL_FOCUS", "")
    plain = search_terms.source_queries(info, "nara", "", info.get("archive_words"))
    assert "track and field" in plain and "auto racing" not in plain
