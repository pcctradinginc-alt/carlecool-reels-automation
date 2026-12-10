"""U.S. National Archives Catalog as a footage source (owner, 27 Nov: "API sauber integrieren";
key limit 10,000 calls per month — "so anpassen, dass jeden Tag ein Video generiert werden kann").

* Search: GET https://catalog.archives.gov/api/v2/records/search (header `x-api-key`) with
  `typeOfMaterials=Moving Images`, `availableOnline=true`, `limit`, `page` — parameter names
  from the official OpenAPI spec (/api/v2/swagger.json). One search = one API call.
* Rights: only records whose `useRestriction.status` AND `accessRestriction.status` are
  exactly "Unrestricted"; only MP4 digital objects. Titles about presidents / politicians /
  war / news are skipped (no celebrity likeness, no political or violent content).
* Media: the MP4 is streamed from catalog.archives.gov (range requests, not an API call);
  only the checked 9 s segment is cut — never the whole film. The same CLIP content gate as
  the Prelinger archive decides (best offset + every frame of the cut), with prompts per
  director (Lana: sunny summers, coast, sailing; Night: city lights, neon, night streets).
* Budget: every call is recorded in data/provider-usage.json ("nara" events). A run may
  use at most  min(RUN_CAP, (90 % of the monthly limit − used this month) ÷ days left ÷ runs
  per day)  calls, so the month can never run dry and every day keeps its Reels. A normal
  run needs 3–6 calls (~300 per month).
* Attribution required by NARA's API terms is part of every clip's licence record.
Without `NARA_API_KEY` the source is simply skipped. Never raises.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import calendar
import json
import os
from pathlib import Path
import subprocess

import requests

API = "https://catalog.archives.gov/api/v2/records/search"
MEDIA_HOST = "catalog.archives.gov"
from .budgets import NARA_MONTHLY as MONTHLY_LIMIT, NARA_PER_RUN
RESERVE = 0.10            # never plan with the last 10 % of the month
RUNS_PER_DAY = 2          # the guard allows two Reels per Berlin day
RUN_CAP = NARA_PER_RUN    # hard cap per run (budgets.py)
PAGE_SIZE = 50
KEEP = timedelta(days=40)
RUN_CALLS = 0             # API calls of this process (recorded by main.record_provider_usage)
ATTRIBUTION = ("This product uses the National Archives Catalog API but is not endorsed or "
               "certified by the National Archives and Records Administration.")
LICENCE = "Public domain – U.S. National Archives (use restriction: Unrestricted)"
EXCLUDE = (# 8 Dec (runs 48141019877, 48141033782, 48158759702): warships, presidential trips, Vietnam roads
           "postwar", "prewar", "wartime", "aircraft carrier", "carrier", "warship", "battleship",
           "destroyer", "submarine", "cruiser", "fleet", "reporters", "en route", "kennebunkport",
           "presidential", "ql1", "ql4", "ql13", "ql14", "ql19", "ql20", "saigon", "da nang", "mekong",
           # 8 Dec (run 48064641617): elections and party politics, even for person themes
           "nomination", "nominations", "nominee", "convention", "campaign", "election", "elections",
           "primary", "ballot", "inauguration", "inaugural", "pact", "neutrality", # 7 Dec (run 47917678531): WWII Pacific and military aid films
           "iwo", "okinawa", "guadalcanal", "saipan", "landing craft", "amphibious", "beachhead",
           "invasion", "civic action", "os2u", "seabees", "president", "kennedy", "jfk", "onassis", "nixon", "eisenhower", "truman", "roosevelt",
           "reagan", "johnson", "carter", "ford", "bush", "clinton", "senator", "congress",
           "white house", "speech", "press conference", "briefing", "news", "interview", "hearing",
           "war", "army", "navy", "air force", "marine", "military", "combat", "bomb", "atomic",
           "nuclear", "weapon", "missile", "soldier", "veteran", "vietnam", "korea", "nazi",
           "propaganda", "crime", "police", "prison", "accident", "disaster", "fire", "riot",
           "funeral", "hospital", "surgery", "disease", "drug", "training film", "lecture",
           # Reel #87: "CD ALERT IN TIMES SQUARE" (Cold-War civil-defence drill)
           "alert", "civil defense", "civil defence", "cd", "air raid", "drill", "emergency", "shelter",
           # 30 Nov: weapon systems / installations, whatever the rest of the title says
           "nike", "rocket", "launcher", "artillery", "equipment", "installation", "battery", "tank", "tanks",
           "remarks", "address", "campaign", "rally",
           # 1 Dec (Europeana): "Return of wounded exchange-prisoners" — injury / captivity never
           "wounded", "injured", "prisoner", "prisoners", "casualty", "casualties", "invalid", "invalids",
           # 6 Dec (persons unlocked for the archive): never the assassination / mourning / politics
           "assassination", "dallas", "motorcade", "burial", "arlington", "eternal flame", "inaugural", "inauguration",
           "mourning", "lying in state", "cabinet", "election", "debate",
           # 6 Dec (run 47690019415): "Photo Op Week …" tapes, "Off-Duty Recreation" (military)
           "photo op", "off-duty", "off duty",
           # 6 Dec (runs 47662635443/47662647335): troop review, summit and diplomacy also when a
           # person or royal title is unlocked ("King George VI ... review troops", "Tokyo Summit")
           "troops", "troop", "review", "reviews", "reviewing", "parade", "honor guard", "honour guard",
           "salute", "summit", "heads of state", "heads of government", "head of state", "conference",
           "talks", "treaty", "diplomat", "diplomatic", "ambassador", "ambassadeur", "embassy",
           "minister", "chancellor", "premier", "prime minister", "delegation", "negotiations",
           "state visit", "staatsbezoek", "official visit",
           # 6 Dec (Hamptons runs): "2ND INFANTRY DIVISION", NSB (Dutch Nazi party) summer feast,
           # "TET CELEBRATION" (Vietnam-war reel), "Photo Op Week" (presidential tape)
           "infantry", "division", "regiment", "battalion", "brigade", "platoon", "corps", "troopers",
           "nsb", "ss", "wehrmacht", "fascist", "tet", "photo op")  # speeches (30 Nov: "Cuts of remarks at a picnic")
DEFAULT_QUERIES = {
    "lana": ("summer beach", "sailing", "regatta", "boardwalk", "amusement park", "cape cod",
             "tennis", "horse show", "parade", "picnic", "swimming", "yacht"),
    "night": ("new york night", "times square", "neon signs", "city lights", "brooklyn bridge",
              "baseball game", "subway", "night traffic", "harlem", "coney island"),
}
POSITIVE = {
    "lana": ("a sunny vintage color film of a beach, sailing boats or the sea",
             "an old color film of an american summer day, a boardwalk or a small town",
             "a vintage film of people at a summer fair, a regatta or a tennis court"),
    "night": ("an old film of a city street at night with neon signs and lights",
              "a vintage film of new york at night with car lights",
              "a black and white film of a city skyline or a bridge at night"),
}
NEGATIVE = {
    "lana": ("a title card with large text", "a person talking to the camera", "soldiers or military",
             "an office, a factory or a laboratory", "a map, a chart or a diagram", "a black or blank screen",
             "a politician giving a speech"),
    "night": ("a sunny daytime scene", "a title card with large text", "a person talking to the camera",
              "soldiers or military", "an office, a factory or a laboratory", "a black or blank screen",
              "a politician giving a speech"),
}


def api_key() -> str:
    return os.getenv("NARA_API_KEY", "").strip()


# ---------------------------------------------------------------- budget

def _events(data: dict, now: datetime) -> list[dict]:
    out = []
    for e in (data.get("nara") or {}).get("events") or []:
        try:
            at = datetime.fromisoformat(str(e.get("at")))
        except (TypeError, ValueError):
            continue
        if now - at <= KEEP:
            out.append(dict(e, _at=at))
    return out


def used_this_month(data: dict, now: datetime | None = None) -> int:
    now = now or datetime.now(timezone.utc)
    return sum(int(e.get("requests") or 0) for e in _events(data, now)
               if e["_at"].year == now.year and e["_at"].month == now.month)


def run_budget(data: dict | None = None, now: datetime | None = None) -> int:
    """API calls this run may use (0 = skip)."""
    from .providers import load
    now = now or datetime.now(timezone.utc)
    data = load() if data is None else data
    left = int(MONTHLY_LIMIT * (1 - RESERVE)) - used_this_month(data, now)
    days_left = calendar.monthrange(now.year, now.month)[1] - now.day + 1
    return max(0, min(RUN_CAP, left // max(1, days_left * RUNS_PER_DAY)))


def record(requests_used: int, run_id: str | None, path: Path | None = None,
           now: datetime | None = None) -> dict:
    """Append this run's NARA calls to data/provider-usage.json (kept 40 days)."""
    from . import providers
    path = path or providers.PATH
    now = now or datetime.now(timezone.utc)
    data = providers.load(path)
    events = [{k: v for k, v in e.items() if k != "_at"} for e in _events(data, now)]
    if requests_used:
        events.append({"at": now.isoformat(timespec="seconds"), "run": str(run_id or ""),
                       "requests": int(requests_used)})
    data["nara"] = {"monthly_limit": MONTHLY_LIMIT, "events": events}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    return data


