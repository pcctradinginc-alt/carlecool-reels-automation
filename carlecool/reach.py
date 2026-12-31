"""Reach effects (owner, 27 Nov: "Optimiere die Videos für mehr Reichweite, mach sie
interessanter, Effekte").

TikTok data of the first 12 Reels: ~220 views each (the platform's test pool), average
watch time ~2 s, completion 1-3 %. People leave in the first two seconds, so the picture
must move from the very first frame and never stand still. The effects stay in the
style's film language (no glitches, no shake, no modern transitions):

1. Opening push: shot 0 starts at full frame and pushes in with an ease-out (~1 s).
   Starting at scale 1.0 keeps the loop seam intact (last frame → first frame).
2. Camera drift: every interior shot slowly pushes in or pulls out (alternating), so
   static stock shots become a moving camera.
3. Film flash: the drop (hook) and the strongest beat cuts open with a short exposure
   flash that decays within ~0.2 s, like a film splice — always on the cut, on the beat.
The last shot stays untouched (it is the loop seam), and so do shots that dissolve in.
CARLECOOL_REACH_FX=off turns everything off.
"""
from __future__ import annotations

import os

FX: dict[str, dict] = {}  # per director, filled from directors/*.json below
# Creative Directors (27 Nov): every director brings its effect strengths ("fx").
from . import directors as _directors  # noqa: E402
for _n, _d in _directors.load_all().items():
    if _d.get("fx"):
        FX[_n] = dict(_d["fx"])
DEFAULT = {"push": 0.07, "drift": 0.04, "flash": 0.14, "flashes": 2}
PUSH_TAU = 0.45        # s: ease-out of the opening push (≈ 90 % reached after 1 s)
FLASH_TAU = 0.07       # s: flash decay (3-4 frames visible)
FLASH_RANK = 0.85      # relative beat energy for a peak flash
FLASH_GAP = 3.0        # s between two flashes
MIN_DRIFT_SHOT = 0.8   # s: shorter shots don't drift (would read as a jerk)
# Unified Creative Director bible (27 Nov): "keine unnötigen Effekte oder künstlichen Zooms",
# "unterschiedliche Hook-Strategien statt obligatorischer Bewegung". A slow zoom only gives
# life to footage that stands still; moving footage keeps its own camera.
STATIC_MOTION = 1.5    # look.motion_score (mean grey-level difference, 6 fps): below = static
HOOK_STRATEGIES = ("motion", "push")  # motion: the liveliest clip opens as it is; push: push-in on a still opener
# Hook Intelligence (owner, 1 Dec): four openings tested against each other, ONE factor each —
# only the first shot changes, everything else of the Reel follows the normal rules.
#   motion  – the liveliest clip opens (picture factor: movement)
#   emotion – the most emotional clip opens (storytelling emotion score)
#   music   – the usual opener, but the first cut lands on the first musical accent
#   unusual – the most striking clip opens (farthest from the rest of the pool)
HOOK_TESTS = ("motion", "emotion", "music", "unusual")
# "peak" (opening_test.py, 23 Dec): the emotional opener, started at its strongest moment. Not in
# HOOK_TESTS: it is compared in its own test, or chosen by hand (workflow input `hook`).


def hook_strategy(run_key: str, strategies=None) -> str:
    """Opening strategy of this Reel (A/B, recorded in reel_facts.hook_strategy)."""
    import hashlib
    pool = tuple(strategies or HOOK_STRATEGIES)
    return pool[int.from_bytes(hashlib.sha256(f"{run_key}|hookstrategy".encode()).digest()[:2], "big") % len(pool)]


def hook_test(previews: list[dict], run_key: str, strategies=None) -> str:
    """Balanced assignment: the least-used opening in the preview history (ties by run)."""
    import hashlib
    pool = tuple(s for s in (strategies or HOOK_TESTS) if s in HOOK_TESTS) or HOOK_TESTS
    from .project import of_project
    used = {s: 0 for s in pool}
    for p in of_project(previews):
        if p.get("hook_strategy") in used:
            used[p["hook_strategy"]] += 1
    low = min(used.values())
    tied = [s for s in pool if used[s] == low]
    return tied[int.from_bytes(hashlib.sha256(f"{run_key}|hooktest".encode()).digest()[:2], "big") % len(tied)]


