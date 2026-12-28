"""Owner goal, 29 Nov: two proposals a day, each one Reel B (with trend), mailed for approval."""
import json
import sys
from pathlib import Path

from carlecool import main as m, reel_run, review


def _meta(path: Path, variant):
    path.parent.mkdir(parents=True, exist_ok=True)
    out = path.parent / ("carlecool_1_b.mp4" if variant == "B" else "carlecool_1.mp4")
    out.write_bytes(b"x")
    data = {"output": str(out), "resolution": "1080x1920", "sha256": variant * 64, "track_id": "1",
            "reel_facts": {"trend_variant": variant}}
    path.write_text(json.dumps(data), encoding="utf-8")


def _run_review(tmp_path, monkeypatch, with_b=True, mode=None):
    monkeypatch.chdir(tmp_path)
    _meta(tmp_path / "output/reel_metadata.json", "A")
    if with_b:
        _meta(tmp_path / "output/variant_b/reel_metadata.json", "B")
    sent, extra = [], []
    monkeypatch.setenv("GITHUB_RUN_ID", "5")
    monkeypatch.setenv("GH_TOKEN", "t")
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.delenv("CARLECOOL_PRODUCTION_DATE", raising=False)
    if mode:
        monkeypatch.setenv("CARLECOOL_DELIVER", mode)
    else:
        monkeypatch.delenv("CARLECOOL_DELIVER", raising=False)
    monkeypatch.delenv("CARLECOOL_REGULAR", raising=False)
    # the pre-delivery checklist has its own tests (test_director_system.py)
    monkeypatch.setattr("carlecool.delivery_check.checklist", lambda md, **kw: [])
    monkeypatch.setattr(review, "prepare_delivery", lambda md, run, path=None: md)
    monkeypatch.setattr(review, "create_review", lambda md, **kw: {"html_url": "https://github.com/o/r/issues/9", "number": 9})
    monkeypatch.setattr(review, "send_review_email", lambda url, md, orig, **kw: sent.append(md) or True)
    monkeypatch.setattr(review, "_remember_sent_preview", lambda *a: None)
    monkeypatch.setattr(review, "deliver_variant_b", lambda *a, **kw: extra.append(a))
    monkeypatch.setattr(sys, "argv", ["review"])
    review.main()
    return sent, extra


def test_only_variant_b_is_mailed_by_default(tmp_path, monkeypatch):
    sent, extra = _run_review(tmp_path, monkeypatch)
    assert [s["reel_facts"]["trend_variant"] for s in sent] == ["B"] and sent[0]["single_b"] and not extra


def test_without_a_trend_variant_a_is_mailed(tmp_path, monkeypatch):
    sent, extra = _run_review(tmp_path, monkeypatch, with_b=False)
    assert [s["reel_facts"]["trend_variant"] for s in sent] == ["A"]


def test_pair_mode_still_available(tmp_path, monkeypatch):
    sent, extra = _run_review(tmp_path, monkeypatch, mode="pair")
    assert [s["reel_facts"]["trend_variant"] for s in sent] == ["A"] and len(extra) == 1


def test_single_b_mail_text_does_not_point_to_a():
    md = {"reel_facts": {"trend_variant": "B"}, "single_b": True}
    assert "nicht mehr verschickt" in review._variant_note(md)


def test_last_resort_switches_director(monkeypatch):
    from carlecool import directors
    for k in ("CARLECOOL_DIRECTORS_RETRY", "CARLECOOL_THEME", "CARLECOOL_DIRECTORS"):
        monkeypatch.setenv(k, "")  # recorded, so the values set by the retry are undone
    monkeypatch.setenv("CARLECOOL_STYLE", "auto")
    monkeypatch.setenv("CARLECOOL_THEME_EXCLUDE", "drive")
    monkeypatch.setenv("CARLECOOL_DIRECTORS", "lana,night")  # retired V1 directors (manual tests only)
    monkeypatch.delenv("CARLECOOL_REGULAR", raising=False)
    monkeypatch.setattr(reel_run, "LAST_DIRECTOR", "night")
    assert m.retry_director_after(reel_run.QualityTooLow("4 clips"))
    assert directors.active() == ["lana"]
    assert not __import__("os").environ.get("CARLECOOL_THEME_EXCLUDE")
    assert not m.retry_director_after(reel_run.QualityTooLow("again"))   # only once


def test_a_regular_slot_mails_exactly_one_video(tmp_path, monkeypatch):
    """Creative Director System V2: a regular production never sends variant B or a pair."""
    monkeypatch.setenv("CARLECOOL_REGULAR", "1")
    monkeypatch.setattr(review, "deliver_mode", lambda: "pair")
    monkeypatch.chdir(tmp_path)
    _meta(tmp_path / "output/reel_metadata.json", "A")
    _meta(tmp_path / "output/variant_b/reel_metadata.json", "B")
    sent, extra = [], []
    for k, v in (("GITHUB_RUN_ID", "5"), ("GH_TOKEN", "t"), ("GITHUB_REPOSITORY", "o/r")):
        monkeypatch.setenv(k, v)
    monkeypatch.setattr("carlecool.delivery_check.checklist", lambda md, **kw: [])
    monkeypatch.setattr(review, "prepare_delivery", lambda md, run, path=None: md)
    monkeypatch.setattr(review, "create_review", lambda md, **kw: {"html_url": "u", "number": 9})
    monkeypatch.setattr(review, "send_review_email", lambda url, md, orig, **kw: sent.append(md) or True)
    monkeypatch.setattr(review, "_remember_sent_preview", lambda *a: None)
    monkeypatch.setattr(review, "deliver_variant_b", lambda *a, **kw: extra.append(a))
    review.deliver(tmp_path / "output/reel_metadata.json")
    assert [s["reel_facts"]["trend_variant"] for s in sent] == ["A"] and not extra
