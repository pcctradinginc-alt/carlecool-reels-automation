"""Openverse (owner, 11 Dec): freely licensed photos of the style icons / sports legends.

Openverse indexes Creative Commons images of Flickr, Wikimedia Commons and other
collections. Only CC0, public domain (PDM) and CC BY are used (never SA / NC / ND), only
photos whose title or tags name the person, and only from hosts we can fetch through the
bridge (Flickr static hosts, Wikimedia upload). Each photo becomes a 5 s Ken Burns shot
(wikimedia._ken_burns) and is checked like a Commons photo. Credit line per photo:
"Author / Flickr via Openverse (CC BY 2.0)". No API key (anonymous rate: a few searches).
"""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
from pathlib import Path

import requests

API = "https://api.openverse.org/v1/images/"
LICENCES = "by,cc0,pdm"
HOSTS = (".staticflickr.com", "upload.wikimedia.org")
MIN_SIDE = 900
MAX_SEARCHES = 6
SEARCHES = 0


def enabled() -> bool:
    return os.getenv("CARLECOOL_OPENVERSE", "on").strip().lower() not in ("off", "0", "false", "no")


def licence_of(item: dict) -> tuple[str, str] | None:
    lic = str(item.get("license") or "").lower()
    ver = str(item.get("license_version") or "")
    url = str(item.get("license_url") or "")
    if lic == "by":
        return f"CC BY {ver}".strip(), url or f"https://creativecommons.org/licenses/by/{ver}/"
    if lic == "cc0":
        return "CC0 1.0", url or "https://creativecommons.org/publicdomain/zero/1.0/"
    if lic == "pdm":
        return "Public Domain Mark", url or "https://creativecommons.org/publicdomain/mark/1.0/"
    return None


def search(name: str, session=None, size: int = 20) -> list[dict]:
    global SEARCHES
    if SEARCHES >= MAX_SEARCHES:
        return []
    SEARCHES += 1
    session = session or requests.Session()
    r = session.get(API, params={"q": f'"{name}"', "license": LICENCES, "page_size": size,
                                 "mature": "false"}, timeout=30,
                    headers={"User-Agent": "carlecool-reels/1.0 (hobby music videos)"})
    if r.status_code != 200:
        print(f"Openverse '{name}': HTTP {r.status_code}, skipped")
        return []
    return list(r.json().get("results") or [])


def _host_ok(url: str) -> bool:
    from urllib.parse import urlparse
    host = (urlparse(url).hostname or "").lower()
    return url.startswith("https://") and any(host == h or (h.startswith(".") and host.endswith(h)) for h in HOSTS)


def item_ok(item: dict, name: str) -> bool:
    from .wikimedia import _name_in
    text = " ".join([str(item.get("title") or "")] + [str(t.get("name") or "") for t in item.get("tags") or []])
    return (licence_of(item) is not None and _host_ok(str(item.get("url") or ""))
            and min(int(item.get("width") or 0), int(item.get("height") or 0)) >= MIN_SIDE
            and _name_in(text, name))


def fetch_people(names, exclude: set[str], workdir: Path, *, run_key: str = "", max_clips: int = 2,
                 session=None) -> list:
    """Checked Ken Burns shots of the named people from Openverse; never raises."""
    if not enabled() or max_clips <= 0:
        return []
    from . import funnel
    from .archives import MIN_MARGIN, frame_margin_custom
    from .stylegate import blocked_words
    from .video import Video
    from .wikimedia import PEOPLE_NEGATIVE, PEOPLE_POSITIVE, PHOTO_SECONDS, _ken_burns, prefer_nineties
    session = session or requests.Session()
    found = []
    for name in list(names or [])[:4]:
        if len(found) >= max_clips:
            break
        try:
            hits = search(name, session)
        except (requests.RequestException, ValueError) as exc:
            print(f"Openverse unavailable: {type(exc).__name__}")
            break
        funnel.note("openverse", "searches")
        funnel.note("openverse", "raw_hits", len(hits))
        items = [h for h in hits if item_ok(h, name)
                 and f"ov-{h.get('id')}" not in exclude]
        shift = int.from_bytes(hashlib.sha256(f"{run_key}|{name}".encode()).digest()[:2], "big") % max(1, len(items))
        for item in prefer_nineties(items[shift:] + items[:shift])[:4]:
            if len(found) >= max_clips:
                break
            cid = "ov-" + re.sub(r"[^A-Za-z0-9_-]+", "", str(item.get("id") or ""))[:40]
            title = str(item.get("title") or name)[:200]
            if blocked_words(Video(cid, "openverse", title=title)):
                funnel.note("openverse", "content_excluded")
                continue
            target = workdir / f"{cid}.mp4"
            try:
                _ken_burns(str(item["url"]), target, f"{run_key}|{cid}", hosts=HOSTS)
                margins = [frame_margin_custom(target, at, PEOPLE_POSITIVE, PEOPLE_NEGATIVE)
                           for at in (0.4, 2.5, PHOTO_SECONDS - 0.6)]
                if not all(m == m and m > 0 for m in margins) or sum(margins) / len(margins) < MIN_MARGIN:
                    print(f"Openverse photo rejected: {title[:50]}")
                    funnel.note("openverse", "content_excluded")
                    target.unlink(missing_ok=True)
                    continue
                lic, lic_url = licence_of(item)
                where = str(item.get("source") or item.get("provider") or "openverse").title()
                who = str(item.get("creator") or "Unknown author")[:80]
                page = str(item.get("foreign_landing_url") or item.get("detail_url") or "")
                found.append(Video(cid, "openverse", path=str(target), title=title,
                                   creator_name=f"{who} / {where} via Openverse ({lic})", creator_url=page,
                                   page_url=page, licence=f"{lic} (via Openverse)", licence_url=lic_url,
                                   query=name, width=1920, height=1440, duration=PHOTO_SECONDS))
                print(f"Openverse photo: {title[:60]} ({lic}, {where})")
                if len(names) > 1:
                    break
            except (requests.RequestException, ValueError, KeyError, OSError, subprocess.SubprocessError) as exc:
                print(f"Openverse photo skipped: {title[:40]}: {type(exc).__name__}")
                funnel.note("openverse", "download_errors")
    return found
