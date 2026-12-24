"""Signed email actions must not be guessable, reusable or auto-post on click."""
import hashlib
import hmac
import re
from urllib.parse import urlsplit

import pytest

from carlecool.approval_links import approval_links
from carlecool.review import review_html, review_plain_text

ISSUE = "https://github.com/pcctradinginc-alt/carlecool-reels-automation/issues/57"
META = {"title": "See Clear", "sha256": "f" * 64, "duration": 30,
        "caption": "Artist own track", "creative_profile": {"pace": "medium", "analog": 65}}
SECRET = "use-at-least-32-random-characters-as-secret-for-tests"


def test_four_links_are_distinct_and_match_worker_hmac_protocol():
    links = approval_links(ISSUE, META, 42, base_url="https://carlecool-approval.example.workers.dev",
                           secret=SECRET, now=1780000000)
    assert set(links) == {"instagram", "tiktok", "both", "discard"}
    assert len(set(links.values())) == 4
    for choice, link in links.items():
        path = urlsplit(link).path.removeprefix("/")
        assert path.startswith("review/57/42/" + "f" * 64 + "/" + choice + "/")
        payload, signature = path.rsplit("/", 1)
        assert hmac.compare_digest(hmac.new(SECRET.encode(), payload.encode(),
                                            hashlib.sha256).hexdigest(), signature)


def test_buttons_open_distinct_safe_links_and_offer_discard_option():
    links = approval_links(ISSUE, META, 42, base_url="https://carlecool-approval.example.workers.dev",
                           secret=SECRET, now=1780000000)
    html = review_html(ISSUE, META, direct_links=links)
    plain = review_plain_text(ISSUE, META, direct_links=links)
    for choice, link in links.items():
        assert link in html and link in plain
    assert "Mehrfachauswahl" in html and "Mehrfachauswahl" in plain
    assert "Freigabe auf GitHub öffnen" not in html and "/reject sync" not in plain
    assert "Ein Linkklick allein löst nichts aus" in html
    assert "meldet dein Urteil" in plain


@pytest.mark.parametrize(("base", "key"), [
    ("http://bad.example", SECRET),
    ("https://real.example.evil.com/path", SECRET),
    ("https://real.example", "short"),
    ("https://real.example", ""),
    ("", SECRET),
    ("https://real.example/?redirect=evil", SECRET),
])
def test_invalid_or_partial_worker_config_is_fail_closed(base, key):
    with pytest.raises((RuntimeError, ValueError)):
        approval_links(ISSUE, META, 42, base_url=base, secret=key)


def test_no_worker_config_preserves_fallback_without_forged_links():
    assert approval_links(ISSUE, META, 42, base_url="", secret="") == {}
    content = review_html(ISSUE, META)
    assert "Ablehnen – nicht veröffentlichen" in content
    assert "href=\"" + ISSUE + "\"" in content
    assert "/reject" in review_plain_text(ISSUE, META)


def test_bad_issue_or_sha_fails_closed():
    with pytest.raises(ValueError):
        approval_links("https://bad.example/issues/4", META, 42,
                       base_url="https://worker.example", secret=SECRET)
    with pytest.raises(ValueError):
        approval_links(ISSUE, dict(META, sha256="invalid"), 42,
                       base_url="https://worker.example", secret=SECRET)


def test_rejection_is_recorded_without_a_previous_reel():
    # audit, 13 Dec: a rejection no longer claims that the previous Reel was better
    from carlecool import verdicts
    data = verdicts.add({"verdicts": []}, 82)
    assert data["verdicts"][0] == {"issue": 82, "verdict": "rejected", "at": data["verdicts"][0]["at"]}
    assert len(verdicts.add(data, 82)["verdicts"]) == 1
    assert verdicts.is_rejection({"verdict": "worse_than_previous"})
    import json
    from pathlib import Path
    rows = json.loads(Path(__file__).resolve().parent.parent.joinpath("data", "owner-verdicts.json")
                      .read_text())["verdicts"]
    assert all(r["verdict"] == "rejected" and "previous" not in r for r in rows)


def test_mail_has_one_reject_button_and_no_reason_list(monkeypatch):
    """Owner, 15 Dec: the reasons are chosen on the page, not repeated in the mail."""
    from carlecool.approval_links import QUICK_REASONS
    monkeypatch.setenv("APPROVAL_REASON_LINKS", "on")
    links = approval_links(ISSUE, META, 42, base_url="https://carlecool-approval.example.workers.dev",
                           secret=SECRET, now=1780000000)
    html = review_html(ISSUE, META, direct_links=links)
    plain = review_plain_text(ISSUE, META, direct_links=links)
    assert html.count(">Nicht veröffentlichen</a>") == 1 and links["discard"] in html
    assert "Nicht veröffentlichen" in plain and links["discard"] in plain
    for code, label in QUICK_REASONS.items():
        assert label not in html and label not in plain
        assert links[f"discard-{code}"] not in html and links[f"discard-{code}"] not in plain
    assert "GRUND ANKLICKEN" not in html


def test_reasons_stay_on_confirmation_page_even_when_quick_links_are_enabled(monkeypatch):
    from carlecool.approval_links import CHOICES, QUICK_REASONS

    monkeypatch.setenv("APPROVAL_REASON_LINKS", "on")
    links = approval_links(ISSUE, META, 42, base_url="https://example.workers.dev", secret=SECRET)
    assert "discard-theme" in links
    for render in (review_html, review_plain_text):
        message = render(ISSUE, META, direct_links=links)
        assert all(message.count(links[choice]) == 1 for choice in CHOICES)
        assert "/discard-" not in message and "GRUND ANKLICKEN" not in message
        assert not any(label in message for label in QUICK_REASONS.values())
        fallback = render(ISSUE, META)
        assert "/reject sync" not in fallback and "/reject footage" not in fallback
