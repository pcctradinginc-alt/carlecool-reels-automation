"""BLUR CLUB: the EP in three chapters. Ballet and street dance against the underground club.

Private archive only, on demand only (theme "rotation": "off"). What a chapter is (song, song part, scenes, shares,
effect) stands in data/blur-club.json and nowhere else. Fixed rules and guide values are kept apart:
* fixed: only approved private scenes of the four worlds, no DJ desk, no parade, no festival; at least half of the
  screen time shows dancing bodies; the payoff is a sharp dancing scene; strobe light is measured in every scene
  (more than three flashes in one second, WCAG 2.3.1, are smoothed into light trails or the scene is left out) and
  once more in the finished Reel, which is not delivered with more;
* guide: the shares of the worlds. They steer how many scenes are offered and are named in the report; the edit is
  only corrected where a world is far off (SOFT). No Reel stops because of them.
Repetition is watched per ORIGINAL FILM: one scene of a film per Reel, and a film that was in any review mail rests
for `film_rest_days` (when too few films are left, the one shown longest ago comes first).
A Reel lasts 20 to 30 seconds in whole four-bar phrases (owner, 2 Jan), so that the song runs on at the repeat. Its art cuts
(art_cuts.py) lie over the finished film and are no part of any share.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from collections import Counter
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

from . import ending_test       # nothing big up here: the daily plan reads this file with next to nothing installed

THEME = "blur_club"
LABEL = "BLUR CLUB"
DIRECTORS = frozenset({"diamond_visuals"})
CONFIG = Path(__file__).resolve().parent.parent / "data" / "blur-club.json"
GROUPS = ("ballet", "dance", "club", "light")
MIN_CLIPS = {"ballet": 3, "dance": 1, "club": 1, "light": 0}   # fewer usable scenes than this: no Reel
LEAST = {"ballet": 2, "dance": 1, "club": 1, "light": 0}       # ... and what must be left after the last check
MIN_CHOSEN = 4         # a trial with chosen recordings: scenes it needs at least
RESERVE = 1            # clips a quota leaves above MIN_CLIPS: the scene check comes later and may take one
FORMS = ("cut", "effect", "long")
COLOURS = ("urban_raw", "cover_pastel", "neon_pastel")
# Neighbours on the cover and on the colour wheel. A chapter runs along this chain in one direction, from its darkest
# lights to its brightest, so that every transition is soft; concrete and silver stand before it.
CHAIN = ("cloud_blue", "dream_lavender", "soft_lilac", "bubblegum_pink", "peach_pink", "light_yellow")
CONCRETE = ("concrete_grey", "silver_grey")
LEAK = ("light_yellow", "peach_pink", "bubblegum_pink")     # the light in the corner of the cover, from its source outwards
EFFECTS = ("blur_to_sharp", "motion_echo", "double_exposure")
MOVEMENTS = ("calm", "strong")
SOFT = 0.15            # a world this far from its share is corrected in the edit, less is left to the pictures
LEDGER = 9             # the shares are looked at over so many Reels that came for approval: three days
STEP = 0.2             # no share of one Reel moves further than this to make up for the last ones
BEHIND = 0.1           # a dancing world this far behind (in Reels) opens the next one
MIN_BODY = 0.5         # ballet and dance together: the least screen time of dancing bodies

CLUB_THEMES = ("nightlife_dj", "music_machines")
CLUB_WORDS = ("club", "nightclub", "party", "rave", "dance floor", "dancing", "nightlife")
DESK_WORDS = ("dj", "djs", "decks", "turntable", "turntables", "mixer", "mpc", "drum pads", "vinyl",
              "festival", "concert", "stage")                 # no DJ desk, no festival aftermovie
LIGHT_CLUB = ("light lines", "empty club")                    # club scenes without people: light, not crowd
LIGHT_WORDS = ("light", "lights", "rope", "silhouette", "kaleidoscope", "pattern")
PARADE_WORDS = ("parade", "majorette", "majorettes", "procession")
STREET_WORDS = ("street dance", "dance on the night street")  # imported with the ballet, but urban dance
PLACES = ("street", "concrete", "bridge", "archway", "urban", "crossing", "crosswalk", "staircase", "stairs", "night",
          "fog", "dark", "courtyard", "industrial", "backlight", "dust", "sidewalk", "sneakers", "hooded",
          "silhouette", "silhouettes", "haze", "smoke", "mist", "blurred", "light trails", "shadow")   # the figure on the cover
# Phone recordings that were cut before the import knew app surfaces: buttons, numbers and names are in every one of
# their old cuts (measured 31 Dec); in three later ones the crop left a strip of the buttons or the badge above the name
# (seen 31 Dec). A clean cut of the same recording by today's rules (social_ui.clean) is welcome.
WITH_APP = frozenset([*(f"CEC-BAL-07{n}" for n in range(1, 9)), "CEC-HIP-059", "CEC-HIP-067", "CEC-HIP-075"])
DARK = 0.34            # mean brightness (0–1) up to which step dance fits the underground
MAX_HASHTAGS = 5       # Instagram and TikTok take no more per post
MAX_FLASHES = 3        # per second in the finished Reel, WCAG 2.3.1
SCENE_FLASHES = 2      # ... and in a scene: cuts and contrast of the edit come on top
SMOOTH_S = (0.2, 0.4)  # length of the light trail that swallows a strobe
BLACK = 18             # mean grey level (0–255) below which the graded picture is just black
LIT_S = 2.5            # shortest usable stretch without black
LEAK_EVERY = 5         # a light leak on every fifth shot, never on the seam of the loop
BARS = (12, 16)        # a Reel: 20.5 or 27.3 seconds at the tempo of the EP; anything between is no whole phrase
LONG_SHOTS = {12: 5, 16: 6}     # a "long" Reel of so many bars: the take around the loop is cut in two by the start of the video ...
LONG_TAKE_S = 7.0      # ... and has to come from a scene this long

REEL: dict | None = None   # chapter and variant of the Reel being made (use / reset)


# ------------------------------------------------------------------ chapters

def check(doc: dict) -> dict:
    """The settings, or ValueError naming what is wrong."""
    def shares(values, where):
        if set(values) != set(GROUPS) or abs(sum(values.values()) - 1) > 1e-6 or min(values.values()) < 0:
            raise ValueError(f"blur-club.json, {where}: the shares of {', '.join(GROUPS)} must add up to 1")
    for phase, values in doc["shares"].items():
        shares(values, phase)
    if doc["end_cover"] not in ending_test.MODES:
        raise ValueError(f"blur-club.json, end_cover: one of {', '.join(ending_test.MODES)}")
    if doc["phase"] not in doc["shares"]:
        raise ValueError("blur-club.json: unknown phase")
    if set(doc["colours"]) != set(COLOURS) or abs(sum(c["share"] for c in doc["colours"].values()) - 1) > 1e-6:
        raise ValueError(f"blur-club.json: the shares of {', '.join(COLOURS)} must add up to 1")
    colours, look = palette(doc), doc["look"]
    named = [look["shade"], look["mid"], look["tone"]["black"], look["tone"]["white"]]
    if not 0 < look["intensity"] <= 1 or not all(re.fullmatch(r"#[0-9a-f]{6}", c) for c in colours.values()):
        raise ValueError("blur-club.json: look")
    chapters = doc["chapters"]
    for c in chapters.values():     # one palette for the whole EP: a chapter names its lights, it brings no colour of its own
        named += [*c["palette"]["lights"], c["palette"]["accent"]]
    if set(named) - set(colours):
        raise ValueError(f"blur-club.json: not in the master palette: {', '.join(sorted(set(named) - set(colours)))}")
    if len({c["track_id"] for c in chapters.values()}) != len(chapters):
        raise ValueError("blur-club.json: one song, one chapter")
    for code, c in chapters.items():
        shares(c["shares"], code)
        lo, hi = c["scenes"]["luma"]
        if c["scenes"]["movement"] not in MOVEMENTS or not 0 <= lo < hi <= 1:
            raise ValueError(f"blur-club.json, {code}: scenes")
        if not c["effects"] or set(c["effects"]) - set(EFFECTS) or not c["payoff"] or set(c["payoff"]) - {"ballet", "dance"}:
            raise ValueError(f"blur-club.json, {code}: effects or payoff")
        if set(c["movement"]) != {"beside", "second", "events"} or not all(0 <= v <= 1 for v in c["movement"].values()):
            raise ValueError(f"blur-club.json, {code}: movement")
        lights = [n for n in c["palette"]["lights"] if n not in CONCRETE]
        way = [CHAIN.index(n) for n in lights if n in CHAIN]
        if (not lights or len(way) < len(lights) or way not in (sorted(way), sorted(way, reverse=True))
                or list(c["palette"]["lights"])[-len(lights):] != lights or min(c["palette"]["lights"].values()) <= 0
                or not 0 < c["palette"]["accent_strength"] <= 1):
            raise ValueError(f"blur-club.json, {code}: palette")
        for name, v in c["variants"].items():
            if v["form"] not in FORMS or v["colour"] not in COLOURS or v["start_s"] < 0 or v["bars"] not in BARS:
                raise ValueError(f"blur-club.json, {code}/{name}: form, colour, start_s or bars")
    art, (lo, hi), (short, long) = doc["art"], doc["art"]["count"], doc["art"]["seconds"]
    if not (isinstance(art["on"], bool) and 1 <= lo <= hi <= 4 and 0.25 <= short < long <= 0.7
            and 0 < art["total_s"] <= 2.0 and art["apart_s"] >= 1.0 and art["recordings"]):
        raise ValueError("blur-club.json, art: on, count, seconds, total_s, apart_s or recordings")
    general = [*doc["hashtags"], *doc["hashtags_shown"].values()]
    if (not set(doc["hashtags_shown"]) <= set(GROUPS) or any(not re.fullmatch(r"#[a-z0-9]+", t) for c in chapters.values() for t in general + c.get("hashtags", []))
            or any(1 + len(general) + len(c.get("hashtags", [])) > MAX_HASHTAGS for c in chapters.values())):
        raise ValueError("blur-club.json: hashtags")
    middle = {g: sum(c["shares"][g] for c in chapters.values()) / len(chapters) for g in GROUPS}
    if any(abs(middle[g] - doc["shares"]["start"][g]) > 0.011 for g in GROUPS):
        raise ValueError(f"blur-club.json: the chapters give {middle}, not the shares of the first phase")
    return doc


def palette(doc: dict | None = None) -> dict[str, str]:
    """The master palette: name → #rrggbb."""
    return {name: colour for part in (doc or settings())["look"]["palette"].values() for name, colour in part.items()}


