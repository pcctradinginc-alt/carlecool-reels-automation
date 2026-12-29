"""Creative Engine V3: the first two seconds, scored on their own (median TikTok watch time
≈ 2 s: most viewers never see second three).

candidate_score()  BEFORE rendering: the opening shot of each storyboard candidate, measured
                   on its decoded first frame and its movement in the first 0.5 s
measure()          AFTER rendering: the same on the finished Reel, plus the time of the first
                   cut and the negative-opening rules

Negative rules (brief 18.3) checked on pixels: black start, a static opening (no measurable
movement and no cut within 2 s), an unreadable first frame (low sharpness and contrast).
What cannot be measured here (a face's expression, "expectation") is not claimed.
"""
from __future__ import annotations

import numpy as np

WEIGHTS = {"sharpness": 0.2, "contrast": 0.15, "brightness": 0.15, "subject": 0.25, "motion": 0.25}
STATIC_MOTION = 0.08


def _score(ff: dict, motion: float) -> float:
    parts = dict(ff, motion=motion)
    return round(sum(w * float(parts[k]) for k, w in WEIGHTS.items()), 4)


def candidate_score(video, offset: float, timeline=None) -> dict | None:
    from . import vision
    from .look import TIMELINE_FPS
    frame = vision.grab(video, offset + 0.02)
    if frame is None:
        return None
    ff = vision.first_frame(frame)
    motion = 0.0
    if timeline is not None and len(timeline):
        tl = np.asarray(timeline, dtype=float)
        lo, hi = int(offset * TIMELINE_FPS), int((offset + 0.5) * TIMELINE_FPS) + 1
        seg = tl[lo:hi]
        ref = float(np.percentile(tl, 90)) + 1e-6
        motion = float(min(1.0, seg.mean() / ref)) if seg.size else 0.0
    return {"score": _score(ff, motion), **ff, "motion": round(motion, 3)}


def strongest_moment(video, duration: float, shot_s: float, *, lead_s: float = 0.0, timeline=None,
                     steps: int = 16, allow=None) -> dict | None:
    """Where inside this clip an opening shot of `shot_s` looks strongest: the best measured
    candidate_score over the whole clip. `lead_s` of footage stays free before it for the loop
    seam; only offsets that `allow` accepts. Offsets keep 0.1 s from the clip's ends; None = nothing
    measurable."""
    lo, hi = max(0.1, lead_s), duration - shot_s - 0.1
    if hi < lo:
        return None
    fine = max(1, int((hi - lo) / 0.05))
    offsets = [at for at in (round(lo + (hi - lo) * k / fine, 4) for k in range(fine + 1)) if allow is None or allow(at)]
    count = min(len(offsets), steps, max(1, int((hi - lo) / 0.25) + 1))
    best = None
    for k in range(count):
        offset = offsets[round(k * (len(offsets) - 1) / max(1, count - 1))]
        scored = candidate_score(video, offset, timeline)
        if scored is not None and not scored.get("black") and (best is None or scored["score"] > best["score"]):
            best = {"offset": offset, "score": scored["score"], "motion": scored["motion"], "measured": count}
    return best


def measure(path, fps: int, first_cut_s: float | None, preferred: list[str] | None = None,
            strategy: str | None = None) -> dict:
    from . import vision
    from .look import residual_motion
    frames = vision.frames(path, 0.0, int(fps * 2), fps)
    if not frames:
        return {"measured": False}
    ff = vision.first_frame(frames[0])
    g = [f.mean(axis=2) for f in frames]
    m = residual_motion(np.asarray(g[: max(3, int(fps * 0.5))]), normalise=False)
    m2 = residual_motion(np.asarray(g), normalise=False)
    motion_half = float(np.mean(m)) if len(m) else 0.0
    motion = float(min(1.0, motion_half / 6.0))
    flags = []
    if ff["black"]:
        flags.append("black first frame")
    if (len(m2) and float(np.max(m2)) / 6.0 < STATIC_MOTION) and (first_cut_s is None or first_cut_s > 2.0):
        flags.append("static opening (no movement, no cut in 2 s)")
    if ff["sharpness"] < 0.1 and ff["contrast"] < 0.2:
        flags.append("unreadable first frame")
    out = {"measured": True, "score": _score(ff, motion), **ff, "motion_first_0_5s": round(motion, 3),
           "first_cut_s": first_cut_s, "flags": flags, "strategy": strategy,
           "strategy_preferred_by_duo": bool(strategy and preferred and strategy in preferred)}
    return out


def strategy_of(format_name: str | None, hook_strategy: str | None, match_opening: bool) -> str:
    """The opening strategy the plan used (brief 18.2 names), from the format and hook test."""
    if format_name == "unfinished_action":
        return "unfinished_action"
    if match_opening:
        return "match_cut_opening"
    return {"motion": "immediate_action", "emotion": "emotional_close_up", "music": "musical_impact",
            "unusual": "unusual_perspective", "peak": "emotional_close_up", "push": "mid_action_entry"}.get(hook_strategy or "", "immediate_action")
