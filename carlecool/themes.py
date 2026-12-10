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


def _interleave(lists) -> list:
    out = []
    for i in range(max((len(x) for x in lists), default=0)):
        out += [x[i] for x in lists if i < len(x) and x[i] not in out]
    return out


def merge_themes(all_themes: dict[str, dict[str, dict]]) -> None:
    """Apply the directors' "merge" lists (in place, after search_terms.merge_into)."""
    for key, table in all_themes.items():
        for parent, info in list(table.items()):
            kids = [k for k in info.get("merge") or () if k in table and k != parent]
            if not kids:
                continue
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
            info["weight"] = sum(float(x.get("weight") or 1.0) for x in parts)
            # one strict scene would reject the other parts' pictures: merged themes run open
            for k in ("scene_reject", "rotation", "search_mix", "years"):
                info.pop(k, None)
            for k in kids:
                table[k]["merged_into"] = parent
                ALIASES.setdefault(key, {})[k] = parent


merge_themes(THEMES)
# owner, 10 Dec: a variant director (LANA GOODVIBES, "extends": "lana") searches exactly like its
# base, including the master search list and the merged themes above
import copy as _copy  # noqa: E402
for _name, _doc in _directors.load_all().items():
    if _doc.get("extends") in THEMES and _name != _doc.get("extends"):
        THEMES[_name] = _copy.deepcopy(THEMES[_doc["extends"]])
        ALIASES[_name] = dict(ALIASES.get(_doc["extends"], {}))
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
            stock = library.theme_stock(data, key, n)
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
    return THEMES.get(key or "", {}).get(theme or "")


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
            k = int.from_bytes(hashlib.sha256(f"{run_key}|bare".encode()).digest()[:2], "big") % len(BARE_SPORTS)
            bare = _mix_sports(BARE_SPORTS[k:] + BARE_SPORTS[:k])
            if variant == "night" or style == "night":  # daylight terms only feed the night light filter
                bare = [w for w in bare if not any(d in w for d in DAY_ONLY)]
            return _rotation.order(rot_key, bare)[:lanes]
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
DAY_ONLY = ("sunrise", "sunset", "morning", "summer", "aerial", "beach", "clay", "grass tennis")
BARE_SPORTS = [
    "baseball",
    "basketball",
    "tennis",
    "running",
    "jogging",
    "boxing",
    "football",
    "college football",
    "college basketball",
    "college baseball",
    "college sports",
    "soccer",
    "volleyball",
    "beach volleyball",
    "softball",
    "track and field",
    "sprinting",
    "marathon",
    "gym",
    "workout",
    "weightlifting",
    "fitness",
    "kickboxing",
    "streetball",
    "rowing",
    "cycling",
    "golf",
    "hockey",
    "rugby",
    "lacrosse",
    "stadium",
    "athlete",
    "baseball player",
    "baseball game",
    "baseball practice",
    "baseball training",
    "baseball pitching",
    "baseball pitcher",
    "baseball catcher",
    "baseball batting",
    "baseball swing",
    "baseball hitter",
    "baseball glove",
    "baseball bat",
    "baseball field",
    "baseball diamond",
    "baseball stadium",
    "baseball dugout",
    "batting cage",
    "home run",
    "baseball team",
    "baseball uniform",
    "baseball cap",
    "baseball coach",
    "baseball tournament",
    "american baseball",
    "baseball field sunset",
    "baseball slow motion",
    "baseball warm up",
    "softball player",
    "softball pitching",
    "softball game",
    "basketball player",
    "basketball game",
    "basketball practice",
    "basketball training",
    "basketball court",
    "outdoor basketball court",
    "indoor basketball court",
    "basketball hoop",
    "basketball net",
    "basketball dribbling",
    "basketball shooting",
    "basketball dunk",
    "slam dunk",
    "jump shot",
    "free throw",
    "three pointer",
    "basketball layup",
    "basketball sneakers",
    "basketball jersey",
    "street basketball",
    "urban basketball",
    "playground basketball",
    "pickup basketball",
    "college basketball court",
    "basketball court sunset",
    "empty basketball court",
    "basketball slow motion",
    "american football",
    "football player",
    "football practice",
    "football training",
    "quarterback",
    "wide receiver",
    "running back",
    "football touchdown",
    "football tackle",
    "football catch",
    "football throw",
    "football helmet",
    "football jersey",
    "football field",
    "football stadium",
    "football team",
    "football huddle",
    "football locker room",
    "football sideline",
    "football floodlights",
    "football tunnel",
    "football warm up",
    "football training camp",
    "tennis player",
    "tennis match",
    "tennis practice",
    "tennis training",
    "tennis serve",
    "tennis forehand",
    "tennis backhand",
    "tennis volley",
    "tennis racket",
    "tennis ball",
    "tennis net",
    "tennis court",
    "clay tennis court",
    "grass tennis court",
    "hard court tennis",
    "outdoor tennis",
    "tennis club",
    "tennis whites",
    "tennis skirt",
    "tennis outfit",
    "tennis shoes",
    "tennis tournament",
    "country club tennis",
    "summer tennis",
    "vintage tennis",
    "retro tennis",
    "elegant tennis",
    "luxury tennis",
    "tennis court aerial",
    "tennis court sunset",
    "tennis ball slow motion",
    "pickleball",
    "pickleball court",
    "pickleball player",
    "padel",
    "padel tennis",
    "padel court",
    "squash",
    "badminton",
    "runner",
    "running athlete",
    "morning run",
    "evening run",
    "road running",
    "trail running",
    "cross country running",
    "track running",
    "endurance running",
    "distance running",
    "marathon runner",
    "half marathon",
    "sprint runner",
    "sprinter",
    "sprint training",
    "sprint start",
    "starting blocks",
    "running track",
    "athletics track",
    "track stadium",
    "track athlete",
    "track meet",
    "hurdles",
    "relay race",
    "long jump",
    "high jump",
    "pole vault",
    "javelin throw",
    "discus throw",
    "decathlon",
    "running shoes",
    "running feet",
    "running silhouette",
    "running in rain",
    "running at sunrise",
    "running at sunset",
    "stadium stairs",
    "stair running",
    "hill sprint",
    "forest running",
    "beach running",
    "coastal running",
    "urban running",
    "boxer",
    "boxing athlete",
    "boxing training",
    "boxing workout",
    "boxing gym",
    "boxing ring",
    "boxing gloves",
    "boxing match",
    "boxing sparring",
    "boxing footwork",
    "shadow boxing",
    "heavy bag",
    "punching bag",
    "speed bag",
    "boxing hand wraps",
    "wrapping hands",
    "boxer training",
    "boxing coach",
    "boxing corner",
    "boxing ropes",
    "boxing knockout",
    "boxing silhouette",
    "vintage boxing gym",
    "underground boxing gym",
    "boxing slow motion",
    "kickboxing training",
    "muay thai",
    "martial arts",
    "mixed martial arts",
    "mma training",
    "wrestling",
    "judo",
    "karate",
    "taekwondo",
    "brazilian jiu jitsu",
    "soccer player",
    "soccer game",
    "soccer training",
    "soccer practice",
    "football pitch",
    "soccer field",
    "soccer stadium",
    "soccer team",
    "soccer ball",
    "soccer cleats",
    "soccer boots",
    "soccer jersey",
    "soccer dribbling",
    "soccer shooting",
    "soccer passing",
    "soccer goal",
    "soccer goalkeeper",
    "penalty kick",
    "free kick",
    "soccer juggling",
    "street soccer",
    "freestyle football",
    "amateur football",
    "soccer warm up",
    "empty soccer pitch",
    "soccer field aerial",
    "soccer field sunset",
    "strength training",
    "resistance training",
    "athletic training",
    "functional training",
    "circuit training",
    "high intensity training",
    "bodybuilding",
    "powerlifting",
    "olympic weightlifting",
    "barbell",
    "dumbbell",
    "kettlebell",
    "bench press",
    "deadlift",
    "overhead press",
    "kettlebell swing",
    "battle ropes",
    "rope climbing",
    "box jump",
    "plyometric training",
    "calisthenics",
    "gymnastics rings",
    "outdoor gym",
    "garage gym",
    "old school gym",
    "industrial gym",
    "empty gym",
    "athlete workout",
    "athlete conditioning",
    "personal training",
    "sports performance",
    "muscular athlete",
    "gym chalk",
    "lifting weights",
    "gym mirror",
    "gym silhouette",
    "rowing team",
    "rowing athlete",
    "rowing boat",
    "rowing race",
    "rowing club",
    "rowing practice",
    "rowing training",
    "rowing regatta",
    "rowing crew",
    "university rowing",
    "college rowing",
    "sculling",
    "rowing shell",
    "rowing at sunrise",
    "sailing",
    "sailing regatta",
    "sailing boat",
    "sailing club",
    "yacht racing",
    "yacht club",
    "windsurfing",
    "kitesurfing",
    "surfing",
    "surfer",
    "surfboard",
    "longboard surfing",
    "paddleboarding",
    "stand up paddle",
    "kayaking",
    "canoeing",
    "water skiing",
    "wakeboarding",
    "golfer",
    "golf swing",
    "golf course",
    "golf club",
    "golf ball",
    "golf tee",
    "golf green",
    "golf fairway",
    "golf putting",
    "golf driving range",
    "golf practice",
    "golf tournament",
    "country club",
    "golf clubhouse",
    "luxury golf",
    "vintage golf",
    "classic golf",
    "summer golf",
    "golf course sunrise",
    "golf course aerial",
    "golf course sunset",
    "field hockey",
    "hockey player",
    "hockey practice",
    "hockey stick",
    "rugby player",
    "rugby match",
    "rugby scrum",
    "rugby tackle",
    "rugby field",
    "rugby team",
    "rugby training",
    "lacrosse player",
    "lacrosse stick",
    "lacrosse field",
    "lacrosse game",
    "lacrosse practice",
    "college lacrosse",
    "skateboarding",
    "skateboarder",
    "skate park",
    "longboarding",
    "bmx",
    "horse riding",
    "equestrian",
    "show jumping",
    "polo",
    "climbing",
    "rock climbing",
    "bouldering",
    "archery",
    "fencing",
    "triathlon",
    "parkour",
    "freerunning",
    "dance training",
    "ballet training",
]


