"""Owner, 13 Dec: a motorsport Reel came out mixed (turntable insert, a Drew Barrymore
childhood photo, a presidential trip). Focus Reels stay on the sport; minors and politics never."""
from pathlib import Path
from types import SimpleNamespace as N

from carlecool import stylegate


def clip(title, source="wikimedia"):
    return N(id="x", title=title, tags=[], source=source)


def test_child_photos_of_style_icons_are_blocked():
    assert stylegate.blocked_words(clip("Drew Barrymore 1987 photo.jpg"))
    assert stylegate.blocked_words(clip("Drew Barrymore Corey Feldman", "openverse"))  # undated
    assert stylegate.minor_icon(clip("Drew Barrymore at a premiere, 1995")) is None
    assert stylegate.minor_icon(clip("Monaco Grand Prix 1966")) is None


def test_political_archive_titles_are_blocked():
    assert stylegate.blocked_words(clip("President's Trip to Europe: Trip to Hungary, Travel Pool 1", "nara"))
    assert stylegate.blocked_words(clip("Inauguration of the new mayor", "prelinger"))
    assert stylegate.blocked_words(clip("Kennedy sailing at Hyannis Port", "nara")) is None


def test_focus_reels_skip_signature_inserts_and_the_trend_variant():
    src = (Path(__file__).resolve().parents[1] / "carlecool" / "main.py").read_text()
    assert "if signature.enabled() and not themes.focus()" in src
    assert "elif themes.focus():" in src and "Trend variant B: skipped for the focus Reel" in src
