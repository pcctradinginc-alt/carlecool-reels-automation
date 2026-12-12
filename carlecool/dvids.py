"""DVIDS (Defense Visual Information Distribution Service) as a footage source.

Owner, 30 Nov: real homecoming / reunion footage for the "Warme Momente" theme, free.
API (api.dvidshub.net/docs): GET /search?api_key=…&q=…&type=video, GET /asset?id=video:N
(`files`: MP4s with src / width / height / size). Terms (dvidshub.net/about/copyright):
DoD visual information is public domain unless marked otherwise; it may not imply
endorsement — the disclaimer below goes into every caption that uses a DVIDS clip;
proper credit is requested (creator in the licence record).

Rules here (fail closed, never raises):
* only assets whose description carries NO usage-rights / restriction / third-party text
  (e.g. "Usage rights … restricted", Reuters, AP, courtesy) and whose credit is not "Courtesy";
* titles only when military words come with a homecoming word (nara._blocked_title + allow);
  children only in the family-reunion theme; no combat, weapons, briefings, parades;
* the same CLIP content gate as the archive films (best 9 s window + every frame of the cut);
* at most MAX_CALLS API calls per run. Without DVIDS_API_KEY the source is skipped.
"""
from __future__ import annotations

import os
import re
from . import human_moments
import subprocess
from itertools import zip_longest
from pathlib import Path
from urllib.parse import urlparse

import requests

API = "https://api.dvidshub.net"
MAX_CALLS = 30  # 1 Dec: 10 ran out after ~3 searches + assets ("MCAS Homecoming" never re-checked)
MAX_BYTES = 150_000_000
DISCLAIMER = ("The appearance of U.S. Department of War (DoW) visual information does not imply or "
              "constitute DoW endorsement.")
LICENCE = "Public domain – U.S. DoD visual information via DVIDS (no usage restriction marked). " + DISCLAIMER
LICENCE_URL = "https://www.dvidshub.net/about/copyright"
RESTRICTED = ("usage rights", "restricted", "restriction", "copyright", "reuters", "associated press",
              "getty", "courtesy", "not for", "permission", "third-party", "third party", "licensed")
NO_PEOPLE = ("child", "children", "kid", "kids", "daughter", "daughters", "son", "sons", "baby",
             "toddler", "student", "students", "school", "youth", "teen", "teens", "teenager", "teenagers",
             "junior", "juniors", "boy scouts", "girl scouts", "cadet", "cadets", "funeral", "memorial", "fallen", "killed",
             "injured", "wounded", "ceremony", "parade", "briefing", "interview", "press")
POSITIVE = ("people hugging and welcoming someone home at an airport, a harbor or a gym",
            "a family reunion, people embracing with joy",
            "a woman hugging someone who just came home")
NEGATIVE = ("a child or a small kid", "soldiers in combat or with weapons", "a military parade or a formation",
            "a person talking to the camera", "a title card with large text", "a couple kissing",
            "a black or blank screen", "an office or a briefing room")
CALLS = 0


def api_key() -> str:
    return os.getenv("DVIDS_API_KEY", "").strip()


def _get(path: str, params: dict, session) -> dict | None:
    global CALLS
    if CALLS >= MAX_CALLS or not api_key():
        return None
    CALLS += 1
    # 30 Nov (run 46496149689): 403 with the Referer from the docs example. A key may be
    # tied to an origin; DVIDS_REFERER overrides it, "none" sends no Referer at all.
    referer = os.getenv("DVIDS_REFERER", "").strip()
    headers = {} if referer.lower() == "none" or not referer else {"Referer": referer}
    r = session.get(f"{API}/{path}", params=dict(params, api_key=api_key()), headers=headers, timeout=30)
    if r.status_code in (401, 403, 429, 503):
        reason = ""
        try:
            body = r.json()
            reason = str(body.get("errors") or body.get("error") or body.get("message") or "")[:200]
        except (ValueError, AttributeError):
            reason = str(getattr(r, "text", "") or "")[:200]
        print(f"DVIDS API refused ({r.status_code}): {reason or 'no reason given'}; source skipped for this run")
        if "format" in reason:
            print("DVIDS key shape (no value): " + key_shape(api_key()))
        CALLS = MAX_CALLS
        return None
    r.raise_for_status()
    return r.json()


def key_shape(key: str) -> str:
    """What the key looks like WITHOUT revealing it: length, prefix, character classes."""
    body = key[4:] if key.startswith("key-") else key
    classes = []
    for name, pat in (("lowercase", r"[a-z]"), ("uppercase", r"[A-Z]"), ("digits", r"[0-9]"),
                      ("dashes", r"-"), ("spaces", r"\s"), ("quotes", r"[\"']"), ("other", r"[^A-Za-z0-9\-\s\"']")):
        if re.search(pat, body):
            classes.append(name)
    return (f"length {len(key)}, starts with 'key-': {key.startswith('key-')}, "
            f"after the prefix: {len(body)} chars of {', '.join(classes) or 'nothing'}")


