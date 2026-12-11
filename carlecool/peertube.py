"""PeerTube as a footage source (owner, 30 Nov: "PeerTube einbauen und Lizenz als vorhanden markieren").

* Search: Sepia Search (the official cross-instance PeerTube search, no key):
  GET https://sepiasearch.org/api/v1/search/videos?search=…&licenceOneOf=1&licenceOneOf=7
* Licence: ONLY 1 = CC BY ("Attribution") and 7 = Public Domain Dedication (CC0). It is
  checked twice — in the search hit and again in the instance's own video record
  (GET https://<host>/api/v1/videos/<uuid>) — and stored with creator, licence name and
  link in the licence record (licences.proof) and the caption credit (CC BY requires it).
  ShareAlike / NonCommercial / NoDerivatives are never used.
* Uploaders set licences themselves, so PeerTube is a supplement: at most one clip per
  Reel, only after the same word, CLIP style (women only, no couples …) and motif gates.
* Media: an MP4 file of the same instance (≤ 1080p, ≤ 150 MB), cut to the best 9 s window
  checked by the archive content gate. Never raises.
"""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from urllib.parse import quote, urlparse

import requests

SEARCH = "https://sepiasearch.org/api/v1/search/videos"
LICENCES = {1: ("CC BY 4.0 (PeerTube, Attribution)", "https://creativecommons.org/licenses/by/4.0/"),
            7: ("Public domain dedication (CC0, PeerTube)", "https://creativecommons.org/publicdomain/zero/1.0/")}
MAX_BYTES = 150_000_000
MAX_DURATION = 900
NEGATIVE = ("a person talking to the camera", "a screen recording or a video game",
            "a computer screen or a software interface", "a title card with large text",
            "a lecture or a presentation", "a black or blank screen", "a man as the main subject of the picture",
            "a couple kissing", "a child or a small kid")


def enabled() -> bool:
    return os.getenv("CARLECOOL_PEERTUBE", "on").strip().lower() not in ("off", "false", "0", "no")


def search(query: str, session, count: int = 15) -> list[dict]:
    r = session.get(SEARCH, params=[("search", query), ("licenceOneOf", "1"), ("licenceOneOf", "7"),
                                    ("count", str(count)), ("nsfw", "false"), ("isLive", "false"),
                                    ("durationMax", str(MAX_DURATION))], timeout=25)
    r.raise_for_status()
    return list((r.json() or {}).get("data") or [])


def _host(hit: dict) -> str:
    return (urlparse(str(hit.get("url") or "")).hostname or "").lower()


def hit_ok(hit: dict) -> bool:
    lic = (hit.get("licence") or {}).get("id")
    return (lic in LICENCES and not hit.get("nsfw") and not hit.get("isLive")
            and 8 <= int(hit.get("duration") or 0) <= MAX_DURATION and bool(_host(hit))
            and re.fullmatch(r"[0-9a-f-]{36}", str(hit.get("uuid") or "")) is not None)


STOP = {"a", "an", "the", "of", "in", "on", "at", "and", "with"}


def title_matches(title: str, query: str) -> bool:
    """Every content word of the search phrase must be in the title (PeerTube's search
    matches any word; a software tutorial matched "sharing coffee")."""
    t = (title or "").lower()
    words = [w for w in re.findall(r"[a-z]+", query.lower()) if w not in STOP]
    return bool(words) and all(re.search(r"\b" + re.escape(w[:-1] if w.endswith("s") else w), t) for w in words)


def video_record(hit: dict, session) -> dict | None:
    host = _host(hit)
    r = session.get(f"https://{host}/api/v1/videos/{quote(str(hit['uuid']))}", timeout=25)
    r.raise_for_status()
    rec = r.json() or {}
    if (rec.get("licence") or {}).get("id") not in LICENCES or rec.get("nsfw"):
        return None  # licence changed / differs on the instance itself
    return rec


def best_file(rec: dict, host: str) -> dict | None:
    files = list(rec.get("files") or [])
    for playlist in rec.get("streamingPlaylists") or []:
        files += list(playlist.get("files") or [])
    ok = []
    for f in files:
        url = str(f.get("fileUrl") or "")
        res = int((f.get("resolution") or {}).get("id") or 0)
        if (url.startswith("https://") and (urlparse(url).hostname or "").lower() == host
                and url.lower().endswith(".mp4") and 0 < int(f.get("size") or 0) <= MAX_BYTES and 480 <= res <= 1080):
            ok.append((res, f))
    return max(ok, key=lambda x: x[0])[1] if ok else None