def zones(code: str, colour: str) -> dict:
    """The grade of one Reel. Contrast, shadows, midtones, skin and film texture are the same in all chapters
    (blur-club.json "look") and so is the palette, measured on the cover of the EP; a chapter only weighs its colours,
    and the colour world says how strong they are."""
    doc, name = settings(), palette()
    look, lights = doc["look"], doc["chapters"][code]["palette"]
    tone = dict(look["tone"], black=name[look["tone"]["black"]], white=name[look["tone"]["white"]])
    return {**{k: look[k] for k in ("intensity", "even", "base", "skin", "shadows", "mids", "film")}, "tone": tone,
            "shade": name[look["shade"]], "mid": name[look["mid"]], **doc["colours"][colour],
            "colours": [(name[n], w) for n, w in lights["lights"].items()],
            "accent": name[lights["accent"]], "accent_strength": lights["accent_strength"],
            "sign": name["signature_green"], "leak": [name[n] for n in LEAK]}


def caption(code: str, shown: dict | None = None) -> dict:
    """Text and hashtags of a chapter for the caption (owner, 31 Dec). A genre is only tagged where the owner named it.
    shown: the shares of the worlds in the finished Reel; a hashtag only names a world that is in the picture."""
    doc = settings()
    general = doc["hashtags"] + [t for g, t in doc["hashtags_shown"].items() if shown is None or shown.get(g)]
    chapter = doc["chapters"][code]
    return {"chapter_title": f"BLUR CLUB [{code}] — {chapter['name'].title()}", "claim": doc["claim"], "question": "",
            "search_line": "", "hashtags": ["#carlecool", *general, *chapter.get("hashtags", [])], "content_tags": []}


