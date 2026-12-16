from types import SimpleNamespace
from carlecool import programme


def _t(i):
    return SimpleNamespace(id=i, title=i)


def test_manual_runs_rotate_past_earlier_test_runs(monkeypatch):
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    monkeypatch.delenv("CARLECOOL_REGULAR", raising=False)
    tracks = [_t("a"), _t("b"), _t("c")]
    hist = [{"at": "2026-12-10T08:00:00+00:00", "kind": "daily", "track_id": t, "slot": 1} for t in "abc"]
    first = programme.rank_songs(tracks, "sport", None, hist, "k1")[0][0].id
    hist.append({"at": "2026-12-16T16:00:00+00:00", "kind": "test", "track_id": first,
                 "trigger": "workflow_dispatch"})
    second = programme.rank_songs(tracks, "sport", None, hist, "k2")[0][0].id
    assert second != first


def test_regular_run_ignores_test_runs(monkeypatch):
    monkeypatch.setenv("CARLECOOL_REGULAR", "1")
    tracks = [_t("a"), _t("b")]
    hist = [{"at": "2026-12-10T08:00:00+00:00", "kind": "daily", "track_id": "a", "slot": 1},
            {"at": "2026-12-16T16:00:00+00:00", "kind": "test", "track_id": "b"}]
    assert programme.rank_songs(tracks, "sport", None, hist, "k")[0][0].id == "b"
