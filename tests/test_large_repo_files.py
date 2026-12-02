"""1 Dec: files over 1 MB come back from the contents API with an EMPTY content."""
import base64
import json

import pytest

from carlecool import library
from carlecool.review import contents_bytes


class Resp:
    def __init__(self, body): self.content = body
    def raise_for_status(self): pass


class Session:
    def __init__(self, body): self.body, self.calls = body, []
    def get(self, url, **kw):
        self.calls.append(url)
        return Resp(self.body)


def test_small_file_from_base64():
    item = {"content": base64.b64encode(b'{"a": 1}').decode(), "encoding": "base64", "size": 8}
    assert contents_bytes(item) == b'{"a": 1}'


def test_large_file_from_download_url_never_empty():
    body = b'{"clips": {"x": {}}}'
    item = {"content": "", "encoding": "none", "size": len(body),
            "download_url": "https://raw.githubusercontent.com/o/r/main/data/footage-library.json"}
    s = Session(body)
    assert contents_bytes(item, token="t", session=s) == body and s.calls
    with pytest.raises(ValueError):
        contents_bytes(dict(item, size=999), token="t", session=Session(body))      # incomplete
    with pytest.raises(ValueError):
        contents_bytes({"content": "", "encoding": "none", "size": 5, "download_url": "https://evil/x"})


def test_library_never_commits_a_smaller_catalogue(monkeypatch, tmp_path):
    monkeypatch.setattr(library, "PATH", tmp_path / "lib.json")
    library.save({"version": 1, "clips": {"new": {"runs": ["1"]}}})
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    from carlecool import review, performance
    commits = []
    monkeypatch.setattr(performance, "commit_json", lambda *a, **k: commits.append(a))
    def boom(*a, **k):
        raise RuntimeError("unreadable")
    monkeypatch.setattr(review, "github_request", boom)
    assert library.main() == 1 and commits == []                                    # unreadable → no commit
    monkeypatch.setattr(review, "github_request", lambda *a, **k: {
        "content": base64.b64encode(json.dumps({"clips": {"a": {}, "b": {}}}).encode()).decode(),
        "encoding": "base64", "size": 10})
    assert library.main() == 0 and len(commits) == 1
    assert set(library.load()["clips"]) == {"a", "b", "new"}
