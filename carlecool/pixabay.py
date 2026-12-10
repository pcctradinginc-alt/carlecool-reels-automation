"""Pixabay videos (owner, 6 Dec: "wieso wird der PIXABAY api nicht verwendet?").

The PIXABAY_API_KEY secret existed since 4 Dec but no code used it. Pixabay is a second
free stock catalogue next to Coverr (84 % of all clips so far → repeats).
* API: GET https://pixabay.com/api/videos/ (100 requests / 60 s per key); this module sends
  at most MAX_REQUESTS per run and caches every answer for the run (API rule: cache).
* Licence (Pixabay Content License): free, commercial use, no attribution required — the
  caption still credits "Pixabay" (API guideline: show where the videos are from).
* video_type=film (no animations), safesearch=true. Pixabay has no AI flag: clips whose
  tags say AI / generated / render / animation are skipped (owner: no AI clips).
* Renditions: "medium" (≈1080p, portrait or landscape), never the 4K "large" file.
Active only when PIXABAY_API_KEY is set; every failure just returns fewer clips.
"""
from __future__ import annotations

import os
import re

import requests

from .video import Video, query_ladder

API = "https://pixabay.com/api/videos/"
MAX_REQUESTS = 90  # 45 lanes × 2 ladder steps (API: 100 requests / 60 s)
CATEGORY = ""  # "sports" for the sports themes (owner, 10 Dec)
MAX_BYTES = 120_000_000
AI_TAGS = ("ai", "ai generated", "ai-generated", "generated", "artificial intelligence", "midjourney",
           "stable diffusion", "sora", "runway", "3d", "3d render", "render", "rendering", "cgi",
           "animation", "animated", "cartoon", "digital art", "fantasy", "illustration", "loop animation")
REQUESTS = 0
_CACHE: dict[tuple, list] = {}


def configured() -> bool:
    return bool(os.getenv("PIXABAY_API_KEY", "").strip())


def tags_of(item: dict) -> list[str]:
    return [t.strip().lower() for t in str(item.get("tags") or "").split(",") if t.strip()]


def looks_generated(item: dict) -> bool:
    tags = tags_of(item)
    text = " ".join(tags)
    return any(t in AI_TAGS for t in tags) or re.search(r"\b(ai|cgi|3d)\b", text) is not None \
        or any(w in text for w in ("generated", "midjourney", "diffusion", "animation", "render"))


def best_file(item: dict, *, landscape: bool = False) -> dict | None:
    """The ≈1080p rendition in the wanted orientation (never 4K, never < 720p)."""
    for size in ("medium", "small"):
        f = (item.get("videos") or {}).get(size) or {}
        try:
            w, h, n = int(f.get("width") or 0), int(f.get("height") or 0), int(f.get("size") or 0)
        except (TypeError, ValueError):
            continue
        url = str(f.get("url") or "")
        if not url.startswith("https://") or n > MAX_BYTES or min(w, h) < 720:
            continue
        if (w > h) == landscape:
            return dict(f, width=w, height=h)
    return None


def _search(key: str, query: str, session) -> list[dict]:
    global REQUESTS
    cache_key = (query, CATEGORY)
    if cache_key in _CACHE:
        return _CACHE[cache_key]
    if REQUESTS >= MAX_REQUESTS:
        return []
    REQUESTS += 1
    r = session.get(API, timeout=30, params={"key": key, "q": query[:100], "video_type": "film",
                                             "safesearch": "true", "per_page": 50, "order": "popular",
                                             **({"category": CATEGORY} if CATEGORY else {})})
    if r.status_code == 429:
        raise RuntimeError("Pixabay rate limit")
    r.raise_for_status()
    hits = r.json().get("hits") or []
    _CACHE[cache_key] = hits
    return hits


def search_pixabay(key: str, keywords: list[str], recent: set[str], *, session=None,
                   wanted: int = 18, per_lane_minimum: int = 6) -> list[Video]:
    """Portrait clips first per search phrase; landscape only fills up (allow_landscape)."""
    if not key:
        return []
    from .video import allow_landscape
    session = session or requests.Session()
    seen: set[str] = set()
    lanes: list[list[Video]] = []
    for editorial in keywords[:45]:
        lane: list[Video] = []
        reserve: list[Video] = []
        from .video import provider_query
        for attempt, query in enumerate(query_ladder(provider_query(editorial, "pixabay"), broad=False)[:2]):
            if attempt and len(lane) >= per_lane_minimum:
                break
            try:
                hits = _search(key, query, session)
            except (requests.RequestException, RuntimeError, ValueError) as exc:
                print(f"Pixabay unavailable ({type(exc).__name__}); retaining earlier candidates")
                lanes.append(lane)
                return _interleave(lanes, wanted)
            from . import search_rotation
            search_rotation.note_hits(editorial, len(hits), "pixabay",
                                      sum(1 for h in hits if f"pxb-{h.get('id')}" not in recent))
            print(f"Pixabay '{query}': {len(hits)} hits")
            for item in hits:
                vid = f"pxb-{item.get('id')}"
                if not item.get("id") or vid in seen or vid in recent or looks_generated(item):
                    continue
                portrait = best_file(item)
                chosen = portrait or (best_file(item, landscape=True) if allow_landscape() else None)
                if chosen is None:
                    continue
                seen.add(vid)
                page = str(item.get("pageURL") or "")
                if not page.startswith("https://pixabay.com/"):
                    continue
                name = str(item.get("user") or "").strip()[:100]
                video = Video(vid, "pixabay", url=str(chosen["url"]), title=", ".join(tags_of(item))[:200],
                              vertical=chosen["height"] > chosen["width"], page_url=page,
                              creator_name=name, creator_url=page, query=editorial,
                              thumb_url=str(chosen.get("thumbnail") or ""),
                              duration=float(item.get("duration") or 0),
                              width=chosen["width"], height=chosen["height"])
                (lane if portrait else reserve).append(video)
        lanes.append(lane + reserve)
    return _interleave(lanes, wanted)


def _interleave(lanes: list[list[Video]], wanted: int) -> list[Video]:
    found: list[Video] = []
    lanes = [list(lane) for lane in lanes]
    while len(found) < wanted and any(lanes):
        for lane in lanes:
            if lane and len(found) < wanted:
                found.append(lane.pop(0))
    return found
