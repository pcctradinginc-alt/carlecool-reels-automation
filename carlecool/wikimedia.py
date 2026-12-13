"""Wikimedia Commons: extra free footage and FSA/OWI Kodachrome photos.

* Category-based (not free text): curated categories per style / role.
* Licence gate: Public domain / CC0 / CC BY only. CC BY-SA (share-alike would bind the
  whole Reel), NC and ND are rejected, as is any file with a "Restrictions" notice
  (personality rights, trademarks, insignia …).
* Quality gate: ≥ 720 px tall, OpenCLIP content check on several frames (same gate as
  archives.py), low-res footage is shown framed by the renderer.
* Photos (FSA/OWI 1939–44 Kodachromes, public domain) become slow Ken-Burns shots.
* Polite API use: one request per category, pauses, Retry-After on HTTP 429, then skip.
  User-Agent from WIKIMEDIA_USER_AGENT (Wikimedia asks for a contact); a generic default
  without personal data is used otherwise and may be throttled.
CC BY credits ("<artist> / Wikimedia Commons, CC BY x.0") go into the caption.
"""
from __future__ import annotations

import hashlib
import html
import os
from pathlib import Path
import re
import subprocess
import time
from urllib.parse import urlparse

import requests

from .video import Video

API = "https://commons.wikimedia.org/w/api.php"
MEDIA_HOST = "upload.wikimedia.org"
# Scaled photos (iiurlwidth) are served from thumb.wikimedia.org since late 2026.
THUMB_HOSTS = (MEDIA_HOST, "thumb.wikimedia.org")
DEFAULT_UA = "ReelBuilder/1.0 (automated short-video montage; python-requests)"
SEGMENT_SECONDS = 7.0
# Videos are fetched ONCE in full (one request) and cut locally: many small range
# requests per file got HTTP 429 from upload.wikimedia.org even with a contact UA
# (run 44899530106). Large files (long documentaries) are skipped instead.
MAX_VIDEO_BYTES = 120 * 1024 * 1024
PHOTO_SECONDS = 5.0

CATEGORIES = {
    # Reel #46: "Videos of horses" brought Slovenian horses → Lana: US Kodachromes, and
    # sunsets only when the title names a US place (US_ONLY below).
    "lana": [("Color photographs from the Farm Security Administration", "photo"),
             ("Time-lapse videos of sunsets", "video")],
    "rubin": [("Time-lapse videos of sunsets", "video")],
    "skater": [("Videos of skateboarding", "video")],
}
POSITIVE = {
    "lana": ("a vintage color photo of an american highway, car, diner or small town",
             "a horse in an open landscape", "a sunset over a calm landscape"),
    "rubin": ("a calm sunset over the sea or a landscape", "a quiet natural landscape"),
    "skater": ("a skateboarder riding a skateboard, face not visible",
               "feet on a skateboard on asphalt"),
}
SENSITIVE = ("how ", "explained", " vs ", " vs. ", "lost to", "review", "tutorial", "unboxing", "trailer",  # explainers / ads (6 Dec: "How Sony's Betamax lost to JVC's VHS")
             "assassinat", "motorcade", "dallas", "slave", "lynch", "klan", "segregat", "internment", "camp", "relief client",
             "borrower", "sharecropper", "migrant", "poverty", "destitute", "jail", "funeral",
             # 6 Dec (persons build 47685447969): Biden's eulogy for Ethel Kennedy, the Queen's
             # speech, Trudeau's tribute, a presidential portrait, a First Lady state visit
             "eulogy", "tribute", "memorial", "minister", "parliament", "ceremony", "speech", "remarks",
             "president", "curator", "portrait", "senate", "congress", "state visit", "visit to",
             "biden", "obama", "trump", "trudeau", "ambassador", "embassy",
             # real, identifiable people of the 1940s in a promotional Reel: no children,
             # no strip/burlesque shows, no ethnic labels from period captions
             "girlie", "burlesque", "strip", "nude", "child", "children", "boy", "girl",
             "baby", "school", "african american", "colored", "mexican", "chinese",
             "japanese", "jewish", "native american", "hispanic", "spanish-american",
             # animal welfare / hunting films sit in the horse and animal categories
             "slaughter", "dominion", "documentary", "feral", "hunt", "abuse", "rodeo")
