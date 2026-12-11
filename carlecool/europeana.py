"""Europeana as a footage source (owner, 1 Dec: "Europeana integrieren – ich habe einen API-Key").

* Search API: GET https://api.europeana.eu/record/v2/search.json?wskey=…&query=…
  &qf=TYPE:VIDEO&reusability=open&media=true (key: EUROPEANA_API_KEY; without it the
  source is skipped). Typical hits: digitised newsreels and amateur films of European
  archives (e.g. Open Beelden / Polygoon, public domain mark) with a direct MP4.
* Licence: ONLY Public Domain Mark, CC0 and CC BY (checked on the item's `rights`);
  CC BY-SA, NonCommercial, NoDerivatives, "In Copyright" are never used. The licence,
  the providing institution and the item page are stored per clip (licences.proof) and
  credited in the caption.
* Same safety as the other archives: title word gate (no war, politics, accidents …,
  military only with a clear homecoming phrase — nara._blocked_title), CLIP content gate on
  the best 9 s window and every frame of the cut; at most a few API calls per run.
Never raises.
"""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from urllib.parse import urlparse

import requests

API = "https://api.europeana.eu/record/v2/search.json"
MAX_CALLS = 6
MAX_BYTES = 200_000_000
RIGHTS = {
    "http://creativecommons.org/publicdomain/mark/1.0/": ("Public Domain Mark (Europeana)",
                                                          "https://creativecommons.org/publicdomain/mark/1.0/"),
    "http://creativecommons.org/publicdomain/zero/1.0/": ("CC0 (Europeana)",
                                                          "https://creativecommons.org/publicdomain/zero/1.0/"),
    "http://creativecommons.org/licenses/by/4.0/": ("CC BY 4.0 (Europeana)", "https://creativecommons.org/licenses/by/4.0/"),
    "http://creativecommons.org/licenses/by/3.0/": ("CC BY 3.0 (Europeana)", "https://creativecommons.org/licenses/by/3.0/"),
}
NEGATIVE = ("a title card with large text", "a person talking to the camera", "soldiers in combat or with weapons",
            "a politician giving a speech", "a crowd at a political rally", "a black or blank screen",
            "a man as the main subject of the picture", "a couple kissing", "a child or a small kid")
CALLS = 0


def api_key() -> str:
    return os.getenv("EUROPEANA_API_KEY", "").strip()


def licence_of(rights: str) -> tuple[str, str] | None:
    r = (rights or "").strip().replace("https://", "http://")
    r = r if r.endswith("/") else r + "/"
    return RIGHTS.get(r)


def search(query: str, session, rows: int = 20) -> list[dict]:
    global CALLS
    if CALLS >= MAX_CALLS or not api_key():
        return []
    CALLS += 1
    r = session.get(API, params={"wskey": api_key(), "query": query, "qf": "TYPE:VIDEO", "reusability": "open",
                                 "media": "true", "rows": rows, "profile": "rich"}, timeout=30)
    if r.status_code in (401, 403, 429):
        print(f"Europeana API refused ({r.status_code}); source skipped for this run")
        CALLS = MAX_CALLS
        return []
    r.raise_for_status()
    return list((r.json() or {}).get("items") or [])


def item_ok(item: dict, allow=()) -> bool:
    from .nara import _blocked_title
    title = " ".join(item.get("title") or [])[:300]
    rights = (item.get("rights") or [""])[0]
    url = (item.get("edmIsShownBy") or [""])[0]
    return (bool(title) and licence_of(rights) is not None and not _blocked_title(title, allow)
            and url.lower().split("?")[0].endswith(".mp4") and urlparse(url).scheme in ("http", "https"))


def media_url(item: dict) -> str:
    url = (item.get("edmIsShownBy") or [""])[0]
    return "https://" + url[len("http://"):] if url.startswith("http://") else url


def credit_of(item: dict) -> str:
    who = (item.get("dataProvider") or item.get("provider") or ["Europeana"])[0]
    return str(who).strip()[:80] or "Europeana"


