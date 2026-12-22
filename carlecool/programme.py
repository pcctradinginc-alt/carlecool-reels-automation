"""Theme and song of a Creative Director System V2 Reel — after the director is fixed.

Order (owner brief, 13 Dec 2026): director (rotation.py) → theme → song → song part. The music
never changes the director.

Theme: one theme of the director's file. Never the theme of this director's previous Reel nor
the theme of the previous regular Reel; the least used theme of this director goes first
(themes waiting for stock — "rotation": "when_ready" — join once the library has enough
on-topic material); ties rotate by run.

Song: one song of the pool.
- never the song of the previous Reel (no direct repetition); songs not yet used today first
  when the pool allows it;
- balance: songs used least often overall go first, then least often by this director,
  then the director–song–theme combination least used;
- music fit to the director (v2.music) and the theme (theme.music), measured on song parts
  that earlier Reels really used (preview history "music"); a song never measured is
  "unknown", not a bad fit;
- songs whose part the owner rejected ("Songstelle passt nicht") keep their turn; only the
  rejected part is avoided (verdicts.avoid_excerpt, applied in main).
"""
from __future__ import annotations

import hashlib
from collections import Counter
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import directors

BERLIN = ZoneInfo("Europe/Berlin")
ORDER = {"tempo": ("slow", "mid", "fast"), "sound": ("dark", "warm", "bright"),
         "drive": ("sparse", "groove"), "space": ("tight", "spacious")}
WEIGHT = {"tempo": 0.35, "sound": 0.3, "drive": 0.2, "space": 0.15}


def _tie(*parts) -> str:
    return hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()


SONG_FIT_WEIGHT = 3.0  # a perfect musical fit outweighs three earlier uses of a song
SONG_MISFIT = 0.3


def _regular(previews):
    """History of the rotation: a regular production only counts regular productions, so a
    manual test never shifts the next scheduled Reel (run_class, P0 13 Dec)."""
    from .run_class import selection_history
    return [p for p in selection_history(previews) if p.get("kind", "daily") == "daily"]


def theme_candidates(director: str) -> list[str]:
    themes = (directors.get(director) or {}).get("themes") or {}
    return [t for t, info in themes.items() if info.get("rotation") != "off"]


def choose_theme(director: str, previews: list[dict], run_key: str, exclude=(), stock=None,
                 verdict_rows: list[dict] | None = None, producible=None, requested_group=None) -> str:
    """`stock(theme) -> int | None`: on-topic usable library clips (None = unknown).
    Themes the owner rejected as "Thema passt nicht zum Regisseur" (last 20 verdicts of this
    director) wait while other themes are left."""
    from .verdicts import avoided_for
    groups = directors.theme_groups(director)
    names = [t for t in theme_candidates(director) if t not in set(exclude)]
    if requested_group is not None:
        names = [t for t in names if t in groups.get(requested_group, {}).get("motifs", ())]
    if producible is not None:  # owner, 14 Dec: only themes with real, fetchable material
        names = [t for t in names if t in set(producible)] or names
    avoided = avoided_for(director, "theme", verdict_rows)
    names = [t for t in names if t not in avoided] or names
    if not names:
        raise RuntimeError(f"{director}: no theme left to choose")
    reg = _regular(previews)
    mine = [p for p in reg if (p.get("director") or p.get("style")) == director]
    blocked = set()
    if mine and mine[-1].get("theme"):
        blocked.add(mine[-1]["theme"])
    if reg and reg[-1].get("theme"):
        blocked.add(reg[-1]["theme"])
    profile = directors.get(director) or {}
    weighted = profile.get("theme_rotation") == "weighted"
    # With only two themes a strict no-repeat rule forces 50:50 regardless of weights.
    pool = names if weighted else ([t for t in names if t not in blocked] or names)
    info = profile.get("themes") or {}
    waiting = [t for t in pool if info[t].get("rotation") == "when_ready"]
    if waiting and stock is not None:
        ready = [t for t in pool if t not in waiting or (stock(t) or 0) >= 12]
        pool = ready or pool
    used = Counter(p.get("theme") for p in mine)
    # owner, 19 Dec ("mach mehr davon", Woodkid ballet Reel #434): a theme may carry a
    # "weight" (default 1); weight 3 comes about three times as often in the rotation
    def weight(t):
        try:
            return max(0.1, float(info.get(t, {}).get("weight", 1)))
        except (TypeError, ValueError):
            return 1.0
    if weighted:
        # Largest deficit relative to the configured proportions (count only current themes).
        active = theme_candidates(director)
        total = sum(used[t] for t in active) + 1
        mass = sum(weight(t) for t in active)
        return min(pool, key=lambda t: (used[t] - total * weight(t) / mass,
                                        _tie(run_key, director, "theme", t)))
    if groups:
        # First choose a broad editorial world by actual regular history, then a fitting
        # leaf motif. Leaf IDs, their topic gates and historical feedback stay unchanged.
        group_of = {t: key for key, cfg in groups.items() for t in cfg.get("motifs", ())}
        available = {group_of[t] for t in pool if t in group_of}
        previous = group_of.get(mine[-1].get("theme")) if mine else None
        if available:
            candidates = available - {previous} or available
            counts = Counter(group_of.get(p.get("theme")) for p in mine)
            chosen = min(candidates, key=lambda key: (counts[key], _tie(run_key, director, "world", key)))
            pool = [t for t in pool if group_of.get(t) == chosen]
    return min(pool, key=lambda t: (used[t] / weight(t), _tie(run_key, director, "theme", t)))


