"""Story formats (audit 16 Dec): the director sets the look, the FORMAT gives the reason to
keep watching. Independent of the directors; one format per Reel, recorded in reel_facts.

unfinished_action  The Reel opens INSIDE the decisive action (the sprinter a stride before
                   the line, the shot leaving the hand) and cuts away before it resolves. The
                   build-up follows; late in the Reel the same clip returns and the action
                   resolves on the strongest musical accent of the second half.
impossible_loop    The opening clip is a steady, continuous movement; the closing shot is that
                   clip's footage directly before the opening, so the end flows into 0:00
                   without a visible seam (measured in the finished Reel: loop_seam).
perfect_sync       Real movement carries the rhythm: more shots get their movement impulse on
                   the beat (lower threshold), each refined to the exact frame and measured.

Pure planning on the storyboard (lists of cinematic.Shot); render.py applies it. No model,
no paid service.
"""
from __future__ import annotations

import hashlib
import os

FORMATS = ("unfinished_action", "impossible_loop", "perfect_sync")
LABELS = {"unfinished_action": "Unfinished Action", "impossible_loop": "Impossible Loop",
          "perfect_sync": "Perfect Sync"}
# planned shares; unfinished_action needs a sports action payoff, otherwise the others share
SPORT_WEIGHTS = {"unfinished_action": 0.4, "impossible_loop": 0.3, "perfect_sync": 0.3}
OTHER_WEIGHTS = {"impossible_loop": 0.5, "perfect_sync": 0.5}
TEASE_GAP = 0.12     # the opening cuts away this long BEFORE the impulse (it stays open)
EDGE = 0.15          # an accent must lie this far inside its shot
SYNC_GAIN = 1.25     # perfect_sync: impulses 1.25× the clip median count (default 1.5)


def _share(key: str) -> float:
    return int.from_bytes(hashlib.sha256(key.encode()).digest()[:2], "big") / 65535.0


def choose(run_key: str, *, sport: bool, weights: dict[str, float] | None = None) -> dict:
    """The format of this Reel; CARLECOOL_FORMAT forces one (manual runs). `weights`: the
    duo's plan (v3.narrative_direction.formats), else the global plan."""
    forced = os.getenv("CARLECOOL_FORMAT", "").strip().lower()
    if forced in FORMATS:
        return {"format": forced, "reason": "manual"}
    weights = weights or (SPORT_WEIGHTS if sport else OTHER_WEIGHTS)
    x, acc = _share(f"{run_key}|format"), 0.0
    for name, w in weights.items():
        acc += w
        if x <= acc + 1e-9:
            return {"format": name, "reason": "plan " + "/".join(f"{int(v * 100)}" for v in weights.values())}
    return {"format": list(weights)[-1], "reason": "plan"}


def starts(board) -> list[float]:
    out, t = [], 0.0
    for sh in board:
        out.append(t)
        t += sh.duration
    return out


def strongest_late_accent(board, accents: dict[float, float], *, first_slot: int, last_slot: int):
    """(slot, accent time) of the strongest accent inside a shot between first_slot and
    last_slot (inclusive); later wins ties. accents: time → strength."""
    best = None
    st = starts(board)
    for r in range(first_slot, last_slot + 1):
        a0, a1 = st[r] + EDGE, st[r] + board[r].duration - EDGE
        for t, strength in accents.items():
            if a0 <= t <= a1:
                key = (round(strength, 6), t)
                if best is None or key > best[0]:
                    best = (key, r, t)
    return None if best is None else (best[1], best[2])


