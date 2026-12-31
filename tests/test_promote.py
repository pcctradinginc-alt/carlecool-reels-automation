"""A liked test video comes for approval as it is: the same file, only from main, only once."""
import hashlib
import json
from email.utils import make_msgid
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml

from carlecool import mailstore, promote, review
from tests.test_public_gmail import FakeSMTP

RUN, NEW = 52993522121, 53000000001
VIDEO = b"THE TEST VIDEO, NOT A NEW RENDER"
SHA = hashlib.sha256(VIDEO).hexdigest()


class Sent:
    """The owner's Sent mailbox with several mails."""
    def __init__(self, mails):
        self.mails = mails

    def list(self):
        return "OK", [b'(\\HasNoChildren \\Sent) "/" "[Gmail]/Sent Mail"']

    def select(self, mailbox, readonly):
        assert readonly is True
        return "OK", [b"1"]

    def search(self, charset, name, query):
        assert name == "X-GM-RAW" and "filename:reel_metadata.json" in query
        return "OK", [b" ".join(str(n).encode() for n in range(len(self.mails)))]

    def fetch(self, number, fields):
        raw = self.mails[int(number)].as_bytes()
        return "OK", [(b"x", raw if fields == "(BODY.PEEK[])" else raw.split(b"\n\n", 1)[0] + b"\n\n"), b")"]


def mail(monkeypatch, tmp_path, run_id, body=VIDEO):
    for name in ("GMAIL_ADDRESS", "REVIEW_EMAIL"):
        monkeypatch.setenv(name, "artist@example.com")
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "app password")
    video = tmp_path / f"{run_id}.mp4"
    video.write_bytes(body)
    data = {"sha256": hashlib.sha256(body).hexdigest(), "track_id": "111", "title": "t", "output": "output/carlecool_111.mp4",
            "caption": "c", "resolution": "1080x1920"}
    with patch("carlecool.review.smtplib.SMTP_SSL", FakeSMTP):
        assert review.send_review_email("", data, video, message_id=make_msgid(domain="carlecool.invalid"), run_id=run_id)
    return FakeSMTP.outgoing


@pytest.fixture
def world(monkeypatch, tmp_path):
    """The stored master, main's history, GitHub and the mailbox; returns what can be changed and what was delivered."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GITHUB_REF", promote.MAIN)
    master = tmp_path / "masters" / str(RUN) / f"{SHA}.mp4"
    master.parent.mkdir(parents=True)
    master.write_bytes(VIDEO)
    state = {"history": [{"run_id": RUN, "kind": "test", "sha256": SHA, "track_id": "111"}], "compare": "ahead", "issues": [],
             "run": {"conclusion": "success", "path": ".github/workflows/daily-reel.yml", "head_sha": "a" * 40},
             "master": master, "delivered": []}
    box = Sent([mail(monkeypatch, tmp_path, 7, b"another one"), mail(monkeypatch, tmp_path, RUN)])
    real = mailstore.fetch_test_from_sent
    monkeypatch.setattr(mailstore, "fetch_test_from_sent", lambda run, sha: real(run, sha, connection=box))

    def github(method, path, **_):
        assert method == "GET"
        if path.startswith("contents/"):
            assert path.endswith("?ref=main")
            return state["history"]
        return {"actions": state["run"], "compare": {"status": state["compare"]}}.get(path.split("/")[0], state["issues"])
    monkeypatch.setattr(review, "github_request", github)
    monkeypatch.setattr(review, "contents_bytes", lambda item: json.dumps({"previews": item}).encode())
    monkeypatch.setattr(review, "deliver", lambda path: state["delivered"].append(json.loads(Path(path).read_text())))
    return state


def test_the_same_file_takes_the_ordinary_way_to_the_owner(world):
    assert promote.main([str(RUN)]) == 0
    sent = world["delivered"][0]
    assert sent["sha256"] == SHA and Path(sent["output"]).read_bytes() == VIDEO
    assert "master_storage" not in sent                                      # stored anew under the new run


def test_another_branch_never_gets_an_approval(world, monkeypatch):
    monkeypatch.setenv("GITHUB_REF", "refs/heads/feat/x")
    assert promote.main([str(RUN), "--check"]) == 0
    with pytest.raises(RuntimeError, match="Only main"):
        promote.main([str(RUN)])
    assert not world["delivered"]


@pytest.mark.parametrize("change, why", [
    ({"compare": "diverged"}, "not on main yet"), ({"compare": "behind"}, "not on main yet"),
    ({"history": []}, "on record"), ({"history": [{"run_id": RUN, "kind": "daily", "sha256": SHA, "track_id": "111"}]}, "on record"),
    ({"history": [{"run_id": RUN, "kind": "test", "sha256": SHA, "track_id": "222"}]}, "another song"),
    ({"run": {"conclusion": "failure", "path": ".github/workflows/daily-reel.yml", "head_sha": "a" * 40}}, "successful trial"),
    ({"run": {"conclusion": "success", "path": ".github/workflows/other.yml", "head_sha": "a" * 40}}, "successful trial")])
def test_every_doubt_stops_it(world, change, why):
    world.update(change)
    with pytest.raises(RuntimeError, match=why):
        promote.main([str(RUN)])
    assert not world["delivered"]


def test_a_changed_or_missing_file_stops_it(world):
    world["master"].write_bytes(VIDEO + b"!")
    with pytest.raises(RuntimeError, match="SHA-256"):
        promote.main([str(RUN)])
    world["master"].unlink()
    with pytest.raises(RuntimeError, match="not stored"):
        promote.main([str(RUN)])


def test_one_file_comes_for_approval_once(world):
    world["issues"] = [{"number": 1, "body": "no payload"},
                       {"number": 9, "body": review.encode_issue_data({"run_id": 5, "sha256": SHA})}]
    with pytest.raises(RuntimeError, match="issue 9"):
        promote.main([str(RUN)])


def test_only_the_mail_of_that_very_file_counts(monkeypatch, tmp_path):
    right = mail(monkeypatch, tmp_path, RUN)
    find = lambda mails: mailstore.fetch_test_from_sent(RUN, SHA, connection=Sent(mails))      # noqa: E731
    assert find([right])["sha256"] == SHA
    for mails in ([], [right, right], [mail(monkeypatch, tmp_path, RUN, b"another file")], [mail(monkeypatch, tmp_path, 8)]):
        with pytest.raises(RuntimeError, match="Exactly one"):
            find(mails)
    del right["From"]
    right["From"] = "someone@else.example"
    with pytest.raises(RuntimeError, match="Exactly one"):
        find([right])


def test_the_workflow_keeps_the_two_ways_apart():
    jobs = yaml.safe_load(Path(".github/workflows/daily-reel.yml").read_text(encoding="utf-8"))["jobs"]
    job, main_only = jobs["approve_test"], "${{ github.ref == 'refs/heads/main' }}"
    assert jobs["guard"]["if"] == "${{ !inputs.approve_run }}" and "guard" in jobs["reel"]["needs"]      # no new Reel beside it
    for step in job["steps"]:
        text = str(step.get("env", ""))
        if "GMAIL" in text or "APPROVAL_LINK_SECRET" in text:
            assert step["if"] == main_only and "carlecool.promote" in step["run"]
        assert not ("FOOTAGE_TOKEN" in text and "GMAIL" in text)
        assert "carlecool.approve" not in step.get("run", "") and "IG_ACCESS_TOKEN" not in text
    names = [s.get("name", "") for s in job["steps"]]
    assert names.index("It is that very file") < min(k for k, n in enumerate(names) if n.startswith(("Keep a private", "Send this")))
