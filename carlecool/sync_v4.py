"""Sync V4, phase 1: a movement put on the music stays there until the export.

Off by default (CARLECOOL_SYNC_V4=on switches it on). Three rules:

  * two grids — the director's cut grid is untouched (downbeat / phrase cuts stay on the One);
    movements go to a kick, snare or beat INSIDE the shot (motion_grid);
  * every placed movement is remembered with its clip and its time in that clip. After each
    later change of the storyboard it is checked again (recheck); a point whose movement no
    longer falls on its accent is removed and listed with the reason, never kept as "planned";
  * slow motion and the speed ramp move everything after the start of a shot. The offset of a
    synced shot is computed again with the same time map (retime); if that is not possible the
    shot plays in real time.
"""
from __future__ import annotations

import os

from .cinematic import FPS, Shot

TOLERANCE_S = 1.0 / FPS      # a placed movement may sit at most one frame off its accent
MARGIN_START, MARGIN_END = 0.15, 0.1   # as look.align_motion: not on the cut itself
ON_BEAT_S = 0.06             # an onset this close to a tracked beat counts as a hit on the beat
RAMP_SOURCE_S = 0.2          # speed ramp: the first 0.2 s of the source take 0.4 s
REAL_TIME = (1.0, False)     # tempo = (slow-motion factor, speed ramp)
RAMP = (1.0, True)


def enabled() -> bool:
    return os.getenv("CARLECOOL_SYNC_V4", "").strip().lower() in ("1", "true", "yes", "on")


def key(accent: float) -> float:
    return round(float(accent), 3)


# ---- time map of one shot (the same mapping as the setpts filters in render.py)
def to_output(source_s: float, tempo=REAL_TIME) -> float:
    """Seconds after the shot's start at which this source moment (after the offset) is shown."""
    speed, ramp = tempo
    if ramp:
        return 2 * source_s if source_s < RAMP_SOURCE_S else source_s + RAMP_SOURCE_S
    return source_s * speed


def to_source(output_s: float, tempo=REAL_TIME) -> float:
    """Inverse of to_output."""
    speed, ramp = tempo
    if ramp:
        return output_s / 2 if output_s < 2 * RAMP_SOURCE_S else output_s - RAMP_SOURCE_S
    return output_s / speed


def tempo_filter(tempo) -> str | None:
    speed, ramp = tempo
    if ramp:
        return "setpts='if(lt(PTS*TB,0.2),2*PTS,PTS+0.2/TB)'"
    return f"setpts={speed}*PTS" if speed != 1.0 else None


# ---- where a movement may land
def motion_grid(features, board) -> list[float]:
    """Accents for movements, chosen per shot: snares and onsets on a tracked beat; without
    one in the shot any onset; without any onset the tracked beats.

    `features.kicks` holds every audible onset, not only bass drums (analysis.py), so an onset
    between the beats is used only when the shot offers nothing better."""
    onsets = [float(t) for t in (getattr(features, "kicks", ()) or ())]
    snares = [float(t) for t in (getattr(features, "snares", ()) or ())]
    beats = [float(t) for t in (getattr(features, "beats", ()) or ())]
    strong = snares + [t for t in onsets if any(abs(t - b) <= ON_BEAT_S for b in beats)]
    out: set[float] = set()
    start = 0.0
    for shot in board:
        end = start + shot.duration
        for tier in (strong, onsets, beats):
            inside = [t for t in tier if start + MARGIN_START < t < end - MARGIN_END]
            if inside:
                out.update(inside)
                break
        start = end
    return sorted(out)


# ---- is a placed movement still on its accent?
def slot_at(board, t: float) -> tuple[int, float] | None:
    start = 0.0
    for i, shot in enumerate(board):
        if start - 1e-3 <= t < start + shot.duration - 1e-3:
            return i, start
        start += shot.duration
    return None


def problem(accent: float, impulse, board, tempos=None) -> str | None:
    """Why the movement no longer lands on its accent (None = it does)."""
    if impulse is None:
        return "no clear movement impulse"
    where = slot_at(board, accent)
    if where is None:
        return "accent outside the edit"
    i, start = where
    shot, (source, moment) = board[i], impulse
    if shot.source_index != source:
        return "another clip in this shot"
    shown = start + to_output(moment - shot.source_offset, (tempos or {}).get(i, REAL_TIME))
    if abs(shown - accent) > TOLERANCE_S:
        return f"movement {round((shown - accent) * 1000)} ms off the accent"
    return None


def recheck(points, impulses: dict, board, stage: str, dropped: list, tempos=None) -> list[float]:
    """The sync points that still hold on this storyboard; the others go to `dropped`."""
    kept = []
    for p in points:
        why = problem(p, impulses.get(key(p)), board, tempos)
        if why is None:
            kept.append(p)
        else:
            dropped.append({"at_s": round(float(p), 3), "stage": stage, "why": why})
            print(f"Sync point {p:.2f} s removed after {stage}: {why}")
    return kept


def retime(shot, start: float, points, impulses: dict, tempo, source_duration: float, tail: float = 0.0):
    """(shot, tempo) of a slowed shot with its movement back on the accent.

    The new source window lies inside the real-time one (the same moment, less footage around
    it), so no new footage appears. Several movements in one slowed shot, or a window that does
    not fit: real time."""
    if tempo == REAL_TIME:
        return shot, tempo
    inside = [p for p in points if start - 1e-3 <= p < start + shot.duration - 1e-3]
    if not inside:
        return shot, tempo
    impulse = impulses.get(key(inside[0]))
    if len(inside) > 1 or impulse is None or impulse[0] != shot.source_index:
        return shot, REAL_TIME
    offset = round(impulse[1] - to_source(inside[0] - start, tempo), 4)
    if offset < 0 or offset + to_source(shot.duration + tail, tempo) > source_duration + 1e-3:
        return shot, REAL_TIME
    return Shot(shot.source_index, offset, shot.duration), tempo
