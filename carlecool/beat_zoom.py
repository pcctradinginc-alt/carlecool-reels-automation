"""A small zoom on the beat (Sync V4) for a shot whose clip has no movement of its own on the music.

The picture jumps in by a few percent within two frames, centred on an accent people hear, and
eases back. It is planned per shot, on the accents the movements are planned with (sync_plan.accents):

* never in a shot that already has a movement on the music, an effect of the V3 engine, or in a break
* not near a cut: the cut has its own accent, and the picture is back at rest before the shot ends
  (the loop seam and dissolves stay as they were)
* reported and measured on its own (`measure`): it is no movement of the clip, and does not count as
  one in the motion check of validation.py
"""
from __future__ import annotations

import math

from .cinematic import FPS

AMOUNT = 0.07                # how far the picture jumps in
QUIET = {"woodkid": 0.05, "anthony_mandler": 0.05}   # calm, wide pictures: less
AFTER_CUT_S = 0.25           # first accent after a cut that can carry a zoom
RELEASE_S = 0.45             # back to the full picture …
MIN_RELEASE_S = 0.25         # … at least this slowly, or no zoom
APART_S = 1.2                # two zooms in one shot
LONG_S = 2.6                 # only a shot this long gets two
MAX_PULSES = 2
FOUND = (0.4, 2.5)           # finished file: size of the jump seen, as a share of the planned one
SHAPE = 0.65                 # … and how well the picture follows its course (correlation). In Reels
#                              without a zoom 1 of 39 places reached this (docs/sync-v4.md)
LAG = 4                      # frames it is searched before and after the accent
AROUND = (10, 15)            # frames compared before and after


def amount_for(director: str | None) -> float:
    return QUIET.get(str(director or ""), AMOUNT)


def plan(start: float, duration: float, grid: dict, calm=(), amount: float = AMOUNT) -> list[dict]:
    """[{accent_s, frame, release, amount}] for the shot from `start` on; `grid`: {accent: strength}."""
    frames = round(duration * FPS)
    fits = []
    for t, strength in grid.items():
        frame = round((t - start) * FPS)
        room = frames - 1 - (frame + 1)      # frames left after the jump
        if t - start < AFTER_CUT_S - 1e-6 or room < MIN_RELEASE_S * FPS or any(a - 0.02 <= t < b - 0.02 for a, b in calm):
            continue
        fits.append({"accent_s": round(float(t), 4), "frame": frame, "release": min(round(RELEASE_S * FPS), room),
                     "amount": amount, "strength": float(strength), "start_s": start, "end_s": start + duration})
    out: list[dict] = []
    for p in sorted(fits, key=lambda p: (-p["strength"], p["frame"])):   # the strongest sound first
        if len(out) < (MAX_PULSES if duration >= LONG_S else 1) and all(
                abs(p["frame"] - q["frame"]) >= APART_S * FPS for q in out):
            out.append(p)
    return sorted(out, key=lambda p: p["frame"])


def scale_at(pulses, frame: float) -> float:
    """Extra size of the picture in this frame of the shot (0 = full picture)."""
    total = 0.0
    for p in pulses:
        up = min(1.0, max(0.0, (frame - p["frame"] + 1) / 2))
        u = min(1.0, max(0.0, (frame - p["frame"] - 1) / p["release"]))
        total += p["amount"] * up * (1 - u * u * (3 - 2 * u))
    return total


def expression(pulses) -> str:
    """scale_at for FFmpeg's perspective filter, whose frame counter `in` starts at 1."""
    terms = []
    for p in pulses:
        up = f"clip((in-{p['frame']})/2,0,1)"
        u = f"clip((in-{p['frame'] + 2})/{p['release']},0,1)"
        terms.append(f"{p['amount']:.4f}*{up}*(1-{u}*{u}*(3-2*{u}))")
    return "+".join(terms)


def measure(path, pulses: list[dict]) -> dict | None:
    """Was each zoom rendered, and when? The growth of the picture from frame to frame in the finished
    file (optical flow) is compared with the planned course: fast in, slowly back. A zoom that cannot
    be told apart, as in the picture of a shaking camera, counts as planned, never as measured."""
    import statistics
    import numpy as np
    from . import clip_motion
    if not pulses:
        return None
    frames, times = clip_motion.decode(path)
    if len(frames) < 6:
        return None
    errors, seen = [], []
    for p in pulses:
        first, last = round(p["start_s"] * FPS), min(round(p["end_s"] * FPS), len(frames)) - 1
        at = first + p["frame"]
        steps = [k for k in range(-AROUND[0], AROUND[1] + 1) if first <= at + k and at + k + 1 <= last]
        if len(steps) < 8:
            continue
        real = np.array([growth(frames[at + k], frames[at + k + 1]) for k in steps])
        best = (0.0, 0.0, 0)
        for lag in range(-LAG, LAG + 1):
            here = [dict(p, frame=lag)]
            plan_ = np.array([(1 + scale_at(here, k + 1)) / (1 + scale_at(here, k)) - 1 for k in steps])
            a, b = real - real.mean(), plan_ - plan_.mean()
            if (a @ a) > 0 and (b @ b) > 0:
                best = max(best, (float(a @ b / np.sqrt((a @ a) * (b @ b))), float(a @ b / (b @ b)), lag))
        fit, size, lag = best
        if fit < SHAPE or not FOUND[0] <= size <= FOUND[1]:
            continue
        near = [(k, max(0.0, g)) for k, g in zip(steps, real) if k in (lag - 1, lag)]     # the two steps of the jump
        total = sum(g for _, g in near)
        middle = at + (sum((k + 0.5) * g for k, g in near) / total if total else lag)
        t = float(np.interp(middle, range(len(times)), times - times[0]))
        seen.append(round(t, 4))
        errors.append(round((t - p["accent_s"]) * 1000))
    return {"planned": len(pulses), "measured": len(errors), "errors_ms": errors, "found_s": seen,
            "median_abs_ms": int(statistics.median(abs(e) for e in errors)) if errors else None,
            "within_80ms": sum(abs(e) <= 80 for e in errors)}


def growth(a, b) -> float:
    """How much larger the picture is in b than in a (0.03 = 3 %), whatever moves inside it."""
    import cv2
    import numpy as np
    h, w = a.shape
    flow = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_FAST).calc(a, b, None)
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    x, y, u, v = (m[4:-4, 4:-4].ravel() for m in (xs - w / 2, ys - h / 2, flow[..., 0], flow[..., 1]))
    gy, gx = np.gradient(a.astype(np.float32))
    weight = np.hypot(gx, gy)[4:-4, 4:-4].ravel()       # even areas say nothing about size
    if not math.isfinite(float(weight.sum())) or weight.max() < 1.0:
        return 0.0
    keep = weight > np.percentile(weight, 40)
    x, y, u, v, weight = (m[keep] for m in (x, y, u, v, weight))
    s = tx = ty = 0.0
    for _ in range(6):        # what does not fit the common movement (a person, a ball) counts less
        rest = np.hypot(u - s * x - tx, v - s * y - ty)
        k = weight / (1.0 + (rest / max(0.15, float(np.median(rest)))) ** 2)
        n = k.sum()
        mx, my, mu, mv = ((k * m).sum() / n for m in (x, y, u, v))
        s = float((k * ((x - mx) * (u - mu) + (y - my) * (v - mv))).sum()
                  / max(1e-6, (k * ((x - mx) ** 2 + (y - my) ** 2)).sum()))
        tx, ty = mu - s * mx, mv - s * my
    return s