def credit_of(rec: dict, host: str) -> str:
    acc = rec.get("account") or {}
    name = str(acc.get("displayName") or acc.get("name") or "unknown").strip()[:60]
    return f"{name} ({host})"


def _download(url: str, target: Path, session, limit: int = MAX_BYTES) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    size = 0
    with session.get(url, stream=True, timeout=(10, 60), allow_redirects=False) as r:
        r.raise_for_status()
        with target.open("wb") as out:
            for chunk in r.iter_content(1 << 20):
                size += len(chunk)
                if size > limit:
                    raise ValueError("PeerTube file too large")
                out.write(chunk)
    return target


def fetch_peertube(words, exclude: set[str], workdir: Path, *, world: str | None = "lana", run_key: str = "",
                   max_clips: int = 1, session=None) -> list:
    """Checked 9 s segments of CC BY / CC0 PeerTube videos for the theme's words; never raises."""
    if not enabled() or max_clips <= 0:
        return []
    from . import archives, stylegate
    from .video import Video
    session = session or requests.Session()
    found = []
    for query in list(words or [])[:3]:
        if len(found) >= max_clips:
            break
        try:
            hits = [h for h in search(query, session) if hit_ok(h)]
            from . import funnel
            funnel.note("peertube", "searches")
            funnel.note("peertube", "raw_hits", len(hits))
        except (requests.RequestException, ValueError) as exc:
            print(f"PeerTube search '{query}' unavailable: {type(exc).__name__}")
            continue
        gate = f"peertube_{re.sub(r'[^a-z0-9]+', '_', query.lower())}"
        archives.POSITIVE.setdefault(gate, (f"a photo of {query}", f"a cinematic shot of {query}"))
        archives.NEGATIVE.setdefault(gate, NEGATIVE)
        for hit in hits[:5]:
            if len(found) >= max_clips:
                break
            cid = f"pt-{hit['uuid']}"
            host = _host(hit)
            title = str(hit.get("name") or "")[:200]
            if cid in exclude or stylegate.blocked_words(Video(cid, "peertube", title=title)):
                continue
            if not title_matches(title, query):
                continue  # 30 Nov: "Sharing in Nextcloud" came in for "sharing coffee"
            try:
                rec = video_record(hit, session)
                f = best_file(rec, host) if rec else None
                if f is None:
                    continue
                raw = _download(str(f["fileUrl"]), workdir / f"raw_{hit['uuid'][:8]}.mp4", session)
                duration, _w, _h = archives.remote_info(str(raw))
                at, margin = (archives.best_offset(str(raw), duration, gate, f"{run_key}|{cid}")
                              if duration >= archives.SEGMENT_SECONDS + 2 else (None, -1.0))
                if at is None:
                    print(f"PeerTube clip rejected by content check: {cid} ({margin})")
                    funnel.note("peertube", "content_excluded")
                    raw.unlink(missing_ok=True)
                    continue
                path = workdir / f"peertube_{len(found):02d}.mp4"
                subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{at:.2f}", "-i", str(raw),
                                "-t", f"{archives.SEGMENT_SECONDS:.2f}", "-an", "-c:v", "libx264", "-preset",
                                "veryfast", "-crf", "16", "-pix_fmt", "yuv420p", str(path)],
                               check=True, capture_output=True, timeout=180)
                raw.unlink(missing_ok=True)
                if not archives.segment_ok(path, gate):
                    print(f"PeerTube clip rejected after cut (mixed content): {cid}")
                    funnel.note("peertube", "content_excluded")
                    path.unlink(missing_ok=True)
                    continue
                lic_name, lic_url = LICENCES[(rec.get("licence") or {}).get("id")]
                page = str(rec.get("url") or hit.get("url"))
                found.append(Video(cid, "peertube", path=str(path), title=title, creator_name=credit_of(rec, host),
                                   creator_url=page, query=query, page_url=page, licence=lic_name,
                                   licence_url=lic_url, duration=archives.SEGMENT_SECONDS))
                exclude.add(cid)
                print(f"PeerTube clip: {cid} '{title[:50]}' ({lic_name}, {credit_of(rec, host)}) @ {at:.0f}s")
            except (requests.RequestException, ValueError, KeyError, OSError, subprocess.SubprocessError) as exc:
                print(f"PeerTube clip skipped: {cid}: {type(exc).__name__}")
                funnel.note("peertube", "download_errors")
    print(f"PeerTube: {len(found)} clips")
    return found