def _download(url: str, target: Path, session) -> Path:
    if urlparse(url).scheme != "https":
        raise ValueError("Europeana media must be https")
    target.parent.mkdir(parents=True, exist_ok=True)
    size = 0
    with session.get(url, stream=True, timeout=(10, 90), allow_redirects=True) as r:
        r.raise_for_status()
        with target.open("wb") as out:
            for chunk in r.iter_content(1 << 20):
                size += len(chunk)
                if size > MAX_BYTES:
                    raise ValueError("Europeana file too large")
                out.write(chunk)
    return target


def fetch_europeana(words, exclude: set[str], workdir: Path, *, run_key: str = "", max_clips: int = 1,
                    allow=(), positive=None, session=None, years=()) -> list:
    """Checked 9 s segments of PD / CC0 / CC BY Europeana films; never raises."""
    if not api_key() or max_clips <= 0:
        return []
    from . import archives
    from .video import Video
    session = session or requests.Session()
    found = []
    for query in list(words or [])[:3]:
        if len(found) >= max_clips:
            break
        try:
            items = [i for i in search(query, session) if item_ok(i, allow)
                     and archives.in_years(i.get("year"), years)]
            from . import funnel
            funnel.note("europeana", "searches")
            funnel.note("europeana", "raw_hits", len(items))
        except (requests.RequestException, ValueError) as exc:
            print(f"Europeana search '{query}' unavailable: {type(exc).__name__}")
            continue
        gate = f"europeana_{re.sub(r'[^a-z0-9]+', '_', query.lower())}"
        archives.POSITIVE.setdefault(gate, tuple(positive or (f"an old film of {query}", f"a vintage film of {query}")))
        archives.NEGATIVE.setdefault(gate, NEGATIVE)
        for item in items[:4]:
            if len(found) >= max_clips:
                break
            cid = "eu-" + re.sub(r"[^A-Za-z0-9_-]+", "_", str(item.get("id") or ""))[-60:]
            if cid in exclude:
                continue
            try:
                raw = _download(media_url(item), workdir / f"raw_{len(found)}.mp4", session)
                duration, _w, _h = archives.remote_info(str(raw))
                at, margin = (archives.best_offset(str(raw), duration, gate, f"{run_key}|{cid}")
                              if duration >= archives.SEGMENT_SECONDS + 2 else (None, -1.0))
                if at is None:
                    print(f"Europeana clip rejected by content check: {cid} ({margin})")
                    funnel.note("europeana", "content_excluded")
                    raw.unlink(missing_ok=True)
                    continue
                path = workdir / f"europeana_{len(found):02d}.mp4"
                subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{at:.2f}", "-i", str(raw),
                                "-t", f"{archives.SEGMENT_SECONDS:.2f}", "-an", "-c:v", "libx264", "-preset",
                                "veryfast", "-crf", "16", "-pix_fmt", "yuv420p", str(path)],
                               check=True, capture_output=True, timeout=180)
                raw.unlink(missing_ok=True)
                if not archives.segment_ok(path, gate):
                    print(f"Europeana clip rejected after cut (mixed content): {cid}")
                    funnel.note("europeana", "content_excluded")
                    path.unlink(missing_ok=True)
                    continue
                lic, lic_url = licence_of((item.get("rights") or [""])[0])
                page = str(item.get("guid") or f"https://www.europeana.eu/item{item.get('id')}")
                title = " ".join(item.get("title") or [])[:200]
                found.append(Video(cid, "europeana", path=str(path), title=title, creator_name=credit_of(item),
                                   creator_url=page, query=query, page_url=page, licence=lic, licence_url=lic_url,
                                   duration=archives.SEGMENT_SECONDS))
                exclude.add(cid)
                print(f"Europeana clip: {cid} '{title[:50]}' ({lic}, {credit_of(item)}) @ {at:.0f}s")
            except (requests.RequestException, ValueError, KeyError, OSError, subprocess.SubprocessError) as exc:
                print(f"Europeana clip skipped: {cid}: {type(exc).__name__}")
                funnel.note("europeana", "download_errors")
    print(f"Europeana: {len(found)} clips, {CALLS} API calls")
    return found