@lru_cache(maxsize=1)
def settings() -> dict:
    return check(json.loads(CONFIG.read_text(encoding="utf-8")))


def song_pool() -> dict:
    """The EP. Only this theme gets these songs; every other Reel keeps the pool in data/song-pool.json."""
    return {"mode": "playlist", "playlist_url": settings()["playlist_url"], "label": settings()["label"]}


def shares_of(chapter: dict | None) -> dict:
    """Guide values of a chapter in the current phase (the chapters are written for the first one)."""
    doc = settings()
    start, now = doc["shares"]["start"], doc["shares"][doc["phase"]]
    if chapter is None:
        return dict(now)
    raw = {g: chapter["shares"][g] * now[g] / start[g] for g in GROUPS}
    return {g: v / sum(raw.values()) for g, v in raw.items()}


def behind(previews) -> dict:
    """What the last LEDGER Reels of the EP owe each world, in Reels: + is too little screen time so far, − too much.
    Only Reels that came for approval count, private tests do not."""
    chapters = settings()["chapters"]
    rows = [p for p in previews or () if p.get("theme") == THEME and p.get("kind") == "daily"
            and p.get("chapter") in chapters and isinstance(p.get("worlds"), dict)][-LEDGER:]
    return {g: round(sum(shares_of(chapters[p["chapter"]])[g] - float(p["worlds"].get(g) or 0) for p in rows), 4) for g in GROUPS}


def made_up(shares: dict, owed: dict) -> dict:
    """The shares of the next Reel: a world that is behind gets more, one that is ahead gets less, in the proportion in
    which they are. Never under half of what the chapter wants, and a world the chapter does without stays out."""
    pace = min(1.0, STEP / max(STEP, *(abs(v) for v in owed.values())))
    raw = {g: max(s / 2, s + pace * owed[g]) if s else 0.0 for g, s in shares.items()}
    return {g: v / sum(raw.values()) for g, v in raw.items()}


def _opens(owed: dict) -> str | None:
    """The dancing world whose turn it is to open. The clip that opens also closes the Reel (loop) and fills a fifth to
    a half of it, and the liveliest clip wins: over nine Reels that was street dance nine times (31 Dec)."""
    world = max(("ballet", "dance"), key=lambda g: owed[g])
    return world if owed[world] > BEHIND else None


def _aim() -> dict:
    return (REEL or {}).get("shares") or shares_of(None)


def _rarest(options, history: list[str], run_key: str):
    """The option used least often, then the one used longest ago, then a draw that is fixed for this run."""
    last = {o: max((n for n, h in enumerate(history) if h == o), default=-1) for o in options}
    return min(options, key=lambda o: (history.count(o), last[o], hashlib.sha256(f"{run_key}|{o}".encode()).hexdigest()))


def _colour_due(history: list[str]) -> str:
    """The colour world furthest behind its share over all Reels of the EP."""
    share = {name: c["share"] for name, c in settings()["colours"].items()}
    return max(COLOURS, key=lambda name: (round(share[name] * (len(history) + 1) - history.count(name), 6), share[name]))


def use(track_id, variant: str = "", previews=(), run_key: str = "") -> dict:
    """The chapter of this song in one of its variants: the wanted one, else the one shown least often. A named
    variant is a comparison and comes exactly as it is written; otherwise effect and colour take turns."""
    global REEL
    doc = settings()
    code = next((k for k, c in doc["chapters"].items() if c["track_id"] == str(track_id)), None)
    if code is None:
        raise ValueError("BLUR CLUB: this song is not on the EP")
    chapter, wanted = doc["chapters"][code], (variant or "").strip().upper()
    if wanted and wanted not in chapter["variants"]:
        raise ValueError(f"BLUR CLUB: [{code}] has no variant {wanted!r}")
    shown = [p for p in previews or () if p.get("theme") == THEME and p.get("chapter")]
    mine = [p for p in shown if p["chapter"] == code]
    name = wanted or _rarest(list(chapter["variants"]), [str(p.get("variant")) for p in mine], run_key)
    chosen, effect = chapter["variants"][name], None
    if chosen["form"] == "effect":
        effect = chapter["effects"][0] if wanted else \
            _rarest(chapter["effects"], [str(p.get("carry")) for p in mine], run_key)
    owed = dict.fromkeys(GROUPS, 0.0) if wanted else behind(previews)
    colour = chosen["colour"] if wanted else _colour_due([str(p.get("colour_world")) for p in shown])
    REEL = {"colour": colour, "palette": chapter["palette"]["name"],
            "zones": zones(code, colour),
            "code": code, "variant": name, "name": chapter["name"], "form": chosen["form"], "effect": effect,
            "ending": ending_test.assign(previews, code, doc["end_cover"]),
            "start_s": float(chosen["start_s"]), "bars": int(chosen["bars"]), "shares": made_up(shares_of(chapter), owed),
            "opens": _opens(owed),
            "scenes": chapter["scenes"], "movement": chapter["movement"], "payoff": tuple(chapter["payoff"]),
            "cut": dict(doc["long_cut"] if chosen["form"] == "long" else chapter["cut"])}
    print(f"BLUR CLUB [{code}] {chapter['name']}, variant {name}: {chosen['form']}"
          + (f" ({effect})" if effect else "") + f", {chapter['palette']['name']} / {colour}, {doc['look']['name']} at {doc['look']['intensity']:.0%}, "
          f"from {chosen['start_s']:.2f} s, {chosen['bars']} bars, ends {'on its cover' if REEL['ending'] == 'cover' else 'without the cover'}")
    if any(owed.values()):
        print("BLUR CLUB shares: behind by " + ", ".join(f"{g} {v:+.2f}" for g, v in owed.items()) + " Reels, so this one aims at "
              + ", ".join(f"{g} {v:.0%}" for g, v in REEL["shares"].items()) + (f" and opens with {REEL['opens']}" if REEL["opens"] else ""))
    return REEL


