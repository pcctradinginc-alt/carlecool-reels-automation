"""One theme per Reel (owner, 26 Nov: "das Video ist nicht stimmig").

Reel #54 mixed six worlds (NYC architecture, aerial clouds, a 1940s farm film, a skate
park, a meadow, an AI clip) because 7 of ~50 search words per style were drawn at random,
and its text line promised a studio that never appeared. Now every Reel picks ONE theme
of its style; the search words, the signature roles, the archive share and the text line
all come from that theme. The car and the US flag stay in every Reel (owner's rule) —
as part of the scene, not as a separate world.

Themes rotate evenly per style (least used in the preview history first).
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

# words: Coverr search words (≤ 2 words each, Coverr matches every word)
# roles: signature roles that fit the scene (flag + car are always added by main.py)
# archive: max. public-domain home movies (they are sunny 1940s–70s daylight footage)
# lines: on-screen text hook candidates (hooktext.py) — only lines the pictures can keep
THEMES: dict[str, dict[str, dict]] = {
    "rubin": {
        "studio": {"label": "Studio",
                   "words": ("record player", "turntable", "mixing console", "tape recorder", "reel tape",
                             "piano", "synthesizer", "white room", "wooden interior", "vinyl records"),
                   "roles": ("gear", "friends"), "archive": 0,
                   "lines": ("pov: the studio after everyone left", "pov: 2 am, one more take")},
        "coast": {"label": "Küste",
                  "words": ("beach house", "ocean", "sunlight window", "empty beach", "waves",
                            "white room", "porch", "golden hour", "silhouette", "rain"),
                  "roles": ("woman", "friends"), "archive": 1,
                  "lines": ("pov: sunday morning, nowhere to be", "for the quiet hours")},
        "road": {"label": "Straße",
                 "words": ("empty road", "pickup truck", "diner", "golden hour", "desert road",
                           "highway", "parking lot", "gas station", "rooftop", "street"),
                 "roles": ("friends",), "archive": 1,
                 "lines": ("pov: driving nowhere on a sunday", "for the quiet hours")},
        "quiet": {"label": "Stille Stunden",
                  "words": ("rain", "window light", "staircase", "bedroom", "typewriter", "rocking chair",
                            "radio", "jukebox", "mirror", "sunlight window"),
                  "roles": ("woman", "gear"), "archive": 0,
                  "lines": ("for the quiet hours", "pov: sunday morning, nowhere to be")},
    },
}
# Creative Directors (27 Nov): every director file brings its own themes (directors/*.json).
from . import directors as _directors  # noqa: E402
for _name, _themes in _directors.table("themes").items():
    THEMES[_name] = {t: {k: v for k, v in info.items() if k != "music"} for t, info in _themes.items()}
# Owner's master search list (6 Dec): extra motif / archive terms per theme, rule-checked
from . import search_terms as _search_terms  # noqa: E402
_search_terms.merge_into(THEMES)

# Merged themes (owner, 8 Dec): 30 themes found too little free portrait stock each (street,
# studio, minimal, cabin ... 5-6 clips per Reel). A theme with "merge": [...] takes over the
# search words, archive queries, prompts and text lines of the listed themes; those leave the
# rotation (still callable as a manual test run) and count toward the merged theme (ALIASES).
_LIST_KEYS = ("phrases", "archive_words", "archive_prompts", "lines", "prelinger_titles",
              "archive_allow", "dvids_queries")
ALIASES: dict[str, dict[str, str]] = {}
# Owner, 11 Dec: one world per Reel. A merged theme is only the roof for the rotation; every
# Reel draws ONE of its worlds (the parent's own part or one merged theme) and searches, looks
# and takes library clips from that world alone — no 1962 Kennedy film next to 4K Montauk.
OWN: dict[str, dict[str, dict]] = {}       # the parent's own part, saved before the merge
ACTIVE_WORLD: tuple[str, str] | None = None  # (key, parent) while a Reel uses the parent's own part
WORLD_MIN_USABLE = 6  # a world joins the draw with this many usable library clips


def _interleave(lists) -> list:
    out = []
    for i in range(max((len(x) for x in lists), default=0)):
        out += [x[i] for x in lists if i < len(x) and x[i] not in out]
    return out


import copy as _copy  # noqa: E402


def merge_themes(all_themes: dict[str, dict[str, dict]]) -> None:
    """Apply the directors' "merge" lists (in place, after search_terms.merge_into)."""
    for key, table in all_themes.items():
        for parent, info in list(table.items()):
            kids = [k for k in info.get("merge") or () if k in table and k != parent]
            if not kids:
                continue
            own = _copy.deepcopy(info)
            own.pop("merge", None)
            OWN.setdefault(key, {})[parent] = own
            parts = [info] + [table[k] for k in kids]
            words = _interleave([list(x.get("words") or ()) for x in parts])  # rotation sees every part
            info["words"] = tuple(words) if isinstance(info.get("words"), tuple) else words
            for k in _LIST_KEYS:
                merged = _interleave([list(x.get(k) or ()) for x in parts])
                if merged:
                    info[k] = merged
            for k in ("role_queries", "source_queries"):
                merged = {}
                for x in parts:
                    for sub, terms in (x.get(k) or {}).items():
                        merged[sub] = _interleave([merged.get(sub, []), list(terms)])
                if merged:
                    info[k] = merged
            info["archive"] = max(int(x.get("archive") or 0) for x in parts)
            # owner, 11 Dec: the six Lana themes rotate evenly ("lineup_weight" beats the sum)
            info["weight"] = float(info.get("lineup_weight") or sum(float(x.get("weight") or 1.0) for x in parts))
            # one strict scene would reject the other parts' pictures: merged themes run open
            for k in ("scene_reject", "search_mix", "years"):
                info.pop(k, None)
            if info.get("rotation") != "when_ready":  # owner, 11 Dec: Ranch & Outdoors waits for stock
                info.pop("rotation", None)
            for k in kids:
                table[k]["merged_into"] = parent
                ALIASES.setdefault(key, {})[k] = parent


