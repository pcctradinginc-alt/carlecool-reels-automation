"""Owner's master search list (6 Dec 2026: "ergänze vor allem die Suchbegriffe für mehr
Bildmaterial") — data/search-taxonomy.json.

What this module does with it (the director files stay the place for a theme's look,
lines and music):
* MOTIF terms are merged into their theme at load time: short terms (≤ 2 words, what
  Coverr / Pixabay match best) become search words, longer ones become phrases
  for the experimental lane; ARCHIVE terms join the theme's archive words (NARA,
  Europeana, Wikimedia).
* Every Reel's stock search is a MIX of lanes (owner's weights): theme motifs, human /
  emotional moments, atmospheric B-roll details and one experimental lane (a longer
  phrase, or a motif + light / film-format modifier, e.g. "wooden sailboat golden hour").
  The query ladder still falls back to the core words when a phrase finds nothing.
* Every term must pass the owner's standing rules at load — women only, no couples or
  romance, no children / school scenes, no smoking, military only for homecoming (theme
  "warm"), no synthetic looks, no blocked places or brands (stylegate) and no real
  persons unless `persons.enabled` is set. Dropped terms stay in the file;
  `python -m carlecool.search_terms` lists them with the reason.
CARLECOOL_SEARCH_MIX=off restores theme-only search lanes.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from functools import lru_cache
from pathlib import Path

PATH = Path(__file__).resolve().parent.parent / "data" / "search-taxonomy.json"
LANE_KINDS = ("theme", "emotion", "broll", "experimental")

# Standing owner rules (memory of this project; see directors/*.json "unwanted")
RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("no couples / romance", ("couple", "couples", "kiss", "romance", "romantic", "partner", "slow dancing")),
    ("no children / minors", ("child", "children", "childhood", "kid", "kids", "baby", "toddler", "son",
                              "daughter", "grandchildren", "grandparents", "school", "prom", "yearbook",
                              "cheerleader", "graduation", "summer camp", "playground")),
    ("no smoking", ("cigarette", "smoke", "smoky", "smoking")),
    ("no nudity", ("swimsuit", "bikini", "sunbathing", "unmade bed")),
    ("women only", ("tuxedo", "bellhop", "attendant", "conductor", "harbor master", "pilot",
                    "lonely man", "grandfather", "father", "necktie", "sound engineer", "drummer")),
    # owner, 13 Dec: "Lasse Markennamen zu" — brand names allowed in search terms again
    ("outside the world (owner block list)", ("tokyo", "shibuya", "shinjuku", "japanese", "izakaya",
                                              "hong kong", "kowloon", "victoria harbour")),
    ("no political scenes", ("inauguration", "motorcade", "speech", "press conference", "campaign",
                             "funeral", "assassination", "state dinner")),
)
# real persons and the presidency: archive sources only (owner, 6 Dec), never stock lanes
PRESIDENCY = ("president", "presidential", "white house", "marine one", "air force one", "camp david")
MILITARY = ("military", "soldier", "soldiers", "troops", "navy", "sailor", "sailors", "deployment",
            "coast guard", "aircraft carrier")
NIGHT_WORDS = ("night", "neon", "midnight", "dark", "after dark", "moon", "late", "dusk", "blue hour", "rain")


def enabled() -> bool:
    return os.getenv("CARLECOOL_SEARCH_MIX", "on").strip().lower() not in ("off", "false", "0", "no")


@lru_cache(maxsize=1)
def load() -> dict:
    try:
        return json.loads(PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _has(text: str, word: str) -> bool:
    return re.search(r"(?<![a-z0-9])" + re.escape(word) + r"(?![a-z0-9])", text) is not None


# Names of real persons (taxonomy "persons"): searched only when persons.enabled is true.
PERSON_NAMES = ("kennedy", "jfk", "rfk", "jackie", "jacqueline", "onassis", "grace kelly", "princess grace",
                "prince rainier", "queen elizabeth", "prince philip", "princess margaret", "princess diana",
                "royal family", "audrey hepburn", "cary grant", "paul newman", "steve mcqueen", "james dean",
                "elizabeth taylor", "marilyn monroe", "sophia loren", "brigitte bardot", "alain delon",
                "vanderbilt", "rockefeller", "stirling moss", "fangio", "carroll shelby", "cecil stoughton",
                "robert knudsen", "jacques lowe", "mark shaw")


def persons_enabled() -> bool:
    return bool((load().get("persons") or {}).get("enabled"))


def rejected(term: str, theme: str | None = None, archive: bool = False) -> str | None:
    """Why a term may not be searched (None = allowed). `archive`: NARA / Commons / Europeana."""
    t = " ".join(str(term).lower().split())
    if not t:
        return "empty"
    for reason, words in RULES:
        if any(_has(t, w) for w in words):
            return reason
    if theme != "warm" and any(_has(t, w) for w in MILITARY):
        return "military only for homecoming (theme warm)"
    if any(_has(t, name) for name in PERSON_NAMES + PRESIDENCY) and not (archive and persons_enabled()):
        return "real person / presidency (archive sources only, persons.enabled)"
    from .stylegate import blocked_words
    from .video import Video
    word = blocked_words(Video("search-term", "coverr", title=t))
    return f"style block word '{word}'" if word else None


def _clean(terms, theme: str | None = None, archive: bool = False) -> list[str]:
    out = []
    for term in terms or ():
        t = " ".join(str(term).lower().split())
        if t and t not in out and rejected(t, theme, archive) is None:
            out.append(t)
    return out


def merge_into(themes: dict[str, dict[str, dict]]) -> None:
    """Add the taxonomy's motif and archive terms to the director themes (in place)."""
    doc = load()
    if not doc:
        return
    for row in doc.get("motifs") or ():
        world, theme = row.get("world"), row.get("theme")
        # "themes": one shared aesthetic block for several themes (owner, 7 Dec: americana preppy)
        targets = ([theme] if theme else list(row.get("themes") or ())) or list(themes.get(world, {}))
        theme = theme or (row.get("themes") and targets[0])  # theme-specific row: short terms → words
        for name in targets:
            info = themes.get(world, {}).get(name)
            if info is None:
                continue
            for term in _clean(row.get("terms"), name):
                # "as": "words" (owner, 6 Dec, dynasty): visual phrases for a strict-scene theme,
                # which searches only its own words (no lane mix); the query ladder shortens them
                key = "words" if (len(term.split()) <= 2 or row.get("as") == "words") and theme else "phrases"
                bucket = list(info.get(key) or ())
                if term not in bucket and term not in (info.get("words") or ()):
                    bucket.append(term)
                info[key] = tuple(bucket) if key == "words" and isinstance(info.get("words"), tuple) else bucket
    for row in doc.get("archive") or ():
        for name in row.get("themes") or ():
            info = themes.get(row.get("world"), {}).get(name)
            if info is None:
                continue
            words = list(info.get("archive_words") or ())
            words += [t for t in _clean(row.get("terms"), name, archive=True) if t not in words]
            info["archive_words"] = words
    for source, worlds in (doc.get("archive_sources") or {}).items():
        if source.startswith("_"):
            continue
        for world, rows in (worlds or {}).items():
            for name, terms in (rows or {}).items():
                info = themes.get(world, {}).get(name)
                if info is None:
                    continue
                # peertube is a community site, not an archive: no real persons there
                clean = [t for t in terms if rejected(t, name, archive=source != "peertube") is None]
                info.setdefault("source_queries", {})[source] = clean
    persons = doc.get("persons") or {}
    if persons.get("enabled"):
        for section, names in (persons.get("themes") or {}).items():
            for name in names:
                info = themes.get("lana", {}).get(name)
                if info is None:
                    continue
                words = list(info.get("archive_words") or ())
                words += [t for t in _clean((persons.get("sections") or {}).get(section), name, archive=True)
                          if t not in words]
                info["archive_words"] = words  # NARA / Europeana / Commons only, never stock lanes
                allow = list(info.get("archive_allow") or ())
                info["archive_allow"] = allow + ["persons"] if "persons" not in allow else allow


