"""Deterministic music-led storyboard: avoid repeating the first frames of stock clips.

All functions are offline, zero-cost and safe if beat tracking has low confidence.
The timeline is a *visual edit plan*, not a claim of semantic film understanding.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import math


@dataclass(frozen=True)
class Shot:
    source_index: int
    source_offset: float
    duration: float


CUT_LEAD_FRAMES = 0  # Creative Engine V3: beats are on the attack now, no compensating lead

def plan_cuts(duration: float, bpm: float, *, pace: str = "medium",
              beat_phase: float = 0.0) -> list[float]:
    """Plan shot boundaries on estimated beat positions (including phase).

    The first shot can be shorter so subsequent boundaries align with the music.
    Avoid sub-second shots, floating-point drift and zero-duration tails.
    """
    if pace not in ("slow", "medium", "fast"):
        raise ValueError("Invalid pace")
    if not 0 < duration <= 600 or not math.isfinite(duration):
        raise ValueError("Invalid video duration")
    if not math.isfinite(bpm) or bpm <= 0:
        bpm = 120.0
    beat = 60.0 / max(65.0, min(200.0, bpm))
    beats_per_shot = {"slow": 12, "medium": 8, "fast": 4}[pace]
    span = beats_per_shot * beat
    # Phase refers to the beginning of the selected audio excerpt, not the song.
    phase = beat_phase % beat if math.isfinite(beat_phase) else 0.0
    boundaries = [0.0]
    candidate = phase
    while candidate < 1.25:
        candidate += beat
    while candidate < duration - 1.0:
        if candidate - boundaries[-1] >= 1.25:
            boundaries.append(candidate)
        candidate += span
    boundaries.append(float(duration))
    # Fold tiny trailing shots into their predecessor.
    if len(boundaries) > 2 and boundaries[-1] - boundaries[-2] < 1.0:
        boundaries.pop(-2)
    out = [round(b - a, 3) for a, b in zip(boundaries, boundaries[1:])]
    out[-1] = round(duration - sum(out[:-1]), 3)
    return out


FPS = 24


def snap_to_frames(durations: list[float], total: float, *, fps: int = FPS) -> list[float]:
    """Round every cut to a whole frame so per-shot renders add up exactly."""
    frame = 1.0 / fps
    edges, elapsed = [], 0.0
    for d in durations[:-1]:
        elapsed += d
        edges.append(round(elapsed / frame) * frame)
    total_frames = round(total / frame)
    points = [0.0] + edges + [total_frames * frame]
    out = [round(b - a, 4) for a, b in zip(points, points[1:])]
    if any(x < frame for x in out):
        return [round(x, 4) for x in durations]
    return out


def _bars_for_energy(level: float, pace: str) -> float:
    """Shot length in BARS. Cuts follow musical phrases, not individual beats.

    Live feedback ("luère froid", 152 BPM): cutting every 2 beats gave 16 identical
    0.79 s shots — flicker, not editing. Bars keep cuts on the "one".
    """
    if pace == "slow":
        return 1.0 if level >= 0.85 else 2.0
    if pace == "fast":
        return 0.5 if level >= 0.6 else 1.0
    return 1.0 if level >= 0.45 else 2.0


FIRST_SHOT_MAX = 1.3  # seconds; first cut inside the window where viewers decide (27 Nov: avg watch ~2 s)


def plan_cuts_from_beats(duration: float, beats: tuple[float, ...] | list[float],
                         downbeats: tuple[float, ...] | list[float],
                         beat_energy: tuple[float, ...] | list[float], *,
                         pace: str = "medium", hook_at: float = 0.0,
                         min_shot: float = 0.9, kicks: tuple[float, ...] | list[float] = (),
                         sections: bool = False, density: float = 1.0,
                         turns: tuple[float, ...] | list[float] = (),
                         action: bool = False) -> list[float]:
    """Bar-based, energy-aware cut plan.

    * Cuts land on bar starts (downbeats); a half-bar only in `fast` pace at peaks.
    * Calm bars → 2-bar shots, energetic bars → 1-bar shots (medium pace).
    * A cut is always placed on the hook's downbeat so picture and drop change together.
    * Very fast songs (>140 BPM) are treated in half-time: their bars are short anyway.
    * A cut snaps to the audible hit (onset) when it is within 40 ms of the tracked grid.
    * Cuts sit ON the hit (CUT_LEAD_FRAMES = 0). Until V3 each cut was pulled one frame early;
      that lead compensated the beat tracker's ~36 ms lag. Since V3 the beats are on the
      attack, so the old lead would put every cut ~42 ms before the sound (smoke audit).
    Falls back to the beat grid planner when no usable bar grid exists.
    """
    if pace not in ("slow", "medium", "fast"):
        raise ValueError("Invalid pace")
    if not 0 < duration <= 600 or not math.isfinite(duration):
        raise ValueError("Invalid video duration")
    beats = [float(b) for b in beats if 0 <= b < duration]
    if len(beats) < 4:
        return plan_cuts(duration, 120.0, pace=pace)
    period = float(sorted(b2 - b1 for b1, b2 in zip(beats, beats[1:]))[len(beats) // 2 - 1])
    energy = [float(e) for e in list(beat_energy)[:len(beats)]] + [0.5] * max(0, len(beats) - len(beat_energy))
    bars = sorted({round(float(d), 4) for d in downbeats if 0 <= d < duration})
    if len(bars) < 2:
        bars = [beats[i] for i in range(0, len(beats), 4)]
    bar_len = float(sorted(b2 - b1 for b1, b2 in zip(bars, bars[1:]))[(len(bars) - 1) // 2]) if len(bars) > 1 else 4 * period
    if action:
        min_shot = min(min_shot, 0.4)  # one beat at ~120 BPM (0.5 s), as in the owner's references
    if bar_len < 1.7:  # >140 BPM: a 2-bar unit is the musical phrase people feel
        min_shot = max(min_shot, bar_len * 0.95)

    def level_at(t0: float, t1: float) -> float:
        vals = [e for b, e in zip(beats, energy) if t0 - 1e-6 <= b < t1]
        return sum(vals) / len(vals) if vals else 0.5

    # Owner, 10 Dec ("Schnitte passen manchmal nicht zur Musik"): past the last detected
    # downbeat the grid used to be extrapolated with one median bar length, which drifts
    # off the beat when the tempo breathes. Continue on the tracked beats instead (every
    # 4th beat after the last "one"), and extrapolate only past the last tracked beat.
    # Gaps INSIDE the detected downbeats (tracker missed some "ones", e.g. Reel #310: no cut
    # between 8.5 s and 12 s) are filled with every 4th tracked beat after the last bar line.
    filled = []
    for a, b in zip(bars, bars[1:]):
        if b - a > 1.5 * bar_len:
            inner = [x for x in beats if a + period * 0.5 < x < b - period * 0.5]
            n = max(1, round((b - a) / bar_len))
            if len(inner) >= 3 * (n - 1) + 1:
                filled += [x for k, x in enumerate(inner, 1) if k % 4 == 0]
            else:  # the beat tracker lost the beat there too: divide the gap into whole bars
                filled += [a + k * (b - a) / n for k in range(1, n)]
    bars = sorted(set(bars + [round(x, 4) for x in filled]))
    after = [b for b in beats if b > bars[-1] + period * 0.5]
    tracked = [b for k, b in enumerate(after, 1) if k % 4 == 0]
    tail_from = tracked[-1] if tracked else bars[-1]
    bar_grid = sorted(set(bars + tracked + [tail_from + k * bar_len for k in range(1, 64)
                                            if tail_from + k * bar_len < duration]))
    # Slow songs (bar > 2.2 s, i.e. < ~110 BPM): a 2-bar shot would last 5 s+. Use
    # half bars (beats 1 and 3) as the editing unit instead ("NAD+", 96 BPM: 3 shots in
    # 10 s was far too static). Fast songs keep whole bars.
    unit = bar_len / 2 if bar_len > 2.2 else bar_len
    grid = (sorted(set(bar_grid + [g + bar_len / 2 for g in bar_grid if g + bar_len / 2 < duration]))
            if unit < bar_len else bar_grid)
    half = sorted(set(grid + [g + unit / 2 for g in grid if g + unit / 2 < duration]))
    hook = min(grid, key=lambda g: abs(g - hook_at)) if hook_at > 0 else None
    # Owner, 10 Dec: musical turning points — where the song's energy really changes
    # (analysis: structure events), snapped to the nearest bar line; only without detected
    # turns the 4-bar phrase is assumed (counted from the hook's downbeat).
    snapped_turns = sorted({min(bar_grid, key=lambda g: abs(g - float(e))) for e in turns
                            if 0 < float(e) < duration
                            and min(abs(g - float(e)) for g in bar_grid) <= 0.35 * bar_len})
    if snapped_turns:
        phrases = [p for p in snapped_turns if p > 0]
    else:
        anchor = hook if hook is not None else bar_grid[0]
        idx = min(range(len(bar_grid)), key=lambda i: abs(bar_grid[i] - anchor))
        phrases = sorted(g for i, g in enumerate(bar_grid) if (i - idx) % 4 == 0 and g > 0)
    boundaries = [0.0]
    t = grid[0] if grid[0] >= min_shot else next((g for g in grid if g >= min_shot), duration)
    if grid[0] > 1e-3 and grid[0] < min_shot:
        t = grid[0] if grid[0] >= 0.5 else t  # short pickup before the first "one"
    elif grid[0] <= 1e-3:
        # Hook first (25 Nov): the first visual change comes within FIRST_SHOT_MAX, on the
        # beat grid, so the opening second has both the strongest image and a cut.
        early = [g for g in half if min_shot * 0.95 - 1e-6 <= g <= FIRST_SHOT_MAX]
        if early:
            t = max(early)
    # Owner, 28 Nov ("besserer Zuschnitt auf den Sound"): with `sections`, the cut density
    # follows the song's own sections inside the excerpt — calm passages 2 units, normal
    # 1, peaks half units, a rising build gets shorter towards its peak, and the final unit
    # is held (one shot) so the loop restarts on the drop with a hard cut.
    unit_levels = []
    if sections:
        g = 0.0
        while g < duration:
            unit_levels.append(level_at(g, g + unit))
            g += unit
        order = sorted(range(len(unit_levels)), key=lambda k: unit_levels[k])
        rank = {k: pos / max(1, len(order) - 1) for pos, k in enumerate(order)}

    def section_units(t0: float) -> float:
        k = min(len(unit_levels) - 1, int(round(t0 / unit))) if unit_levels else 0
        r = rank.get(k, 0.5)
        if action:
            # Owner, 11 Dec ("Sport-Videos mehr Bewegung/Action, wenn der Song wild ist"):
            # a wild song in a sports Reel cuts on every bar and on half bars from the
            # upper half of the excerpt's energy on; calm breaks get one bar, never two.
            # Reference (owner, 11 Dec, two baseball edits at 117 BPM): the action passage
            # cuts about once per beat (median shot 0.63 s), the atmosphere passage holds
            # 3–7 s. So the loudest fifth goes down to single beats.
            u = 0.25 if r > 0.8 else 0.5 if r > 0.5 else 1.0
        elif r < 0.3:
            u = 2.0                      # calm / break: let it breathe
        elif r > 0.75:
            u = 0.5                      # peak: quick accents
        else:
            u = 1.0
        rising = k + 1 < len(unit_levels) and unit_levels[k + 1] > unit_levels[k] * 1.08 and \
            k > 0 and unit_levels[k] > unit_levels[k - 1]
        if rising:
            u = min(u, 1.0) / (2.0 if action or rank.get(k + 1, 0) > 0.75 else 1.0)  # the build accelerates
        if density != 1.0:
            u = max(0.5, u * density)  # trend variant B: "short glimpses" (density 0.5)
        if t0 + u * unit >= duration - unit + 1e-3:
            u = max(u, (duration - t0) / unit)  # hold the last unit into the loop / drop
        return u

    while t < duration - min_shot * 0.6:
        if t - boundaries[-1] >= min(min_shot, 0.5) - 1e-6:
            boundaries.append(t)
        units = section_units(t) if sections else _bars_for_energy(level_at(t, t + unit), "fast" if action else pace)
        if units * unit > 3.3:
            units = max(1.0, units / 2)  # never longer than ~3 s per shot
        if units < 1 and units * unit < (0.4 if action else 0.9):
            units = 1.0  # sub-unit cuts only where they stay readable
        if action and units > 1:
            units = 1.0  # wild sports song: at least one cut per bar, also in the intro
        step = units * unit
        target = t + step
        pool = (beats if action and step < unit / 2 - 1e-6 else half) if step < unit else grid
        nxt = min((g for g in pool if g >= target - 1e-3), default=duration)
        if hook is not None and t + 1e-3 < hook < nxt - 1e-3 and hook - t >= min_shot * 0.9:
            nxt = hook  # always change picture on the hook
        # Owner, 10 Dec ("Schnitte an musikalischen Phrasen ausrichten"): a shot does not run
        # across the start of a 4-bar phrase — the picture turns where the music turns.
        crossing = [p for p in phrases if t + min_shot * 0.9 <= p < nxt - 1e-3]
        if crossing:
            nxt = crossing[0]
        if nxt - t < min_shot - 1e-6:
            nxt = min((g for g in grid if g - t >= min_shot - 1e-6), default=duration)
        if nxt - t > (1.5 if action else 2.5) * unit and nxt < duration - 1e-3:
            # beat tracking hole: never hold one picture over two bars in action mode;
            # owner, 12 Dec ("Synchronisation bei allen Videos optimieren"): calm Reels
            # hold two units at most, a hole in the grid never stretches a shot further
            nxt = min(nxt, min((b for b in beats if b >= t + unit - 0.1), default=t + unit))
        t = nxt
    frame = 1.0 / FPS
    kick_list = sorted(float(k) for k in kicks if 0 < k < duration)
    if kick_list:
        snapped = [boundaries[0]]
        for b in boundaries[1:]:
            near = min(kick_list, key=lambda k: abs(k - b))
            # an audible hit up to 60 ms away is where the ear hears the "one" (was 40 ms);
            # in action mode up to 90 ms: the hit, not the computed grid, is what the ear hears
            snapped.append(near if abs(near - b) <= (0.09 if action else 0.075) else b)
        boundaries = snapped
    lead = CUT_LEAD_FRAMES * frame
    edges = [b - lead if b - lead > 0 else b for b in boundaries[1:]]
    points = [0.0] + [e for e in edges if 0 < e < duration] + [float(duration)]
    out = [round(b - a, 4) for a, b in zip(points, points[1:]) if b - a > 1e-6]
    out[-1] = round(duration - sum(out[:-1]), 4)
    if len(out) > 1 and out[-1] < 0.5:
        out[-2] = round(out[-2] + out[-1], 4)
        out.pop()
    return out


def build_storyboard(durations: list[float], source_durations: list[float],
                     *, seed: str = "", no_bookend: set[int] | frozenset[int] = frozenset()) -> list[Shot]:
    """Rotate sources without repeatedly restarting every video at time zero.

    Distinct clips are preferred over immediate repeats. Each reused clip
    advances through its own footage. Sources in `no_bookend` (e.g. a short,
    low-resolution AI shot) never open or close the Reel, and a shot avoids a
    source whose remaining footage would force a visible loop.
    """
    if not durations or not source_durations:
        raise ValueError("At least one shot and source required")
    if any(not math.isfinite(x) or x <= 0 for x in durations + source_durations):
        raise ValueError("Durations must be positive and finite")
    count = len(source_durations)
    bookend = next((i for i in range(count) if i not in no_bookend), 0)
    second = next((i for i in range(count) if i not in no_bookend and i != bookend), None)
    offsets = [0.0] * count
    uses = [0] * count
    shots = []
    last = -1
    for index, length in enumerate(durations):
        shift = int.from_bytes(hashlib.sha256(f"{seed}:{index}".encode()).digest()[:2], "big")
        preferred = (index + shift % count) % count
        # Story arc: open with the best cover-matching clip and return to it at
        # the end, so the last frame flows back into the first (loop).
        if len(durations) >= 3 and count >= 2:
            if index == 0 or index == len(durations) - 1:
                preferred = bookend
            elif index == 1 and second is not None:
                preferred = second
        rotation = [(preferred + k) % count for k in range(count)]
        # Never repeat a clip while another one is still unused: least-used first, the
        # seeded rotation only breaks ties. (The closing shot returns to the opening clip
        # on purpose: it continues that footage into the loop, see look.seal_loop.)
        closing = len(durations) >= 3 and count >= 2 and index == len(durations) - 1
        candidates = rotation if closing else sorted(rotation, key=lambda c: uses[c])

        def fits(src):
            return source_durations[src] - offsets[src] >= length - 1e-6 or offsets[src] == 0 and source_durations[src] >= length - 1e-6

        def allowed(src):
            if src == last and count > 1:
                return False
            if src in no_bookend and (index == 0 or index == len(durations) - 1) and count > 1:
                return False
            return True

        choice = next((c for c in candidates if allowed(c) and fits(c)), None)
        if choice is None:
            choice = next((c for c in candidates if allowed(c) and source_durations[c] >= length - 1e-6), None)
        if choice is None:
            choice = next((c for c in candidates if allowed(c)), preferred)
        source_duration = source_durations[choice]
        if source_duration - offsets[choice] < length - 1e-6:
            offsets[choice] = 0.0  # rewind rather than loop past the end
        room = max(0.0, source_duration - min(length, source_duration))
        offset = min(offsets[choice], room)
        shots.append(Shot(choice, round(offset, 3), length))
        uses[choice] += 1
        offsets[choice] = offset + max(0.5, length)
        if offsets[choice] >= source_duration:
            offsets[choice] = 0.0
        last = choice
    return shots


def cut_strengths(intervals: list[float], downbeats, kicks=(), hook_at: float = 0.0) -> list[float]:
    """Musical weight of every inner cut (between shot i and i+1): a cut on a 4-bar phrase
    start weighs most, then a bar start ("the one"), a kick, the hook. Owner, 28 Nov
    ("Schnitte passen nicht wirklich zur Musik"): when shots must be merged, the weakest
    cuts go first, so the remaining cuts sit on the phrases the ear expects."""
    bars = sorted(float(d) for d in downbeats or ())
    kick_list = [float(k) for k in kicks or ()]
    out, t = [], 0.0
    for d in intervals[:-1]:
        t += float(d)
        w = 0.0
        if bars:
            k = min(range(len(bars)), key=lambda j: abs(bars[j] - t))
            if abs(bars[k] - t) <= 0.08:
                w += 2.0 + (1.5 if k % 4 == 0 else 0.5 if k % 2 == 0 else 0.0)
        if any(abs(k - t) <= 0.06 for k in kick_list):
            w += 0.75
        if hook_at and abs(hook_at - t) <= 0.15:
            w += 3.0
        out.append(w)
    return out


def merge_to_count(intervals: list[float], count: int, max_len: float = 4.5,
                   strengths: list[float] | None = None, protected=()) -> list[float]:
    """Owner, 28 Nov ("nur 1 Bild doppelt"): with fewer clips than planned shots, merge
    neighbouring shots (cuts stay on the beat grid) instead of showing a clip again.
    Never longer than `max_len` per shot; the first cut (hook) is kept. With `strengths`
    (cut_strengths) the musically weakest cut is removed first, else the shortest pair. `protected` (Sync V4):
    cut times that stay whatever the count (end of a break, drop)."""
    from .song_structure import _edges, pinned
    out = list(intervals)
    weights = list(strengths) if strengths is not None and len(strengths) == len(out) - 1 else None
    while len(out) > max(1, count):
        edges = _edges(out) if protected else None
        pairs = [((weights[i] if weights else 0.0), out[i] + out[i + 1], i)
                 for i in range(1, len(out) - 1) if out[i] + out[i + 1] <= max_len
                 and not (edges and pinned(edges[i + 1], protected))]
        if not pairs:
            break
        _, _, i = min(pairs)
        out[i:i + 2] = [round(out[i] + out[i + 1], 4)]
        if weights:
            del weights[i]
    return out
