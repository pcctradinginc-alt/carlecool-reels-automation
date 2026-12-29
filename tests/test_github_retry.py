"""28 Dec: a finished Reel was thrown away because GitHub failed for a moment.

Runs 52001835281 and 52238974668: the Reel was rendered, then ONE read of the footage catalogue
failed, the step ended red and the approval mail after it was skipped."""
import base64
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import requests
import yaml

from carlecool import library, performance, review

ROOT = Path(__file__).resolve().parent.parent
API = "https://api.github.com/repos/o/r/git/blobs/"
RAW = "https://raw.githubusercontent.com/o/r/main/data/footage-library.json"


def answer(status=200, body=b"{}", **headers):
    r = requests.Response()
    r.status_code, r._content = status, body
    r.headers.update({k.replace("_", "-"): v for k, v in headers.items()})
    return r


class GitHub:
    """Plays the given answers one after the other; an exception is raised."""
    def __init__(self, *answers): self.answers, self.calls = list(answers), []

    def request(self, method, url, **kw):
        self.calls.append((method, url, kw))
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a

    def get(self, url, **kw): return self.request("GET", url, **kw)


@pytest.fixture
def waits(monkeypatch):
    seen = []
    monkeypatch.setattr(review.time, "sleep", seen.append)
    return seen


def ask(gh, method="GET", **kw):
    return review.github_request(method, "contents/x", token="t", repo="o/r", session=gh, **kw)


@pytest.mark.parametrize("trouble", [answer(500), answer(502), answer(503), answer(504), answer(429),
                                     requests.ConnectionError("reset"), requests.ReadTimeout("slow")])
def test_a_read_is_tried_again(trouble, waits):
    gh = GitHub(trouble, answer(body=b'{"a": 1}'))
    assert ask(gh) == {"a": 1}
    assert len(gh.calls) == 2 and waits == [2]


def test_it_gives_up_with_the_real_error(waits):
    gh = GitHub(*[answer(503)] * 9)
    with pytest.raises(requests.HTTPError) as e:
        ask(gh)
    assert e.value.response.status_code == 503 and len(gh.calls) == 3 and waits == [2, 8]


@pytest.mark.parametrize("status", [400, 401, 403, 404, 409, 422])
def test_a_real_no_is_not_asked_again(status, waits):
    gh = GitHub(answer(status), answer())
    with pytest.raises(requests.HTTPError) as e:
        ask(gh)
    assert e.value.response.status_code == status and len(gh.calls) == 1 and waits == []


@pytest.mark.parametrize("status,asked,waited", [(429, "12", 12), (403, "5", 5), (503, "0", 2), (429, "3600", 30),
                                                 (429, "Mon, 28 Dec 2026 07:00:00 GMT", 2)])
def test_the_wait_github_asks_for_is_kept_within_limits(status, asked, waited, waits):
    assert ask(GitHub(answer(status, Retry_After=asked), answer())) == {}
    assert waits == [waited]


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
@pytest.mark.parametrize("trouble", [answer(503), requests.ReadTimeout("slow")])
def test_a_write_is_never_sent_twice(method, trouble, waits):
    """The first one may have arrived: a second approval issue or comment must not appear."""
    gh = GitHub(trouble, answer())
    with pytest.raises(requests.RequestException):
        ask(gh, method, json_body={})
    assert len(gh.calls) == 1 and waits == []


def big(body, **kw):
    sha = hashlib.sha1(b"blob %d\0" % len(body) + body).hexdigest()
    return {"content": "", "encoding": "none", "size": len(body), "sha": sha,
            "git_url": API + sha, "download_url": RAW, **kw}


def test_a_big_file_comes_from_its_exact_version(waits):
    body = b'{"clips": {}}'
    gh = GitHub(answer(body=body))
    assert review.contents_bytes(big(body), token="t", session=gh) == body
    assert gh.calls[0][1].startswith(API) and gh.calls[0][2]["headers"]["Accept"].endswith("raw+json")


def test_a_big_file_has_a_second_source(waits):
    body = b'{"clips": {}}'
    gh = GitHub(*[answer(503)] * 3, answer(body=body))
    assert review.contents_bytes(big(body), token="t", session=gh) == body
    assert [c[1] for c in gh.calls][-1] == RAW and len(gh.calls) == 4


