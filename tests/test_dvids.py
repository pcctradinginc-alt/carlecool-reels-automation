"""DVIDS source (owner, 30 Nov): homecoming footage, public domain, strict rules."""
from pathlib import Path

from carlecool import dvids


def test_titles_need_homecoming_and_never_children_or_combat():
    allow = ("army", "navy", "soldier", "military", "air force", "marine", "veteran", "war")
    assert dvids.title_ok("Navy sailors return home to Norfolk", allow=allow)
    assert not dvids.title_ok("Navy sailors at sea", allow=allow)                        # no homecoming
    assert not dvids.title_ok("Soldier surprises daughter at school homecoming", allow=allow)  # child
    assert not dvids.title_ok("Combat training range", allow=allow)
    assert not dvids.title_ok("Homecoming ceremony", allow=allow)                          # ceremony


def test_marked_usage_rights_and_courtesy_are_rejected():
    ok = {"description": "Families welcome the unit home.", "credit": [{"name": "Sgt. A"}]}
    assert dvids.asset_ok(ok)
    assert not dvids.asset_ok({"description": "Usage rights: free for editorial use, restricted otherwise"})
    assert not dvids.asset_ok({"description": "Contains Thomson Reuters library material"})
    assert not dvids.asset_ok({"description": "ok", "credit": "Courtesy"})
    assert dvids.credit_of({"credit": [{"name": "Sgt. A"}], "unit_name": "1st Unit"}) == "Sgt. A, 1st Unit"


def test_best_file_prefers_hd_within_size():
    files = [{"type": "video/mp4", "src": "https://cdn.dvidshub.net/a.mp4", "height": 1080, "bitrate": 9000, "size": 10},
             {"type": "video/mp4", "src": "https://cdn.dvidshub.net/b.mp4", "height": 720, "bitrate": 3000, "size": 5},
             {"type": "video/mp4", "src": "https://cdn.dvidshub.net/c.mp4", "height": 2160, "bitrate": 30000, "size": 9},
             {"type": "video/mp4", "src": "http://insecure/d.mp4", "height": 1080, "bitrate": 9999, "size": 5}]
    assert dvids.best_file({"files": files})["src"].endswith("a.mp4")


def test_without_key_nothing_happens(monkeypatch, tmp_path):
    monkeypatch.delenv("DVIDS_API_KEY", raising=False)
    assert dvids.fetch_dvids(["homecoming"], set(), tmp_path) == []


def test_media_host_is_restricted(tmp_path):
    import pytest
    with pytest.raises(ValueError):
        dvids._download("https://evil.example.com/x.mp4", tmp_path / "x.mp4", session=None)


def test_refusal_stops_the_source(monkeypatch, tmp_path):
    class R:
        status_code = 403
    class S:
        calls = 0
        def get(self, *a, **k):
            S.calls += 1
            return R()
    monkeypatch.setenv("DVIDS_API_KEY", "k")
    monkeypatch.setattr(dvids, "CALLS", 0)
    assert dvids.fetch_dvids(["homecoming", "reunion"], set(), tmp_path, session=S()) == []
    assert S.calls == 1


def test_key_shape_never_shows_the_key():
    shape = dvids.key_shape("key-abc123XYZ")
    assert "abc" not in shape and "XYZ" not in shape and "length 13" in shape
    assert "starts with 'key-': True" in shape and "uppercase" in shape and "digits" in shape
    assert "spaces" in dvids.key_shape("key-ab cd") and "quotes" in dvids.key_shape('"key-ab"')


def test_warm_theme_searches_emotional_homecomings_first():
    from carlecool import themes
    q = themes.THEMES["lana"]["warm"]["dvids_queries"]
    assert q[0] == "soldier deployment homecoming embrace"
    assert dvids.title_ok("Emotional homecoming at Fort Hood",
                          allow=themes.THEMES["lana"]["warm"]["archive_allow"])


def test_budget_end_is_not_reported_as_usage_rights(monkeypatch, tmp_path, capsys):
    """1 Dec: when the 10 calls ran out, good clips were logged as 'usage rights'."""
    monkeypatch.setenv("DVIDS_API_KEY", "key-x")
    monkeypatch.setattr(dvids, "CALLS", dvids.MAX_CALLS)
    assert dvids.fetch_dvids(["homecoming"], set(), tmp_path, session=object()) == []
    out = capsys.readouterr().out
    assert "budget" in out and "usage rights" not in out
    assert dvids.MAX_CALLS >= 30


def test_searches_share_asset_budget(monkeypatch, tmp_path):
    monkeypatch.setenv("DVIDS_API_KEY", "key-test")
    monkeypatch.setattr(dvids, "CALLS", 0)
    monkeypatch.setattr(dvids, "MAX_CALLS", 4)
    calls = []

    def get(path, params, session):
        dvids.CALLS += 1
        calls.append((path, params.get("q") or params["id"]))
        if path == "search":
            ids = (1, 2, 3) if params["q"] == "broad" else (4,)
            return {"results": [
                {"id": f"video:{asset_id}", "title": "Emotional homecoming"}
                for asset_id in ids
            ]}
        return None

    monkeypatch.setattr(dvids, "_get", get)
    assert dvids.fetch_dvids(["broad", "specific"], set(), tmp_path) == []
    assert calls == [
        ("search", "broad"), ("search", "specific"),
        ("asset", "video:1"), ("asset", "video:4"),
    ]


