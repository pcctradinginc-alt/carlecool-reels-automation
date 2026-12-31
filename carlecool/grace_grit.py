"""A deliberate two-world private archive edit: grace (ballet) and grit (hip-hop).

No stock or unrelated archive substitutes. Screen time, not file or shot count, is
the 70/30 target; the final timeline must still contain both groups.
"""
from __future__ import annotations

THEME = "grace_grit"
LABEL = "GRACE & GRIT"
GROUPS = ("ballet", "hiphop")
MIN_CLIPS = {"ballet": 2, "hiphop": 2}
DIRECTOR = "visual_sampling"  # original route, also used to recognize legacy catalogues
DIRECTORS = frozenset({DIRECTOR, "diamond_visuals"})
TARGET = 0.70
TOLERANCE = 0.12


def group(entry):
    if not entry.get("private_scene") or entry.get("consent") is not True:
        return None
    if entry.get("shared_ballet") is True and entry.get("theme") == "ballet_dance":
        return "ballet"
    if (entry.get("theme") == "hiphop_archive"
            and [DIRECTOR, "hiphop_archive"] in entry.get("shared_archive_routes", ())):
        return "hiphop"
    return None


def pool(data, limit, exclude, prefer, locked, used_at, plan, director=DIRECTOR):
    if director not in DIRECTORS:
        raise ValueError("GRACE & GRIT is not available for this director")
    from . import library, scene_store

    _, _, index = scene_store.runtime()
    picked = []
    limit = max(6, limit)
    hip = max(2, round(limit * (1 - TARGET)))
    for kind, count in (("ballet", limit - hip), ("hiphop", hip)):
        eligible = {cid for cid, entry in index.items() if group(entry) == kind}
        # Only the selected category is hydrated (the other category cannot crowd it out).
        block = set(index) - eligible
        scene_store.hydrate(data, director, THEME, block | set(exclude),
                            set(prefer) & eligible, locked, count, used_at=used_at, plan=plan)
        # Reuse the normal candidate/history/licence gates on this private category only.
        scoped = {"clips": {cid: entry for cid, entry in data.get("clips", {}).items()
                             if cid in eligible}}
        fresh = library.candidates(scoped, director=director, theme=THEME,
                                   exclude=set(exclude) | (set(locked) - set(prefer)),
                                   limit=count, plan=plan, used_at=used_at)
        if len(fresh) < count:
            fresh += library.candidates(scoped, director=director, theme=THEME,
                                        exclude=set(exclude) | {v.id for v in fresh},
                                        limit=count - len(fresh), plan=plan, used_at=used_at)
        if len(fresh) < 2:
            raise ValueError(f"GRACE & GRIT needs at least two usable {kind} clips")
        picked.extend(fresh)
    return picked


def missing(groups, left_out=()) -> list[str]:
    """Worlds without which there is no Reel, once every check has taken its clips."""
    return [g for g in GROUPS if sum(kind == g and i not in left_out for i, kind in groups.items()) < 2]


def keeps_mix(i, groups, remaining, need):
    """May clip `i` be left out? Not when its world would then have too few clips for its share.

    Run 51162360283: dancers seen from the side or behind have no detectable face, so the
    people rule removed 5 of 10 ballet clips and the edit could no longer reach 70/30.
    """
    kind = groups.get(i)
    if kind not in ("ballet", "hiphop"):
        return True
    hip = max(2, round(need * (1 - TARGET)))
    floor = hip if kind == "hiphop" else max(2, need - hip)
    return sum(groups.get(j) == kind for j in remaining) > floor


def _free_offset(source, length, durations, shots):
    """Start of a stretch of `source` that no shot in `shots` shows yet (None = none left)."""
    busy = sorted((sh.source_offset, sh.source_offset + sh.duration) for sh in shots if sh.source_index == source)
    if not busy:
        return max(0.0, (durations[source] - length) / 2) if durations[source] + 1e-6 >= length else None
    gaps, at = [], 0.0
    for a, b in busy + [(durations[source], durations[source])]:
        if a - at + 1e-6 >= length:
            gaps.append((a - at, at))
        at = max(at, b)
    if not gaps:
        return None
    room, start = max(gaps)
    return round(start + max(0.0, room - length) / 2, 4)


def ratio(shots, groups):
    durations = {"ballet": 0.0, "hiphop": 0.0, "other": 0.0}
    for shot in shots:
        if isinstance(shot, dict):
            i, duration = shot.get("source_index"), shot.get("duration")
        else:
            i, duration = shot.source_index, shot.duration
        kind = groups.get(i)
        durations[kind if kind in ("ballet", "hiphop") else "other"] += float(duration or 0)
    total = sum(durations.values())
    ballet = durations["ballet"] / total if total else 0.0
    return {"ballet_share": round(ballet, 4),
            "hiphop_share": round(durations["hiphop"] / total, 4) if total else 0.0,
            "other_seconds": round(durations["other"], 4),
            "ok": bool(total and durations["hiphop"] and durations["ballet"]
                       and durations["other"] < 1e-6 and abs(ballet - TARGET) <= TOLERANCE)}


def balance(board, durations, groups, eligible, locked=(), reuse=False):
    """Keep cut times intact. Swap available source takes towards 70/30 before syncing motion.

    No source is stretched or invented. `reuse`: when no unused clip helps, another, not yet
    shown stretch of a clip already in the edit may be used, never next to itself.
    """
    from .cinematic import Shot
    out = list(board)
    available = [i for i in eligible if groups.get(i) in ("ballet", "hiphop")]
    locked = set(locked)
    total = sum(sh.duration for sh in out)
    if not total:
        raise ValueError("GRACE & GRIT needs a nonempty timeline")
    for _ in range(len(out)):
        current = sum(sh.duration for sh in out if groups.get(sh.source_index) == "ballet")
        want = "hiphop" if current > TARGET * total else "ballet"
        used = {sh.source_index for sh in out}
        options, again = [], []
        current_error = abs(current - TARGET * total)
        for k, sh in enumerate(out):
            if k in locked or groups.get(sh.source_index) == want:
                continue
            for source in available:
                if groups[source] != want or durations[source] + 1e-6 < sh.duration:
                    continue
                if source in used and (not reuse or any(
                        out[j].source_index == source for j in (k - 1, k + 1) if 0 <= j < len(out))
                        or _free_offset(source, sh.duration, durations, out) is None):
                    continue
                new = current + sh.duration * (1 if want == "ballet" else -1)
                error = abs(new - TARGET * total)
                if error + 1e-6 < current_error:
                    contrast = sum(groups.get(out[j].source_index) != want
                                   for j in (k - 1, k + 1) if 0 <= j < len(out))
                    (again if source in used else options).append((error, -contrast, k, source))
        if not options and not again:
            break
        _, _, k, source = min(options or again)
        out[k] = Shot(source, _free_offset(source, out[k].duration, durations, out), out[k].duration)
    return out