merge_themes(THEMES)
# owner, 10 Dec: a variant director (LANA GOODVIBES, "extends": "lana") searches exactly like its
# base, including the master search list and the merged themes above
for _name, _doc in _directors.load_all().items():
    if _doc.get("extends") in THEMES and _name != _doc.get("extends"):
        THEMES[_name] = _copy.deepcopy(THEMES[_doc["extends"]])
        ALIASES[_name] = dict(ALIASES.get(_doc["extends"], {}))
        OWN[_name] = _copy.deepcopy(OWN.get(_doc["extends"], {}))
ALWAYS_ROLES = ("flag", "car")  # owner: US flag and a classic car in every Reel

# Music first (26 Nov): which kind of song suits a theme. Classes from analysis.py:
# tempo slow < 95 ≤ mid < 125 ≤ fast BPM; sound dark < 1800 ≤ warm < 2500 ≤ bright Hz
# (spectral centroid); percussion sparse < 0.15 ≤ groove; spacious = loud/quiet ≥ 2.8.
# "Energy" is left out: it reads 1.0 for every song of the EP (saturated, no signal).
MUSIC = {
    ("rubin", "studio"): {"tempo": "mid", "drive": "groove"},
    ("rubin", "coast"): {"tempo": "slow", "space": "spacious"},
    ("rubin", "road"): {"tempo": "mid", "sound": "warm"},
    ("rubin", "quiet"): {"tempo": "slow", "sound": "dark", "drive": "sparse"},
}
for _name, _themes in _directors.table("themes").items():
    MUSIC.update({(_name, t): dict(info.get("music") or {}) for t, info in _themes.items()})
ORDER = {"tempo": ("slow", "mid", "fast"), "sound": ("dark", "warm", "bright"),
         "drive": ("sparse", "groove"), "space": ("tight", "spacious")}
WEIGHT = {"tempo": 0.35, "sound": 0.3, "drive": 0.2, "space": 0.15}  # energy, cover: no usable signal
MUSIC_SHARE = 0.6  # theme choice = 60 % musical fit + 40 % even rotation


def music_classes(features) -> dict[str, str]:
    """Classes of the song; a missing measurement (0) gives no class."""
    out = {}
    bpm = float(getattr(features, "bpm", 0) or 0)
    if bpm:
        out["tempo"] = "slow" if bpm < 95 else "mid" if bpm < 125 else "fast"
    hz = float(getattr(features, "timbre_hz", 0) or 0)
    if hz:
        out["sound"] = "dark" if hz < 1800 else "warm" if hz < 2500 else "bright"
    perc = float(getattr(features, "percussive", 0) or 0)
    if perc:
        out["drive"] = "sparse" if perc < 0.15 else "groove"
    dyn = float(getattr(features, "dynamics", 0) or 0)
    if dyn:
        out["space"] = "spacious" if dyn >= 2.8 else "tight"
    return out


def music_fit(key: str, theme: str, classes: dict[str, str]) -> float | None:
    """0..1: how well the song suits the theme (neighbouring class = half); None = unknown."""
    wants = MUSIC.get((key, theme)) or {}
    num = den = 0.0
    for dim, want in wants.items():
        have = classes.get(dim)
        if have is None:
            continue
        steps = abs(ORDER[dim].index(have) - ORDER[dim].index(want))
        num += WEIGHT[dim] * (1.0 if steps == 0 else 0.5 if steps == 1 and len(ORDER[dim]) > 2 else 0.0)
        den += WEIGHT[dim]
    return num / den if den else None


def key_for(style: str | None, variant: str | None) -> str | None:
    key = _directors.key(style, variant)
    return key if key in THEMES else None