NEGATIVE = ("a portrait of a person looking at the camera", "a document, map or text",
            "a black and white photo", "a logo or graphic", "a black or blank screen",
            "a crowd at an event", "a car crash or an accident")


# Categories without a country: a file is used only when its title names a US place.
US_ONLY = ("Time-lapse videos of sunsets",)
US_PLACES = ("usa", "u.s.", "united states", "california", "yosemite", "arizona",
             "nevada", "utah", "texas", "florida", "new york", "hawaii", "oregon", "washington",
             "colorado", "montana", "wyoming", "new mexico", "louisiana", "georgia", "carolina",
             "maine", "massachusetts", "michigan", "illinois", "chicago", "los angeles",
             "san francisco", "san diego", "malibu", "miami", "las vegas", "seattle", "boston",
             "grand canyon", "route 66", "big sur", "monument valley", "death valley", "cape cod",
             "nantucket", "hamptons", "key west", "santa monica", "venice beach", "half dome")


def in_usa(title: str) -> bool:
    text = " " + re.sub(r"[^a-z0-9.]+", " ", str(title or "").lower()) + " "
    text = text.replace(" ca ", " california ")  # "Yosemite CA 2023 …"
    return any(" " + p + " " in text or (" " + p) in text and p.endswith(".") for p in US_PLACES)


def enabled() -> bool:
    return os.getenv("CARLECOOL_WIKIMEDIA", "true").strip().lower() in ("true", "1", "yes", "on")


def user_agent() -> str:
    return os.getenv("WIKIMEDIA_USER_AGENT", "").strip() or DEFAULT_UA


def _session(session=None):
    session = session or requests.Session()
    session.headers["User-Agent"] = user_agent()
    return session


def license_ok(name: str, restrictions: str) -> bool:
    low = (name or "").strip().lower()
    if restrictions and restrictions.strip():
        return False
    if any(tag in low.replace("-", " ").split() for tag in ("sa", "nc", "nd")):
        return False
    return (low.startswith(("public domain", "cc0", "pd")) or low.startswith("cc by"))


def _text(value) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", str(value or "")))).strip()


