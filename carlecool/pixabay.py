"""Pixabay videos: an additional free stock source (owner, 4 Dec).

Pixabay Content License: free for commercial use, no attribution required; the caption
still names the source ("Video by <user> from Pixabay"), as the API terms ask that users
are shown where the videos come from. API limits: 100 requests per 60 s; one Reel uses at
most MAX_REQUESTS. Clips are downloaded (never hotlinked) and pass the same word, CLIP,
licence and quarantine gates as every other source.
Active only when the PIXABAY_API_KEY secret is set.
"""
from __future__ import annotations

import os
from urllib.parse import urlparse

import requests

from .video import Video, query_ladder

API = "https://pixabay.com/api/videos/"
MAX_REQUESTS = 6
SIZES = ("large", "medium", "small")


def configured() -> bool:
    return bool(os.getenv("PIXABAY_API_KEY", "").strip())


def _best_file(videos: dict, *, landscape: bool = False) -> dict | None:
    """Portrait rendition closest to 1080x1920 (no < 720p, prefer not to download 4K)."""
    usable = []
    for size in SIZES:
        f = (videos or {}).get(size) or {}
        try:
            w, h = int(f.get("width") or 0), int(f.get("height") or 0)
        except (TypeError, ValueError):
            continue
        url = str(f.get("url") or "")
        if urlparse(url).scheme != "https":
            continue
        ok = (w > h and h >= 720) if landscape else (h > w and h >= 1280)
        if ok:
            usable.append((abs((w if landscape else h) - 1920), -h, f))
    return min(usable, key=lambda x: (x[0], x[1]))[2] if usable else None


def _credit(item: dict) -> tuple[str, str]:
    name = str(item.get("user") or "").strip()[:100]
    uid = str(item.get("user_id") or "").strip()
    if not name or not uid.isdigit():
        return name, ""
    return name, f"https://pixabay.com/users/{name}-{uid}/"


def _page(item: dict) -> str:
    url = str(item.get("pageURL") or "")
    parsed = urlparse(url)
    return url if parsed.scheme == "https" and parsed.hostname in ("pixabay.com", "www.pixabay.com") else ""


def search_pixabay(key: str, keywords: list[str], recent: set[str], *, session=None,
                   per_query: int = 50, per_lane_minimum: int = 6, wanted: int = 18) -> list[Video]:
    """Portrait search per lane: full phrase, then its core words (at most MAX_REQUESTS)."""
    if not key:
        return []
    session = session or requests.Session()
    from .video import allow_landscape
    seen: set[str] = set()
    lanes: list[list[Video]] = []
    requests_made = 0
    stopped = False
    for editorial in keywords[:6]:
        if stopped:
            break
        lane: list[Video] = []
        ladder = query_ladder(editorial)
        attempts = [(q, False) for q in ladder[:2]] + ([(ladder[0], True)] if allow_landscape() and ladder else [])
        for attempt, (query, landscape) in enumerate(attempts):
            if attempt and not landscape and len(lane) >= per_lane_minimum:
                continue
            if requests_made >= MAX_REQUESTS:
                stopped = True
                break
            requests_made += 1
            try:
                r = session.get(API, timeout=30, params={"key": key, "q": query[:100], "video_type": "film",
                                                          "safesearch": "true", "per_page": per_query})
                r.raise_for_status()
                hits = r.json().get("hits", [])
            except (requests.RequestException, ValueError) as exc:
                print(f"Pixabay unavailable ({type(exc).__name__}); retaining earlier candidates")
                stopped = True
                break
            print(f"Pixabay '{query}': {len(hits)} hits")
            for item in hits:
                vid = f"pb-{item.get('id')}"
                if not item.get("id") or vid in seen or vid in recent:
                    continue
                best = _best_file(item.get("videos") or {}, landscape=landscape)
                page = _page(item)
                if best is None or not page:
                    continue
                seen.add(vid)
                name, url = _credit(item)
                tags = tuple(t.strip() for t in str(item.get("tags") or "").split(",") if t.strip())
                lane.append(Video(vid, "pixabay", url=str(best["url"]), title=" ".join(tags) or page,
                                  vertical=int(best.get("height") or 0) > int(best.get("width") or 0),
                                  page_url=page, creator_name=name, creator_url=url, query=editorial,
                                  thumb_url=str(best.get("thumbnail") or ""), tags=tags,
                                  duration=float(item.get("duration") or 0),
                                  width=int(best.get("width") or 0), height=int(best.get("height") or 0)))
        lanes.append(lane)
    found: list[Video] = []
    while len(found) < wanted and any(lanes):
        lanes = [lane for lane in lanes if lane]
        for lane in lanes:
            if lane and len(found) < wanted:
                found.append(lane.pop(0))
    return found
