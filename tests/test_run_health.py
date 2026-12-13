"""Audit, 13 Dec: problems of a run are visible; data paths follow the GitHub contents contract."""
import base64
import json
import re

from pathlib import Path

import pytest
import requests

from carlecool import funnel, health, performance, providers, replaced, search_rotation, verdicts, clicks, decisions, library


@pytest.fixture
def log(tmp_path, monkeypatch):
    path = tmp_path / "run-health.jsonl"
    monkeypatch.setattr(health, "PATH", path)
    return path


def test_errors_fail_the_check_and_reach_summary_and_mail(log, tmp_path, monkeypatch, capsys):
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    assert health.check() == 0 and health.mail_line() == ""
    health.note("coverr", "hourly limit reached (HTTP 429)")
    assert health.check() == 0  # a warning alone keeps the run green
    exc = requests.HTTPError(response=type("R", (), {"status_code": 422})())
    health.note("funnel", "source funnel not stored", "error", exc)
    health.note("funnel", "source funnel not stored", "error", exc)  # duplicates count once
    assert health.check() == 1
    out = capsys.readouterr().out
    assert "::error title=CarleCool funnel::source funnel not stored: HTTPError 422" in out
    assert "::warning title=CarleCool coverr::" in out
    assert "| error | funnel |" in summary.read_text()
    assert health.mail_line().startswith("Lauf-Hinweise: coverr: hourly limit")


def test_bookkeeping_failure_is_recorded(log, monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setattr(funnel, "PATH", log.parent / "f.json")
    funnel.PATH.write_text("{}")
    def boom(*a, **k):
        raise requests.HTTPError(response=type("R", (), {"status_code": 422})())
    monkeypatch.setattr(performance, "commit_json", boom)
    assert funnel.main() == 0       # the Reel step continues ...
    assert health.check() == 1      # ... but the run turns red at the end


class FakeContents:
    """GitHub contents API contract (as answered by api.github.com): repository-relative path
    without leading slash, base64 content with line breaks, sha required to update."""
    PATH_RE = re.compile(r"^(?!/)[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*$")

    def __init__(self):
        self.files, self.puts = {}, []

    def _err(self, code):
        raise requests.HTTPError(f"{code}", response=type("R", (), {"status_code": code})())

    def __call__(self, method, url, json_body=None, **_):
        path, _, _ = url.removeprefix("contents/").partition("?")
        if not self.PATH_RE.match(path):
            self._err(422)
        if method == "GET":
            if path not in self.files:
                self._err(404)
            text, sha = self.files[path]
            b64 = base64.b64encode(text.encode()).decode()
            return {"sha": sha, "encoding": "base64", "content": "\n".join(b64[i:i + 60] for i in range(0, len(b64), 60))}
        if path in self.files and json_body.get("sha") != self.files[path][1]:
            self._err(409)
        self.files[path] = (base64.b64decode(json_body["content"]).decode(), f"sha{len(self.puts)}")
        self.puts.append(path)
        return {}


@pytest.mark.parametrize("module", [funnel, search_rotation, replaced, providers, library, verdicts, clicks, decisions])
def test_every_data_file_is_stored_at_a_repository_path(module, monkeypatch):
    api = FakeContents()
    path = module.PATH
    if module is replaced:  # conftest moves it to tmp; the production default is inside data/
        path = Path(replaced.__file__).resolve().parent.parent / "data" / "replaced-clips.json"
    original = path.read_text(encoding="utf-8") if path.exists() else None
    try:
        if original is None:
            path.write_text("{}\n", encoding="utf-8")
        api.files[f"data/{path.name}"] = ("{}\n", "old")
        performance.commit_json(path, "test [skip ci]", request=api, replace=True)
        performance.commit_json(path, "test [skip ci]", request=api,
                                merge_remote=lambda remote, local: dict(remote, n=1))
    finally:
        if original is None:
            path.unlink()
        else:
            path.write_text(original, encoding="utf-8")
    assert api.puts and set(api.puts) == {f"data/{path.name}"}


def test_foreign_paths_are_refused(tmp_path):
    outside = tmp_path / "x.json"
    outside.write_text("{}")
    for bad in (outside, Path("../x.json")):
        with pytest.raises(ValueError):
            performance.commit_json(bad, "x", request=FakeContents(), replace=True)