def reset() -> None:
    global REEL
    REEL = None


def song_part(reel: dict, bpm: float) -> dict:
    """Where the excerpt starts and how long it is. The start is given half a bar early: the analysis takes the first
    downbeat after it, and that is the one meant even when its grid sits a little off."""
    bar = 240.0 / bpm
    length = reel["bars"] * bar
    return {"fixed_start": max(0.0, reel["start_s"] - bar / 2), "target": round(length, 2),
            "min": round(length - 0.45 * bar, 2), "max": round(length + 0.45 * bar, 2)}


def direct(plan: dict) -> dict:
    """The director's plan with this chapter's shot lengths and colours. Its colour world is a grade in zones
    (grading.zone_grade) instead of a tint over the whole picture, with a faint light leak now and then as in the corner of
    the cover; no black-and-white Reel, no flash, no zoom punch."""
    if not REEL:
        return plan
    cut = dict(plan.get("cut") or {}, **REEL["cut"])
    look = dict(plan.get("look") or {}, slowmo_share=list(cut["slowmo"]), zones=REEL["zones"], transitions=["light_leak"], flash=False,
                light_leaks=True, leak_every=LEAK_EVERY, leak_inside=True, punch_in_above=None, bw_share=0.0, bw_share_range=None)
    return dict(plan, cut=cut, look=look, grade=[], dominant_colour=REEL["palette"], colour_hex=max(REEL["zones"]["colours"], key=lambda c: c[1])[0])


def flashing(path) -> int | None:
    """Flashes per second of the finished Reel when they are too many (WCAG 2.3.1), else None."""
    found = flashes_per_second(path)
    print(f"BLUR CLUB flash check of the finished Reel: {found} per second at most ({MAX_FLASHES} allowed)")
    return found if found > MAX_FLASHES else None


# ------------------------------------------------------------------ which scene belongs here

def chosen() -> frozenset[str]:
    """Recordings a trial is made of and nothing else (CARLECOOL_FOOTAGE, form of the daily Reel, manual runs only):
    "CEC-HIP-056 CEC-HIP-060:063". Empty in every regular run."""
    out: set[str] = set()
    for part in re.split(r"[\s,]+", os.getenv("CARLECOOL_FOOTAGE", "").strip().upper()):
        if not part:
            continue
        found = re.fullmatch(r"(CEC-[A-Z0-9]{2,5}-)(\d{3})(?::(\d{3}))?", part)
        if not found or int(found[3] or found[2]) < int(found[2]):
            raise ValueError("CARLECOOL_FOOTAGE: names of recordings such as CEC-HIP-056 or CEC-HIP-056:060")
        out |= {f"{found[1]}{n:03d}" for n in range(int(found[2]), int(found[3] or found[2]) + 1)}
    return frozenset(out)


def least(clips: dict | None = None) -> dict:
    """Usable scenes each world needs. In a trial with chosen recordings: MIN_CHOSEN of whatever they show."""
    if not chosen():
        return LEAST if clips is None else MIN_CLIPS
    return {g: MIN_CHOSEN if share >= max(_aim().values()) else 0 for g, share in _aim().items()}


def group(entry):
    if not entry.get("private_scene") or entry.get("consent") is not True:
        return None
    if chosen() and entry.get("camera_id") not in chosen():
        return None
    from .theme_gate import _has, _norm
    if entry.get("camera_id") in WITH_APP:
        from .social_ui import clean
        if not clean(entry):
            return None
    title, theme = _norm(str(entry.get("title") or "")), entry.get("theme")

    def names(words):
        return any(_has(title, w) for w in words)
    if "montage" in title:  # has cuts of its own: neither a held payoff nor a clean cut on the beat
        return None
    if theme in CLUB_THEMES:
        if names(LIGHT_CLUB):
            return "light"
        return "club" if names(CLUB_WORDS) and not names(DESK_WORDS) else None
    # Only ballet the owner shared with other directors. Scenes from Creative Commons videos are not: they need the
    # name of their author in the caption, and nothing writes that for private scenes yet.
    if entry.get("shared_ballet") is True and theme == "ballet_dance":
        if names(PARADE_WORDS):
            return None
        if names(STREET_WORDS):
            return "dance"
        return "ballet" if "ballet" in title else "dance" if "danc" in title else None
    if theme == "hiphop_archive" and ["visual_sampling", "hiphop_archive"] in entry.get("shared_archive_routes", ()):
        return "dance" if any(w in title for w in ("danc", "footwork")) else None
    if theme == "step_knot":  # owner, 31 Dec: step dance selectively, where it fits the underground
        return "dance" if "danc" in title and _luma(entry) <= DARK else None
    if theme == "infinite_motion":
        return "light" if names(LIGHT_WORDS) else None
    return None