ARCHIVE_SOURCES = ("nara", "europeana", "prelinger_titles", "peertube", "dvids", "wikimedia", "newsreels")
# words that describe the medium, not the picture: archive catalogues do not use them
MEDIUM_WORDS = ("vintage", "archival", "archive", "retro", "footage", "cinematic", "aesthetic", "old",
                "historic", "historical", "classic", "film", "films")


def shaped(term: str, source: str) -> str | None:
    """A theme term the way an archive catalogue would title it (None = not useful there).
    nara / europeana / wikimedia: without medium words, at most 3 words; peertube: 1–2 words."""
    words = [w for w in str(term).split() if w.lower() not in MEDIUM_WORDS]
    if not words:
        return None
    if source == "peertube":
        return " ".join(words) if len(words) <= 2 else None
    return " ".join(words[:3]) if len(words) <= 4 else None


def focus_archive_terms(source: str) -> list[str]:
    """Owner analysis, 13 Dec: the focus sport in each archive's own catalogue wording
    (NARA "auto racing", Open Beelden "autoraces") — data/sports-search.json archive_focus_terms."""
    try:
        from . import themes
        if not themes.focus():
            return []
        family = themes.focus_plan()[0]
        return list(((themes.SPORTS_SEARCH.get("archive_focus_terms") or {}).get(family) or {}).get(source) or ())
    except Exception:
        return []


