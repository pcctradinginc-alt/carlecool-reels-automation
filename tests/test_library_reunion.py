"""Owner, 10 Dec: the library build looks for reunion clips for hamptons in every run."""
from pathlib import Path

from carlecool import library_builder


def test_hamptons_is_a_reunion_target():
    targets = {(d, t) for d, t, _ in library_builder.reunion_targets()}
    assert ("lana", "california") in targets  # owner, 11 Dec: reunion is part of Summer Vibes
    assert not any(d == "lana_goodvibes" for d, _ in targets)  # variants share lana's shelf


def test_every_library_run_has_a_reunion_pass(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(library_builder, "_refetch", lambda: [])  # never download the live catalogue
    monkeypatch.setattr(library_builder, "_build", lambda **k: {"added": 0})
    monkeypatch.setattr(library_builder, "build_reunion", lambda **k: calls.append(k) or {"added": 0})
    monkeypatch.delenv("CARLECOOL_LIBRARY_TARGET", raising=False)
    report = library_builder.build(out_dir=tmp_path)
    assert calls and report["reunion"] == {"added": 0}


def test_reunion_pass_searches_reunion_words_first(monkeypatch, tmp_path):
    from carlecool import dvids, library, nara
    seen = {}
    monkeypatch.setattr(library, "load", lambda: {"clips": {}})
    monkeypatch.setattr(library, "save", lambda data: seen.setdefault("saved", True))
    monkeypatch.setattr(nara, "api_key", lambda: "k")
    monkeypatch.setattr(nara, "record", lambda *a, **k: None)

    def fake_nara(director, known, workdir, **k):
        seen["priority"] = list(k.get("priority") or ())
        return [], 2
    monkeypatch.setattr(nara, "fetch_nara", fake_nara)
    monkeypatch.setattr(dvids, "fetch_dvids", lambda *a, **k: seen.setdefault("dvids_family", k.get("allow_family")) and [])
    report = library_builder.build_reunion(out_dir=tmp_path)
    assert set(seen["priority"]) <= {"homecoming", "soldiers return home", "welcome home", "family reunion", "troops return"}
    assert seen["priority"] and seen["dvids_family"] is True
    assert report["nara_calls"] == 2 and "saved" not in seen  # nothing found → the catalogue is not rewritten