def choose(style: str | None, variant: str | None, previews: list[dict], run_key: str,
           features=None) -> str | None:
    """Theme that suits the song best (60 %) while every theme keeps its turn (40 %)."""
    key = key_for(style, variant)
    if key is None:
        return None
    import os
    forced = os.getenv("CARLECOOL_THEME", "").strip().lower()
    if forced and forced in THEMES[key]:
        return forced  # manual test run (workflow input `theme`)
    # a theme that just failed for lack of material (main.main retry) is skipped once
    excluded = {x.strip() for x in os.getenv("CARLECOOL_THEME_EXCLUDE", "").lower().split(",") if x.strip()}
    # owner, 10 Dec: daily line-up — the second Lana Reel and LANA GOODVIBES never pick sport
    excluded |= {x.strip() for x in os.getenv("CARLECOOL_THEME_SKIP", "").lower().split(",") if x.strip()}
    rotation = [name for name, info in THEMES[key].items()
                if not info.get("tracks") and not info.get("merged_into")
                and info.get("rotation") != "off"] or list(THEMES[key])  # owner, 10 Dec: "off" = out
    # owner plan, 6 Dec: a new theme ("rotation": "when_ready") joins only with usable stock;
    # until then it runs only as a manual test (CARLECOOL_THEME above)
    waiting = [n for n in rotation if THEMES[key][n].get("rotation") == "when_ready"]
    if waiting:
        from . import library
        data = library.load()
        for n in waiting:
            # owner, 11 Dec: a roof theme is ready as soon as ONE of its worlds is (a Reel uses one)
            stocks = {w: library.theme_stock(data, key, w) for w in worlds(style, variant, n)}
            stock = max(stocks.values(), key=lambda x: (x["ready"], x["usable"]))
            if not stock["ready"]:
                print(f"Theme '{n}' not in rotation yet: {stock}")
                rotation.remove(n)
        rotation = rotation or [n for n in THEMES[key] if n not in waiting] or list(THEMES[key])
    # owner, 9 Dec: three Reels a day with three different themes, never the same theme twice a day
    from datetime import datetime, timedelta, timezone
    since = datetime.now(timezone.utc) - timedelta(hours=20)
    today = set()
    for entry in previews:
        try:
            at = datetime.fromisoformat(str(entry.get("at") or "").replace("Z", "+00:00"))
        except ValueError:
            continue
        if entry.get("style") == key and at.tzinfo and at >= since:
            today.add(ALIASES.get(key, {}).get(entry.get("theme"), entry.get("theme")))
    excluded |= today
    names = [name for name in rotation if name not in excluded] or rotation
    used = {n: 0 for n in names}
    for entry in previews:
        name = ALIASES.get(key, {}).get(entry.get("theme"), entry.get("theme"))
        if entry.get("style") == key and name in used and entry.get("kind", "daily") == "daily":
            used[name] += 1
    # Motif weights of the director (unified bible, 27 Nov: e.g. analog music 25 %, Royals
    # 10 %): a theme's use is counted relative to its weight. Equal weights = plain rotation.
    weight = {n: float(THEMES[key][n].get("weight") or 1.0) for n in names}
    top = max(weight.values())
    ahead = {n: used[n] * top / weight[n] for n in names}
    low, high = min(ahead.values()), max(ahead.values())
    classes = music_classes(features) if features is not None else {}

    def score(n):
        fair = 1.0 if high == low else (high - ahead[n]) / (high - low)
        fit = music_fit(key, n, classes)
        tie = int.from_bytes(hashlib.sha256(f"{run_key}|theme|{n}".encode()).digest()[:2], "big") / 65535 * 1e-3
        if fit is None:
            return fair + tie
        return MUSIC_SHARE * fit + (1 - MUSIC_SHARE) * fair + tie
    # never more than 2 Reels ahead of the least-used theme (no theme starves)
    eligible = [n for n in names if ahead[n] - low < 2] or names
    return max(eligible, key=score)


def get(style: str | None, variant: str | None, theme: str | None) -> dict | None:
    key = key_for(style, variant)
    if ACTIVE_WORLD == (key, theme) and theme in OWN.get(key or "", {}):
        return OWN[key][theme]  # this Reel uses only the parent's own part
    return THEMES.get(key or "", {}).get(theme or "")


def worlds(style: str | None, variant: str | None, theme: str | None) -> list[str]:
    """The worlds of a theme: itself (its own part) and every theme merged into it."""
    key = key_for(style, variant)
    table = THEMES.get(key or "", {})
    if not theme or theme not in table:
        return [theme] if theme else []
    return [theme] + [k for k in table[theme].get("merge") or () if k in table and k != theme]


def pick_world(style: str | None, variant: str | None, theme: str | None, previews: list[dict],
               run_key: str, data: dict | None = None) -> str | None:
    """Owner, 11 Dec: the one world of this Reel. Only worlds with usable library stock join
    (else the richest one); the least used world goes first, ties rotate per run."""
    ws = worlds(style, variant, theme)
    if len(ws) < 2:
        return theme
    forced = os.getenv("CARLECOOL_WORLD", "").strip().lower()
    if forced in ws:
        return forced
    key = key_for(style, variant)
    from . import library
    data = library.load() if data is None else data
    usable = {w: library.theme_stock(data, key, w)["usable"] for w in ws}
    ok = [w for w in ws if usable[w] >= WORLD_MIN_USABLE] or [max(ws, key=lambda w: (usable[w], -ws.index(w)))]
    used = {w: 0 for w in ok}
    for entry in previews:
        if entry.get("style") == key and entry.get("theme") in used:
            used[entry["theme"]] += 1
    def tie(w):
        return hashlib.sha256(f"{run_key}|world|{w}".encode()).hexdigest()
    world = min(ok, key=lambda w: (used[w], tie(w)))
    print(f"World: {world} of {theme} — usable stock {usable}, used {used}")
    return world


def use_world(style: str | None, variant: str | None, theme: str | None, world: str | None) -> None:
    """Let get() answer with the parent's own part while this Reel uses it."""
    global ACTIVE_WORLD
    key = key_for(style, variant)
    ACTIVE_WORLD = (key, world) if world and world == theme and world in OWN.get(key or "", {}) else None


def roof(style: str | None, variant: str | None, theme: str | None) -> str | None:
    """The rotation theme a world belongs to."""
    return ALIASES.get(key_for(style, variant) or "", {}).get(theme or "", theme)


SONG_MOTIFS = Path(__file__).resolve().parent.parent / "data" / "song-motifs.json"


def song_motif(track_id: str) -> dict | None:
    try:
        plan = json.loads(SONG_MOTIFS.read_text(encoding="utf-8")).get(str(track_id))
    except FileNotFoundError:
        return None
    if plan and plan["director"] in _directors.active() and plan["theme"] in THEMES.get(plan["director"], {}):
        return plan
    return None


# Owner, 8 Dec: no song decides the theme any more (10 EP songs were bound to one theme
# each, three of them to the thin 90s minimalism). Every song goes through the rotation.
SONG_BINDING = False


def for_track(track_id: str) -> tuple[str, str] | None:
    if not SONG_BINDING:
        return None
    plan = song_motif(track_id)
    if plan:
        return plan["director"], plan["theme"]
    for director in _directors.active():
        for theme, info in THEMES.get(director, {}).items():
            if str(track_id) in info.get("tracks", ()):
                return director, theme
    return None