# ---------------------------------------------------------------- search

# Owner, 30 Nov ("Militärische Heimkehr-Filme NICHT ausschließen"): a theme may allow
# words for its own searches (warm moments: homecoming films). Combat, weapons, politics,
# disasters and the like stay excluded for every theme.
ALLOWABLE = ("war", "army", "navy", "air force", "marine", "military", "soldier", "veteran")
# Owner, 6 Dec: real persons unlocked for archive footage — a theme with "persons" in its
# archive_allow may find films whose title names the Kennedys or the President.
PERSON_ALLOW = ("kennedy", "jfk", "onassis", "president", "white house")
# Owner, 6 Dec: theme "Kennedy & Onassis" (lana/dynasty) carries archive_allow ["persons"].


# 30 Nov (test run 46482781801): "The Army of Occupation, 1918" got in — military words are
# allowed ONLY when the title itself is about coming home (owner: "verschärfen").
# 30 Nov (run 46501769052): "Arrival of equipment and setting of Nike …" (a missile site)
# passed on "arrival" — only phrases that clearly mean PEOPLE coming home count.
HOMECOMING = ("homecoming", "home coming", "welcome home", "come home", "comes home", "coming home",
              "came home", "return home", "returns home", "returning home", "returned home", "back home",
              "reunion", "reunited", "reunite", "families greet", "family greets")