def _words(text: str, words) -> list[str]:
    t = (text or "").lower()
    return [w for w in words if re.search(r"\b" + re.escape(w) + r"\b", t)]


FAMILY_WORDS = ("child", "children", "kid", "kids", "daughter", "daughters", "son", "sons", "baby", "toddler")
FAMILY_POSITIVE = POSITIVE + ("a child running into the arms of a returning parent",
                              "a parent and child embracing during a homecoming",
                              "a child turning toward a returning parent and reaching out",
                              "a returning service member bending to a child's eye level",
                              "a family holding each other with relief after a reunion")
FAMILY_NEGATIVE = NEGATIVE[1:] + ("a staged advertisement or a school dance",
                                  "a close-up of military insignia or a weapon",)

def title_ok(title: str, short: str = "", allow=(), *, family_reunion=False) -> bool:
    from .nara import _blocked_title, HOMECOMING
    text = f"{title} {short}"
    blocked = tuple(w for w in NO_PEOPLE if w not in FAMILY_WORDS) if family_reunion else NO_PEOPLE
    return (bool(title) and bool(_words(text, HOMECOMING))
            and not _blocked_title(text, allow) and not _words(text, blocked))



# Owner, 11 Dec: "Szenen ohne Kämpfe, Gefechte, Tote etc. sollten möglich sein" — peaceful
# DVIDS scenes (sports on base, runs, concerts, beaches, sunsets …) beyond homecomings.
COMBAT_WORDS = ("combat", "battle", "war", "warfare", "deployment", "deployed", "patrol", "raid", "assault",
                "attack", "attacks", "strike", "strikes", "airstrike", "live fire", "live-fire", "firing",
                "fire", "shooting", "shoot", "sniper", "gunnery", "marksmanship", "range", "convoy", "ied",
                "casualty", "casualties", "dead", "death", "died", "killed", "kill", "wounded", "injured",
                "injury", "funeral", "fallen", "memorial", "mortar", "grenade", "munitions", "explosive",
                "detonation", "enemy", "hostile", "insurgent", "terror", "terrorist", "weapon", "weapons",
                "rifle", "rifles", "gun", "guns", "tank", "tanks", "missile", "missiles", "bomb", "bombs",
                "artillery", "fighter", "jet", "jets", "helicopter", "drill", "drills", "exercise", "tactical",
                "rescue", "evacuation", "medevac", "riot", "police", "security forces", "detainee")
PEACEFUL_NEGATIVE = NEGATIVE + ("weapons, guns or military vehicles", "an explosion, fire or smoke",
                                "an injured or dead person", "soldiers in uniform marching or training",
                                "a warship, a fighter jet or a helicopter")


FLYOVER_TERMS = ("flyover", "flyovers", "fly over", "fly past", "flypast", "flies over", "flying over")
FLYOVER_QUERIES = ("military flyover family waving parent", "air force flyover children watching")
FLYOVER_CONTEXT = (*FAMILY_WORDS, "family", "families", "parent", "parents", "father", "mother", "dad",
                   "mom", "brother", "sister", "spouse")
FLYOVER_REACTION = ("watch", "watches", "watching", "waving", "waves", "wave", "cheer", "cheers", "cheering",
                    "looks up", "looking up", "points", "pointing", "greets")
FLYOVER_AIRCRAFT = ("fighter", "jet", "jets", "helicopter")
FLYOVER_POSITIVE = ("a child outdoors points up and smiles while watching an aircraft pass overhead",
                    "a family waves at a passing aircraft from their front yard or a bridge",
                    "family members look up together and cheer with delight outdoors")
FLYOVER_NEGATIVE = NEGATIVE[1:] + ("an aircraft or helicopter alone in the sky",
                                 "a military aircraft formation over a parade or airshow",
                                 "a crowd at a military display without a visible family reaction",
                                 "social media interface, subtitle, watermark or lower third",
                                 "an explosion or smoke from a weapon", "a funeral procession")


def flyover_ok(title: str, short: str = "", allow=(), *, require_reaction=True) -> bool:
    from .nara import _blocked_title

    text = f"{title} {short}"
    blocked = tuple(word for word in COMBAT_WORDS if word not in FLYOVER_AIRCRAFT)
    if not title or not _words(text, FLYOVER_TERMS) or _words(text, blocked):
        return False
    if _blocked_title(f"welcome home {text}", allow) or _words(
        text, ("ceremony", "parade", "formation", "airshow", "air show", "memorial", "funeral", "tribute")
    ):
        return False
    return not require_reaction or bool(_words(text, FLYOVER_CONTEXT) and _words(text, FLYOVER_REACTION))