def category_files(category: str, *, session=None, limit: int = 60, pause: float = 1.5) -> list[dict]:
    """Files of one category with licence, size and URLs; [] when throttled/unavailable."""
    session = _session(session)
    params = {"action": "query", "generator": "categorymembers", "gcmtitle": f"Category:{category}",
              "gcmtype": "file", "gcmlimit": limit, "prop": "imageinfo",
              "iiprop": "size|mime|extmetadata|url", "iiurlwidth": 1920,
              "iiextmetadatafilter": "LicenseShortName|LicenseUrl|Restrictions|Artist",
              "format": "json", "maxlag": 5}
    for attempt in range(2):
        time.sleep(pause)
        r = session.get(API, params=params, timeout=30)
        if r.status_code == 429 and attempt == 0:
            time.sleep(min(30.0, float(r.headers.get("Retry-After") or 10)))
            continue
        if r.status_code != 200:
            print(f"Wikimedia '{category}': HTTP {r.status_code}, skipped")
            return []
        break
    try:
        pages = r.json().get("query", {}).get("pages", {}).values()
    except ValueError:
        return []
    out = []
    for page in pages:
        info = (page.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata") or {}
        lic = _text((meta.get("LicenseShortName") or {}).get("value"))
        restr = _text((meta.get("Restrictions") or {}).get("value"))
        url = str(info.get("url") or "")
        if not license_ok(lic, restr) or urlparse(url).hostname != MEDIA_HOST:
            continue
        # Historical captions (e.g. 1940s FSA) can contain slurs or depict real people
        # in sensitive contexts — never use those in promotional Reels.
        from .archives import PRELINGER_EXCLUDE, _blocked
        if _blocked(str(page.get("title", "")).lower(), PRELINGER_EXCLUDE + SENSITIVE):
            continue
        out.append({"id": "wm-" + hashlib.sha1(page.get("title", "").encode()).hexdigest()[:12],
                    "title": str(page.get("title", ""))[5:120], "license": lic,
                    "license_url": _text((meta.get("LicenseUrl") or {}).get("value"))[:200],
                    "artist": _text((meta.get("Artist") or {}).get("value"))[:80],
                    "page": str(info.get("descriptionurl") or ""), "url": url,
                    "thumb": str(info.get("thumburl") or ""), "mime": str(info.get("mime") or ""),
                    "width": int(info.get("width") or 0), "height": int(info.get("height") or 0),
                    "bytes": int(info.get("size") or 0)})
    return out


def artist_name(raw: str) -> str:
    """Readable author for the caption: a bare URL becomes its account name
    ("https://www.youtube.com/user/93galas" → "93galas"); other links are dropped."""
    text = (raw or "").strip()
    url = re.fullmatch(r"https?://\S+", text)
    if url:
        parts = [p for p in urlparse(text).path.split("/") if p and p not in ("user", "channel", "c", "wiki")]
        return parts[-1][:60] if parts else ""
    return re.sub(r"\s*https?://\S+", "", text).strip(" ,;/")[:80]


def credit_line(item: dict) -> str:
    if item["license"].lower().startswith("cc by"):
        who = artist_name(item["artist"]) or "Unknown author"
        return f"{who} / Wikimedia Commons ({item['license']})"
    return "Wikimedia Commons (public domain)"


def download_video(item: dict, destination: Path, *, session=None) -> Path:
    """Whole file in a single streamed GET (≤ MAX_VIDEO_BYTES); one polite retry on 429."""
    url = str(item["url"])
    if urlparse(url).scheme != "https" or urlparse(url).hostname != MEDIA_HOST:
        raise ValueError("Unexpected Wikimedia media host")
    if not 0 < int(item.get("bytes") or 0) <= MAX_VIDEO_BYTES:
        raise ValueError("Video too large or size unknown")
    session = _session(session)
    destination.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(2):
        r = session.get(url, stream=True, timeout=(15, 120), allow_redirects=True)
        try:
            if r.status_code == 429 and attempt == 0:
                wait = min(30.0, float(r.headers.get("Retry-After") or 15))
                print(f"Wikimedia media throttled (429); waiting {wait:.0f}s once")
                time.sleep(wait)
                continue
            if r.status_code != 200:
                raise ValueError(f"Wikimedia media HTTP {r.status_code}")
            final = (urlparse(r.url).hostname or "").lower()
            if not (final == "wikimedia.org" or final.endswith(".wikimedia.org")):
                raise ValueError("Wikimedia redirect to a foreign host")
            total = 0
            with open(destination, "wb") as fh:
                for chunk in r.iter_content(1024 * 1024):
                    total += len(chunk)
                    if total > MAX_VIDEO_BYTES:
                        raise ValueError("Video larger than announced")
                    fh.write(chunk)
            return destination
        finally:
            r.close()
    raise ValueError("Wikimedia media throttled (429)")


def _cut_local(source: Path, start: float, destination: Path, seconds: float) -> Path:
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{start:.2f}", "-i", str(source),
                    "-t", f"{seconds:.2f}", "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
                    "-pix_fmt", "yuv420p", str(destination)], check=True, capture_output=True, timeout=180)
    if destination.stat().st_size < 10_000:
        raise ValueError("Segment too small")
    return destination


def _ken_burns(image_url: str, destination: Path, key: str, hosts=THUMB_HOSTS) -> Path:
    """Slow zoom (and gentle drift) over a still photo: 5 s, 24 fps, 1920 px wide."""
    host = urlparse(image_url).hostname or ""
    if not (host in hosts or any(h.startswith(".") and host.endswith(h) for h in hosts)):
        raise ValueError("Unexpected Wikimedia image host")
    zoom_in = int(hashlib.sha256(key.encode()).digest()[0]) % 2 == 0
    frames = int(PHOTO_SECONDS * 24)
    z = "min(1+0.0011*on,1.13)" if zoom_in else "max(1.13-0.0011*on,1.0)"
    destination.parent.mkdir(parents=True, exist_ok=True)
    from .httpbridge import local_url
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", local_url(str(image_url), user_agent()), "-vf",
                    f"scale=3840:-2,zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
                    f":d={frames}:s=1920x1440:fps=24,format=yuv420p",
                    "-frames:v", str(frames), "-c:v", "libx264", "-crf", "16", "-preset", "veryfast",
                    str(destination)], check=True, capture_output=True, timeout=180)
    return destination