def _blocked_title(title: str, allow: tuple[str, ...] | list[str] = ()) -> bool:
    import re
    t = title.lower()

    def has(w):
        return re.search(r"\b" + re.escape(w) + r"\b", t) is not None
    allowed = {w for w in allow if w in ALLOWABLE} if any(has(h) for h in HOMECOMING) else set()
    if allowed:  # a homecoming of soldiers may name the troops (warm theme)
        allowed |= {"troops", "troop"}
    if "persons" in allow:
        allowed |= set(PERSON_ALLOW)
    return any(has(w) for w in EXCLUDE if w not in allowed)


def parse_hits(payload: dict, allow: tuple[str, ...] | list[str] = ()) -> list[dict]:
    """Usable records of one search response: unrestricted, with an MP4, safe title."""
    body = payload.get("body", payload) if isinstance(payload, dict) else {}
    out = []
    for hit in ((body.get("hits") or {}).get("hits") or []):
        rec = (hit.get("_source") or {}).get("record") or {}
        if (rec.get("useRestriction") or {}).get("status") != "Unrestricted":
            continue
        if (rec.get("accessRestriction") or {}).get("status") != "Unrestricted":
            continue
        title = str(rec.get("title") or "").strip()
        if not title or _blocked_title(title, allow):
            continue
        mp4 = next((o for o in rec.get("digitalObjects") or []
                    if str(o.get("objectFilename") or o.get("objectUrl") or "").lower().endswith(".mp4")
                    and str(o.get("objectUrl") or "").startswith(f"https://{MEDIA_HOST}/")), None)
        if mp4 is None:
            continue
        na_id = str(rec.get("naId") or hit.get("_id") or "")
        if not na_id.isdigit():
            continue
        dates = rec.get("productionDates") or rec.get("coverageDates") or []
        year = next((d.get("year") for d in dates if isinstance(d, dict) and d.get("year")), None)
        out.append({"id": f"nara-{na_id}", "naId": na_id, "title": title, "url": mp4["objectUrl"],
                    "year": year, "page": f"https://catalog.archives.gov/id/{na_id}"})
    return out


class Searcher:
    """Counts every API call against this run's budget."""

    def __init__(self, budget: int, session=None, allow: tuple[str, ...] | list[str] = ()):
        self.allow = tuple(allow)
        self.budget = budget
        self.used = 0
        self.session = session or requests.Session()

    def search(self, query: str, page: int = 1) -> list[dict]:
        if self.used >= self.budget or not api_key():
            return []
        self.used += 1
        r = self.session.get(API, params={"q": query, "typeOfMaterials": "Moving Images", "availableOnline": "true",
                                          "limit": PAGE_SIZE, "page": page},
                             headers={"x-api-key": api_key(), "Content-Type": "application/json"}, timeout=30)
        if r.status_code in (401, 403, 429):
            print(f"NARA API refused ({r.status_code}); source skipped for this run")
            self.budget = self.used
            return []
        r.raise_for_status()
        return parse_hits(r.json(), self.allow)


def queries_for(director: str | None) -> tuple[str, ...]:
    from . import directors
    d = directors.get(director) or {}
    return tuple(d.get("nara_queries") or DEFAULT_QUERIES.get(director or "", DEFAULT_QUERIES["lana"]))


# ---------------------------------------------------------------- footage