def music_fit(wants: dict, classes: dict) -> float | None:
    """0..1: how well measured song classes suit a profile ({"tempo": "slow"|[...], ...})."""
    num = den = 0.0
    for dim, want in (wants or {}).items():
        if dim not in ORDER:
            continue
        have = classes.get(dim)
        if have is None or have not in ORDER[dim]:
            continue
        options = want if isinstance(want, (list, tuple)) else [want]
        steps = min(abs(ORDER[dim].index(have) - ORDER[dim].index(w)) for w in options if w in ORDER[dim])
        num += WEIGHT[dim] * (1.0 if steps == 0 else 0.5 if steps == 1 and len(ORDER[dim]) > 2 else 0.0)
        den += WEIGHT[dim]
    return num / den if den else None


def measured_classes(previews: list[dict]) -> dict[str, dict]:
    """Newest measured music classes per song (from the song parts really used)."""
    out: dict[str, dict] = {}
    for p in previews or []:
        if isinstance(p.get("music"), dict) and p.get("track_id"):
            out[str(p["track_id"])] = p["music"]
    return out


def song_fit(director: str, theme: str | None, classes: dict | None) -> float | None:
    if not classes:
        return None
    doc = directors.get(director) or {}
    fits = [music_fit((doc.get("v2") or {}).get("music") or {}, classes)]
    if theme:
        fits.append(music_fit(((doc.get("themes") or {}).get(theme) or {}).get("music") or {}, classes))
    known = [f for f in fits if f is not None]
    return sum(known) / len(known) if known else None


def rank_songs(tracks, director: str, theme: str | None, previews: list[dict], run_key: str,
               now: datetime | None = None, verdict_rows: list[dict] | None = None) -> list[tuple]:
    """Tracks in order of preference with the reasons (first = chosen). Songs the owner
    rejected as "Song passt nicht zum Regisseur" for THIS director come last."""
    from .verdicts import avoided_for
    avoided = avoided_for(director, "song", verdict_rows)
    # Owner, 16 Dec ("nur noch voco babie"): a manual/test run must also see earlier manual/test
    # runs, otherwise every test production picks the same least-used song again.
    from .run_class import current as _current_class
    pool = _regular(previews) if _current_class() == "regular" else \
        [p for p in previews or [] if p.get("kind") != "revision"]
    reg = [p for p in pool if p.get("track_id")]
    last = str(reg[-1]["track_id"]) if reg else None
    now = (now or datetime.now(timezone.utc)).astimezone(BERLIN)
    today = set()
    for p in reg:
        try:
            at = datetime.fromisoformat(str(p.get("at")).replace("Z", "+00:00")).astimezone(BERLIN)
        except ValueError:
            continue
        if at.date() == now.date():
            today.add(str(p["track_id"]))
    overall = Counter(str(p["track_id"]) for p in reg)
    by_director = Counter(str(p["track_id"]) for p in reg if (p.get("director") or p.get("style")) == director)
    combo = Counter(str(p["track_id"]) for p in reg
                    if (p.get("director") or p.get("style")) == director and p.get("theme") == theme)
    measured = measured_classes(previews)
    ids = [str(t.id) for t in tracks]
    fresh_today = [i for i in ids if i not in today and i != last]
    rows = []
    for t in tracks:
        tid = str(t.id)
        fit = song_fit(director, theme, measured.get(tid))
        # P1 13 Dec: the musical fit weighs against the rotation instead of only breaking ties.
        # A clear misfit (< SONG_MISFIT) comes after every fitting song; otherwise each use of
        # a song costs 1 and a perfect fit is worth SONG_FIT_WEIGHT uses (unknown fit = neutral).
        f = fit if fit is not None else 0.5
        cost = overall[tid] + by_director[tid] + 2 * combo[tid] - SONG_FIT_WEIGHT * (f - 0.5) * 2
        rows.append(((tid in avoided and len(ids) > len(avoided)),
                     (tid == last and len(ids) > 1),
                     (tid in today and bool(fresh_today)),
                     (fit is not None and fit < SONG_MISFIT),
                     round(cost, 4), combo[tid], -f,
                     _tie(run_key, director, "song", tid), t,
                     {"fit": None if fit is None else round(fit, 3), "used": overall[tid],
                      "used_by_director": by_director[tid], "combo": combo[tid],
                      "today": tid in today, "last": tid == last, "rejected_for_director": tid in avoided}))
    rows.sort(key=lambda r: r[:8])
    return [(r[8], r[9]) for r in rows]


def theme_switch_order(director: str, failed: str, previews: list[dict], run_key: str, tried=()) -> str | None:
    """Another theme of the same director after `failed` ran out of on-topic material."""
    try:
        return choose_theme(director, previews, run_key, exclude=set(tried) | {failed})
    except RuntimeError:
        return None


def day_bounds(now: datetime | None = None):
    now = (now or datetime.now(timezone.utc)).astimezone(BERLIN)
    start = datetime.combine(now.date(), datetime.min.time(), tzinfo=BERLIN)
    return start, start + timedelta(days=1)