def fetch_wikimedia(role: str, exclude: set[str], workdir: Path, *, run_key: str = "",
                    max_clips: int = 2, attempts: int = 6, session=None) -> list[Video]:
    """Checked Commons clips for a style ("lana", "rubin") or role ("skater"); never raises."""
    if not enabled() or role not in CATEGORIES:
        return []
    from .archives import MIN_MARGIN, remote_info
    from .archives import frame_margin_custom, sample_best
    session = _session(session)
    pool: list[tuple[dict, str]] = []
    try:
        for category, kind in CATEGORIES[role]:
            pool += [(item, kind) for item in category_files(category, session=session)
                     if item["id"] not in exclude
                     and (category not in US_ONLY or in_usa(item["title"]))]
    except (requests.RequestException, ValueError) as exc:
        print(f"Wikimedia unavailable: {type(exc).__name__}")
        return []
    if not pool:
        return []
    shift = int.from_bytes(hashlib.sha256(f"{run_key}|{role}".encode()).digest()[:2], "big") % len(pool)
    pool = pool[shift:] + pool[:shift]
    positive, negative = POSITIVE[role], NEGATIVE
    found: list[Video] = []
    for item, kind in pool:  # unusable items (size, resolution) are skipped without a request
        if len(found) >= max_clips or attempts <= 0:
            break
        try:
            target = workdir / f"wm_{role}_{len(found):02d}.mp4"
            if kind == "photo":
                if not item["thumb"] or min(item["width"], item["height"]) < 900:
                    continue
                attempts -= 1
                _ken_burns(item["thumb"], target, f"{run_key}|{item['id']}")
            else:
                if (not item["mime"].startswith("video/") or item["height"] < 720
                        or not 0 < item.get("bytes", 0) <= MAX_VIDEO_BYTES):
                    continue
                attempts -= 1
                suffix = Path(urlparse(item["url"]).path).suffix.lower()[:6] or ".webm"
                local = download_video(item, workdir / f"wm_src_{role}{suffix}", session=session)
                try:
                    duration, _w, _h = remote_info(str(local))
                    if duration < SEGMENT_SECONDS + 2:
                        continue
                    start, margin = sample_best(str(local), duration, positive, negative,
                                                f"{run_key}|{item['id']}", SEGMENT_SECONDS)
                    if start is None:
                        print(f"Wikimedia clip rejected by content check: {item['title'][:50]} ({margin})")
                        continue
                    _cut_local(local, start, target, SEGMENT_SECONDS)
                finally:
                    local.unlink(missing_ok=True)
            margins = [frame_margin_custom(target, at, positive, negative)
                       for at in (0.4, 2.5, (PHOTO_SECONDS if kind == "photo" else SEGMENT_SECONDS) - 0.6)]
            if not all(m == m and m > 0 for m in margins) or sum(margins) / len(margins) < MIN_MARGIN:
                print(f"Wikimedia clip rejected after cut: {item['title'][:50]}")
                target.unlink(missing_ok=True)
                continue
            found.append(Video(item["id"], "wikimedia", path=str(target), title=item["title"],
                               creator_name=credit_line(item), creator_url=item["page"], page_url=item["page"],
                               licence=f"{item['license']} (Wikimedia Commons)",
                               licence_url=item.get("license_url") or item["page"],
                               query=f"wikimedia:{role}",
                               duration=PHOTO_SECONDS if kind == "photo" else SEGMENT_SECONDS))
            print(f"Wikimedia {kind}: {item['title'][:60]} ({item['license']})")
        except (requests.RequestException, ValueError, KeyError, OSError, subprocess.SubprocessError) as exc:
            print(f"Wikimedia clip skipped: {item.get('title', '')[:40]}: {type(exc).__name__}: {str(exc)[:140]}"
                  + ("" if os.getenv("WIKIMEDIA_USER_AGENT") else
                     " (tip: set WIKIMEDIA_USER_AGENT with a contact; Wikimedia throttles anonymous clients)"))
    return found


# ---------------------------------------------------------------- theme search (28 Nov)
# Owner goal: maximally professional Reels without costs. Commons holds many freely
# licensed videos (PD / CC0 / CC BY only — never SA / NC / ND). Searching with the
# theme's own words ("skateboarding", "basketball", "sailing", "piano") adds on-brief
# material for the library and for thin Reels.