def unfinished_action(board, source_durations: list[float], clip: int, impulse: float,
                      accents: dict[float, float], *, locked: set[int] = frozenset()):
    """Opening = the action clip cut away TEASE_GAP before its impulse; resolution = the same
    clip later, its impulse on the strongest accent of the Reel's second half.
    Returns (board, info) or None when the material or the music does not allow it."""
    from .cinematic import Shot
    n = len(board)
    if n < 5:
        return None
    dur = source_durations[clip]
    first = board[0]
    tease_offset = impulse - first.duration - TEASE_GAP
    if tease_offset < 0:
        return None  # not enough footage before the action
    # resolution: second half, never the last shot (the loop seam) nor the one before it
    # (seal_loop needs it free of the opening clip)
    pick = strongest_late_accent(board, accents, first_slot=max(2, n // 2), last_slot=n - 3)
    if pick is None:
        return None
    r, accent = pick
    if r in locked:
        return None
    offset_r = impulse - (accent - starts(board)[r])
    if offset_r < 0 or offset_r + board[r].duration > dur:
        return None
    out = list(board)
    old = [i for i, sh in enumerate(out) if sh.source_index == clip and i not in (0, r)]
    displaced = out[r]
    out[0] = Shot(clip, round(tease_offset, 4), first.duration)
    out[r] = Shot(clip, round(offset_r, 4), board[r].duration)
    # the slot(s) that showed the action clip before take the displaced shot's clip, so the
    # action is seen exactly twice: open, then resolved
    for i in old:
        if i in locked:
            return None
        room = max(0.0, source_durations[displaced.source_index] - out[i].duration)
        out[i] = Shot(displaced.source_index, round(min(displaced.source_offset, room), 4), out[i].duration)
    if any(out[i].source_index == out[i + 1].source_index for i in range(n - 1)):
        return None  # the same clip twice in a row would read as one long shot
    info = {"format": "unfinished_action", "tease_slot": 0, "resolution_slot": r, "clip": clip,
            "accent_s": round(accent, 3), "impulse_src": round(impulse, 3)}
    return out, info


def tease_intact(board, info: dict) -> bool:
    """The opening must still end before the impulse (seal_loop may move it)."""
    first = board[0]
    return first.source_index == info["clip"] and \
        first.source_offset + first.duration <= info["impulse_src"] - 0.04


def steadiness(timeline) -> float:
    """Continuous, even movement (a camera flow, a long run): high mean, low spread."""
    import numpy as np
    tl = np.asarray(timeline, dtype=float)
    if tl.size < 4:
        return 0.0
    return float(tl.mean() / (tl.std() + 0.5 * tl.mean() + 1e-6))


SYNCED_BONUS = 0.05   # Sync V4: of two nearly equally steady clips the one without a movement on the music


def loop_opener(board, source_durations: list[float], timelines: dict, *, locked: set[int] = frozenset(),
                synced: set[int] = frozenset()):
    """impossible_loop: put the steadiest clip that is long enough for both loop halves into
    the opening slot (swapped with where it was used). Returns (board, clip) or None.
    `synced` (Sync V4): shots with a movement on the music, kept when another clip is as steady."""
    from .cinematic import Shot
    n = len(board)
    if n < 4:
        return None
    need = board[0].duration + board[-1].duration + 0.3
    used = {sh.source_index for sh in board}
    on_music = {board[i].source_index for i in synced}
    cands = sorted(((steadiness(timelines[k]) * (1 - SYNCED_BONUS if k in on_music else 1), k) for k in used
                    if timelines.get(k) is not None and source_durations[k] >= need), reverse=True)
    for _, clip in cands:
        out = list(board)
        if out[0].source_index != clip:
            j = next((i for i, sh in enumerate(out) if sh.source_index == clip), None)
            if j is None or j in locked or j == n - 1:
                continue
            a, b = out[0], out[j]
            room_a = max(0.0, source_durations[a.source_index] - b.duration)
            out[0] = Shot(clip, round(min(b.source_offset, source_durations[clip] - a.duration), 4), a.duration)
            out[j] = Shot(a.source_index, round(min(a.source_offset, room_a), 4), b.duration)
            if any(out[i].source_index == out[i + 1].source_index for i in range(n - 1)):
                continue
        return out, clip
    return None


def seam_ratio(frames) -> float | None:
    """impossible_loop check on the finished Reel: subject movement across the loop seam
    (last frame → first frame) against the median movement between neighbouring frames near
    it. ≈ 1: the seam reads as one continuous shot; ≫ 2: a visible jump."""
    import numpy as np
    from .look import residual_motion
    f = np.asarray(frames, dtype=np.float32)
    if len(f) < 6:
        return None
    k = len(f) // 2  # frames = last k of the Reel followed by its first k
    # grey levels with pan compensation (no contrast normalisation: a cut to a darker or
    # flatter picture must count as the jump it is)
    inner = residual_motion(f, normalise=False)
    seam = float(inner[k - 1])
    around = np.delete(inner, k - 1)
    return round(seam / (float(np.median(around)) + 1.0), 2)
