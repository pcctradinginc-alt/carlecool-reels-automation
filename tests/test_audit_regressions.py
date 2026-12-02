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