def test_an_old_copy_of_the_same_size_is_refused(waits):
    """The cache behind download_url may be five minutes old; merging it would lose clips."""
    new, old = b'{"clips": {"b": 1}}', b'{"clips": {"a": 1}}'
    with pytest.raises(ValueError, match="another version"):
        review.contents_bytes(big(new), token="t", session=GitHub(*[answer(503)] * 3, answer(body=old)))
    with pytest.raises(ValueError, match="incomplete"):
        review.contents_bytes(big(new), token="t", session=GitHub(answer(body=new[:5]), answer(body=new[:5])))


def test_the_token_goes_to_github_only(waits):
    gh = GitHub()
    with pytest.raises(ValueError):
        review.contents_bytes(big(b"x", git_url="https://evil/x", download_url="https://api.github.com.evil/x"),
                              token="t", session=gh)
    assert gh.calls == []


def test_the_failure_of_28_december_now_stores_the_catalogue(monkeypatch, tmp_path, waits):
    remote = json.dumps({"clips": {"a": {}, "b": {}}}).encode()
    gh = GitHub(answer(503), answer(body=json.dumps(big(remote)).encode()), answer(502), answer(body=remote))
    monkeypatch.setattr(review.requests, "request", gh.request)
    monkeypatch.setattr(review.requests, "get", gh.get)
    monkeypatch.setattr(library, "PATH", tmp_path / "lib.json")
    monkeypatch.setattr(library, "persist_valuable", lambda data: None)
    commits = []
    monkeypatch.setattr(performance, "commit_json", lambda *a, **k: commits.append(a))
    for k, v in {"GITHUB_ACTIONS": "true", "GITHUB_REPOSITORY": "o/r", "GH_TOKEN": "t"}.items():
        monkeypatch.setenv(k, v)
    library.save({"version": 1, "clips": {"new": {"runs": ["1"]}}})
    assert library.main() == 0 and commits
    assert set(library.load()["clips"]) == {"a", "b", "new"} and gh.answers == []


def steps():
    jobs = yaml.safe_load((ROOT / ".github/workflows/daily-reel.yml").read_text(encoding="utf-8"))["jobs"]
    return [(s.get("name", ""), s.get("run")) for s in jobs["reel"]["steps"]]


def between_reel_and_mail():
    names = [n for n, _ in steps()]
    first = next(i for i, n in enumerate(names) if n.startswith("Render one Reel"))
    found = [(n, run) for n, run in steps()[first + 1:names.index("Deliver private approval email")] if run]
    assert len(found) == 4, found  # search terms, funnel, provider usage, catalogue
    return found


@pytest.mark.parametrize("name,command", between_reel_and_mail())
def test_bookkeeping_never_costs_a_finished_reel(name, command, tmp_path):
    """The real step without any access to GitHub: the mail step still runs, the run ends red."""
    data = tmp_path / "data"
    data.mkdir()
    for f in ("footage-library.json", "provider-usage.json"):
        (data / f).write_text((ROOT / "data" / f).read_text(encoding="utf-8") if f.startswith("prov")
                              else json.dumps({"version": 1, "clips": {}}), encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k not in ("GH_TOKEN", "GITHUB_REPOSITORY", "GITHUB_STEP_SUMMARY")}
    env |= {"GITHUB_ACTIONS": "true", "PYTHONPATH": str(ROOT), "CARLECOOL_HEALTH_FILE": str(tmp_path / "health.jsonl"),
            "PATH": str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")}
    step = subprocess.run(["bash", "-e", "-c", command], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60)
    assert step.returncode == 0, (name, step.stdout, step.stderr)
    health = subprocess.run([sys.executable, "-m", "carlecool.health", "--check"], cwd=tmp_path, env=env,
                            capture_output=True, text=True, timeout=60)
    assert health.returncode == 1 and "::error" in health.stdout, (name, step.stdout, health.stdout)


def test_run_health_comes_after_the_mail():
    names = [n for n, _ in steps()]
    assert names.index("Deliver private approval email") < names.index("Run health")
