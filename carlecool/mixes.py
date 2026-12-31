"""Themes that are a mix of private worlds (screen-time shares, no stock filler)."""
from __future__ import annotations


def of(theme: str | None):
    """The module that owns this mix, or None. Each one has THEME, LABEL, DIRECTORS, GROUPS,
    MIN_CLIPS, group(), pool(), keeps_mix(), missing(), balance() and ratio(). BLUR CLUB also brings its own songs
    and chapters: song_pool(), use(), direct(), story(), openers(), payoffs(), stage() and signature()."""
    from . import blur_club, grace_grit
    return {m.THEME: m for m in (grace_grit, blur_club)}.get(theme or "")