def words(style, variant, theme, run_key: str, lanes: int, theme_only: bool = False) -> list[str]:
    """`lanes` search words: one classic car + the US flag, the rest from the theme.
    `theme_only` (cinematic, 28 Nov): every lane searches the theme — car and flag come
    through their own, stricter signature roles (search lanes brought a river for
    "land rover" and a Ford for "american flag" in Reel #92)."""
    info = get(style, variant, theme)
    if info is None:
        return []
    pool = list(info["words"])
    start = int.from_bytes(hashlib.sha256(f"{run_key}|themewords".encode()).digest()[:2], "big") % len(pool)
    pool = pool[start:] + pool[:start]
    # owner, 10 Dec: longest-unsearched terms first, dead terms last (data/search-rotation.json)
    from . import search_rotation as _rotation
    rot_key = f"{key_for(style, variant)}/{theme}"
    pool = _rotation.order(rot_key, pool)
    cars = ("g-class", "ford bronco", "jeep wrangler", "land rover", "classic car")  # owner, 30 Nov
    car = cars[int.from_bytes(hashlib.sha256(f"{run_key}|themecar".encode()).digest()[:1], "big") % len(cars)]
    if (_directors.get(key_for(style, variant)) or {}).get("v2"):
        # Creative Director System V2: the theme's own words only (rotation-ordered), no
        # owner master list, no generic sport terms, no car / flag lanes
        return pool[:lanes]
    if theme_only:
        # owner, 6 Dec: theme + emotion + B-roll + experiment lanes. Not for themes with a strict
        # scene (scene_reject, e.g. 90s minimalism): run 47640394322 searched "running on beach"
        # and "hotel room key" for a minimal Reel and the critic called it incoherent.
        if _search_terms.enabled() and info.get("search_mix", not info.get("scene_reject")):
            world = "night" if variant == "night" or style == "night" else (key_for(style, variant) or "lana")
            return _search_terms.mix(world, theme, info, pool, run_key, lanes)
        # owner, 10 Dec: sports themes search only bare sport terms (no cinematic / 4k /
        # broadcast modifiers: Coverr found 0–2 clips per modified term)
        if info.get("people") == "all":
            return sports_words(rot_key, run_key, lanes, theme)
        # owner, 9 Dec (sports): "priority_words" are searched in every Reel, two per run
        must = list(info.get("priority_words") or ())
        if must:
            k = int.from_bytes(hashlib.sha256(f"{run_key}|priority".encode()).digest()[:2], "big") % len(must)
            every = set(must)
            must = (must[k:] + must[:k])[:min(2, lanes)]
            rest = [w for w in pool if w not in every]
            if info.get("people") == "all":
                return _one_per_sport(must, rest, lanes)
            return must + rest[:lanes - len(must)]
        return pool[:lanes]
    return [car, "american flag"] + pool[:max(0, lanes - 2)]


# owner, 10 Dec: bare sport terms only (sports themes); extended list, filtered for the
# owner rules (no children, snow/ice, swimming, roller skates, brands) and the look.
# Owner, 10 Dec: the sports search runs in seven dimensions (sport, action, detail,
# location, aesthetic, emotion, lifestyle) with shares, plus generated SPORT + modifier
# combinations — data/sports-search.json. Terms are filtered for the owner rules.
SPORTS_SEARCH = json.loads((Path(__file__).resolve().parent.parent / "data" / "sports-search.json")
                           .read_text(encoding="utf-8"))


def _profile(theme: str) -> dict:
    return (SPORTS_SEARCH.get("themes") or {}).get(theme) or (SPORTS_SEARCH.get("themes") or {}).get("sportsday") or {}


def sports_pools(theme: str = "sportsday") -> dict[str, list[str]]:
    """The shared dimensions plus the theme's own SPORT + modifier combinations, without
    the terms that do not fit the theme's look (daylight / country club at night, neon by day)."""
    prof = _profile(theme)
    skip = tuple(prof.get("skip") or ())
    pools = {d: [w for w in ws if not any(x in w for x in skip)] for d, ws in SPORTS_SEARCH["dims"].items()}
    for d, templates in (prof.get("combos") or {}).items():
        for t in templates:
            for sport in prof.get("combo_sports") or ():
                w = t.format(s=sport)
                if w not in pools.setdefault(d, []):
                    pools[d].append(w)
    return pools


BARE_SPORTS = list(dict.fromkeys(w for t in (SPORTS_SEARCH.get("themes") or {"sportsday": 0})
                                 for ws in sports_pools(t).values() for w in ws))


def _shares(lanes: int, theme: str = "sportsday") -> dict[str, int]:
    shares = _profile(theme).get("shares") or {}
    exact = {d: lanes * float(v) for d, v in shares.items()}
    counts = {d: int(v) for d, v in exact.items()}
    for d in sorted(exact, key=lambda d: -(exact[d] - counts[d]))[:lanes - sum(counts.values())]:
        counts[d] += 1
    return counts


def _sport_stock(director_key: str, theme: str) -> dict[str, int]:
    """Usable library clips per sport family of this theme (gap-driven search: the sports
    with the fewest clips are searched first)."""
    try:
        from . import library
        data = library.load()
    except Exception:
        return {}
    have: dict[str, int] = {}
    for cid, e in (data.get("clips") or {}).items():
        if e.get("theme") == theme:
            fam = sport_of(str(e.get("query") or ""))
            have[fam] = have.get(fam, 0) + 1
    return have


