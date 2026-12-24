"""BLUR CLUB: a dark club night (DJ, crowd, light trails) cut against ballet and street dance.

Private archive only, on demand only (theme "rotation": "off"). Three rules are enforced, not
only described:
* screen time 50 % club / 30 % ballet / 20 % dance, each ±12 points, or the Reel fails;
* the opening is one of the most blurred club scenes, the payoff on the drop a SHARP ballet
  scene: blur → sharp is the signature of this theme;
* strobe light is measured in every scene before the edit. More than three flashes in one
  second (WCAG 2.3.1) are smoothed into light trails; a scene that still flashes is left out.
"""
from __future__ import annotations

import os
import subprocess
from dataclasses import replace
from pathlib import Path

THEME = "blur_club"
LABEL = "BLUR CLUB"
DIRECTORS = frozenset({"diamond_visuals"})
MIX = {"club": 0.50, "ballet": 0.30, "dance": 0.20}
GROUPS = tuple(MIX)
TOLERANCE = 0.12
MIN_CLIPS = {"club": 3, "ballet": 2, "dance": 2}
RESERVE = 1            # clips a quota leaves above MIN_CLIPS: the scene check comes later and may take one
CLUB_THEMES = ("nightlife_dj", "music_machines")
CLUB_WORDS = ("dj", "club", "nightclub", "party", "rave", "dance floor")
DARK = 0.34            # mean brightness (0–1): ballet and dance have to live in the club's night
MAX_FLASHES = 3        # per second, WCAG 2.3.1
SMOOTH_S = (0.2, 0.4)  # length of the light trail that swallows a strobe
BLACK = 18             # mean grey level (0–255) below which the graded picture is just black
LIT_S = 2.5            # shortest usable stretch without black


def group(entry):
    if not entry.get("private_scene") or entry.get("consent") is not True:
        return None
    from .theme_gate import _has, _norm
    title, theme = _norm(str(entry.get("title") or "")), entry.get("theme")
    if "montage" in title:  # has cuts of its own: neither a held payoff nor a clean cut on the beat
        return None
    if theme in CLUB_THEMES:
        return "club" if any(_has(title, w) for w in CLUB_WORDS) else None
    if entry.get("shared_ballet") is True and theme == "ballet_dance":
        return "ballet" if "ballet" in title else None
    if (theme == "hiphop_archive" and ["visual_sampling", "hiphop_archive"] in entry.get("shared_archive_routes", ())
            and any(w in title for w in ("danc", "footwork"))):
        return "dance"
    return None


def _luma(entry) -> float:
    value = (entry.get("dna") or {}).get("luma")
    return 1.0 if value is None else float(value)


def dark(entries: dict, need: int) -> set:
    """The scenes that fit a night club; the next darkest ones only fill a small archive."""
    ranked = sorted(entries, key=lambda cid: (_luma(entries[cid]), cid))
    fits = [cid for cid in ranked if _luma(entries[cid]) <= DARK]
    return set(fits if len(fits) >= 3 * need else ranked[:3 * need])


def counts(limit: int) -> dict:
    limit = max(11, limit)
    out = {g: max(MIN_CLIPS[g] + 2 * RESERVE, round(limit * share)) for g, share in MIX.items()}
    out["club"] = max(MIN_CLIPS["club"], limit - out["ballet"] - out["dance"])
    return out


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
    if before <= MAX_FLASHES:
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
            if after <= MAX_FLASHES:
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
    from . import library, scene_store
    _, _, index = scene_store.runtime()
    picked = []
    for kind, count in counts(limit).items():
        members = {cid: e for cid, e in index.items() if group(e) == kind}
        eligible = set(members) if kind == "club" else dark(members, count) | (set(prefer) & set(members))
        want = 2 * count  # reserve: strobe and black checks leave scenes out, club ranks by blur
        scene_store.hydrate(data, director, THEME, (set(index) - eligible) | set(exclude),
                            set(prefer) & eligible, locked, want, used_at=used_at, plan=plan)
        scoped = {"clips": {cid: e for cid, e in data.get("clips", {}).items() if cid in eligible}}
        fresh = library.candidates(scoped, director=director, theme=THEME,
                                   exclude=set(exclude) | (set(locked) - set(prefer)),
                                   limit=want, plan=plan, used_at=used_at)
        if len(fresh) < want:
            fresh += library.candidates(scoped, director=director, theme=THEME,
                                        exclude=set(exclude) | {v.id for v in fresh},
                                        limit=want - len(fresh), plan=plan, used_at=used_at)
        if kind == "club":  # two of the most blurred scenes always come along: one of them opens
            blur = sorted(fresh, key=lambda v: float((index[v.id].get("dna") or {}).get("sharpness") or 1e9))[:2]
            fresh = blur + [v for v in fresh if v not in blur]
        safe = []
        for video in fresh:
            if len(safe) == count:
                break
            # a ballet scene has to stay sharp: no trails there, the next scene is taken instead
            video = steady(video, smooth=kind != "ballet")
            video = video and lit(video)
            if video is not None:
                safe.append(video)
        if len(safe) < MIN_CLIPS[kind]:
            raise ValueError(f"BLUR CLUB needs at least {MIN_CLIPS[kind]} usable {kind} clips")
        picked.extend(safe)
    return picked