def test_family_segment_selected_without_master_store(monkeypatch, tmp_path):
    from carlecool import archives

    monkeypatch.setenv("DVIDS_API_KEY", "key-test")
    monkeypatch.delenv("MASTER_S3_BUCKET", raising=False)
    monkeypatch.delenv("CARLECOOL_MASTER_STORE", raising=False)
    monkeypatch.setattr(dvids, "CALLS", 0)
    title = "Soldier welcomes daughter at homecoming"
    hit = {"id": "video:42", "title": title}
    asset = {"title": title, "files": [
        {"type": "video/mp4", "src": "https://cdn.dvidshub.net/42.mp4", "height": 720, "size": 1000},
    ]}
    monkeypatch.setattr(dvids, "_get", lambda path, params, session: {
        "results": [hit] if path == "search" else asset,
    })
    monkeypatch.setattr(dvids, "_download", lambda url, path, session: path)
    monkeypatch.setattr(archives, "remote_info", lambda path: (20, 1280, 720))
    monkeypatch.setattr(archives, "_remote_frame", lambda path, at: None)
    monkeypatch.setattr(archives, "frame_margin", lambda frame, gate: 0.3)
    monkeypatch.setattr(dvids.subprocess, "run", lambda *args, **kwargs: None)
    monkeypatch.setattr(archives, "segment_ok", lambda path, gate: gate == "dvids_family")
    kwargs = {"allow_family": True, "allow": ("soldier",), "session": object()}
    assert [clip.id for clip in dvids.fetch_dvids(["homecoming"], set(), tmp_path, **kwargs)] == [
        "dvids-family-42",
    ]

    monkeypatch.setenv("CARLECOOL_MASTER_STORE", "actions-cache")
    assert [clip.id for clip in dvids.fetch_dvids(["homecoming"], set(), tmp_path, **kwargs)] == [
        "dvids-family-42",
    ]
    assert dvids.fetch_dvids(["homecoming"], set(), tmp_path, **dict(kwargs, allow_family=False)) == []


def test_flyover_requires_visible_family_context_in_full_metadata():
    allow = ("air force",)
    title = "Air Force flyover above a neighborhood"
    assert dvids.flyover_ok(title, allow=allow, require_reaction=False)
    assert not dvids.flyover_ok(title, allow=allow)
    assert dvids.flyover_ok(title, "His children watch and wave from the front yard", allow)
    assert not dvids.flyover_ok(title, "His children watch an air show", allow)
    assert not dvids.flyover_ok(title, "His family waves during a live fire exercise", allow)
    assert not dvids.flyover_ok("Memorial flyover", "Family waves", allow)


def test_flyover_uses_family_reaction_gate(monkeypatch, tmp_path):
    from carlecool import archives

    monkeypatch.setenv("DVIDS_API_KEY", "key-test")
    monkeypatch.setattr(dvids, "CALLS", 0)
    title = "Air Force flyover"
    hit = {"id": "video:43", "title": title}
    asset = {"title": title, "description": "Family members wave as their father flies over",
             "files": [{"type": "video/mp4", "src": "https://cdn.dvidshub.net/43.mp4", "size": 1000}]}
    searches = []

    def get(path, params, session):
        if path == "asset":
            return {"results": asset}
        searches.append(params["q"])
        return {"results": [hit] if params["q"] in dvids.FLYOVER_QUERIES else []}

    monkeypatch.setattr(dvids, "_get", get)
    monkeypatch.setattr(dvids, "_download", lambda url, path, session: path)
    monkeypatch.setattr(archives, "remote_info", lambda path: (20, 1280, 720))
    monkeypatch.setattr(archives, "_remote_frame", lambda path, at: None)
    monkeypatch.setattr(archives, "frame_margin", lambda frame, gate: 0.3)
    monkeypatch.setattr(dvids.subprocess, "run", lambda *args, **kwargs: None)
    monkeypatch.setattr(archives, "segment_ok", lambda path, gate: gate == "dvids_family_flyover")
    queries = ["reunion"] * 6
    kwargs = {"allow_family": True, "allow": ("air force",), "session": object()}
    clips = dvids.fetch_dvids(queries, set(), tmp_path, **kwargs)
    assert searches[1:] == list(dvids.FLYOVER_QUERIES)
    assert [(clip.id, clip.title) for clip in clips] == [("dvids-family-43", "Family waves at a flyover")]
    assert not dvids.fetch_dvids(queries, set(), tmp_path, **dict(kwargs, allow_family=False))