def sports_words(rot_key: str, run_key: str, lanes: int, theme: str = "sportsday") -> list[str]:
    """Per dimension its share of the lanes; inside a dimension the sports alternate,
    the sports with the fewest library clips first, and the adaptive rotation picks
    (longest unsearched, then best measured yield)."""
    from . import search_rotation as _rotation
    stock = _sport_stock(rot_key.split("/")[0], theme)
    out: list[str] = []
    sport = focus_plan(run_key)[0] if focus() else None
    if sport:  # focus Reel: the focus sport's own terms make up the search (owner, 11 Dec)
        mine = list((SPORTS_SEARCH.get("focus_terms") or {}).get(sport) or [])
        pools = sports_pools(theme)
        mine += [w for d in pools.values() for w in d if sport_of(f" {w} ") == sport and w not in mine]
        return mine[:lanes]
    for d, n in _shares(lanes, theme).items():
        pool = sports_pools(theme).get(d) or []
        if not pool:
            continue
        k = int.from_bytes(hashlib.sha256(f"{run_key}|{d}".encode()).digest()[:2], "big") % len(pool)
        pool = _mix_sports(pool[k:] + pool[:k], stock)
        out += [w for w in _rotation.pick(rot_key, pool, n) if w not in out]
    return out[:lanes]


# Owner, 10 Dec (#271: three boxing searches, no tennis/baseball): one search per sport.
SPORTS = {
    "motorsport": ("formula 1", "formula one", "formel 1", "f1", "motorsport", "motor racing", "race car", "racing car", "grand prix", "formula racing",
                   "pit stop", "race track", "racetrack", "racing circuit", "checkered flag", "karting", "go kart",
                   "racing driver", "racing helmet"),
    "boxing": ("box", "boxer", "punch", "sparring", "ring", "heavyweight", "jab", "glove", "heavy bag", "speed bag",
               "wrapping hands", "hand wraps", "kickbox", "muay thai", "martial", "wrestl", "judo", "karate",
               "taekwondo", "jiu jitsu", "mma"),
    "racket": ("tennis", "racket", "serve", "pickleball", "padel", "squash", "badminton"),
    "baseball": ("baseball", "softball", "ballpark", "pitch", "pitcher", "batter", "batting", "dugout", "home run",
                 "catcher", "bat"),
    "basketball": ("nba", "basketball", "streetball", "hoop", "dribbl", "dunk", "slam", "jump shot", "free throw",
                   "three pointer", "layup", "pickup basketball"),
    "american football": ("american football", "football player", "football practice", "football training",
                          "football", "quarterback", "wide receiver", "running back", "touchdown", "tackle",
                          "huddle", "locker room"),
    "soccer": ("soccer", "football pitch", "freestyle football", "amateur football", "goal", "goalkeeper",
               "penalty", "free kick", "juggling"),
    "running": ("run", "runner", "sprint", "track", "jog", "marathon", "relay", "hurdle", "starting blocks",
                "long jump", "high jump", "pole vault", "javelin", "discus", "decathlon", "athletics",
                "stadium stairs", "stair running", "hill sprint", "triathlon", "parkour", "freerunning"),
    "gym": ("gym", "workout", "weight", "barbell", "dumbbell", "kettlebell", "jump rope", "training", "lift",
            "strength", "resistance", "functional", "circuit", "high intensity", "bodybuild", "powerlift",
            "bench press", "deadlift", "overhead press", "battle ropes", "rope climbing", "box jump",
            "plyometric", "calisthenics", "gymnastics rings", "conditioning", "muscular", "fitness",
            "sports performance", "personal training"),
    "water": ("rowing", "rower", "scull", "regatta", "sail", "yacht", "windsurf", "kitesurf", "surf", "paddle",
              "kayak", "canoe", "water ski", "wakeboard"),
    "golf": ("golf", "golfer", "country club"),
    "field": ("hockey", "rugby", "scrum", "lacrosse", "cricket"),
    "riding": ("horse", "equestrian", "show jumping", "polo", "bmx", "skate", "longboard", "cycling", "climb",
               "boulder", "archery", "fencing", "ballet", "dance"),
    "fans": ("fan", "crowd", "stand", "cheer", "flag", "scoreboard", "bleacher", "celebrat", "trophy"),
}