# Owner, 10 Dec (#271: three boxing searches, no tennis/baseball): one search per sport.
SPORTS = {
    "boxing": ("box", "boxer", "punch", "sparring", "ring", "heavyweight", "jab", "glove", "heavy bag", "speed bag",
               "wrapping hands", "hand wraps", "kickbox", "muay thai", "martial", "wrestl", "judo", "karate",
               "taekwondo", "jiu jitsu", "mma"),
    "racket": ("tennis", "racket", "serve", "pickleball", "padel", "squash", "badminton"),
    "baseball": ("baseball", "softball", "ballpark", "pitch", "pitcher", "batter", "batting", "dugout", "home run",
                 "catcher", "bat"),
    "basketball": ("basketball", "streetball", "hoop", "dribbl", "dunk", "slam", "jump shot", "free throw",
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
    return sport_of(t) in SPORTS or any(f" {w}" in t for w in SPORT_TITLE_WORDS)


def _mix_sports(words: list[str]) -> list[str]:
    """Round-robin over the sports (baseball, tennis, boxing, …) so any 45 consecutive
    terms cover many sports, not 45 basketball terms in a row."""
    groups: dict[str, list[str]] = {}
    for w in words:
        fam = sport_of(w)
        groups.setdefault(fam if fam in SPORTS else "other", []).append(w)
    out, lists = [], list(groups.values())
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