def search_files(query: str, *, session=None, limit: int = 30, pause: float = 1.5,
                 filetype: str = "video") -> list[dict]:
    """Files (videos, or photos with filetype="bitmap") whose title / description matches
    `query` (same fields as category_files)."""
    session = _session(session)
    params = {"action": "query", "generator": "search", "gsrsearch": f"{query} filetype:{filetype}",
              "gsrnamespace": 6, "gsrlimit": limit, "prop": "imageinfo",
              "iiprop": "size|mime|extmetadata|url", "iiurlwidth": 1920,
              "iiextmetadatafilter": "LicenseShortName|LicenseUrl|Restrictions|Artist",
              "format": "json", "maxlag": 5}
    time.sleep(pause)
    r = session.get(API, params=params, timeout=30)
    if r.status_code != 200:
        print(f"Wikimedia search '{query}': HTTP {r.status_code}, skipped")
        return []
    try:
        pages = r.json().get("query", {}).get("pages", {}).values()
    except ValueError:
        return []
    from .archives import PRELINGER_EXCLUDE, _blocked
    out = []
    for page in pages:
        info = (page.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata") or {}
        lic = _text((meta.get("LicenseShortName") or {}).get("value"))
        restr = _text((meta.get("Restrictions") or {}).get("value"))
        url = str(info.get("url") or "")
        title = str(page.get("title", ""))
        if not license_ok(lic, restr) or urlparse(url).hostname != MEDIA_HOST:
            continue
        if _blocked(title.lower(), PRELINGER_EXCLUDE + SENSITIVE):
            continue
        out.append({"id": "wm-" + hashlib.sha1(title.encode()).hexdigest()[:12], "title": title[5:120],
                    "license": lic, "license_url": _text((meta.get("LicenseUrl") or {}).get("value"))[:200],
                    "artist": _text((meta.get("Artist") or {}).get("value"))[:80],
                    "page": str(info.get("descriptionurl") or ""), "url": url,
                    "thumb": str(info.get("thumburl") or ""), "mime": str(info.get("mime") or ""),
                    "width": int(info.get("width") or 0), "height": int(info.get("height") or 0),
                    "bytes": int(info.get("size") or 0)})
    return out


# ---------------------------------------------------------------- people photos (owner, 11 Dec)
# Freely licensed VIDEO of celebrities is rare; CC photos are plentiful (Senna, Agassi, Jordan,
# Kate Moss …). A slow Ken Burns zoom over the photo works like a moving shot in the Reel.
PEOPLE_POSITIVE = ("a photo of a person", "a portrait photo of a famous person",
                   "an athlete during a sports event", "a candid photo of a celebrity")
PEOPLE_NEGATIVE = ("a document, map or text", "a logo or graphic", "a poster or a magazine cover with text",
                   "a signature or an autograph", "a statue or a painting", "a crowd seen from far away",
                   "a grave or a memorial", "a car crash or an accident")


def _name_in(title: str, name: str) -> bool:
    norm = lambda t: " " + " ".join("".join(c if c.isalnum() else " " for c in t.lower()).split()) + " "
    parts = [p for p in norm(name).split() if len(p) > 2 and p not in ("jr",)]
    t = norm(title)
    return bool(parts) and all(f" {p} " in t for p in parts[-2:])


def prefer_nineties(items):
    """Stable order within each period. A year in the title is a hint, not a capture date."""
    return sorted(items, key=lambda item: not re.search(r"(?<![0-9])199[0-9](?![0-9])", str(item.get("title") or "")))


def category_people(name: str, *, session=None, subcats: int = 3) -> list[dict]:
    """Files of the person's own Commons category ("Category:Ayrton Senna") and of a few of
    its subcategories — membership identifies the person, the file name need not."""
    title = name.strip().replace(" ", "_")
    items = category_files(title, session=session, limit=80)
    if subcats:
        try:
            session = _session(session)
            r = session.get(API, params={"action": "query", "list": "categorymembers",
                                         "cmtitle": f"Category:{title}", "cmtype": "subcat", "cmlimit": 20,
                                         "format": "json"}, timeout=30)
            subs = [m["title"].split(":", 1)[1] for m in (r.json().get("query") or {}).get("categorymembers") or []]
        except (requests.RequestException, ValueError, KeyError):
            subs = []
        for sub in subs[:subcats]:
            items += category_files(sub, session=session, limit=40)
    return items


def fetch_people_photos(names, exclude: set[str], workdir: Path, *, run_key: str = "", max_clips: int = 2,
                        attempts: int = 6, session=None) -> list[Video]:
    """CC / PD photos of the named people (file title names them), as 5 s Ken Burns shots."""
    if not enabled() or max_clips <= 0:
        return []
    from .archives import MIN_MARGIN, frame_margin_custom
    from .stylegate import blocked_words
    from . import funnel
    session = _session(session)
    found: list[Video] = []
    for name in list(names or [])[:4]:
        if len(found) >= max_clips or attempts <= 0:
            break
        try:
            # owner, 11 Dec: the person's own category first (more photos), then the text search
            items = [i for i in category_people(name, session=session)
                     if i["id"] not in exclude and _name_in(i["title"], name)]
            seen_ids = {i["id"] for i in items}
            items += [i for i in search_files(f'"{name}"', session=session, filetype="bitmap")
                      if i["id"] not in exclude and i["id"] not in seen_ids and _name_in(i["title"], name)]
        except (requests.RequestException, ValueError) as exc:
            print(f"Wikimedia photo search unavailable: {type(exc).__name__}")
            break
        funnel.note("wikimedia", "searches")
        funnel.note("wikimedia", "raw_hits", len(items))
        shift = int.from_bytes(hashlib.sha256(f"{run_key}|{name}".encode()).digest()[:2], "big") % max(1, len(items))
        items = prefer_nineties(items[shift:] + items[:shift])
        budget = min(attempts, 3) if len(names) > 1 else attempts
        for item in items:
            if len(found) >= max_clips or budget <= 0:
                break
            if (not item["thumb"] or min(item["width"], item["height"]) < 900
                    or not item["mime"].startswith("image/") or item["mime"] == "image/svg+xml"
                    or blocked_words(Video(item["id"], "wikimedia", title=item["title"]))):
                continue
            budget -= 1
            attempts -= 1
            target = workdir / f"wm_photo_{len(found):02d}.mp4"
            try:
                _ken_burns(item["thumb"], target, f"{run_key}|{item['id']}")
                margins = [frame_margin_custom(target, at, PEOPLE_POSITIVE, PEOPLE_NEGATIVE)
                           for at in (0.4, 2.5, PHOTO_SECONDS - 0.6)]
                if not all(m == m and m > 0 for m in margins) or sum(margins) / len(margins) < MIN_MARGIN:
                    print(f"Wikimedia photo rejected: {item['title'][:50]}")
                    funnel.note("wikimedia", "content_excluded")
                    target.unlink(missing_ok=True)
                    continue
                found.append(Video(item["id"], "wikimedia", path=str(target), title=item["title"],
                                   creator_name=credit_line(item), creator_url=item["page"], page_url=item["page"],
                                   licence=f"{item['license']} (Wikimedia Commons)",
                                   licence_url=item.get("license_url") or item["page"], query=name,
                                   width=1920, height=1440, duration=PHOTO_SECONDS))
                print(f"Wikimedia photo: {item['title'][:60]} ({item['license']})")
                if len(names) > 1:
                    break
            except (requests.RequestException, ValueError, KeyError, OSError, subprocess.SubprocessError) as exc:
                print(f"Wikimedia photo skipped: {item.get('title', '')[:40]}: {type(exc).__name__}")
                funnel.note("wikimedia", "download_errors")
    return found


def fetch_theme(words: list[str], exclude: set[str], workdir: Path, *, night: bool = False,
                run_key: str = "", max_clips: int = 3, attempts: int = 6, session=None,
                people: bool = False) -> list[Video]:
    """Checked Commons video segments for a theme's words; never raises."""
    if not enabled() or max_clips <= 0:
        return []
    from .archives import MIN_MARGIN, remote_info, frame_margin_custom, sample_best
    from .stylegate import blocked_words
    session = _session(session)
    found: list[Video] = []
    mood = ("at night with city lights", ) if night else ("in warm natural light", )
    for word in words[:4]:
        if len(found) >= max_clips or attempts <= 0:
            break
        try:
            items = [i for i in search_files(f'"{word}"' if people else word, session=session)
                     if i["id"] not in exclude and (not people or _name_in(i["title"], word))]
            if people:  # owner, 11 Dec: videos of the person's own Commons category as well
                have = {i["id"] for i in items}
                items += [i for i in category_people(word, session=session, subcats=2)
                          if i["mime"].startswith("video/") and i["id"] not in exclude and i["id"] not in have
                          and _name_in(i["title"], word)]
                items = prefer_nineties(items)
            from . import funnel
            funnel.note("wikimedia", "searches")
            funnel.note("wikimedia", "raw_hits", len(items))
        except (requests.RequestException, ValueError) as exc:
            print(f"Wikimedia search unavailable: {type(exc).__name__}")
            break
        positive = (f"a photo of {word}", f"a photo of {word} {mood[0]}")
        base = tuple(n for n in NEGATIVE if not people or n not in (  # icons: B&W and portraits are the look
            "a portrait of a person looking at the camera", "a black and white photo"))
        negative = base + ("a crowd at a public event", "a title card with text",
                               # 28 Nov e2e test: a NASA night-lights world map passed as "city lights"
                               "a world map or a satellite image", "an infographic or a chart with labels",
                               "shaky amateur phone footage")
        budget = min(attempts, 3) if people and len(words) > 1 else attempts
        for item in items:
            if len(found) >= max_clips or budget <= 0:
                break
            if (not item["mime"].startswith("video/") or min(item["height"], item["width"]) < 1080
                    or not 0 < item.get("bytes", 0) <= MAX_VIDEO_BYTES
                    or blocked_words(Video(item["id"], "wikimedia", title=item["title"]))):
                continue
            budget -= 1
            attempts -= 1
            try:
                suffix = Path(urlparse(item["url"]).path).suffix.lower()[:6] or ".webm"
                local = download_video(item, workdir / f"wmt_src{suffix}", session=session)
                target = workdir / f"wmt_{len(found):02d}.mp4"
                try:
                    duration, _w, _h = remote_info(str(local))
                    if duration < SEGMENT_SECONDS + 2:
                        continue
                    start, margin = sample_best(str(local), duration, positive, negative,
                                                f"{run_key}|{item['id']}", SEGMENT_SECONDS)
                    if start is None:
                        print(f"Wikimedia theme clip rejected: {item['title'][:50]} ({margin})")
                        funnel.note("wikimedia", "content_excluded")
                        continue
                    _cut_local(local, start, target, SEGMENT_SECONDS)
                finally:
                    local.unlink(missing_ok=True)
                if night:
                    from .shot_analysis import sample_frames
                    _t, frames = sample_frames(target, SEGMENT_SECONDS, 4)
                    if len(frames) and float(frames.mean()) / 255 > 0.42:
                        print(f"Wikimedia theme clip rejected (daylight in a Night Reel): {item['title'][:50]}")
                        target.unlink(missing_ok=True)
                        continue
                margins = [frame_margin_custom(target, at, positive, negative) for at in (0.4, 3.5, SEGMENT_SECONDS - 0.6)]
                if not all(m == m and m > 0 for m in margins) or sum(margins) / len(margins) < MIN_MARGIN:
                    target.unlink(missing_ok=True)
                    continue
                found.append(Video(item["id"], "wikimedia", path=str(target), title=item["title"],
                                   creator_name=credit_line(item), creator_url=item["page"], page_url=item["page"],
                                   licence=f"{item['license']} (Wikimedia Commons)",
                                   licence_url=item.get("license_url") or item["page"], query=word,
                                   width=item["width"], height=item["height"], duration=SEGMENT_SECONDS))
                print(f"Wikimedia theme clip: {item['title'][:60]} ({item['license']})")
                if people and len(words) > 1:
                    break
            except (requests.RequestException, ValueError, KeyError, OSError, subprocess.SubprocessError) as exc:
                print(f"Wikimedia theme clip skipped: {item.get('title', '')[:40]}: {type(exc).__name__}")
                funnel.note("wikimedia", "download_errors")
    if people:
        words = sorted(words, key=lambda w: any(v.query == w for v in found))
    if people and len(found) < max_clips:  # owner, 11 Dec: CC photos of the people, Ken Burns
        found += fetch_people_photos(words, exclude, workdir / "photos", run_key=run_key,
                                     max_clips=max_clips - len(found), session=session)
    if people and len(found) < max_clips:  # then Openverse (Flickr & co., CC0 / PDM / CC BY)
        from .openverse import fetch_people
        found += fetch_people(words, exclude, workdir / "openverse", run_key=run_key,
                              max_clips=max_clips - len(found))
    return found