# Owner, 13 Dec ("Läufe scheitern häufig an den Suchwörtern"): broad vocabulary per sport —
# equipment, moves, places, people and the German / Dutch / French / Italian words archive
# titles use — so clips that clearly show the sport are no longer dropped by the title gate.
SPORTS_MORE = {
    "motorsport": ("racing", "race driver", "pit lane", "pitlane", "paddock", "pit crew", "grid girl",
                   "starting grid", "podium", "nascar", "indycar", "le mans", "touring car",
                   "drag race", "dragster", "speedway", "autodrom", "circuit", "monza", "silverstone",
                   "nurburgring", "steering wheel", "tyre change", "tire change", "motorcycle race",
                   "motocross", "superbike", "autorennen", "rennwagen", "rennfahrer", "autorace",
                   "course automobile", "corsa", "vintage race", "classic race", "hill climb"),
    "boxing": ("boxen", "boxkampf", "boxeur", "bokser", "boksen", "pugil", "punching bag", "bandage",
               "wrapping hand", "hand wrap", "uppercut", "hook punch", "shadowbox", "mouthguard",
               "corner man", "trainer pads", "focus mitts", "mitts", "fight night", "fighter", "knockout",
               "weigh in", "title fight", "boxing ring", "ringside", "ring ropes", "ring corner",
               "punching", "kick", "sparring partner", "dojo", "black belt", "grappl"),
    "racket": ("tennis court", "clay court", "grass court", "forehand", "backhand", "volley", 
               "tennis ball", "wimbledon", "roland garros", "table tennis", "ping pong",
               "tischtennis", "shuttlecock", "racquet", "tennisplatz", "tennisspiel", "baseline"),
    "baseball": ("inning", "home plate", "mound", "bullpen", "outfield", "infield", "shortstop",
                 "umpire", "strike out", "strikeout", "slide into", "base runner", "baseman", "glove and ball",
                 "batting cage", "little league", "world series", "minor league", "major league"),
    "basketball": ("backboard", "rebound", "point guard", "alley oop", "crossover",
                   "baller", "playground court", "half court", "full court", "net swish",
                   "basketbal", "korbball"),
    "american football": ("gridiron", "end zone", "linebacker", "lineman", "kickoff", "field goal",
                          "super bowl", "college football", "helmet", "shoulder pads", "punt",
                          "cheerleader", "marching band", "homecoming game", "friday night lights"),
    "soccer": ("fussball", "fußball", "voetbal", "calcio", "futbol", "fútbol", "striker", "midfielder",
               "defender", "header", "corner kick", "world cup", "kick off", "goal net", "pitch side",
               "match day", "matchday", "dribble", "cleats", "football boots", "football club", "fc ",
               "stadium", "ball at feet"),
    "running": ("laufen", "läufer", "hardlopen", "course à pied", "atletica", "leichtathletik", "atletiek",
                "running shoes", "lacing", "finish line", "start line", "starting gun", "stopwatch",
                "cross country", "trail run", "road race", "10k", "half marathon", "olympic",
                "olympics", "olympia", "shot put", "hammer throw", "steeplechase", "baton"),
    "gym": ("fitnessstudio", "turnen", "gymnast", "aerobic", "pilates", "yoga", "stretching", "warm up",
            "warmup", "squat", "lunge", "plank", "push up", "pushup", "pull up", "pullup", "chin up",
            "sit up", "situp", "crunch", "burpee", "crossfit", "rowing machine", "treadmill",
            "exercise bike", "spinning", "medicine ball", "chalk", "lifting", "weightlift", "sweat",
            "athlete", "athletic", "exercise", "trainer", "coach", "physical education", "calisthenic"),
    "water": ("swim", "swimmer", "swimming", "schwimm", "zwemm", "diving", "diver", "pool", "lifeguard",
              "waterpolo", "water polo", "sailing", "segeln", "zeilen", "rudern", "roeien", "surfer",
              "surfboard", "bodyboard", "snorkel", "boat race", "dragon boat", "stand up paddle"),
    "golf": ("golf course", "putting green", "fairway", "caddie", "caddy", "golf club", "golf ball",
             "putt", "driving range", "bunker", "hole in one", "golfplatz"),
    "field": ("field hockey", "ice hockey", "hockey stick", "puck", "rink", "rugby ball", "lineout",
              "try line", "cricket bat", "wicket", "bowler", "batsman", "hurling", "handball", "volleyball",
              "beach volleyball", "netball", "ultimate frisbee", "korfbal", "softball"),
    "riding": ("rider", "jockey", "dressage", "showjumping", "racehorse", "horse race", "derby", 
               "saddle", "pferd", "reiten", "paard", "skateboard", "skater", "skatepark", "kickflip",
               "roller skat", "inline skat", "rollerblad", "cyclist", "bicycle race", "tour de france",
               "radrennen", "wielren", "velodrome", "mountain bike", "climber", "climbing wall",
               "bouldering", "archer", "fencer", "dancer", "ballerina", "figure skat", "gymnastics"),
    "fans": ("supporter", "spectator", "stadium crowd", "fan zone", 
             "face paint", "champion", "medal", "podium", "ceremony", 
             "tailgate", "applause", "cheering", "wave in stadium", "jubel", "zuschauer", "publiek"),
}
for _fam, _words in SPORTS_MORE.items():
    SPORTS[_fam] = tuple(dict.fromkeys(SPORTS[_fam] + _words))

def sport_of(word: str) -> str:
    w = f" {word.lower()} "
    best, size = None, 0
    for sport, keys in SPORTS.items():
        for k in keys:  # word starts ("cheering" is no boxing ring); the longest key wins
            if f" {k.strip()}" in w and len(k) > size:  # "box jump" is gym, "boxing training" boxing
                best, size = sport, len(k)
    return best or w.strip()  # unknown sport: the word is its own family (generic terms included)


SPORT_TITLE_WORDS = ("sport", "athlet", "stadium", "arena", "court", "field", "match", "game", "tournament",
                     "championship", "fitness", "workout", "exercis", "player", "team", "coach", "referee",
                     "rowing", "cycling", "cyclist", "golf", "volleyball", "rugby", "hockey", "lacrosse",
                     "skate", "surf", "climb", "yoga", "pilates", "stretch", "race", "racing", "olymp",
                     "league", "score", "medal", "trophy", "ball ", "shadowbox", "kickbox", "football",
                     "basketball", "softball", "honkbal", "pickleball", "padel", "squash", "badminton", "sail", "regatta",
                     "yacht", "surf", "windsurf", "kitesurf", "paddle", "kayak", "canoe", "wakeboard", "water ski",
                     "equestrian", "horse riding", "show jumping", "polo", "fencing", "archery", "parkour",
                     "freerunning", "triathlon", "decathlon", "wrestl", "judo", "karate", "taekwondo", "jiu jitsu",
                     "muay thai", "martial art", "mma", "bmx", "longboard", "quarterback", "receiver", "touchdown",
                     "dunk", "layup", "pitcher", "catcher", "batter", "batting", "home run", "dugout", "hurdle",
                     "javelin", "discus", "pole vault", "long jump", "high jump", "relay", "sprinter", "runner",
                     "rower", "scull", "deadlift", "bench press", "barbell", "dumbbell", "kettlebell", "bodybuild",
                     "powerlift", "calisthenic", "battle rope", "plyometric", "ballet", "golfer", "putting",
                     "fairway", "goalkeeper", "goalie", "penalty", "scrum", "tackle", "lacrosse", "voetbal", "wedstrijd", "wettkampf", "turnier", "streetball", "dribbl", "floodlit", "floodlight")