def peaceful_ok(title: str, short: str = "") -> bool:
    from .stylegate import ARCHIVE_UNWANTED
    text = f"{title} {short}"
    return bool(title) and not _words(text, NO_PEOPLE) and not _words(text, COMBAT_WORDS) \
        and not _words(text, ARCHIVE_UNWANTED)


def asset_ok(asset: dict) -> bool:
    """No restriction / third-party text, a creator that is not just "Courtesy"."""
    text = " ".join(str(asset.get(k) or "") for k in ("description", "short_description", "title"))
    if _words(text, RESTRICTED):
        return False
    credit = asset.get("credit")
    names = ([str(c.get("name") or "") for c in credit if isinstance(c, dict)] if isinstance(credit, list)
             else [str(credit or "")])
    return not any(n.strip().lower() == "courtesy" for n in names)


def credit_of(asset: dict) -> str:
    credit = asset.get("credit")
    if isinstance(credit, list):
        names = [str(c.get("name") or "").strip() for c in credit if isinstance(c, dict)]
        who = ", ".join(n for n in names if n)
    else:
        who = str(credit or "").strip()
    unit = str(asset.get("unit_name") or "").strip()
    return ", ".join(x for x in (who, unit) if x) or "DVIDS"


def best_file(asset: dict) -> dict | None:
    files = [f for f in asset.get("files") or [] if str(f.get("type") or "").startswith("video/mp4")
             and str(f.get("src") or "").startswith("https://")
             and 0 < int(f.get("size") or 0) <= MAX_BYTES]
    good = [f for f in files if 480 <= int(f.get("height") or 0) <= 1080]
    pool = good or files
    return max(pool, key=lambda f: (int(f.get("height") or 0), int(f.get("bitrate") or 0))) if pool else None


def _download(url: str, target: Path, session) -> Path:
    host = (urlparse(url).hostname or "").lower()
    if urlparse(url).scheme != "https" or not (host.endswith("dvidshub.net") or host.endswith("cloudfront.net")):
        raise ValueError("DVIDS media host not allowed")
    target.parent.mkdir(parents=True, exist_ok=True)
    size = 0
    with session.get(url, stream=True, timeout=(10, 60), allow_redirects=False) as r:
        r.raise_for_status()
        with target.open("wb") as out:
            for chunk in r.iter_content(1 << 20):
                size += len(chunk)
                if size > MAX_BYTES:
                    raise ValueError("DVIDS file too large")
                out.write(chunk)
    return target


