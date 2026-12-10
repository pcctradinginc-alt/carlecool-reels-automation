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
    monkeypatch.setattr(rot, "_SEARCHED", {}); monkeypatch.setattr(rot, "_HITS", {})
    monkeypatch.setattr(rot, "THEME_KEY", "lana/x")
    rot.note_hits("d", 0); rot.note_hits("c", 4)
    out = rot.updated(rot.load(), now="2026-12-10T00:00:00")["terms"]
    assert out["lana/x|d"] == {"last": "2026-12-10T00:00:00", "zero": 1}
    assert out["lana/x|c"]["zero"] == 0 and out["lana/x|a"]["last"] == "2026-12-09T00:00:00"


def test_rotation_off_keeps_order(monkeypatch):
    monkeypatch.delenv("CARLECOOL_SEARCH_ROTATION", raising=False)
    assert rot.order("lana/x", ["b", "a"]) == ["b", "a"]


def test_merge_keeps_newest():
    m = rot.merge({"terms": {"k": {"last": "2026-12-10"}}}, {"terms": {"k": {"last": "2026-12-09"}, "j": {"last": "1"}}})
    assert m["terms"]["k"]["last"] == "2026-12-10" and "j" in m["terms"]


def test_45_terms_per_run():
    assert style.SEARCH_LANES == 45