def is_sport_title(title: str) -> bool:
    """Owner, 10 Dec ("bei Sports nur Sport-Bilder und -Videos"): the clip's own title or
    search query must name a sport, an athlete or a sports place."""
    t = f" {(title or '').lower()} "
    t = " " + "".join(c if c.isalnum() else " " for c in t) + " "
    return (sport_of(t) in SPORTS or any(f" {w}" in t for w in SPORT_TITLE_WORDS)
            or any(f" {n} " in t for n in legend_names()))


def legends() -> dict[str, list[str]]:
    """Owner, 11 Dec: 90s sports legends (sport → names), searched only in free archives."""
    return {k: list(v) for k, v in (SPORTS_SEARCH.get("legends") or {}).items() if not k.startswith("_")}


def legend_names() -> list[str]:
    """Surnames / full names, normalised like titles (lower case, alphanumerics)."""
    out = []
    for names in legends().values():
        for n in names:
            norm = " ".join("".join(c if c.isalnum() else " " for c in n.lower()).split())
            out.append(norm)
    return out


def focus() -> str:
    return os.getenv("CARLECOOL_FOCUS", "").strip()


# focus word → (search family in SPORTS, legends group)
FOCUS_ALIASES = {"nba": ("basketball", "basketball"), "streetball": ("basketball", "basketball"),
                 "f1": ("motorsport", "motorsport"), "formel": ("motorsport", "motorsport"),
                 "fußball": ("soccer", "soccer"), "fussball": ("soccer", "soccer"),
                 "cycling": (None, "cycling"), "swimming": (None, "swimming"),
                 "ice hockey": (None, "hockey"), "volleyball": (None, "volleyball"),
                 "climbing": (None, "climbing"), "skiing": (None, "skiing"),
                 "american football": ("american football", "american football"), "nfl": ("american football", "american football"),
                 "rugby": ("field", "rugby"), "gym": ("gym", "gym"), "jump rope": ("gym", "gym"),
                 "calisthenics": ("gym", "gym"), "baseball": ("baseball", "baseball"), "running": ("running", "track"),
                 "jogging": ("running", "track"), "track": ("running", "track"), "sprint": ("running", "track"),
                 "skate": (None, "skateboarding"), "skateboard": (None, "skateboarding"),
                 "formula": ("motorsport", "motorsport"), "motorsport": ("motorsport", "motorsport"),
                 "racing": ("motorsport", "motorsport"), "basketball": ("basketball", "basketball"),
                 "tennis": ("racket", "tennis"), "boxing": ("boxing", "boxing"), "soccer": ("soccer", "soccer"),
                 "golf": ("golf", "golf"), "surf": (None, "surfing")}


