"""Owner goal, 28 Nov: "Freigabe per E-Mail störungsfrei dauerhaft". The whole approval
chain for EVERY kind of Reel the pipeline delivers (single / variant A / trend variant B),
with the real code of each link: review mail → Gmail Sent → cached master → SHA check.
Issue #116 failed because variant B's path was not allowed by mailstore."""
from email.utils import make_msgid
import hashlib
from pathlib import Path
from unittest.mock import patch

import pytest

from carlecool import masterstore
from carlecool.approve import verify_artifact
from carlecool.mailstore import SAFE_OUTPUT, fetch_reel_from_sent
from carlecool.reel_delivery import variant_b_path
from carlecool.review import create_review, encode_issue_data, send_review_email
from test_public_gmail import FakeIMAP, FakeSMTP


def test_every_render_path_is_accepted_by_the_approval():
    assert SAFE_OUTPUT.fullmatch("output/carlecool_2437525047.mp4")
    assert SAFE_OUTPUT.fullmatch(variant_b_path(Path("output"), "2437525047").as_posix())
    for bad in ("output/../x.mp4", "/etc/carlecool_1.mp4", "output/variant_b/../../x_b.mp4",
                "output/variant_c/carlecool_1_b.mp4", "output/carlecool_1.mp4.sh"):
        assert not SAFE_OUTPUT.fullmatch(bad)


@pytest.mark.parametrize("variant", [None, "A", "B"])
def test_full_email_approval_chain(tmp_path, monkeypatch, variant):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GMAIL_ADDRESS", "artist@example.com")
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "app password")
    monkeypatch.setenv("REVIEW_EMAIL", "artist@example.com")
    monkeypatch.setenv("CARLECOOL_MASTER_STORE", "actions-cache")
    monkeypatch.delenv("MASTER_S3_BUCKET", raising=False)
    monkeypatch.delenv("APPROVAL_LINK_SECRET", raising=False)
    monkeypatch.delenv("APPROVAL_BASE_URL", raising=False)
    out = variant_b_path(Path("output"), "111") if variant == "B" else Path("output/carlecool_111.mp4")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(b"MASTER " + (variant or "single").encode())
    sha = hashlib.sha256(out.read_bytes()).hexdigest()
    run_id = 222
    metadata = {"sha256": sha, "track_id": "111", "title": "t", "output": out.as_posix(), "caption": "c",
                "video_ids": ["a", "b"], "footage_sources": [{"provider": "coverr"}],
                "reel_facts": {"trend_variant": variant} if variant else {}}
    metadata["master_storage"] = masterstore.upload_master(out, run_id=run_id, sha256=sha)
    # the mailed full-HD copy is re-encoded by ffmpeg in production; a byte copy here
    with patch("carlecool.review.make_full_hd_copy", lambda src, dst: (dst.write_bytes(src.read_bytes()), dst)[1]):
        message_id = make_msgid(domain="carlecool.invalid")
        with patch("carlecool.review.smtplib.SMTP_SSL", FakeSMTP):
            assert send_review_email("https://github.com/o/r/issues/9", metadata, out,
                                     message_id=message_id, run_id=run_id)
    captured = {}
    with patch("carlecool.review.github_request", lambda m, p, **kw: captured.setdefault(p, kw.get("json_body")) or {}):
        create_review(metadata, run_id=run_id, token="t", repo="o/r", mail_message_id=message_id)
    issue = {"state": "open", "labels": [{"name": "carlecool-review"}], "body": captured["issues"]["body"]}
    from carlecool.review import decode_issue_data
    approval = decode_issue_data(issue["body"])
    restored_meta, restored = fetch_reel_from_sent(approval, tmp_path / "approval_artifact",
                                                   connection=FakeIMAP(FakeSMTP.outgoing.as_bytes()))
    assert restored.read_bytes() == out.read_bytes()               # the full-quality master, not the copy
    assert verify_artifact(issue, restored_meta, restored, run_id=run_id)["sha256"] == sha