def source_queries(info: dict, source: str, run_key: str = "", fallback=()) -> list[str]:
    """Search terms for one archive source: the owner's per-source list for this theme first,
    then the theme's archive / stock words shaped for that source; rotated per run so that
    sources that only try the first few terms (Europeana 3, PeerTube 3, Commons 4) still
    get through the whole list over the days."""
    from .stylegate import blocked_words
    from .video import Video
    curated = list((info.get("source_queries") or {}).get(source) or ())
    focus = focus_archive_terms(source) if info.get("people") == "all" else []
    if focus:  # owner, 13 Dec: a focus Reel searches the archives for its sport only
        return _rotated(focus, f"{run_key}|{source}|focus") if run_key else focus
    rest = []
    for term in fallback or ():
        t = shaped(term, source) if source != "dvids" else str(term)
        # 6 Dec: NARA searched "yacht" from a director file although "yacht" is a style block word
        if t and blocked_words(Video("search-term", "coverr", title=t.lower())):
            continue
        if t and t.lower() not in (c.lower() for c in curated + rest):
            rest.append(t)
    head = _rotated(curated, f"{run_key}|{source}") if run_key else curated
    return head + (_rotated(rest, f"{run_key}|{source}|rest") if run_key else rest)


def pool(kind: str, world: str, theme: str | None = None) -> list[str]:
    """Emotion or B-roll terms for a world (night terms get a night cue)."""
    out: list[str] = []
    for row in load().get(kind) or ():
        if world not in (row.get("worlds") or ()):
            continue
        if row.get("themes") and theme not in row["themes"]:  # e.g. studio hand details
            continue
        for term in _clean(row.get("terms"), theme):
            if world == "night" and kind == "emotion" and not any(w in term for w in NIGHT_WORDS):
                term = f"{term} night"
            if term not in out:
                out.append(term)
    return out


def lane_counts(lanes: int) -> dict[str, int]:
    """Largest-remainder split of the stock lanes by the owner's weights (≥ 2 theme lanes)."""
    weights = {k: float((load().get("weights") or {}).get(k, 0)) for k in LANE_KINDS}
    total = sum(weights.values())
    if lanes <= 0 or total <= 0:
        return {"theme": max(0, lanes), "emotion": 0, "broll": 0, "experimental": 0}
    exact = {k: lanes * w / total for k, w in weights.items()}
    counts = {k: int(v) for k, v in exact.items()}
    for k in sorted(exact, key=lambda k: -(exact[k] - counts[k]))[:lanes - sum(counts.values())]:
        counts[k] += 1
    while counts["theme"] < min(2, lanes):
        donor = max((k for k in LANE_KINDS if k != "theme"), key=lambda k: counts[k])
        counts[donor] -= 1
        counts["theme"] += 1
    return counts


def _rotated(items: list[str], key: str) -> list[str]:
    if not items:
        return []
    start = int.from_bytes(hashlib.sha256(key.encode()).digest()[:2], "big") % len(items)
    return items[start:] + items[:start]


def mix(world: str, theme: str, info: dict, theme_words: list[str], run_key: str, lanes: int) -> list[str]:
    """The Reel's stock search lanes: theme motifs + emotion + B-roll + one experiment."""
    counts = lane_counts(lanes)
    out = list(theme_words[:counts["theme"]])

    def take(items, n):
        for term in items:
            if n <= 0:
                break
            if term not in out:
                out.append(term)
                n -= 1
        return n

    take(_rotated(pool("emotion", world, theme), f"{run_key}|emotion"), counts["emotion"])
    take(_rotated(pool("broll", world, theme), f"{run_key}|broll"), counts["broll"])
    phrases = list(info.get("phrases") or ())
    mods = [m.lower() for m in (load().get("experimental_modifiers") or {}).get(world, ())]
    experiments = list(phrases)
    if mods:
        motif = _rotated(list(theme_words), f"{run_key}|expmotif")[:3]
        experiments += [f"{m} {mod}" for m in motif for mod in _rotated(mods, f"{run_key}|expmod")[:2]]
    take(_rotated(experiments, f"{run_key}|experimental"), counts["experimental"])
    take(theme_words[counts["theme"]:], lanes - len(out))  # never fewer lanes than before
    return out[:lanes]


def report() -> dict:
    """Allowed / dropped terms per section (for the owner and the tests)."""
    doc = load()
    dropped: dict[str, list[str]] = {}
    kept = 0
    persons = doc.get("persons") or {}
    rows = [(r.get("section"), r.get("theme"), r.get("terms"), False) for r in doc.get("motifs") or ()]
    rows += [(r.get("section"), (r.get("themes") or [None])[0], r.get("terms"), True) for r in doc.get("archive") or ()]
    rows += [(r.get("section"), None, r.get("terms"), False) for k in ("emotion", "broll") for r in doc.get(k) or ()]
    rows += [(s, ((persons.get("themes") or {}).get(s) or [None])[0], t, True)
             for s, t in (persons.get("sections") or {}).items()]
    for section, theme, terms, archive in rows:
        for term in terms or ():
            why = rejected(term, theme, archive)
            if why:
                dropped.setdefault(why, []).append(f"{term} ({section})")
            else:
                kept += 1
    return {"kept": kept, "dropped": dropped}


if __name__ == "__main__":
    r = report()
    print(f"{r['kept']} terms in use")
    for why, terms in sorted(r["dropped"].items()):
        print(f"\n{why} ({len(terms)}):")
        for t in terms:
            print("  -", t)