def rotated_legends(group: str, run_key: str, n: int = 4) -> list[str]:
    """The first two names in each roster lead, then rotate the supporting cast."""
    names = legends().get(group, [])
    seed = int(hashlib.sha256(f"{run_key}|{group}".encode()).hexdigest(), 16)
    lead, rest = names[:2], names[2:]
    if seed % 2:
        lead.reverse()
    k = (seed // 2) % max(1, len(rest))
    return (lead + rest[k:] + rest[:k])[:n]


def focus_plan(run_key: str = "") -> tuple[str | None, list[str]]:
    """(search family, people) of a focus Reel: a person ("Ayrton Senna") or a sport
    ("baseball mix", "running jogging track", "skate legends")."""
    f = focus().lower()
    alias = {"schumacher": "Michael Schumacher", "senna": "Ayrton Senna",
             "jordan": "Michael Jordan", "magic": "Magic Johnson"}.get(f)
    if alias:
        f = alias.lower()
    if not f:
        return None, []
    person = legend_sport(f)
    if person:
        family = next((fam for fam, grp in FOCUS_ALIASES.values() if grp == person and fam), None)
        return family, [alias or focus()]
    for word, (family, group) in FOCUS_ALIASES.items():
        if word in f:
            return family, rotated_legends(group, run_key)
    return None, [focus()]


def focus_search_words(run_key: str = "") -> list[str]:
    """Owner, 11 Dec: in a focus Reel the general Commons search stays in the focus sport
    (Senna -> motor racing, not baseball or boxing). Empty = no focus / unknown sport."""
    if not focus():
        return []
    family, _people = focus_plan(run_key)
    f = focus().lower()
    group = legend_sport(f) or next((g for w, (_fam, g) in FOCUS_ALIASES.items() if w in f), None)
    words = list((SPORTS_SEARCH.get("focus_terms") or {}).get(family or "") or [])
    words += [w for w in SPORTS.get(family or "", ()) if len(w) > 4][:6]
    if not words and group:
        words = {"skateboarding": ["skateboarding", "skateboarder", "skate park", "skateboard trick"],
                 "surfing": ["surfing", "surfer", "surfboard", "big wave surfing"]}.get(group, [group])
    return list(dict.fromkeys(words))


def legend_sport(name: str) -> str | None:
    n = name.lower()
    return next((s for s, names in legends().items() if any(n == x.lower() for x in names)), None)


def footage_legends(videos, run_key: str, n: int = 4) -> list[str]:
    """Prefer one sport already present in the footage, with explicit focus taking priority."""
    from collections import Counter

    if focus():
        return focus_plan(run_key)[1]
    import re
    # General tags such as "training", "field" and "racket" cannot identify a discipline.
    patterns = {
        "basketball": "basketball|streetball|nba|slam dunk|layup|free throw",
        "motorsport": "motorsport|formula ?(?:1|one)|formel ?1|f1|grand prix|race car|pit stop",
        "baseball": "baseball|mlb|home run|ballpark", "tennis": "tennis",
        "soccer": "soccer|football pitch|fußball|fussball|goalkeeper",
        "american football": "american football|nfl|quarterback|touchdown",
        "rugby": "rugby", "surfing": "surf|surfing|surfer|surfboard", "skateboarding": r"skateboard\w*|skate park",
        "track": r"running|runner[s]?|sprint\w*|jogging|marathon|track and field|hurdles|athletics",
        "boxing": "boxing|boxer|heavy bag", "gym": r"bodybuild\w*|weightlifting|barbell|bench press",
        "golf": "golf|golfer", "cycling": "cyclist[s]?|cycling|tour de france", "swimming": r"swim\w*",
        "hockey": "ice hockey|nhl", "volleyball": "volleyball", "climbing": r"rock climb\w*|bouldering",
        "skiing": "skiing|slalom|alpine ski",
    }
    counts = Counter()
    for video in videos:
        for text in (video.title, video.query):
            title = (text or "").lower().replace("-", " ")
            if "table tennis" in title:
                break
            matches = [group for group, pattern in patterns.items() if re.search(r"\b(?:" + pattern + r")\b", title)]
            if matches:
                if len(matches) == 1:
                    counts[matches[0]] += 1
                break
    return rotated_legends(counts.most_common(1)[0][0], run_key, n) if counts else []


def legend_words(run_key: str, n: int = 2) -> list[str]:
    """Library build without footage yet. Rotate one discipline per batch."""
    if focus():
        return focus_plan(run_key)[1][:n]
    groups = sorted(legends())
    if not groups:
        return []
    group = groups[int(hashlib.sha256(run_key.encode()).hexdigest(), 16) % len(groups)]
    return rotated_legends(group, run_key, n)


_DETAIL_TERMS = None


def sports_title_ok(title: str, query: str) -> bool:
    """Sports gate: the title names a sport — or, for detail / emotion shots (shoelaces,
    chalk, sweat …), the title shows the searched detail itself (a shared content word)."""
    global _DETAIL_TERMS
    if is_sport_title(title or query or ""):
        return True
    if _DETAIL_TERMS is None:
        _DETAIL_TERMS = set(SPORTS_SEARCH["dims"].get("detail", ())) | set(SPORTS_SEARCH["dims"].get("emotion", ()))
    if (query or "").lower() not in _DETAIL_TERMS or not title:
        return False
    stop = {"close", "up", "on", "the", "a", "of", "in", "at", "athlete", "sports", "putting", "heavy"}
    want = {w.rstrip("s") for w in query.lower().split() if w not in stop and len(w) > 3}
    have = {w.rstrip("s") for w in "".join(c if c.isalnum() else " " for c in title.lower()).split()}
    return bool(want & have)


def _mix_sports(words: list[str], stock: dict[str, int] | None = None) -> list[str]:
    """Round-robin over the sports (baseball, tennis, boxing, …) so any 45 consecutive
    terms cover many sports, not 45 basketball terms in a row."""
    groups: dict[str, list[str]] = {}
    for w in words:
        fam = sport_of(w)
        groups.setdefault(fam if fam in SPORTS else "other", []).append(w)
    order = sorted(groups, key=lambda f: (stock or {}).get(f, 0))  # thin sports first (stable)
    out, lists = [], [groups[f] for f in order]
    while any(lists):
        for g in lists:
            if g:
                out.append(g.pop(0))
    return out


def _one_per_sport(must: list[str], rest: list[str], lanes: int) -> list[str]:
    """The priority words, then one word for each sport not yet covered (the rotated pool
    decides which word), then the rest of the pool if lanes are left."""
    out = list(must)
    used = {sport_of(w) for w in must if sport_of(w) in SPORTS}
    # owner, 10 Dec (#275/#276): action before broadcast/crowd/graphics within a sport
    calm = ("broadcast", "crowd", "fans", "graphics", "screen", "scoreboard", "camera", "presentation")
    rest = sorted(rest, key=lambda w: any(c in w.lower() for c in calm))
    for w in rest:
        if len(out) >= lanes:
            return out
        fam = sport_of(w)
        if fam in SPORTS and fam not in used:
            out.append(w)
            used.add(fam)
    return out + [w for w in rest if w not in out][:lanes - len(out)]


def roles(style, variant, theme) -> tuple[str, ...]:
    """Signature roles: the director's always-roles (flag, car, analog gear) + the theme's."""
    info = get(style, variant, theme)
    if not info:
        return ()
    d = _directors.get(key_for(style, variant))
    # a theme may set its own always-roles (the #73 reference theme had no analog gear)
    always = tuple(info.get("always_roles", (d or {}).get("always_roles") or ALWAYS_ROLES))
    return always + tuple(r for r in info["roles"] if r not in always)


def archive_films(style, variant, theme, default: int) -> int:
    info = get(style, variant, theme)
    return min(default, int(info["archive"])) if info else default


def lines(style, variant, theme) -> tuple[str, ...]:
    info = get(style, variant, theme)
    return tuple(info["lines"]) if info else ()


def icon_words(theme: str | None, run_key: str, n: int = 2) -> list[str]:
    """Owner, 11 Dec: style icons that fit this theme (data/style-icons.json), rotating by run."""
    import hashlib
    try:
        data = json.loads((Path(__file__).resolve().parent.parent / "data" / "style-icons.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    names = sorted(k for k, ts in (data.get("icons") or {}).items() if theme in ts)
    if not names:
        return []
    start = int(hashlib.sha256(f"{run_key}|{theme}".encode()).hexdigest(), 16) % len(names)
    return [names[(start + i) % len(names)] for i in range(min(n, len(names)))]
