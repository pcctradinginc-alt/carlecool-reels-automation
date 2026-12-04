import ast
from pathlib import Path
from carlecool import library, decisions

def test_contents_helpers_exist_before_cli_entrypoint():
    for path in Path("carlecool").glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        helper = next((x for x in tree.body if isinstance(x, ast.FunctionDef) and x.name == "_contents_bytes"), None)
        if helper is None:
            continue
        for node in tree.body:
            if isinstance(node, ast.If) and "__name__" in ast.unparse(node.test) and "__main__" in ast.unparse(node.test):
                assert helper.lineno < node.lineno, str(path)

def test_negative_reel_feedback_is_not_clip_ban(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "CACHE", tmp_path)
    monkeypatch.setattr(decisions, "scores", lambda: ({"clip": -1}, {}))
    monkeypatch.setenv("CARLECOOL_QUARANTINE", "off")  # ranking only; rights / file checks: test_quarantine.py
    (tmp_path / "clip.mp4").touch()
    data = {"clips": {"clip": {"id": "clip", "source": "coverr", "director": "lana",
                               "title": "Ocean sunset", "query": "sunset", "dna": {"quality": .8}},
                      "missing": {"id": "missing", "source": "coverr", "director": "lana"},
                      "other": {"id": "other", "director": "night"}}}
    diag = {}
    got = library.candidates(data, director="lana", theme=None, exclude=set(), limit=3, diagnostics=diag)
    assert [v.id for v in got] == ["clip"]
    assert diag["negative_feedback_ranked_not_banned"] == 1
    assert diag["missing_cache"] == diag["other_director"] == 1


def test_catalogue_and_cache_are_distinct(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "CACHE", tmp_path)
    (tmp_path / "present.mp4").touch()
    stats = library.cache_inventory({"clips": {"present": {}, "evicted": {}}})
    assert stats["catalogued"] == 2 and stats["resident"] == 1
    assert stats["missing_ids"] == {"evicted"}


def test_temporal_payoff_requires_change_and_beats_staged():
    from carlecool.storytelling import temporal_scores
    got = temporal_scores([.3, .3, None, .3], [.1, .3, .1, .1],
                          [.35, .3, .35, .3], [.1, .1, .1, .4])
    assert got[0] is not None and got[1:] == [None, None, None]

def test_repeated_track_does_not_inflate_sample_size():
    from carlecool.performance import _compare
    rows = [{"track_id": "same", "relative": 2.0, "facts": {"flag": True}} for _ in range(40)]
    rows += [{"track_id": "other", "relative": 1.0, "facts": {"flag": False}} for _ in range(40)]
    result = _compare(rows, lambda f: f["flag"])
    assert result["n_yes"] == result["n_no"] == 1 and not result["decided"]


def test_catalogue_conflict_remerges_fresh_remote(tmp_path, monkeypatch):
    import base64
    import json
    import requests
    from types import SimpleNamespace
    from carlecool import performance
    monkeypatch.chdir(tmp_path)
    path = Path("catalogue.json")
    path.write_text(json.dumps({"clips": {"local": {}}}))
    remote = {"clips": {"first": {}}}
    puts = []
    def request(method, url, json_body=None):
        if method == "GET":
            return {"sha": str(len(puts)), "content": base64.b64encode(json.dumps(remote).encode()).decode()}
        puts.append(json_body)
        if len(puts) == 1:
            remote["clips"]["concurrent"] = {}
            raise requests.HTTPError(response=SimpleNamespace(status_code=409))
        remote.update(json.loads(base64.b64decode(json_body["content"])))
        return {}
    monkeypatch.setattr(performance.time, "sleep", lambda s: None)
    performance.commit_json(path, "merge", request=request, merge_remote=library.merge)
    assert set(remote["clips"]) == {"local", "first", "concurrent"}
    assert set(json.loads(path.read_text())["clips"]) == set(remote["clips"])
