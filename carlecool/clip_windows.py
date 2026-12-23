"""Sync V4, phase 3: which part of a whole clip a shot shows.

Private clips are no longer shortened to 8 s before planning (main.analyse_shots). Each shot's
window is judged by itself instead:

  * never across a cut inside the clip while the clip offers another window;
  * not much blurrier than the clip itself and not black (the quality check then applies to what
    is shown, not to a part that was chosen earlier);
  * footage an earlier shot of the same clip already showed comes last;
  * the clip's best window (shot_analysis) is a bonus, no longer a limit.

The text check has always looked at the shown window (render._text_free); moving away from text
now also keeps clear of cuts.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import numpy as np

from .cinematic import Shot

STEP_S = 0.1
CUT_CLEAR_S = 0.06         # a window after a cut starts this much later
CUT_EDGE_S = 0.01          # less than half a frame: one or two frames of another scene are a visible flash
BLUR_SHARE = 0.4           # less than this part of the clip's own sharpness: blurred stretch
BLACK = 0.02               # mean luma (0–1) of a black stretch; dark club scenes are above it
BLACK_FRAME = 0.07         # the grade turns such a frame black (validation.py); in a brighter clip it is no scene
TAIL_S = 0.6               # source kept after a shot for the next dissolve


@lru_cache(maxsize=64)
def _samples(path: str, duration: float) -> tuple:
    """(time, sharpness, luma) twice a second."""
    from . import shot_analysis
    times, frames = shot_analysis.sample_frames(Path(path), duration, min(80, max(2, int(duration * 2))))
    return tuple((t, s["sharp"], s["luma"]) for t, s in zip(times, shot_analysis.pixel_stats(frames)))


def crossing(offset: float, length: float, cuts) -> list[float]:
    return [c for c in cuts if offset + CUT_EDGE_S < c < offset + length - CUT_EDGE_S]


def poor(offset: float, length: float, samples) -> str | None:
    inside = [s for s in samples if offset - 0.25 <= s[0] <= offset + length + 0.25]
    if not inside:
        return None
    if max(s[2] for s in inside) < BLACK or (min(s[2] for s in inside) < BLACK_FRAME
                                             and float(np.median([s[2] for s in samples])) > 2 * BLACK_FRAME):
        return "black"
    typical = float(np.median([s[1] for s in samples]))
    if typical > 0 and float(np.median([s[1] for s in inside])) < BLUR_SHARE * typical:
        return "blurred"
    return None


def acceptable(offset: float, length: float, record, samples) -> bool:
    return not crossing(offset, length, (record or {}).get("cuts") or ()) and poor(offset, length, samples) is None


def choose(length: float, duration: float, current: float, record, samples=(), best=None, taken=()) -> float:
    """Start of the best window of `length` in the clip; `current` wins a tie."""
    room = duration - length
    if room <= 0.02:
        return current
    tail = room - TAIL_S if room > TAIL_S + 0.2 else room
    cuts = (record or {}).get("cuts") or ()

    def value(offset: float) -> float:
        end = offset + length
        shown = sum(max(0.0, min(end, b) - max(offset, a)) for a, b in taken) / length
        score = -10.0 * bool(crossing(offset, length, cuts)) - 4.0 * bool(poor(offset, length, samples)) - 2.0 * min(1.0, shown)
        if best:
            score += 0.5 * max(0.0, min(end, best[0] + best[1]) - max(offset, best[0])) / length
        return score - 0.02 * abs(offset - current) / max(1.0, duration)
    options = [min(max(0.0, current), room)] + [k * STEP_S for k in range(int(max(0.0, tail) / STEP_S) + 1)]
    # a window that begins right after a cut is the longest clean one
    options += [c + CUT_CLEAR_S for c in cuts if c + CUT_CLEAR_S <= room]
    return round(max(options, key=value), 4)


def best_of(dna, duration: float):
    """(start, length) of the analysed best window, only when the analysis saw this same file."""
    if not dna or abs(float(dna.get("duration") or 0) - duration) > 0.3 or not dna.get("best_length"):
        return None
    if float(dna["best_length"]) >= duration - 0.1:
        return None
    return float(dna.get("best_start") or 0.0), float(dna["best_length"])


def settle(board, videos, durations, records, dna, fixed, report: dict, stage: str):
    """Every free shot on the best window of its clip."""
    out, taken = list(board), {}
    for i, sh in enumerate(board):
        if i in fixed:
            taken.setdefault(sh.source_index, []).append((sh.source_offset, sh.source_offset + sh.duration))
    for i, sh in enumerate(board):
        k = sh.source_index
        if i not in fixed:
            offset = choose(sh.duration, durations[k], sh.source_offset, records.get(k), _samples(str(videos[k]), durations[k]),
                            best_of(dna[k], durations[k]) if dna and k < len(dna) else None, taken.get(k, ()))
            if abs(offset - sh.source_offset) > 0.02:
                out[i] = Shot(k, offset, sh.duration)
                report.setdefault("moved", []).append({"shot": i + 1, "stage": stage, "from_s": round(sh.source_offset, 2),
                                                       "to_s": round(offset, 2)})
            taken.setdefault(k, []).append((out[i].source_offset, out[i].source_offset + sh.duration))
    return out


def repair(board, videos, durations, records, fixed, sealed: bool, report: dict):
    """Last look after all changes: a shot that now runs across a cut of its clip moves to the
    nearest clean window. The two halves of the loop seam move together."""
    out = list(board)
    n = len(out)
    if sealed and n >= 3 and not {0, n - 1} & set(fixed):
        first, last = out[0], out[-1]
        k, span = first.source_index, first.duration + last.duration
        sharp = _samples(str(videos[k]), durations[k])
        if not acceptable(last.source_offset, span, records.get(k), sharp):
            start = choose(span, durations[k], last.source_offset, records.get(k), sharp)
            if acceptable(start, span, records.get(k), sharp):
                out[-1] = Shot(k, round(start, 4), last.duration)
                out[0] = Shot(k, round(start + last.duration, 4), first.duration)
                report.setdefault("moved", []).append({"shot": 1, "stage": "loop seam", "from_s": round(first.source_offset, 2),
                                                       "to_s": round(out[0].source_offset, 2)})
    for i in range(n):
        sh = out[i]
        k = sh.source_index
        cuts = (records.get(k) or {}).get("cuts") or ()
        if i in fixed or (sealed and i in (0, n - 1)) or (not crossing(sh.source_offset, sh.duration, cuts) and poor(
                sh.source_offset, sh.duration, _samples(str(videos[k]), durations[k])) != "black"):
            continue
        used = [(o.source_offset, o.source_offset + o.duration) for j, o in enumerate(out) if j != i and o.source_index == k]
        start = choose(sh.duration, durations[k], sh.source_offset, records.get(k), _samples(str(videos[k]), durations[k]),
                       taken=used)
        if not crossing(start, sh.duration, cuts):
            out[i] = Shot(k, start, sh.duration)
            report.setdefault("moved", []).append({"shot": i + 1, "stage": "repair", "from_s": round(sh.source_offset, 2),
                                                   "to_s": round(start, 2)})
    report["across_a_cut"] = [i + 1 for i, sh in enumerate(out)
                              if crossing(sh.source_offset, sh.duration, (records.get(sh.source_index) or {}).get("cuts") or ())]
    return out


def without_cuts(timeline, record):
    """Movement curve of a clip with its cuts taken out: a cut is not movement."""
    from .look import TIMELINE_FPS
    if timeline is None or not (record or {}).get("cuts"):
        return timeline
    line = np.array(timeline, dtype=float)
    typical = float(np.median(line))
    for c in record["cuts"]:
        k = int(c * TIMELINE_FPS)
        line[max(0, k - 1):k + 2] = np.minimum(line[max(0, k - 1):k + 2], typical)
    return line