def film(entry) -> str:
    """The original film of a scene. All step dance counts as one: at most one scene per Reel, then a rest."""
    if entry.get("theme") == "step_knot":
        return "step dance"
    return str(entry.get("source_hash") or entry.get("page_url") or entry.get("id"))


def _luma(entry) -> float:
    value = (entry.get("dna") or {}).get("luma")
    return 1.0 if value is None else float(value)


def suits(entry, record, scenes) -> float:
    """0–1: brightness, movement and place this chapter asks for. What was not measured counts as neutral."""
    lo, hi = scenes["luma"]
    luma = (entry.get("dna") or {}).get("luma")
    light = 0.5 if luma is None else 1.0 - min(1.0, max(lo - luma, luma - hi, 0.0) / 0.25)
    # a calm chapter needs movements that can land on the music too, so a clear hit is never unfit
    table = {"calm": {"flow": 1.0, "hold": 0.6, "hit": 0.7}, "strong": {"hit": 1.0, "flow": 0.5, "hold": 0.0}}
    move = table[scenes["movement"]].get((record or {}).get("fit"), 0.5)
    from .theme_gate import _has, _norm
    title = _norm(str(entry.get("title") or ""))
    place = 1.0 if any(_has(title, w) for w in PLACES) else 0.5
    return round(0.4 * light + 0.4 * move + 0.2 * place, 4)


def suited(entries: dict, records: dict, scenes, need: int) -> set:
    """The scenes that fit the chapter; the next best ones only fill a small archive."""
    if not scenes:
        return set(entries)
    value = {cid: suits(e, records.get(cid), scenes) for cid, e in entries.items()}
    ranked = sorted(entries, key=lambda cid: (-value[cid], cid))
    fits = [cid for cid in ranked if value[cid] >= 0.7]
    return set(fits if len(fits) >= need else ranked[:need])


def rested(ids, index: dict, used_at: dict, need: int, now: datetime | None = None) -> set:
    """Scenes of films that were in no review mail of the last days. When fewer than `need` films are left, those
    shown longest ago come back first."""
    last: dict[str, str] = {}
    for cid, entry in index.items():
        source = film(entry)
        last[source] = max(last.get(source, ""), (used_at or {}).get(cid) or "")
    films = sorted({film(index[cid]) for cid in ids}, key=lambda s: (last[s], s))
    edge = ((now or datetime.now(timezone.utc)) - timedelta(days=settings()["film_rest_days"])).isoformat()
    free = [s for s in films if last[s] < edge]
    allowed = set(free if len(free) >= need else films[:need])
    return {cid for cid in ids if film(index[cid]) in allowed}


def counts(limit: int, shares: dict | None = None) -> dict:
    """How many scenes of each world are offered to the edit."""
    limit, need = max(11, limit), least({})
    return {g: max(need[g] + RESERVE if need[g] else 0, round(limit * s), 1 if s else 0)
            for g, s in (shares or shares_of(None)).items()}


# ------------------------------------------------------------------ strobe light

def flashes_per_second(path, fps: int = 24) -> int:
    """Most general flashes in any second, on at least a quarter of the picture (WCAG 2.3.1:
    a flash is a pair of opposite changes of ≥ 10 % relative luminance, darker side < 0.8)."""
    import numpy as np
    w, h = 9, 16
    p = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vf", f"fps={fps},scale={w}:{h}:flags=area,format=gray",
                        "-f", "rawvideo", "-"], capture_output=True, timeout=120, check=True)
    n = len(p.stdout) // (w * h)
    if n < 3:
        return 0
    lum = (np.frombuffer(p.stdout[:n * w * h], dtype=np.uint8).reshape(n, -1) / 255.0) ** 2.2
    changes = np.zeros((n, w * h), dtype=np.int32)
    for c in range(w * h):
        low = high = lum[0, c]
        direction = 0
        for t in range(1, n):
            x = lum[t, c]
            low, high = min(low, x), max(high, x)
            if direction <= 0 and x - low >= 0.1 and low < 0.8:
                changes[t, c], direction, high = 1, 1, x
            elif direction >= 0 and high - x >= 0.1 and x < 0.8:
                changes[t, c], direction, low = 1, -1, x
    total = np.vstack([np.zeros((1, w * h), dtype=np.int64), np.cumsum(changes, axis=0)])
    window = min(fps, n)
    pairs = (total[window:] - total[:-window]) // 2
    return int(np.quantile(pairs, 0.75, axis=1, method="lower").max())


def _source_fps(path) -> float:
    from .look import probe_fps
    return float(probe_fps(Path(path)) or 30.0)


def steady(video, *, smooth: bool = True):
    """The scene, safe to watch: unchanged, with light trails instead of strobe, or None."""
    before = flashes_per_second(video.path)
    if before <= SCENE_FLASHES:
        return video
    if smooth:
        source, fps = Path(video.path), _source_fps(video.path)
        for seconds in SMOOTH_S:
            out = source.with_name(f"{source.stem}-steady{int(seconds * 100)}.mp4")
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(source), "-an", "-vf",
                            f"tmix=frames={max(3, min(60, round(fps * seconds)))}", "-c:v", "libx264", "-preset",
                            "medium", "-crf", "16", "-pix_fmt", "yuv420p", str(out)],
                           check=True, capture_output=True, timeout=300)
            after = flashes_per_second(out)
            if after <= SCENE_FLASHES:
                print(f"BLUR CLUB strobe: {video.id} {before} → {after} flashes/s (light trails)")
                return replace(video, path=str(out))
            os.unlink(out)
    print(f"BLUR CLUB strobe: {video.id} left out ({before} flashes/s)")
    return None


