from types import SimpleNamespace

from carlecool import quarantine


def clip(source="coverr", page="https://coverr.co/videos/x-1", licence=None, licence_url=None):
    return SimpleNamespace(id="x-1", source=source, title="a woman on a pier", page_url=page,
                           creator_url="", creator_name="", licence=licence, licence_url=licence_url)


def test_complete_licence_record_passes():
    assert quarantine.rights_issue(clip()) is None


def test_missing_source_page_is_quarantined():
    assert quarantine.rights_issue(clip(page="")) == "no source page"


def test_unknown_licence_is_quarantined():
    assert quarantine.rights_issue(clip(licence="unknown")) == "licence unknown"


def test_unknown_provider_is_quarantined():
    assert quarantine.rights_issue(clip(source="somewhere")) == "unknown footage source 'somewhere'"


def test_owned_and_ai_keep_their_own_rules():
    assert quarantine.rights_issue(clip(source="owned", page="")) is None
    assert quarantine.rights_issue(clip(source="ai", page="")) is None


def test_broken_files_are_quarantined(tmp_path):
    assert quarantine.file_issue(tmp_path / "missing.mp4") == "file missing"
    small = tmp_path / "small.mp4"
    small.write_bytes(b"\x00\x00\x00\x18ftypisom" + b"\x00" * 100)
    assert quarantine.file_issue(small).startswith("file too small")
    html = tmp_path / "error.mp4"
    html.write_bytes(b"<!DOCTYPE html><html>Access denied</html>" + b" " * 30_000)
    assert quarantine.file_issue(html) == "error page instead of a video"
    junk = tmp_path / "junk.mp4"
    junk.write_bytes(b"\x01\x02\x03\x04ABCD" + b"\x00" * 30_000)
    assert quarantine.file_issue(junk) == "not a video container"


def test_real_containers_pass(tmp_path):
    mp4 = tmp_path / "ok.mp4"
    mp4.write_bytes(b"\x00\x00\x00\x18ftypisom" + b"\x00" * 30_000)
    webm = tmp_path / "ok.webm"
    webm.write_bytes(b"\x1a\x45\xdf\xa3" + b"\x00" * 30_000)
    assert quarantine.file_issue(mp4) is None
    assert quarantine.file_issue(webm) is None


def test_report_lists_this_runs_blocks(monkeypatch):
    quarantine.reset()
    quarantine.note("x-1", "no source page", "coverr")
    assert quarantine.report() == {"x-1": {"reason": "no source page", "source": "coverr"}}
    quarantine.reset()
    assert quarantine.report() == {}


def test_library_never_offers_clips_with_unclear_rights_or_broken_files(tmp_path, monkeypatch):
    from carlecool import decisions, library
    monkeypatch.setattr(library, "CACHE", tmp_path)
    monkeypatch.setattr(decisions, "scores", lambda: ({}, {}))
    monkeypatch.delenv("CARLECOOL_QUARANTINE", raising=False)
    quarantine.reset()
    video = b"\x00\x00\x00\x18ftypisom" + b"\x00" * 30_000
    (tmp_path / "empty.mp4").touch()
    (tmp_path / "ok.mp4").write_bytes(video)
    (tmp_path / "nopage.mp4").write_bytes(video)
    entry = {"source": "coverr", "director": "lana", "dna": {"quality": 0.8}}
    data = {"clips": {
        "empty": dict(entry, id="empty", title="pier", query="pier", page_url="https://coverr.co/videos/pier-1"),
        "ok": dict(entry, id="ok", title="dunes", query="dunes", page_url="https://coverr.co/videos/dunes-2"),
        "nopage": dict(entry, id="nopage", title="harbor", query="harbor"),
    }}
    diag = {}
    got = library.candidates(data, director="lana", theme=None, exclude=set(), limit=3, diagnostics=diag)
    assert [v.id for v in got] == ["ok"]
    assert diag["quarantined"] == 2
    assert quarantine.report()["empty"]["reason"] == "file too small (0 bytes)"
    assert quarantine.report()["nopage"]["reason"] == "no source page"
    quarantine.reset()


def test_switch(monkeypatch):
    monkeypatch.delenv("CARLECOOL_QUARANTINE", raising=False)
    assert quarantine.enabled() is True
    monkeypatch.setenv("CARLECOOL_QUARANTINE", "off")
    assert quarantine.enabled() is False