def keeps_mix(i, groups, remaining, need):
    """May clip `i` be left out? Not when its world would then have too few clips for its share.

    Run 51532035061: three dance clips, the people rule took one (a dancer in a hoodie at night has no
    detectable face), the scene check another: one was left and no Reel came out."""
    kind = groups.get(i)
    if kind not in MIX:
        return True
    floor = max(MIN_CLIPS[kind] + RESERVE, round(need * MIX[kind]))
    return sum(groups.get(j) == kind for j in remaining) > floor


# ------------------------------------------------------------------ blur → sharp

def _sharpness(dna, i):
    value = (dna[i] or {}).get("sharpness") if i < len(dna or ()) else None
    return None if value is None else float(value)


def openers(groups, dna, left_out=()) -> set:
    """The most blurred half of the club scenes (at least two)."""
    club = [i for i, g in groups.items() if g == "club" and i not in left_out]
    known = sorted((i for i in club if _sharpness(dna, i) is not None), key=lambda i: (_sharpness(dna, i), i))
    return set(known[:max(2, len(known) // 2)]) or set(club)


def payoffs(groups, dna, left_out=()) -> dict:
    """Payoff score (0–1): the sharper half of the ballet scenes, the most moving one first."""
    ballet = [i for i, g in groups.items() if g == "ballet" and i not in left_out]
    ranked = sorted(ballet, key=lambda i: (_sharpness(dna, i) or 0.0, -i), reverse=True)
    best = sorted(ranked[:max(1, (len(ranked) + 1) // 2)], reverse=True,
                  key=lambda i: (float((dna[i] or {}).get("motion") or 0.0) if i < len(dna or ()) else 0.0, -i))
    return {i: round(1.0 - 0.5 * k / max(1, len(best)), 4) for k, i in enumerate(best)}


def stage(board, durations, groups, eligible, slot, scores, locked=()):
    """The two pictures this theme lives from, whatever earlier steps did to the storyboard:
    a sharp ballet scene in the payoff slot (→ its clip), and never one clip twice in a row.
    Cut times stay. The opening, the ending and `locked` slots are not touched."""
    from .cinematic import Shot
    from .grace_grit import _free_offset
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
        shot = fresh(j, sorted((i for i in eligible if groups.get(i) in MIX),
                               key=lambda i: (used.count(i), groups.get(i) != kind, i)))
        if shot is not None:
            out[j] = shot
    return out, clip


def signature(details, groups, dna) -> dict:
    """Measured in the finished edit: club blur first, sharp ballet as the payoff?"""
    shots = details.get("edit_plan") or []
    first = shots[0].get("source_index") if shots else None
    payoff = (details.get("payoff") or {}).get("clip")
    a = None if first is None else _sharpness(dna, first)
    b = None if payoff is None else _sharpness(dna, payoff)
    return {"opening": groups.get(first), "payoff": groups.get(payoff), "opening_sharpness": a, "payoff_sharpness": b,
            "ok": groups.get(first) == "club" and groups.get(payoff) == "ballet"
            and a is not None and b is not None and b > a}


# ------------------------------------------------------------------ screen time

def ratio(shots, groups):
    durations = dict.fromkeys((*GROUPS, "other"), 0.0)
    for shot in shots:
        i, seconds = ((shot.get("source_index"), shot.get("duration")) if isinstance(shot, dict)
                      else (shot.source_index, shot.duration))
        kind = groups.get(i)
        durations[kind if kind in MIX else "other"] += float(seconds or 0)
    total = sum(durations.values())
    shares = {g: durations[g] / total if total else 0.0 for g in GROUPS}
    return {**{f"{g}_share": round(s, 4) for g, s in shares.items()}, "other_seconds": round(durations["other"], 4),
            "ok": bool(total and durations["other"] < 1e-6 and all(durations[g] for g in GROUPS)
                       and all(abs(shares[g] - MIX[g]) <= TOLERANCE + 1e-9 for g in GROUPS))}


def balance(board, durations, groups, eligible, locked=(), reuse=False):
    """Swap takes towards 50/30/20 with the cut times intact (see grace_grit.balance)."""
    from .cinematic import Shot
    from .grace_grit import _free_offset
    out = list(board)
    locked = set(locked)
    total = sum(sh.duration for sh in out)
    if not total:
        raise ValueError("BLUR CLUB needs a nonempty timeline")
    available = [i for i in eligible if groups.get(i) in MIX]

    def error(now):
        return sum(abs(now[g] - MIX[g] * total) for g in GROUPS) + now["other"]
    for _ in range(2 * len(out)):
        now = dict.fromkeys((*GROUPS, "other"), 0.0)
        for sh in out:
            now[groups.get(sh.source_index) if groups.get(sh.source_index) in MIX else "other"] += sh.duration
        used, current = {sh.source_index for sh in out}, error(now)
        options, again = [], []
        for k, sh in enumerate(out):
            old = groups.get(sh.source_index) if groups.get(sh.source_index) in MIX else "other"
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