def music_entry_cut(intervals: list[float], kicks, downbeats, lo: float = 0.8, hi: float = 2.2,
                    max_len: float | None = None) -> list[float]:
    """First cut on the first musical accent in [lo, hi] s; the second cut stays where it was.

    `max_len` (the director's maximum shot length): the earliest accent that keeps shot 2
    within it (real-pool run 13 Dec: Woodkid's shot 2 grew to 7 s against a 5 s maximum)."""
    accents = sorted(float(t) for t in list(kicks) + list(downbeats) if lo <= float(t) <= hi)
    if not accents or len(intervals) < 3:
        return list(intervals)
    second = intervals[0] + intervals[1]
    out = list(intervals)
    for accent in accents:
        from .cinematic import CUT_LEAD_FRAMES, FPS
        t = accent - CUT_LEAD_FRAMES / FPS  # on the accent, like every cut since V3
        if t >= second - 0.6:
            break
        if max_len is not None and second - t > max_len + 1e-6:
            continue
        out[0], out[1] = round(t, 4), round(second - t, 4)
        break
    return out


def special_opening(strategy: str, pool: list[int], durations: list[float], *, emotion=None,
                    dna=None, min_seconds: float = 6.0) -> int | None:
    """Opener for the emotion / unusual tests (None = the normal strongest-opening rule)."""
    usable = [i for i in pool if i < len(durations) and durations[i] >= min_seconds] or list(pool)
    if not usable:
        return None
    if strategy in ("emotion", "peak") and emotion:  # peak: opening_test.py
        scored = [i for i in usable if i < len(emotion) and emotion[i] is not None]
        return max(scored, key=lambda i: emotion[i]) if scored else None
    if strategy == "unusual" and dna:
        import numpy as np
        from .shot_analysis import decode_embedding
        vecs = {}
        for i, d in enumerate(dna):
            if d and d.get("embedding"):
                v = decode_embedding(d["embedding"])
                vecs[i] = v / (float(np.linalg.norm(v)) or 1.0)
        cand = [i for i in usable if i in vecs]
        if len(vecs) < 3 or not cand:
            return None
        quality = sorted(float((dna[i] or {}).get("quality") or 0) for i in cand)
        floor = quality[len(quality) // 2]
        cand = [i for i in cand if float((dna[i] or {}).get("quality") or 0) >= floor] or cand
        centre = np.mean(list(vecs.values()), axis=0)
        return min(cand, key=lambda i: float(vecs[i] @ centre))
    return None


def picture_strategy(strategy: str) -> str:
    """What the effect planner should do: only the motion test keeps the opener untouched."""
    return "motion" if strategy == "motion" else "push"


def is_static(motion: float | None) -> bool:
    return motion is not None and 0 <= float(motion) < STATIC_MOTION


def enabled() -> bool:
    return os.getenv("CARLECOOL_REACH_FX", "on").strip().lower() not in ("off", "false", "0", "no")


def plan(style: str | None, features, starts: list[float], durations: list[float],
         shot_look: list[dict], motion: list[float] | None = None, strategy: str = "push",
         flashes: bool = True) -> list[dict]:
    """Per shot: {"zoom": None | ("push"|"in"|"out", amount), "flash": 0..1}.

    `motion`: motion score of each shot's source (None = unknown → no zoom on it)."""
    n = len(starts)
    out = [{"zoom": None, "flash": 0.0} for _ in range(n)]
    if n == 0 or not enabled():
        return out
    from .look import shot_energy
    fx = FX.get(_directors.current() or "") or FX.get(style or "", DEFAULT)
    if not flashes:
        fx = dict(fx, flash=0.0, flashes=0)
    if os.getenv("CARLECOOL_PIPELINE", "").strip().lower() == "classic":
        still = [True] * n  # #73 code: push on the opener, drift on every interior shot
    else:
        still = [is_static(motion[i]) if motion is not None and i < len(motion) else False for i in range(n)]
    if strategy == "push" and still[0]:
        out[0]["zoom"] = ("push", fx["push"])
    direction = "in"
    for i in range(1, n - 1):
        if still[i] and durations[i] >= MIN_DRIFT_SHOT and not shot_look[i].get("punch_in"):
            out[i]["zoom"] = (direction, fx["drift"])
            direction = "out" if direction == "in" else "in"
    energy = [shot_energy(features, s, d) for s, d in zip(starts, durations)]
    order = sorted(range(n), key=lambda k: (energy[k], k))
    rank = [0.0] * n
    for pos, k in enumerate(order):
        rank[k] = pos / max(1, n - 1)
    hook = float(getattr(features, "hook_at", 0.0) or 0.0)
    candidates = [i for i in range(1, n - 1) if not shot_look[i].get("dissolve_in")]
    # the drop first, then the loudest cuts
    candidates.sort(key=lambda i: (0 if hook > 0 and abs(starts[i] - hook) < 0.15 else 1, -rank[i], i))
    chosen: list[int] = []
    for i in candidates:
        is_hook = hook > 0 and abs(starts[i] - hook) < 0.15
        if not is_hook and rank[i] < FLASH_RANK:
            continue
        if len(chosen) >= fx["flashes"]:
            break
        if all(abs(starts[i] - starts[j]) >= FLASH_GAP for j in chosen):
            chosen.append(i)
    for i in chosen:
        out[i]["flash"] = fx["flash"]
    return out


def zoom_filters(zoom, duration: float, width: int, height: int, base: float = 1.0) -> list[str]:
    """Per-frame scale + centre crop; t is the shot's local time (input seeked to 0).
    `base` > 1 folds a punch-in into the same transform (one resampling)."""
    if not zoom:
        return []
    kind, amount = zoom
    d = max(0.1, float(duration))
    if kind == "hold":
        if base <= 1.0:
            return []
        return [f"scale={int(round(width * base / 2) * 2)}:{int(round(height * base / 2) * 2)}:flags=lanczos",
                f"crop={width}:{height}"]
    if kind == "push":
        z = f"({base:.4f}+{amount:.4f}*(1-exp(-t/{PUSH_TAU})))"
    elif kind == "in":
        z = f"({base:.4f}+{amount:.4f}*min(t/{d:.3f},1))"
    else:
        z = f"({base:.4f}+{amount:.4f}*max(1-t/{d:.3f},0))"
    return [f"scale=w='trunc({width}*{z}/2)*2':h='trunc({height}*{z}/2)*2':eval=frame:flags=bicubic",
            f"crop={width}:{height}"]


WHIP_S = 0.12  # s: length of the whip-pan smear at the start of the incoming shot


def whip_filter(width: int, height: int, sign: int = 1) -> list[str]:
    """Whip pan into a shot (Dexter Navy): the first ~0.12 s slide in sideways with a strong
    horizontal motion blur that fades out (two blur stages + a decaying horizontal offset)."""
    # Anchor the shrinking overscan to the edge opposite the image motion.
    x = "iw-ow" if sign > 0 else "0"
    s = f"max(0,1-t/{WHIP_S:.3f})"
    return [f"avgblur=sizeX={max(4, width // 18)}:sizeY=1:enable='lt(t,{WHIP_S * 0.5:.3f})'",
            f"avgblur=sizeX={max(2, width // 48)}:sizeY=1:enable='between(t,{WHIP_S * 0.5:.3f},{WHIP_S:.3f})'",
            # horizontal stretch that relaxes to 1.0 while the crop window slides left → right
            f"scale=w='trunc({width}*(1+0.18*{s})/2)*2':h={height}:eval=frame",
            f"crop={width}:{height}:'{x}':0"]


def flash_filter(amount: float) -> list[str]:
    if amount <= 0:
        return []
    return [f"eq=brightness='{amount:.3f}*exp(-t/{FLASH_TAU})':eval=frame"]