def fetch_nara(director: str | None, exclude: set[str], workdir: Path, *, run_key: str = "",
               max_clips: int = 2, session=None, budget: int | None = None,
               queries: list[str] | tuple[str, ...] | None = None,
               positive: list[str] | tuple[str, ...] | None = None,
               allow: list[str] | tuple[str, ...] | None = None, years=(),
               priority: list[str] | tuple[str, ...] | None = None) -> tuple[list, int]:
    """(clips, API calls used). Checked 9 s segments of unrestricted NARA films.
    `queries` / `positive`: a theme's own archive words and content prompts (owner, 29 Nov:
    free archive footage for the club-sport theme) instead of the director's defaults."""
    from . import archives
    from .video import Video
    if not api_key() or max_clips <= 0:
        return [], 0
    world = "night" if director == "night" or (director or "").startswith("night") else "lana"
    gate = f"nara_{world}"
    if positive:
        import hashlib as _h
        gate = f"nara_{world}_{_h.sha256('|'.join(positive).encode()).hexdigest()[:8]}"
    negative = NEGATIVE[world]
    if allow and any(w in ALLOWABLE for w in allow):
        # homecoming films: soldiers may be in the picture, fighting may not
        gate += "_allow"
        negative = tuple(n for n in negative if n != "soldiers or military") + (
            "soldiers in combat or with weapons", "a military parade or tanks", "a couple kissing")
    archives.POSITIVE.setdefault(gate, tuple(positive) if positive else POSITIVE[world])
    archives.NEGATIVE.setdefault(gate, negative)
    searcher = Searcher(run_budget() if budget is None else budget, session=session, allow=allow or ())
    if searcher.budget <= 0:
        print("NARA: monthly budget reserved for the remaining days — skipped this run")
        return [], 0
    import hashlib
    queries = list(queries or queries_for(director))
    # 6 Dec (run 47641928789: 40 calls, 0 films): NARA titles films with short catalogue
    # words, so 1–2-word queries go first; each group still rotates per run.
    short = [q for q in queries if len(str(q).split()) <= 2]
    long_ = [q for q in queries if len(str(q).split()) > 2]
    def rotate(items, tag):
        if not items:
            return []
        start = int.from_bytes(hashlib.sha256(f"{run_key}|{tag}".encode()).digest()[:1], "big") % len(items)
        return items[start:] + items[:start]
    queries = rotate(short, "nara") + rotate(long_, "nara-long")
    # owner, 10 Dec (run 48520282056: the 40-call budget ran out before "homecoming"): the song
    # treatment's reunion words are searched first, before the rotating theme words
    first = [str(q) for q in (priority or ()) if str(q).strip()]
    queries = first + [q for q in queries if q not in first]
    found = []
    for query in queries:
        if len(found) >= max_clips or searcher.used >= searcher.budget:
            break
        try:
            items = [i for i in searcher.search(query) if i["id"] not in exclude
                     and archives.in_years(i.get("year"), years)]
            if not items and searcher.used < searcher.budget:  # 6 Dec: page 1 used up / filtered
                items = [i for i in searcher.search(query, page=2) if i["id"] not in exclude
                         and archives.in_years(i.get("year"), years)]
        except (requests.RequestException, ValueError) as exc:
            print(f"NARA search '{query}' unavailable: {type(exc).__name__}")
            continue
        print(f"NARA '{query}': {len(items)} usable films")
        for item in items[:6]:
            if len(found) >= max_clips:
                break
            try:
                duration, _w, _h = archives.remote_info(item["url"])
                if duration < archives.SEGMENT_SECONDS + 5:
                    continue
                at, margin = archives.best_offset(item["url"], duration, gate, f"{run_key}|{item['id']}")
                if at is None:
                    print(f"NARA clip rejected by content check: {item['id']} ({margin})")
                    continue
                path = archives.cut_segment(item["url"], at, workdir / f"nara_{len(found):02d}.mp4")
                if not archives.segment_ok(path, gate):
                    print(f"NARA clip rejected after cut (mixed content): {item['id']}")
                    path.unlink(missing_ok=True)
                    continue
                found.append(Video(item["id"], "nara", path=str(path), title=item["title"],
                                   creator_name="U.S. National Archives", creator_url=item["page"],
                                   query=query, page_url=item["page"], licence=f"{LICENCE}. {ATTRIBUTION}",
                                   licence_url=item["page"], duration=archives.SEGMENT_SECONDS))
                exclude.add(item["id"])
                print(f"NARA clip: {item['id']} '{item['title'][:50]}' @ {at:.0f}s")
            except (requests.RequestException, ValueError, KeyError, OSError, subprocess.SubprocessError) as exc:
                print(f"NARA clip skipped: {item.get('id')}: {type(exc).__name__}")
    global RUN_CALLS
    RUN_CALLS += searcher.used
    print(f"NARA: {len(found)} clips, {searcher.used} API calls (run budget {searcher.budget})")
    return found, searcher.used
