"""Where the pictures of a Reel come from, in the owner's order.

Owner, 26 Dec: the own archive first, then Wikimedia, Prelinger, Europeana, NARA, DVIDS, PeerTube,
Openverse; "Pixabay und Coverr nur wenn wirklich guter Content".

The order decides who gets a free place and who is given up first. It opens no gate: licence, theme,
content and quality checks and the director's archive range apply to every source as before.
"""
from __future__ import annotations

OWN = "own"
STOCK = ("pixabay", "coverr")
ORDER = (OWN, "wikimedia", "prelinger", "europeana", "nara", "dvids", "peertube", "openverse")
# "Really good" stock: picture in the better half of the stock library (median of 1,212 clips on
# 26 Dec: 0.50) and a clear fit for the director. About one stock clip in five has both.
GOOD_QUALITY = 0.50     # shot_analysis quality
GOOD_SCORE = 0.55       # director_scoring score
LOOKED_AT = 2           # stock clips fetched per free place, so there is a choice


def source(video) -> str:
    from . import scene_store
    name = str(getattr(video, "source", "") or "")
    return OWN if name == "owned" or scene_store.ID.fullmatch(str(getattr(video, "id", ""))) else name


def rank(video) -> int:
    """0 = first choice. A source without a place in the list stands between the archives and the stock."""
    name = source(video)
    return ORDER.index(name) if name in ORDER else len(ORDER) + (name in STOCK)


def is_stock(video) -> bool:
    return source(video) in STOCK


def good(quality, score) -> bool:
    """Measured and good; a clip that could not be measured is not proven good."""
    return (isinstance(quality, (int, float)) and quality >= GOOD_QUALITY
            and isinstance(score, (int, float)) and score >= GOOD_SCORE)


def good_entry(entry: dict, director: str | None) -> bool:
    """The same bar for a clip of the footage library."""
    fit = (entry.get("director_fit") or {}).get(director) or {}
    return good((entry.get("dna") or {}).get("quality"), fit.get("bar", fit.get("score")))


def free_places(selected: list, places: int, archive_max: int | None, weak: int = 0) -> int:
    """Places left for stock. Archive clips above the director's share and weak library stock are
    given up later, so they do not take a place."""
    from .direction import is_archive
    archive = sum(1 for v in selected if source(v) != OWN and is_archive(v))
    too_many = max(0, archive - archive_max) if archive_max is not None else 0
    return max(0, places - (len(selected) - too_many - weak))