def lit(video, fps: int = 24):
    """The scene without its black stretches (a strobe pause, a fade), or None when too little is left."""
    import numpy as np
    p = subprocess.run(["ffmpeg", "-v", "error", "-i", str(video.path), "-vf",
                        f"fps={fps},scale=18:32:flags=area,format=gray", "-f", "rawvideo", "-"],
                       capture_output=True, timeout=120, check=True)
    n = len(p.stdout) // (18 * 32)
    bright = np.frombuffer(p.stdout[:n * 18 * 32], dtype=np.uint8).reshape(n, -1).mean(axis=1) >= BLACK
    if n and bright.all():
        return video
    best, start = (0, 0), None
    for t in range(n + 1):
        if t < n and bright[t]:
            start = t if start is None else start
        elif start is not None:
            best, start = max(best, (t - start, -start)), None
    length, begin = best[0] / fps, -best[1] / fps
    if length < LIT_S:
        print(f"BLUR CLUB: {video.id} left out (only {length:.1f} s without black)")
        return None
    source = Path(video.path)
    out = source.with_name(f"{source.stem}-lit.mp4")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{begin:.3f}", "-i", str(source), "-t", f"{length:.3f}", "-an",
                    "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p", str(out)],
                   check=True, capture_output=True, timeout=300)
    print(f"BLUR CLUB: {video.id} uses {begin:.1f}–{begin + length:.1f} s (black removed)")
    return replace(video, path=str(out), duration=round(length, 3))


# ------------------------------------------------------------------ selection

def pool(data, limit, exclude, prefer, locked, used_at, plan, director="diamond_visuals"):
    if director not in DIRECTORS:
        raise ValueError("BLUR CLUB is not available for this director")
    from . import library, scene_store, sync_v4
    _, _, index = scene_store.runtime()
    reel = REEL or {}
    if chosen() and REEL:       # the shares of the worlds that were chosen, whatever the chapter wants otherwise
        there = Counter(g for g in map(group, index.values()) if g)
        if not there:
            raise ValueError("BLUR CLUB: none of the chosen recordings can be used")
        REEL.update(shares={g: there[g] / sum(there.values()) for g in GROUPS}, opens=None)
        print(f"BLUR CLUB trial with chosen recordings only: {dict(there)} scenes")
    need = least({})
    records = scene_store.motion() if reel and sync_v4.enabled() else {}
    picked, films = [], set()
    for kind, count in counts(limit, reel.get("shares")).items():
        if not count:
            continue
        members = {cid: e for cid, e in index.items() if group(e) == kind}
        if reel.get("form") == "long":  # one take has to carry both ends of the Reel
            takes = {cid: e for cid, e in members.items() if float(e.get("seconds") or 0) >= LONG_TAKE_S}
            members = takes if len({film(e) for e in takes.values()}) > need[kind] else members
        want = 2 * count  # reserve: the strobe and black checks and the film rule leave scenes out
        eligible = rested(suited(members, records, reel.get("scenes"), 3 * want), index, used_at, want)
        eligible |= set(prefer) & set(members)
        scene_store.hydrate(data, director, THEME, (set(index) - eligible) | set(exclude),
                            set(prefer) & eligible, locked, want, used_at=used_at, plan=plan)
        scoped = {"clips": {cid: e for cid, e in data.get("clips", {}).items() if cid in eligible}}
        fresh = library.candidates(scoped, director=director, theme=THEME,
                                   exclude=set(exclude) | (set(locked) - set(prefer)),
                                   limit=2 * want, plan=plan, used_at=used_at, prefer=prefer)
        if len(fresh) < want:
            fresh += library.candidates(scoped, director=director, theme=THEME,
                                        exclude=set(exclude) | {v.id for v in fresh},
                                        limit=want - len(fresh), plan=plan, used_at=used_at)
        safe, again = [], []
        for video in fresh:
            if len(safe) == count:
                break
            source = film(index[video.id])
            if source in films and video.id not in prefer:
                again.append(video)
                continue
            video = _usable(video, kind)
            if video is not None:
                safe.append(video)
                films.add(source)
        for video in again:  # a second scene of one film only where the Reel would fail without it
            if len(safe) >= need[kind]:
                break
            video = _usable(video, kind)
            if video is not None:
                print(f"BLUR CLUB: {video.id} is a second scene of its film (too few other {kind} films)")
                safe.append(video)
        if len(safe) < need[kind]:
            raise ValueError(f"BLUR CLUB needs at least {need[kind]} usable {kind} clips")
        print(f"BLUR CLUB {kind}: {len(safe)} of {count} scenes ({len(members)} in the archive, {len(eligible)} fit "
              "the chapter and are rested)")
        picked.extend(safe)
    return picked


def design(entry: dict) -> bool:
    """A design video: only for art cuts, never a scene of the film."""
    return str(entry.get("camera_id") or "").startswith(tuple(settings()["art"]["recordings"]))


def art(data: dict, used_at: dict, prefer=(), run_key: str = "") -> dict | None:
    """The design video of this Reel's art cuts with their rules (art_cuts.plan), or None. Always one for the whole Reel: the one
    kept in a revision, else the one shown longest ago. None of them is ever a scene of the film (`group`)."""
    rules = settings()["art"]
    if not rules["on"] or (REEL or {}).get("form") not in ("cut", "effect") or chosen():
        return None
    from . import library, quarantine, scene_store, social_ui
    from .stylegate import blocked_clips, blocked_words
    _, _, index = scene_store.runtime()
    gone = {*blocked_clips(), *os.getenv("CARLECOOL_REPLACED_CLIPS", "").split(",")}
    mine = [cid for cid, e in index.items() if design(e) and e.get("private_scene") is True and e.get("consent") is True
            and group(e) is None and cid not in gone]
    draw = lambda cid: hashlib.sha256(f"{run_key}|{cid}".encode()).hexdigest()  # noqa: E731
    for cid in sorted(mine, key=lambda c: (c not in prefer, (used_at or {}).get(c, ""), draw(c))):
        try:
            scene_store.hydrate_ids(data, [cid])
        except Exception as exc:        # an ornament: the Reel is made without it
            print(f"Art cuts: {cid} not available ({type(exc).__name__})")
            continue
        video = library.to_video(dict(index[cid], id=cid))
        if quarantine.rights_issue(video) or blocked_words(video) or social_ui.with_text({cid: video.path}):
            print(f"Art cuts: {cid} left out (rights, words or text in the picture)")
            continue
        print(f"Art cuts: {index[cid].get('camera_id')}, {len(mine)} design clips in the archive")
        return {**rules, "id": cid, "title": video.title, "path": video.path, "video": video}
    print(f"Art cuts: none usable ({len(mine)} design clips in the archive)")
    return None


