"""CarleCool Gmail editorial review: aesthetic, accessibility and safety."""
import html
import pytest
from carlecool.review import review_html, review_plain_text

META = {
    "title": "see clear",
    "permalink": "https://soundcloud.com/carlecool/see-clear",
    "duration": 30,
    "caption": "A creative reel.",
    "creative_profile": {
        "preset": "rubin_analog_lana_skate",
        "pace": "slow",
        "analog": 65,
    },
}
URL = "https://github.com/pcctradinginc-alt/carlecool-reels-automation/issues/1"


def test_gmail_contains_clear_hero_label_and_designed_approval():
    email = review_html(URL, META)
    plain = review_plain_text(URL, META)
    assert "NEUER VIDEOENTWURF" in email
    assert "CARLECOOL" in email
    assert 'href="' + URL + '"' in email
    assert "Freigabe auf GitHub öffnen" in email
    assert "CarleCool-Original.mp4" in email
    assert "SCHNITT" in email and "Ruhig" in email  # 10 Dec: the short fact block has no analog share
    assert "/revise mehr natur" not in email and "Gefällt mir" not in email and "DEINE OPTIONEN" not in email
    assert "/approve" not in email
    assert "/reject" in email
    assert URL in plain
    assert "MP4 im Anhang" in plain


def test_unsafe_user_fields_escaped_and_link_restricted():
    meta = dict(META, title="<script>alert(1)</script>", caption="ok")
    content = review_html(URL, meta)
    assert "<script>" not in content
    assert "&lt;script&gt;" in content
    with pytest.raises(ValueError):
        review_html("https://evil.test/issues/1", META)
    with pytest.raises(ValueError):
        review_html("https://github.com.evil.test/issues/1", META)


def test_smoke_emails_do_not_pretend_approval_is_enabled():
    content = review_html("", META)
    assert "kein Freigabelink" in content
    assert "href=\"https://github.com" not in content
    assert "TESTVORSCHAU" in review_plain_text("", META)


CHAPTER = {**META, "reel_facts": {"director": "diamond_visuals", "theme": "blur_club"}, "chapter": {"code": "0x", "name": "SYSTEM OVERLOAD", "variant": "A", "form": "cut", "colour": "urban_raw"},
           "blur_club_mix": {"ballet_share": 0.0, "dance_share": 1.0, "club_share": 0.0, "light_share": 0.0},
           "creative_brief": {"creative_director": "Diamond Visuals", "creative_partner": "Tyrus", "identity": "X",
                              "creative_concept": "Chicago DIY music culture"}}
MUSTS = [{"item": i, "ok": True, "detail": "fine", "repair": ""} for i in ("text", "sound", "cuts", "loop")]
OLD_LOOP = {"loop": {"rendered": True, "measured": True, "seam_ratio": 1.3}, "loop_audio_error_ms": 206.0,
            "twice": {"beat_error_ms": 9.4}, "verdict": {"violations": ["musical loop: 206.0"], "unmeasured": []}}


def test_the_mail_speaks_of_this_film_and_not_of_another_director():
    """Owner, 31 Dec: an EP Reel was announced with "California Nostalgia und ein bisschen Skate"."""
    for meta in (META, CHAPTER):
        for text in (html.unescape(review_html(URL, meta)), review_plain_text(URL, meta)):
            assert "California" not in text and "Skate." not in text and "Chicago" not in text
    ep = html.unescape(review_html(URL, CHAPTER))
    assert "[0x] SYSTEM OVERLOAD: Spannung → Explosion → Ekstase. Grace against chaos." in ep
    plain = review_plain_text(URL, CHAPTER)
    assert "BILDANTEILE Tanz 100 %\n" in plain and "RICHTWERT über alle Reels, nicht je Reel: Ballett 60 %" in plain


def test_the_mail_reports_one_loop_measurement():
    """Owner, 31 Dec: the old and the new loop measure stood side by side and contradicted each other."""
    meta = {**CHAPTER, "must_haves": MUSTS, "v3": {"validation": OLD_LOOP}}
    text = review_plain_text(URL, meta)
    assert "nahtlos ✓" in text and "9,4 ms" in text and "Pflichtprüfung bestanden ✓" in text
    assert "206" not in text and "nicht verifiziert" not in text and "nicht bestanden" not in text
    failed = [{**m, "ok": m["item"] != "loop", "detail": "a click at the seam"} for m in MUSTS]
    text = review_plain_text(URL, {**meta, "must_haves": failed})
    assert "nicht nahtlos ✗ · a click at the seam" in text and "Pflichtprüfung nicht bestanden: Loop" in text
    other = {**OLD_LOOP, "verdict": {"violations": ["musical loop: 206.0", "true peak"], "unmeasured": ["cuts"]}}
    text = review_plain_text(URL, {**meta, "v3": {"validation": other}})
    assert "Hinweis: true peak" in text and "Messlücken: cuts" in text                # everything else stays visible
    assert "206.0 ms neben dem Takt" in review_plain_text(URL, {**meta, "must_haves": []})      # other directors as before


def test_the_mail_names_the_file_that_is_attached():
    assert "CarleCool-Original.mp4" in review_html(URL, META)
    assert "CarleCool-Preview.mp4" in review_html(URL, {**META, "master_storage": "actions-cache"})
