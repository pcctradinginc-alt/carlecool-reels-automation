"""Material check BEFORE the theme choice (owner, 14 Dec: "Vor der Themenwahl tatsächlich
verfügbares und wiederbeschaffbares Videomaterial prüfen").

Run 49255458811 chose motorsport, then london_paris, then new_york and failed all three for lack
of on-theme clips although 412 search hits came back. Before a V2 theme is chosen, each theme
of the director is now measured with what really exists and can be fetched:

- library: catalogued clips whose title belongs to the theme (binding theme gate), with a file
  in the footage cache and not locked;
- pixabay: one free search per theme (its first search phrases, the next only while the earlier ones
  is thin); hits whose tags belong to the theme, not generated, not locked.

Only themes with at least MIN_CLIPS such clips are chosen; when none reaches it, the theme with
the most material. No paid service: Pixabay is the free API already in use (100 requests/min).
"""
from __future__ import annotations

import os

MIN_CLIPS = 12
PROBE_PHRASES = 3  # run 49419450035: two phrases left american_football at 10 of 12


def _rule(director: str, theme: str):
    from . import theme_gate
    return theme_gate.topic_rule(director, theme)


def library_count(director: str, theme: str, locked: set[str], data: dict | None = None) -> int:
    from . import library, theme_gate
    from .stylegate import blocked_words
    if not library.enabled():
        return 0
    data = library.load() if data is None else data
    rule = _rule(director, theme)
    n = 0
    for cid, e in (data.get("clips") or {}).items():
        if cid in locked or str(e.get("licence") or "unknown") == "unknown":
            continue
        if theme_gate.topic_reason(str(e.get("title") or ""), str(e.get("query") or ""), rule):
            continue
        if not library.file_for(cid).is_file() or blocked_words(library.to_video(dict(e, id=cid))):
            continue
        n += 1
    return n


def pixabay_count(director: str, theme: str, locked: set[str], session=None) -> int | None:
    """None = Pixabay not configured / unavailable (unknown, not zero)."""
    from . import directors, pixabay, theme_gate
    key = os.getenv("PIXABAY_API_KEY", "")
    if not key:
        return None
    import requests
    session = session or requests.Session()
    words = list(((directors.get(director) or {}).get("themes") or {}).get(theme, {}).get("words") or [])
    rule = _rule(director, theme)
    seen: set[str] = set()
    try:
        for phrase in words[:PROBE_PHRASES]:
            for item in pixabay._search(key, phrase, session):
                vid = f"pxb-{item.get('id')}"
                if vid in seen or vid in locked or pixabay.looks_generated(item):
                    continue
                if theme_gate.topic_reason(", ".join(pixabay.tags_of(item)), phrase, rule) is None:
                    seen.add(vid)
            if len(seen) >= MIN_CLIPS:
                break
    except (requests.RequestException, RuntimeError, ValueError) as exc:
        print(f"Material check: Pixabay unavailable ({type(exc).__name__})")
        return None
    return len(seen)


def grace_grit_count(director: str, locked: set[str]) -> dict:
    return mix_count(director, "grace_grit", locked)


def mix_count(director: str, theme: str, locked: set[str]) -> dict:
    from . import mixes, scene_store, theme_gate
    mix = mixes.of(theme)
    counts = dict.fromkeys(mix.GROUPS, 0)
    rule = _rule(director, theme)
    try:
        if scene_store.configured():
            _, _, index = scene_store.runtime()
            for cid, entry in index.items():
                group = mix.group(entry)
                if (group and cid not in locked and scene_store.ID.fullmatch(cid)
                        and entry.get("source") == "upload"
                        and str(entry.get("licence") or "unknown") != "unknown"
                        and not theme_gate.topic_reason(str(entry.get("title") or ""),
                                                        str(entry.get("query") or ""), rule)):
                    counts[group] += 1
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"{mix.LABEL} catalogue unavailable ({type(exc).__name__})")
    total = sum(counts.values())
    return {"library": total, "pixabay": None, "total": total, "known": True,
            "private_groups": counts, "ready": all(counts[g] >= n for g, n in mix.MIN_CLIPS.items())}


def estimate(director: str, theme: str, locked: set[str], *, data: dict | None = None, session=None) -> dict:
    from . import mixes
    if mixes.of(theme):
        return mix_count(director, theme, locked)
    lib = library_count(director, theme, locked, data)
    if director == "diamond_visuals" and theme == "street_sports":
        # The private basketball archive already exists; no stock-only bias at preflight.
        from . import scene_store, theme_gate
        try:
            if scene_store.configured():
                _, _, index = scene_store.runtime()
                rule = _rule(director, theme)
                cached = (data or {}).get("clips", {})
                lib += sum(1 for cid, entry in index.items()
                           if cid not in locked and cid not in cached
                           and scene_store.ID.fullmatch(cid)
                           and entry.get("private_scene") is True
                           and entry.get("consent") is True
                           and entry.get("source") == "upload"
                           and entry.get("theme") == "basketball_archive"
                           and ["visual_sampling", "basketball_archive"] in entry.get("shared_archive_routes", ())
                           and str(entry.get("licence") or "unknown") != "unknown"
                           and not theme_gate.topic_reason(str(entry.get("title") or ""),
                                                           str(entry.get("query") or ""), rule))
        except (OSError, ValueError, RuntimeError) as exc:
            print(f"STREET SPORTS catalogue unavailable ({type(exc).__name__})")
    pxb = pixabay_count(director, theme, locked, session)
    return {"library": lib, "pixabay": pxb, "total": lib + (pxb or 0), "known": pxb is not None or lib > 0}


def feasible_themes(director: str, themes: list[str], locked: set[str], *, data: dict | None = None,
                    session=None) -> tuple[list[str], dict]:
    """(themes that can realistically be produced, measurement per theme)."""
    from . import library
    if data is None and library.enabled():
        try:
            data = library.load()
        except (OSError, ValueError):
            data = {}
    found = {t: estimate(director, t, locked, data=data, session=session) for t in themes}
    if not any(v["known"] for v in found.values()):
        return list(themes), found  # nothing measurable: the normal rotation decides
    # Private-only GRACE & GRIT needs both worlds, not twelve arbitrary stock hits.
    eligible = [t for t in themes if found[t].get("ready", True)]
    ok = [t for t in eligible if found[t].get("ready", found[t]["total"] >= MIN_CLIPS)]
    if not ok and eligible:
        best = max(found[t]["total"] for t in eligible)
        ok = [t for t in eligible if found[t]["total"] == best]
    print("Material check: " + ", ".join(f"{t} {v['total']} (library {v['library']}, pixabay {v['pixabay']})"
                                         for t, v in found.items())
          + f" → producible: {', '.join(ok)}")
    return ok, found