def _usable(video, kind: str):
    # a ballet scene has to stay sharp: no trails there, the next scene is taken instead
    video = steady(video, smooth=kind != "ballet")
    return video and lit(video)


def keeps_mix(i, groups, remaining, need):
    """May clip `i` be left out? Not when its world would then have too few clips for its share.

    Run 51532035061: three dance clips, the people rule took one (a dancer in a hoodie at night has no
    detectable face), the scene check another: one was left and no Reel came out."""
    kind = groups.get(i)
    if kind not in GROUPS:
        return True
    few = least({})[kind]
    floor = max(few + RESERVE if few else 0, round(need * _aim()[kind]))
    return sum(groups.get(j) == kind for j in remaining) > floor


# ------------------------------------------------------------------ opening and payoff

def _sharpness(dna, i):
    value = (dna[i] or {}).get("sharpness") if i < len(dna or ()) else None
    return None if value is None else float(value)


def openers(groups, dna, left_out=()) -> set:
    """The first second belongs to a dancing body, never to a crowd or a light: to the world whose turn it is, where it
    has a clip left."""
    bodies = {i for i, g in groups.items() if g in ("ballet", "dance") and i not in left_out}
    return {i for i in bodies if groups[i] == (REEL or {}).get("opens")} or bodies


def payoffs(groups, dna, left_out=()) -> dict:
    """Payoff score (0–1): the sharper half of the chapter's dancing scenes, the most moving one first."""
    kinds = (REEL or {}).get("payoff") or ("ballet",)
    bodies = [i for i, g in groups.items() if g in kinds and i not in left_out]
    ranked = sorted(bodies, key=lambda i: (_sharpness(dna, i) or 0.0, -i), reverse=True)
    best = sorted(ranked[:max(1, (len(ranked) + 1) // 2)], reverse=True,
                  key=lambda i: (float((dna[i] or {}).get("motion") or 0.0) if i < len(dna or ()) else 0.0, -i))
    return {i: round(1.0 - 0.5 * k / max(1, len(best)), 4) for k, i in enumerate(best)}


def story() -> dict:
    """What the edit has to know about this variant."""
    if not REEL:
        return {}
    # One idea per Reel: the cut alone, one carrying effect, or long takes with the small zoom on the beat.
    # The cover at the end comes every other time (ending_test); the last frame meets the first either way.
    # The loop is planned first: one clip opens and closes the Reel in one movement (edit._cuts_for_loop).
    out = {"carry": REEL["effect"], "beat_zoom": "on" if REEL["form"] == "long" else "off", "end_card": REEL["ending"] == "cover", "loop": True, "must": True,
           "movement": REEL["movement"]}       # every visible movement belongs to the music (sync_plan, `care`)
    if REEL["form"] == "long":
        out.update(max_shots=LONG_SHOTS[REEL["bars"]], max_shot_s=REEL["cut"]["max"])
    return out


def stage(board, durations, groups, eligible, slot, scores, locked=()):
    """The picture this theme lives from, whatever earlier steps did to the storyboard: a sharp dancing scene in the
    payoff slot (→ its clip), and never one clip twice in a row.
    Cut times stay. The opening, the ending and `locked` slots are not touched."""
    from .cinematic import Shot
    from .grace_grit import _free_offset
    if (REEL or {}).get("form") == "long":
        return _takes(board, durations, groups, eligible, scores), None
    out, clip = list(board), None
    keep = {0, len(out) - 1} | {k for k in locked if k is not None}

    def fresh(k, sources):
        """The first of `sources` that fits slot k, not next to itself, on footage not shown yet."""
        near = {out[j].source_index for j in (k - 1, k + 1) if 0 <= j < len(out)}
        rest = [sh for j, sh in enumerate(out) if j != k]
        for source in sources:
            if source not in near and durations[source] + 1e-6 >= out[k].duration:
                offset = _free_offset(source, out[k].duration, durations, rest)
                if offset is not None:
                    return Shot(source, offset, out[k].duration)
        return None
    if slot is not None and 0 < slot < len(out) - 1:
        sharp = sorted((i for i in eligible if i < len(scores) and scores[i] is not None), key=lambda i: -scores[i])
        if out[slot].source_index in sharp:
            clip = out[slot].source_index
        else:
            shot = fresh(slot, sharp)
            if shot is not None:
                out[slot], clip = shot, shot.source_index
        keep.add(slot)
    for k in range(1, len(out)):
        if out[k].source_index != out[k - 1].source_index:
            continue
        j = k if k not in keep else k - 1
        if j in keep:
            continue
        used = [sh.source_index for sh in out]
        kind = groups.get(out[j].source_index)
        shot = fresh(j, sorted((i for i in eligible if groups.get(i) in GROUPS),
                               key=lambda i: (used.count(i), groups.get(i) != kind, i)))
        if shot is not None:
            out[j] = shot
    return out, clip


def _takes(board, durations, groups, eligible, scores) -> list:
    """The few takes of a long Reel: a dancing body opens it, other worlds answer, and the take of the opening ends it:
    played again and again, that is one long take. Every other clip once, cut times stay, and a take that already fits
    its place stays too. Where the opening clip is too short for that, a sharp dancing scene ends the Reel."""
    from .cinematic import Shot
    from .grace_grit import _free_offset
    out, last = list(board), len(board) - 1
    bodies = [i for i in eligible if groups.get(i) in ("ballet", "dance")]
    sharp = sorted((i for i in eligible if i < len(scores) and scores[i] is not None), key=lambda i: -scores[i])
    placed: dict = {}
    first = out[0].source_index
    if last > 1 and first in bodies and durations[first] >= out[0].duration + out[last].duration:
        placed = {0: first, last: first}
        if out[last].source_index != first:
            out[last] = Shot(first, 0.0, out[last].duration)       # its moment follows from the seal (look.seal_loop)
    for k in dict.fromkeys((last, 0, *range(1, last))):
        if k in placed:
            continue
        now = out[k].source_index
        if k == last:
            wishes, fits = [*sharp, *bodies], now in sharp
        elif k == 0:
            wishes, fits = bodies, now in bodies
        else:
            near = [groups.get(placed[j]) for j in (k - 1, k + 1) if j in placed]
            wishes = sorted((i for i in eligible if groups.get(i) in GROUPS), key=lambda i: (near.count(groups[i]), i))
            fits = groups.get(now) in GROUPS and groups.get(now) not in near
        if fits and now not in placed.values():
            placed[k] = now
            continue
        choice = next((i for i in wishes if i not in placed.values() and durations[i] + 1e-6 >= out[k].duration), None)
        placed[k] = now if choice is None else choice
        if choice is not None:
            out[k] = Shot(choice, _free_offset(choice, out[k].duration, durations, []) or 0.0, out[k].duration)
    return out


def signature(details, groups, dna) -> dict:
    """What this Reel is within the EP, read from the finished edit."""
    shots = details.get("edit_plan") or []
    first, last = (shots[0].get("source_index"), shots[-1].get("source_index")) if shots else (None, None)
    payoff = last if (REEL or {}).get("form") == "long" else (details.get("payoff") or {}).get("clip")
    return {**{k: (REEL or {}).get(k) for k in ("code", "variant", "name", "form", "effect", "colour")},
            "opening": groups.get(first), "payoff": groups.get(payoff),
            "clips": len({s.get("source_index") for s in shots}), "ending": ending_test.realised(details),
            "effect_shown": [e.get("verified") for e in (((details.get("v3") or {}).get("sampling") or {}).get("effects") or ())]}


# ------------------------------------------------------------------ screen time

def ratio(shots, groups):
    """Screen time per world. `ok`: nothing foreign in the Reel and dancing bodies in at least half of it.
    `far_off`: worlds more than SOFT away from their share, named in the report and never a reason to stop."""
    durations = dict.fromkeys((*GROUPS, "other"), 0.0)
    for shot in shots:
        i, seconds = ((shot.get("source_index"), shot.get("duration")) if isinstance(shot, dict)
                      else (shot.source_index, shot.duration))
        kind = groups.get(i)
        durations[kind if kind in GROUPS else "other"] += float(seconds or 0)
    total, aim = sum(durations.values()), _aim()
    now = {g: durations[g] / total if total else 0.0 for g in GROUPS}
    return {**{f"{g}_share": round(s, 4) for g, s in now.items()}, "other_seconds": round(durations["other"], 4),
            "far_off": [g for g in GROUPS if abs(now[g] - aim[g]) > SOFT + 1e-9],
            "ok": bool(total and durations["other"] < 1e-6 and now["ballet"] + now["dance"] >= MIN_BODY - 1e-9)}


def balance(board, durations, groups, eligible, locked=(), reuse=False):
    """Swap takes only while a world is far off its share, with the cut times intact (see grace_grit.balance).
    The few takes of a "long" Reel are chosen for their picture and never swapped for a share."""
    from .cinematic import Shot
    from .grace_grit import _free_offset
    out = list(board)
    locked = set(locked)
    total = sum(sh.duration for sh in out)
    if not total:
        raise ValueError("BLUR CLUB needs a nonempty timeline")
    aim, slack = _aim(), 1.0 if (REEL or {}).get("form") == "long" else SOFT
    available = [i for i in eligible if groups.get(i) in GROUPS]

    def error(now):
        bodies = max(0.0, MIN_BODY * total - now["ballet"] - now["dance"])
        return sum(max(0.0, abs(now[g] - aim[g] * total) - slack * total) for g in GROUPS) + bodies + now["other"]
    for _ in range(2 * len(out)):
        now = dict.fromkeys((*GROUPS, "other"), 0.0)
        for sh in out:
            now[groups.get(sh.source_index) if groups.get(sh.source_index) in GROUPS else "other"] += sh.duration
        used, current = {sh.source_index for sh in out}, error(now)
        if current < 1e-6:
            break
        options, again = [], []
        for k, sh in enumerate(out):
            old = groups.get(sh.source_index) if groups.get(sh.source_index) in GROUPS else "other"
            if k in locked:
                continue
            near = [out[j].source_index for j in (k - 1, k + 1) if 0 <= j < len(out)]
            for source in available:
                new = groups[source]
                if new == old or durations[source] + 1e-6 < sh.duration:
                    continue
                if source in used and (not reuse or source in near
                                       or _free_offset(source, sh.duration, durations, out) is None):
                    continue
                after = dict(now)
                after[old] -= sh.duration
                after[new] += sh.duration
                if error(after) + 1e-6 < current:
                    contrast = sum(groups.get(j) != new for j in near)
                    (again if source in used else options).append((error(after), -contrast, k, source))
        if not options and not again:
            break
        _, _, k, source = min(options or again)
        out[k] = Shot(source, _free_offset(source, out[k].duration, durations, out), out[k].duration)
    return out