def fetch_dvids(queries, exclude: set[str], workdir: Path, *, run_key: str = "", max_clips: int = 2,
                allow=(), session=None, allow_family=False, peaceful: bool = False) -> list:
    """Checked 9 s segments of unrestricted DVIDS videos; never raises."""
    from . import archives
    from .video import Video
    if not api_key() or max_clips <= 0:
        return []
    session = session or requests.Session()
    if not api_key().startswith("key-"):
        # the API answers 403 "API key is not in a valid format" — say so without showing the key
        print("DVIDS_API_KEY does not start with 'key-' (format of DVIDS keys); check the secret")
    gate = "dvids_warm"
    archives.POSITIVE.setdefault(gate, POSITIVE)
    archives.NEGATIVE.setdefault(gate, NEGATIVE)
    family_gate = "dvids_family"
    archives.POSITIVE.setdefault(family_gate, FAMILY_POSITIVE)
    archives.NEGATIVE.setdefault(family_gate, FAMILY_NEGATIVE)
    flyover_gate = "dvids_family_flyover"
    archives.POSITIVE.setdefault(flyover_gate, FLYOVER_POSITIVE)
    archives.NEGATIVE.setdefault(flyover_gate, FLYOVER_NEGATIVE)
    queries = list(queries or [])
    if allow_family and not peaceful:
        queries[2:2] = FLYOVER_QUERIES
    found = []
    seen: set[str] = set()
    batches = []
    for query in dict.fromkeys(queries[:6]):
        if CALLS >= MAX_CALLS:
            break
        try:
            data = _get("search", {"q": query, "type": "video", "max_results": 25, "sort": "score"}, session)
        except (requests.RequestException, ValueError) as exc:
            print(f"DVIDS search '{query}' unavailable: {type(exc).__name__}")
            continue
        hits = (data or {}).get("results") or []
        batches.append([(query, hit) for hit in hits])

    # Inspect the top-ranked result of each search before going deeper into any one search.
    for rank in zip_longest(*batches):
        if len(found) >= max_clips or CALLS >= MAX_CALLS:
            break
        for query, hit in (candidate for candidate in rank if candidate is not None):
            if len(found) >= max_clips or CALLS >= MAX_CALLS:
                break
            vid = str(hit.get("id") or "")
            num = vid.split(":", 1)[-1]
            cid = f"dvids-{num}"
            family_id = f"dvids-family-{num}"
            if not vid.startswith("video:") or not num.isdigit() or cid in exclude or family_id in exclude or cid in seen:
                continue
            seen.add(cid)
            if CALLS >= MAX_CALLS:
                break
            title = str(hit.get("title") or "")
            short = str(hit.get("short_description") or "")
            family = bool(_words(f"{title} {short}", FAMILY_WORDS))
            flyover = allow_family and not peaceful and bool(_words(f"{title} {short}", FLYOVER_TERMS))
            if flyover and not flyover_ok(title, short, allow, require_reaction=False):
                continue
            if peaceful:
                family = False
                if not peaceful_ok(title, short):
                    continue
            elif not flyover and not title_ok(title, short, allow, family_reunion=family and allow_family):
                continue
            try:
                asset = ((_get("asset", {"id": vid}, session) or {}).get("results")) or {}
                if not asset:
                    continue
                if not asset_ok(asset):
                    print(f"DVIDS clip skipped (usage rights / credit): {cid}")
                    continue
                title = str(asset.get("title") or "")
                desc = str(asset.get("description") or "")
                if peaceful:
                    if not peaceful_ok(title, desc):
                        continue
                elif allow_family and (flyover or _words(f"{title} {desc}", FLYOVER_TERMS)):
                    if not flyover_ok(title, desc, allow):
                        continue
                    family = flyover = True
                else:
                    family = family or bool(_words(f"{title} {desc}", FAMILY_WORDS))
                    if family and not allow_family:
                        continue
                    if not title_ok(title, desc, allow, family_reunion=family):
                        continue
                f = best_file(asset)
                if f is None:
                    continue
                raw = _download(str(f["src"]), workdir / f"raw_{num}.mp4", session)
                duration, _w, _h = archives.remote_info(str(raw))
                if duration < archives.SEGMENT_SECONDS + 2:
                    raw.unlink(missing_ok=True)
                    continue
                active_gate = flyover_gate if flyover else family_gate if family else gate
                if peaceful:
                    active_gate = "dvids_peaceful_" + re.sub(r"[^a-z0-9]+", "_", query.lower())
                    archives.POSITIVE.setdefault(active_gate, (f"a photo of {query}", f"a cinematic shot of {query}"))
                    archives.NEGATIVE.setdefault(active_gate, PEACEFUL_NEGATIVE)
                def score_frame(at):
                    try:
                        return archives.frame_margin(archives._remote_frame(str(raw), at), active_gate)
                    except (OSError, ValueError, subprocess.SubprocessError):
                        return float("nan")

                at, margin = human_moments.event_window(duration, score_frame, length=archives.SEGMENT_SECONDS)
                if margin < archives.MIN_MARGIN:
                    at = None
                if at is None:
                    print(f"DVIDS clip rejected by content check: {cid} ({margin})")
                    raw.unlink(missing_ok=True)
                    continue
                path = workdir / f"dvids_{len(found):02d}.mp4"
                subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{at:.2f}", "-i", str(raw),
                                "-t", f"{archives.SEGMENT_SECONDS:.2f}", "-an", "-c:v", "libx264", "-preset",
                                "veryfast", "-crf", "16", "-pix_fmt", "yuv420p", str(path)],
                               check=True, capture_output=True, timeout=180)
                raw.unlink(missing_ok=True)
                if not archives.segment_ok(path, active_gate):
                    print(f"DVIDS clip rejected after cut (mixed content): {cid}")
                    path.unlink(missing_ok=True)
                    continue
                page = str(asset.get("url") or hit.get("url") or f"https://www.dvidshub.net/video/{num}")
                if family:
                    cid = family_id
                label = "Family waves at a flyover" if flyover else "Documentary family reunion"
                found.append(Video(cid, "dvids", path=str(path), title=(label if family else title)[:200],
                                   creator_name=credit_of(asset), creator_url=page, query=query, page_url=page,
                                   licence=LICENCE, licence_url=LICENCE_URL, duration=archives.SEGMENT_SECONDS))
                exclude.add(cid)
                print(f"DVIDS clip: {cid} '{str(asset.get('title') or '')[:50]}' @ {at:.0f}s")
            except (requests.RequestException, ValueError, KeyError, OSError, subprocess.SubprocessError) as exc:
                print(f"DVIDS clip skipped: {cid}: {type(exc).__name__}")
    if CALLS >= MAX_CALLS:
        print("DVIDS: API call budget of this run used up")
    print(f"DVIDS: {len(found)} clips, {CALLS} API calls")
    return found
