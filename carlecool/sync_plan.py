"""Sync V4, phase 4: clip and song planned together (replaces look.align_motion under V4).

align_motion knew one movement per clip (the strongest) and one accent per shot (the first). Here
every clear impulse of a clip (clip_motion.py) is tried on every accent inside the shot:

  score = accent strength, impulse strength, confidence, picture quality
          + a second impulse that lands on a second accent in the same shot
          − strong movements that would be visible beside the music

  * the same footage is never shown twice, no window runs across a cut of the clip;
  * two free shots may exchange their clips (or one takes an unused clip of the Reel's pool) when that puts a movement on a stronger accent (or a
    calm clip into the break) and costs the edit less coherence than it gains;
  * the payoff shot of every director takes part, but stays at the moment it was chosen for;
  * tempo 0.92–1.08 only when two impulses then hit two accents, and only with enough source
    frames (no repeated ones);
  * no clear impulse: the shot keeps its cut on the music and is NOT counted as motion sync.

`care` (a story that lives from movement, data/blur-club.json "movement"; None = as before): every clear movement of the
finished Reel should belong to the music, not only the planned one. Then a movement beside every heard accent costs as
much as a hit is worth, a shot without a hit shows a stretch of its clip that is quiet between the accents, or one
whose landing, stop, start or turn (clip_motion.events) lies on an accent, and both halves of the loop are judged
together. Nothing is moved inside a clip: the choreography stays, only its start changes.
"""
from __future__ import annotations

from .cinematic import FPS, Shot
from . import song_structure
from .clip_windows import TAIL_S, acceptable, choose, crossing, poor
from .sync_v4 import MARGIN_END, MARGIN_START, REAL_TIME, TOLERANCE_S, key, motion_grid, slot_at as sync_v4_slot

WEIGHTS = {"accent": 0.40, "strength": 0.25, "confidence": 0.25, "quality": 0.10}
MAX_TRIES = 8                # previews per shot
BESIDE_BEAT = 0.5            # worth of a heard onset between the beats
TAIL_COST = 0.05             # no source left for a dissolve: the next cut is then hard (edit.py)
HEARD_S = 0.05               # a tracked beat and the sound that belongs to it
NO_CLEAN_WINDOW = 0.4        # a clip whose every window runs across a cut or is black
SECOND = 0.5                 # worth of a second hit in the same shot
BESIDE = 0.15                # a strong movement beside the music
TEMPO = (0.92, 1.08)         # playback speed
TEMPO_COST = 0.03
MIN_FRESH_FPS = 23.9         # source frames per output second: below it frames would repeat
PAYOFF_NEAR_S = 0.5          # the payoff keeps the action it was chosen for
SWAP_GAIN = 0.15             # exchange of two clips: gain in score after the loss in coherence
COHERENCE_WEIGHT = 0.5
MIN_STRENGTH = 0.25          # grade, grain and new framing swallow weaker movements
MIN_LEAD = 0.15              # … and a rival movement nearly as fast can overtake the planned one
MAX_RENDERS = 3              # other placements rendered for a shot whose movement does not show
CLOSE_S = 0.08               # … when none does: within the sync limit is better than not at all
MATCH_S = 0.3                # finished file: search range around the accent
ON_ACCENT_S = 0.06           # `care`: this close to a heard accent a movement belongs to it (the limit is 0.08)
EVENT_NEAR_S = 0.03          # ... and a landing or a stop is put this exactly
FAR = 0.02                   # ... cost per second a shot moves away from the stretch chosen for it
CUT_REACH = 0.25             # a cut belongs to a sound this close (validation.MATCH_WINDOW_S)
SILENT_CUT, MOVED_CUT = 1.0, 0.6   # cost of a cut nobody hears / of moving one as far as allowed
LEFT_OUT_CUT = 0.85          # … of leaving a cut out (`fewer`): better than a silent one, worse than any audible place
NO_ACCENT_INSIDE = 0.2       # … and of a shot without any accent for a movement: never worth a silent cut


def accents(features, board, strengths: dict, marks=(), hook=None, heard=None) -> dict[float, float]:
    """{accent inside a shot: strength 0–1}. `strengths`: edit_sync.accent_strengths; `marks`: end of
    a break and drop — the first accents after them count most. `heard`: the accents really audible in
    this song part (validation.band_accents, also used on the finished file). A beat nobody hears is
    no accent; a heard one counts at the moment it is heard."""
    out = {}
    main = motion_grid(features, board)
    # a clearly heard kick beside the beat is an accent too, only a weaker one (a short shot often
    # holds a single beat)
    sounds = [float(t) for t in (heard if heard is not None else getattr(features, "kicks", ()) or ())]
    if heard is not None:
        main = sorted({min(sounds, key=lambda s: abs(s - m)) for m in main
                       if any(abs(s - m) <= HEARD_S for s in sounds)})
    beside = [t for t in sounds if sync_v4_slot(board, t) and all(abs(t - m) > (0.2 if heard is not None else 0.06)
                                                                  for m in main)]
    for t in [*main, *beside]:
        near = min(strengths, key=lambda a: abs(a - t), default=None)
        value = min(1.0, strengths[near] / 1.5) if near is not None and abs(near - t) <= 0.06 else 0.3
        if any(-0.02 <= t - m <= 1.0 for m in marks) or (hook is not None and abs(t - hook) <= 0.06):
            value = max(value, 0.9)
        out[t] = round(value * (BESIDE_BEAT if t in beside else 1.0), 3)
    return dict(sorted(out.items()))


def beat_of(features) -> float:
    """Seconds between two tracked beats of this song part."""
    beats = [float(b) for b in (getattr(features, "beats", ()) or ())]
    gaps = sorted(b - a for a, b in zip(beats, beats[1:]))
    return gaps[len(gaps) // 2] if gaps else 0.0


def cuts_on_heard(intervals, heard, protected=(), shot_min=0.5, shot_max=4.5, beat=0.0, fewer=False) -> list[float]:
    """The planned cuts on the accents people really hear. A cut on a silent beat moves onto an audible
    accent, the nearest one first and at most one beat away (a song that is only heard on every second beat
    was cut on the silent ones); all cuts are placed together, so none blocks a better place of the next.
    Among equally audible places a shot with an accent left inside wins: only there a movement can land.
    Cuts on a break end or drop stay, and so do the limits of the shot lengths (a shot that is already
    shorter or longer than allowed must not get worse). No sound near: the cut stays on its beat, or with `fewer`
    it goes and two shots become one, as long as that one is not too long and three shots remain."""
    edges = [0.0]
    for d in intervals:
        edges.append(edges[-1] + float(d))
    if len(edges) < 3 or not heard:
        return list(intervals)
    reach = max(CUT_REACH, min(float(beat or 0.0), 1.0) + 0.02)
    frame = lambda t: round(t * FPS) / FPS  # noqa: E731
    places = [{0.0: 0.0}]                                   # per edge: time → cost
    for e in edges[1:-1]:
        here = {e: SILENT_CUT}
        if song_structure.pinned(e, protected):
            here = {e: 0.0}
        else:
            for t in (h for h in heard if abs(h - e) <= reach):
                at = e if abs(t - e) <= 0.5 / FPS else frame(t)
                here[at] = min(here.get(at, 9.0), MOVED_CUT * abs(t - e) / reach)
        places.append(here)
    places.append({edges[-1]: 0.0})
    best = {(0.0, 0): (0.0, (0.0,))}                        # (last edge, cuts left out) → (cost, all edges so far)
    spare = max(0, len(intervals) - 3) if fewer else 0
    for n in range(1, len(places)):
        length = edges[n] - edges[n - 1]
        low, high = min(shot_min, length) - 1e-6, max(shot_max, length) + 1e-6
        now = {}
        if spare and n < len(places) - 1 and not song_structure.pinned(edges[n], protected):
            now = {(last, out + 1): (c + LEFT_OUT_CUT, path) for (last, out), (c, path) in best.items() if out < spare}
        for at, cost in places[n].items():
            for (last, out), (c, path) in best.items():
                if low <= at - last <= high:
                    way = (c + cost + (0.0 if any(last + MARGIN_START < h < at - MARGIN_END for h in heard) else NO_ACCENT_INSIDE),
                           path + (at,))
                    now[at, out] = min(now.get((at, out), way), way)
        best = now
        if not best:
            return list(intervals)
    path = min(best.values())[1]
    if path == tuple(edges):
        return list(intervals)
    out = [round(b - a, 4) for a, b in zip(path, path[1:])]
    out[-1] = round(edges[-1] - sum(out[:-1]), 4)
    return out


def with_movement(paths: dict) -> set:
    """Keys of the clips (key → file) with a movement clear enough to be put on an accent."""
    from . import clip_motion
    return {k for k, path in paths.items()
            if any(i["strength"] >= MIN_STRENGTH for i in (clip_motion.for_file(path) or {}).get("impulses") or ())}


def placements(source: int, start: float, length: float, duration: float, record, grid: dict,
               samples=(), best=None, near=None, shown=None, care=None, heard=()) -> list[dict]:
    """Every way to put a movement of this clip on an accent of this shot, best first.
    `shown(offset, length)`: the impulses still clear in that window at 24 fps; others do not count."""
    second = (care or {}).get("second", SECOND)
    found = (record or {}).get("impulses") or []
    cuts = (record or {}).get("cuts") or ()
    inside = [a for a in sorted(grid) if start + MARGIN_START < a < start + length - MARGIN_END]
    fresh = float((record or {}).get("real_fps") or 0.0)

    def rate(offset, speed, lead):
        """Score of the window that starts at `offset` and plays at `speed`."""
        span = length * speed
        room = duration - span
        if offset < 0 or offset > room + 1e-6 or crossing(offset, span, cuts):
            return None
        if near is not None and not near[0] - PAYOFF_NEAR_S <= lead["t"] <= near[1] + PAYOFF_NEAR_S:
            return None
        hits, beside = {}, 0.0
        clear = found
        if shown is not None:
            clear = shown(offset, span)
            here = min(clear, key=lambda x: abs(x["t"] - lead["t"]), default=None)
            if here is None or abs(here["t"] - lead["t"]) > 0.08:
                return None
            if abs(here["t"] - lead["t"]) > 0.01 and offset + here["t"] - lead["t"] >= 0:
                offset += here["t"] - lead["t"]      # where the movement is at 24 fps
                if offset > room + 1e-6 or crossing(offset, span, cuts):
                    return None
                clear = shown(offset, span)
        for im in clear:
            if im["strength"] < MIN_STRENGTH:
                continue
            at = start + (im["t"] - offset) / speed
            if not start <= at <= start + length:
                continue
            a = min(inside, key=lambda x: abs(x - at))
            if abs(a - at) <= TOLERANCE_S / 2 and a not in hits:
                hits[a] = im
            elif care:
                beside += _beside(im, at, care, heard)
            else:
                beside += BESIDE * im["strength"] * im["confidence"]
        if not hits:
            return None
        bad = poor(offset, span, samples) if samples else None
        quality = 0.0 if bad else 0.6
        if best and not bad:
            quality += 0.4 * max(0.0, min(offset + span, sum(best)) - max(offset, best[0])) / span
        values = sorted((WEIGHTS["accent"] * grid[a] + WEIGHTS["strength"] * im["strength"]
                         + WEIGHTS["confidence"] * im["confidence"] for a, im in hits.items()), reverse=True)
        score = values[0] + second * sum(values[1:]) + WEIGHTS["quality"] * quality - beside
        return {"score": round(score - (TEMPO_COST if speed != 1.0 else 0.0)
                               - (TAIL_COST if offset > room - TAIL_S else 0.0), 4), "shot": Shot(source, round(offset, 4), length),
                "speed": speed, "hits": {key(a): (source, im["t"]) for a, im in hits.items()}, "poor": bad}
    if not found or not inside:
        return []
    out = [rate(im["t"] - (a - start), 1.0, im) for im in found for a in inside]
    for i, one in enumerate(found):
        for two in found[i + 1:]:
            for k, a in enumerate(inside):
                for b in inside[k + 1:]:
                    speed = (two["t"] - one["t"]) / (b - a)
                    if TEMPO[0] <= speed <= TEMPO[1] and fresh * speed >= MIN_FRESH_FPS:
                        out.append(rate(one["t"] - (a - start) * speed, round(speed, 5), one))
    return sorted((c for c in out if c), key=lambda c: -c["score"])


def _beside(im, at: float, care: dict, heard) -> float:
    """What a clear movement at `at` costs when no heard accent is near."""
    if any(abs(at - h) <= ON_ACCENT_S for h in heard):
        return 0.0
    return care["beside"] * (0.5 + im["strength"])


def quiet(source: int, start: float, length: float, duration: float, record, grid: dict, *, care: dict, heard=(),
          current=0.0, samples=(), shown=None, happens=(), near=None, taken=(), apart=()) -> dict | None:
    """The best stretch of this clip for a shot without a movement on an accent: as few clear movements beside the
    music as possible, then a landing, stop, start or turn on an accent, then close to the stretch chosen before.
    {"offset", "score", "beside", "event"}; None: no clean stretch. `apart`: starts that were rendered already."""
    room = duration - length
    if room < -1e-6:
        return None
    inside = [a for a in sorted(grid) if start + MARGIN_START < a < start + length - MARGIN_END]
    offsets = {round(min(max(0.0, current), room), 4), *(round(k * 0.1, 4) for k in range(int(room / 0.1) + 1))}
    offsets |= {round(e["t"] - (a - start), 4) for e in happens for a in inside if 0 <= e["t"] - (a - start) <= room}
    best = None
    for offset in sorted(offsets, key=lambda o: abs(o - current)):
        if (near is not None and abs(offset - current) > PAYOFF_NEAR_S) or any(abs(offset - x) < 0.15 for x in apart):
            continue
        if crossing(offset, length, (record or {}).get("cuts") or ()) or (samples and poor(offset, length, samples)) \
                or _overlap((offset, offset + length), taken) > 1 / FPS:
            continue
        seen = [im for im in (shown(offset, length) if shown else (record or {}).get("impulses") or ())
                if im["strength"] >= MIN_STRENGTH and offset < im["t"] < offset + length]
        costs = [c for im in seen if (c := _beside(im, start + im["t"] - offset, care, heard))]
        on = [(care["events"] * grid[a] * e["strength"], a, e) for e in happens for a in inside
              if abs(start + e["t"] - offset - a) <= EVENT_NEAR_S]
        top = max(on, key=lambda x: x[0], default=None)
        score = (top[0] if top else 0.0) + 0.1 * (len(seen) - len(costs)) - sum(costs) - FAR * abs(offset - current)
        if best is None or score > best["score"] + 1e-9:
            best = {"offset": offset, "score": round(score, 4), "beside": len(costs),
                    "event": None if top is None else {"kind": top[2]["kind"], "at_s": round(top[1], 3)}}
    return best


def _why(record, start, length, duration, grid, shown=None) -> dict:
    """For the log: what a shot without a placement had to offer, and what each try failed on."""
    inside = [a for a in grid if start + MARGIN_START < a < start + length - MARGIN_END]
    clear = [im for im in record.get("impulses") or () if im["strength"] >= MIN_STRENGTH]
    out = {"shot_s": round(length, 2), "clip_s": round(duration, 2), "accents": len(inside), "movements": len(clear)}
    for im in clear:
        for a in inside:
            offset = im["t"] - (a - start)
            what = ("before the clip" if offset < 0 else "after the clip" if offset > duration - length + 1e-6 else
                    "across a cut" if crossing(offset, length, record.get("cuts") or ()) else
                    "not clear at 24 fps" if shown is not None and not any(
                        abs(x["t"] - im["t"]) <= 0.08 for x in shown(offset, length)) else "other")
            out[what] = out.get(what, 0) + 1
    return out


def confirm(c: dict, start: float, preview) -> dict | None:
    """The placement with only those hits that the finished shot will really show; the offset is
    corrected once when the movement sits elsewhere in the frames shown there."""
    for _ in range(2):
        shot, speed = c["shot"], c["speed"]
        seen = [i for i in preview(shot.source_index, shot.source_offset, shot.duration, speed)
                if i["strength"] >= MIN_STRENGTH and i["lead"] >= MIN_LEAD]
        hits, off = {}, []
        for a, (source, t) in c["hits"].items():
            near = min(seen, key=lambda i: abs(start + i["t"] - a), default=None)
            if near is None or abs(start + near["t"] - a) > 2 / FPS:
                continue
            if abs(start + near["t"] - a) <= 0.6 / FPS:
                hits[a] = (source, shot.source_offset + near["t"] * speed)
            off.append(start + near["t"] - a)
        if hits:
            return dict(c, hits=hits)
        if not off or shot.source_offset + off[0] * speed < 0:
            return None
        c = dict(c, shot=Shot(shot.source_index, round(shot.source_offset + off[0] * speed, 4), shot.duration))
    return None


def clear_in_slow_motion(shot, start: float, points, tempo, preview) -> bool:
    """Does the slowed shot still show its movement clearly on the accent? Slow motion softens a hit
    (24 Dec: two of three slowed movements of the real-song runs were not found in the finished file). A speed
    ramp cannot be previewed: no."""
    inside = [p for p in points if start - 1e-3 <= p < start + shot.duration - 1e-3]
    if not inside or tempo == REAL_TIME:
        return True
    if tempo[1]:
        return False
    seen = [i for i in preview(shot.source_index, shot.source_offset, shot.duration, 1.0 / tempo[0])
            if i["strength"] >= MIN_STRENGTH and i["lead"] >= MIN_LEAD]
    return all(any(abs(start + i["t"] - p) <= 1 / FPS for i in seen) for p in inside)


def _starts(board):
    out, t = [], 0.0
    for sh in board:
        out.append(t)
        t += sh.duration
    return out


def _overlap(window, taken) -> float:
    return max((min(window[1], b) - max(window[0], a) for a, b in taken), default=0.0)


def _exchange(board, value, fixed, durations, groups, coherence, report, spare=(), most=None):
    """Two free shots change clips, or a clip of the Reel's pool that is not in the edit yet takes a
    shot, while the plan gains more than the edit loses. `most`: so many exchanges, else one for every four shots."""
    board = list(board)
    free = [i for i in range(len(board)) if i not in fixed]
    base = coherence(board)
    for _ in range(most or max(1, len(board) // 4)):
        best = None

        def offer(gain, out, *what):
            nonlocal best
            if sum(x.source_index == y.source_index for x, y in zip(out, out[1:])) \
                    > sum(x.source_index == y.source_index for x, y in zip(board, board[1:])):
                return
            now = coherence(out)
            loss = COHERENCE_WEIGHT * (base - now) * (len(board) - 1) if None not in (base, now) else 0.0
            if gain - loss > SWAP_GAIN and (best is None or gain - loss > best[0]):
                best = (gain - loss, out, now, what)
        used = {sh.source_index for sh in board}
        for n, i in enumerate(free):
            for k in spare:
                a = board[i]
                if k in used or durations[k] < a.duration or (groups and groups[a.source_index] != groups[k]):
                    continue
                gain = value(k, i) - value(a.source_index, i)
                if gain > SWAP_GAIN and not (best and gain <= best[0]):
                    offer(gain, [*board[:i], Shot(k, 0.0, a.duration), *board[i + 1:]], i + 1, "pool")
            for j in free[n + 1:]:
                a, b = board[i], board[j]
                if a.source_index == b.source_index or durations[a.source_index] < b.duration \
                        or durations[b.source_index] < a.duration \
                        or (groups and groups[a.source_index] != groups[b.source_index]):
                    continue
                gain = value(b.source_index, i) + value(a.source_index, j) - value(a.source_index, i) - value(b.source_index, j)
                if gain <= SWAP_GAIN or (best and gain <= best[0]):
                    continue
                out = list(board)
                out[i] = Shot(b.source_index, min(b.source_offset, durations[b.source_index] - a.duration), a.duration)
                out[j] = Shot(a.source_index, min(a.source_offset, durations[a.source_index] - b.duration), b.duration)
                offer(gain, out, i + 1, j + 1)
        if best is None:
            break
        _, board, base, what = best
        report["exchanged"].append(list(what))
    return board


def plan(board, grid: dict, records: dict, durations, *, fixed=frozenset(), keep_clip=frozenset(), payoff=None,
         calm=(), samples=lambda k: (), best=lambda k: None, shown=None, preview=None, groups=None, coherence=lambda b: None, spare=(),
         care=None, heard=(), happens=lambda k: ()) -> dict:
    """{"board", "points", "impulses", "speeds" (Shot → playback speed), "report"}.

    `fixed`: shots nobody touches; `keep_clip`: shots that keep their clip; `payoff`: slot of the
    payoff; `calm`: (from, to) of the song's breaks."""
    board, starts = list(board), _starts(board)
    report: dict = {"exchanged": [], "synced": [], "tempo": {}, "no_clear_impulse": [], "not_placeable": [], "tried": {}, "why": {}}
    cache: dict = {}
    windows: dict = {}
    quieter: dict = {}

    def ways(source, i):
        if (source, i) not in cache:
            sh = board[i]
            cache[source, i] = placements(source, starts[i], sh.duration, durations[source], records.get(source), grid,
                                          samples(source), best(source),
                                          (sh.source_offset, sh.source_offset + sh.duration) if i == payoff else None,
                                          (lambda o, n: shown(source, o, n)) if shown else None, care, heard)
        return cache[source, i]

    def still(source, i, taken=()):
        """The quiet stretch of this clip for shot i (`care`)."""
        sh = board[i]
        if (source, i, len(taken)) not in quieter:
            quieter[source, i, len(taken)] = quiet(
                source, starts[i], sh.duration, durations[source], records.get(source), grid, care=care, heard=heard,
                current=sh.source_offset if source == sh.source_index else 0.0, samples=samples(source),
                shown=(lambda o, n: shown(source, o, n)) if shown else None, happens=happens(source),
                near=True if i == payoff else None, taken=taken)
        return quieter[source, i, len(taken)]

    def clean(source, length):
        key_ = (source, round(length, 3))
        if key_ not in windows:
            start = choose(length, durations[source], 0.0, records.get(source), samples(source))
            windows[key_] = acceptable(start, length, records.get(source), samples(source))
        return windows[key_]

    def value(source, i):
        middle = starts[i] + board[i].duration / 2
        if any(a <= middle < b for a, b in calm):     # the break belongs to calm and flowing pictures
            fits = (records.get(source) or {}).get("fits") or {}
            calm_ = 0.5 * max(fits.get("hold", 0.0), fits.get("flow", 0.0)) - 0.3 * fits.get("hit", 0.0)
            # with `care` a break is no free ticket: a stroke that shows while nothing is heard is beside the music too
            window = still(source, i) if care else None
            return calm_ + (min(0.0, window["score"]) if window else -NO_CLEAN_WINDOW if care else 0.0)
        got = ways(source, i)
        if care:
            calmer = still(source, i)
            return max(got[0]["score"] if got else -9.0, calmer["score"] if calmer else -NO_CLEAN_WINDOW)
        if got:
            return max(0.0, got[0]["score"])
        return 0.0 if clean(source, board[i].duration) else -NO_CLEAN_WINDOW
    board = _exchange(board, value, set(fixed) | set(keep_clip) | {payoff}, durations, groups, coherence, report,
                      spare, len(board) if care else None)

    taken: dict[int, list] = {}
    for i in fixed:
        sh = board[i]
        taken.setdefault(sh.source_index, []).append((sh.source_offset, sh.source_offset + sh.duration))
    free = [i for i in range(len(board)) if i not in fixed]
    options = sorted(((c["score"], -i, n) for i in free for n, c in enumerate(ways(board[i].source_index, i))
                      if c["score"] > 0 and not c["poor"]), reverse=True)
    points, impulses, speeds, done, tries = [], {}, {}, set(), {}
    for _, minus, n in options:
        i = -minus
        if i in done:
            continue
        if tries.get(i, 0) >= MAX_TRIES:
            continue
        c = ways(board[i].source_index, i)[n]
        k, a = c["shot"].source_index, c["shot"].source_offset
        window = (a, a + c["shot"].duration * c["speed"])
        if _overlap(window, taken.get(k, ())) > 1 / FPS:
            continue
        if preview is not None:
            tries[i] = tries.get(i, 0) + 1
            c = confirm(c, starts[i], preview)
            if c is None:
                continue
            if c["speed"] != 1.0 and len(c["hits"]) < 2:
                continue   # the tempo change is only for a second hit
            window = (c["shot"].source_offset, c["shot"].source_offset + c["shot"].duration * c["speed"])
            if crossing(window[0], window[1] - window[0], (records.get(k) or {}).get("cuts") or ()) \
                    or window[1] > durations[k]:
                continue
        done.add(i)
        board[i] = c["shot"]
        taken.setdefault(k, []).append(window)
        points += c["hits"]
        impulses.update(c["hits"])
        if c["speed"] != 1.0:
            speeds[c["shot"]] = c["speed"]
            report["tempo"][i + 1] = round(c["speed"], 3)
    for i in free:
        if i in done:
            continue
        sh, k = board[i], board[i].source_index
        has = bool((records.get(k) or {}).get("impulses"))
        report["not_placeable" if has else "no_clear_impulse"].append(i + 1)
        if has:   # possible placements, and how many of them the preview turned down
            report["tried"][i + 1] = [len(ways(k, i)), tries.get(i, 0)]
            report["why"][i + 1] = _why(records[k], starts[i], sh.duration, durations[k], grid,
                                        (lambda o, n, k=k: shown(k, o, n)) if shown else None)
        if care:
            calmer = still(k, i, taken.get(k, []))
            if calmer is not None:
                board[i] = Shot(k, round(calmer["offset"], 4), sh.duration)
                report.setdefault("quiet", {})[i + 1] = {x: calmer[x] for x in ("beside", "event")}
        elif i != payoff and _overlap((sh.source_offset, sh.source_offset + sh.duration), taken.get(k, ())) > 1 / FPS:
            board[i] = Shot(k, choose(sh.duration, durations[k], sh.source_offset, records.get(k), samples(k), best(k),
                                      taken[k]), sh.duration)
        taken.setdefault(k, []).append((board[i].source_offset, board[i].source_offset + sh.duration))
    report["synced"] = sorted(i + 1 for i in done)
    return {"board": board, "points": sorted(points), "impulses": impulses, "speeds": speeds, "report": report}


def ends(board, grid: dict, records: dict, durations, slots, *, sealed=False, allow=lambda shot: True,
         samples=lambda k: (), best=lambda k: None, shown=None, preview=None, care=None, heard=(), happens=lambda k: ()) -> dict:
    """The first and the last shot, planned when their clips are final (after format, ending and loop).

    They keep their clip and play in real time; only the moment inside the clip moves. `allow(shot)`:
    may the Reel open with this window (its first picture must not get weaker)? `sealed`: the last shot
    is the footage right before the first one, so both move together and the loop stays closed.
    Returns {"board", "points", "impulses", "synced"}."""
    board, starts = list(board), _starts(board)
    last = len(board) - 1
    out: dict = {"points": [], "impulses": {}, "synced": []}
    if care and sealed and slots:
        return _loop_pair(board, starts, grid, records, durations, allow, samples, best, shown, preview, care, heard)

    def moved(i, shot):
        """The board with this shot, and with its partner when the loop is closed; None = not possible."""
        new = list(board)
        new[i] = shot
        if sealed:
            one, two = new[0], new[last]
            if i == 0:
                new[last] = Shot(two.source_index, round(shot.source_offset - two.duration, 4), two.duration)
            else:
                new[0] = Shot(one.source_index, round(shot.source_offset + shot.duration, 4), one.duration)
        for j in ({0, last} if sealed else {i}):
            sh = new[j]
            k, a, b = sh.source_index, sh.source_offset, sh.source_offset + sh.duration
            if a < 0 or b > durations[k] or crossing(a, sh.duration, (records.get(k) or {}).get("cuts") or ()) \
                    or (samples(k) and poor(a, sh.duration, samples(k))) or (j == 0 and not allow(sh)):
                return None
            others = [(x.source_offset, x.source_offset + x.duration) for n, x in enumerate(new)
                      if n != j and x.source_index == k]
            if _overlap((a, b), others) > 1 / FPS:
                return None
        return new
    for i in slots:
        if sealed and out["synced"]:
            break                       # moving the pair again would undo the first one
        sh, tries = board[i], 0
        for c in placements(sh.source_index, starts[i], sh.duration, durations[sh.source_index],
                            records.get(sh.source_index), grid, samples(sh.source_index), best(sh.source_index), None,
                            (lambda o, n, k=sh.source_index: shown(k, o, n)) if shown else None):
            if c["speed"] != 1.0 or c["score"] <= 0 or c["poor"] or moved(i, c["shot"]) is None:
                continue
            if preview is not None:
                if tries >= MAX_TRIES:
                    break
                tries += 1
                c = confirm(c, starts[i], preview)
                if c is None:
                    continue
            new = moved(i, c["shot"])
            if new is None:
                continue
            board = new
            out["points"] += c["hits"]
            out["impulses"].update(c["hits"])
            out["synced"].append(i + 1)
            break
    out["points"].sort()
    return dict(out, board=board)


def _loop_pair(board, starts, grid, records, durations, allow, samples, best, shown, preview, care, heard) -> dict:
    """`ends` for a closed loop with `care`: both halves are one piece of the same clip, so every place for it is
    judged by the movements of both, the ones on accents and the ones beside them."""
    last = len(board) - 1
    head, tail = board[0], board[last]
    k, span = head.source_index, tail.duration + head.duration
    record, room = records.get(k), durations[k] - span
    if k != tail.source_index or room < -1e-6:
        return {"board": board, "points": [], "impulses": {}, "synced": []}
    view = (lambda o, n: shown(k, o, n)) if shown else None
    taken = [(s.source_offset, s.source_offset + s.duration) for s in board[1:last] if s.source_index == k]
    halves = ((0, tail.duration, head.duration), (last, 0.0, tail.duration))      # slot, place in the piece, length

    def judged(offset):
        """(score, {slot: movements on accents}) of the piece that starts at `offset`."""
        if offset < 0 or offset > room + 1e-6 or crossing(offset, span, (record or {}).get("cuts") or ()) \
                or (samples(k) and poor(offset, span, samples(k))) or _overlap((offset, offset + span), taken) > 1 / FPS:
            return None
        score = 0.0
        for slot, at, length in halves:
            for im in (view(offset + at, length) if view else (record or {}).get("impulses") or ()):
                when = starts[slot] + im["t"] - offset - at
                if im["strength"] < MIN_STRENGTH or not starts[slot] <= when <= starts[slot] + length:
                    continue
                cost = _beside(im, when, care, heard)
                score += -cost if cost else 0.3
        return score
    options = []
    for slot, at, length in halves:
        for c in placements(k, starts[slot], length, durations[k], record, grid, samples(k), best(k), None, view, care, heard):
            offset = round(c["shot"].source_offset - at, 4)
            if c["speed"] == 1.0 and not c["poor"] and (score := judged(offset)) is not None:
                options.append((round(score + 0.5 * max(0.0, c["score"]), 4), offset, slot, c))
    for offset in [tail.source_offset, *(round(n * 0.1, 4) for n in range(int(max(0.0, room) / 0.1) + 1))]:
        if (score := judged(offset)) is not None:
            options.append((round(score - FAR * abs(offset - tail.source_offset), 4), offset, None, None))
    tries = 0
    for _, offset, slot, c in sorted(options, key=lambda o: (-o[0], abs(o[1] - tail.source_offset))):
        hits: dict = {}
        if c is not None:
            if preview is not None:
                if tries >= 2 * MAX_TRIES:
                    continue
                tries += 1
                c = confirm(c, starts[slot], preview)
                if c is None:
                    continue
                offset = round(c["shot"].source_offset - (tail.duration if slot == 0 else 0.0), 4)
                if judged(offset) is None:
                    continue
            hits = c["hits"]
        first = Shot(k, round(offset + tail.duration, 4), head.duration)
        if not allow(first):
            continue
        new = [first, *board[1:last], Shot(k, round(offset, 4), tail.duration)]
        return {"board": new, "points": sorted(hits), "impulses": dict(hits), "synced": [slot + 1] if hits else []}
    return {"board": board, "points": [], "impulses": {}, "synced": []}


def seen_in_shot(part, points, length: float) -> tuple[int, float | None]:
    """How many of these accents (seconds after the shot's start) carry a clear movement in the rendered
    shot, at most one frame beside: the instrument of the finished file, before the Reel is joined. And how
    many seconds late (+) or early (-) a single movement is that shows clearly, but elsewhere."""
    m = measure(part, points, [0.0, length]) or {}
    seen, errors = int(m.get("within_one_frame") or 0), m.get("errors_ms") or []
    return seen, errors[0] / 1000 if not seen and len(points) == len(errors) == 1 else None


def movements(part, start: float, length: float, heard) -> tuple[int, int]:
    """(on, beside): the clear movements of a rendered shot that belong to a heard accent, and the others."""
    from . import clip_motion
    frames, times = clip_motion.decode(part)
    if len(frames) < 6:
        return 0, 0
    fresh = clip_motion.fresh_frames(frames, between=True)
    mid, speed, error, _ = clip_motion.motion(frames[fresh], (times - times[0])[fresh])
    half = 0.5 / FPS
    found = [m["t"] for m in clip_motion.impulses(mid, clip_motion.smooth(mid, speed), [-half, length - half], error)
             if m["strength"] >= MIN_STRENGTH and m["t"] <= length]
    on = sum(any(abs(start + t - h) <= CLOSE_S for h in heard or ()) for t in found)
    return on, len(found) - on


def another(board, i: int, grid: dict, records: dict, durations, takes: list, *, tail=0.0, payoff=None,
            samples=lambda k: (), best=lambda k: None, shown=None, preview=None, care=None, heard=(), happens=lambda k: ()) -> dict | None:
    """The next placement of shot i with its clip, in real time, that was not rendered yet: the last one moved
    by what its movement was late or early in the picture, else the next best one."""
    tried, last = [t["shot"] for t in takes], takes[-1]
    sh, start = board[i], _starts(board)[i]
    k = sh.source_index
    near = (tried[0].source_offset, tried[0].source_offset + tried[0].duration) if i == payoff else None
    taken = [(x.source_offset, x.source_offset + x.duration) for n, x in enumerate(board) if n != i and x.source_index == k]
    old = {round(t.source_offset * FPS) for t in tried}
    tries = 0

    def possible(a):
        return (a >= 0 and round(a * FPS) not in old and a + sh.duration + tail <= durations[k]
                and _overlap((a, a + sh.duration), taken) <= 1 / FPS
                and not crossing(a, sh.duration, (records.get(k) or {}).get("cuts") or ()))
    if last.get("late") is not None and last["points"]:
        a, p = round(last["shot"].source_offset + last["late"], 4), last["points"][0]
        if possible(a) and not (samples(k) and poor(a, sh.duration, samples(k))):
            return {"shot": Shot(k, a, sh.duration), "points": [p], "impulses": {key(p): (k, a + p - start)}, "slowmo": 1.0}
    for c in placements(k, start, sh.duration, durations[k], records.get(k), grid, samples(k), best(k), near,
                        (lambda o, n: shown(k, o, n)) if shown else None, care, heard):
        if c["speed"] != 1.0 or c["score"] <= 0 or c["poor"] or tries >= MAX_TRIES:
            continue
        if preview is not None:
            tries += 1
            c = confirm(c, start, preview)
        if c is not None and possible(c["shot"].source_offset):
            return {"shot": c["shot"], "points": sorted(c["hits"]), "impulses": dict(c["hits"]), "slowmo": 1.0}
    if care:        # no other movement fits: a calmer stretch, away from the ones that were rendered
        view = (lambda o, n: shown(k, o, n)) if shown else None
        calm = quiet(k, start, sh.duration, durations[k] - tail, records.get(k), grid, care=care, heard=heard,
                     current=tried[0].source_offset, samples=samples(k), shown=view, happens=happens(k),
                     near=True if i == payoff else None,
                     taken=taken,
                     apart=[t.source_offset for t in tried])
        if calm is not None and possible(calm["offset"]):
            return {"shot": Shot(k, calm["offset"], sh.duration), "points": [], "impulses": {},
                    "slowmo": last.get("slowmo", 1.0)}
    return None


def next_take(takes: list, propose) -> dict | None:
    """What to render next for a shot: nothing when its last take shows every planned movement and the
    picture does not stand still, else a new placement (`propose(takes)`), and after MAX_RENDERS of them
    the best take again. None = keep the last."""
    def worth(t):
        beside = abs(t["late"]) if t.get("late") is not None else 9.0       # clear, but more than a frame beside
        close = 1 - beside / (2 * CLOSE_S) if beside <= CLOSE_S else 0.0
        return 2 * (t["seen"] + close) - len(t["points"]) - bool(t.get("still")) - 1.5 * (t.get("stray") or 0)
    last = takes[-1]
    if (last["seen"] >= len(last["points"]) and not last.get("still") and not last.get("stray")) or len(takes) > MAX_RENDERS + 1:
        return None
    new = propose(takes) if len(takes) <= MAX_RENDERS else None
    if new is not None:
        return new
    top = max(takes, key=worth)
    return top if worth(top) > worth(last) else None


def tempo_of(shot, speeds: dict):
    """The shot's time map for sync_v4 (setpts factor = 1 / playback speed)."""
    return (1.0 / speeds[shot], False) if shot in speeds else REAL_TIME


def measure(path, points, cuts) -> dict | None:
    """Distance between each planned accent and the movement in the FINISHED file, found by the
    detector that measured the clips (full frame rate, same thresholds). A movement that is not
    clear there counts as planned but not measured, never as a hit."""
    import statistics
    from . import clip_motion
    if not points:
        return None
    frames, times = clip_motion.decode(path)
    if len(frames) < 6:
        return None
    times = times - times[0]
    fresh = clip_motion.fresh_frames(frames, between=True)
    mid, speed, error, _ = clip_motion.motion(frames[fresh], times[fresh])
    # a planned cut lies between two frames: the step that ends on the first frame of the new shot
    edges = [c - 0.5 / FPS for c in sorted(cuts or ())]
    found = [i["t"] for i in clip_motion.impulses(mid, clip_motion.smooth(mid, speed, edges), edges, error)]
    errors, seen, planned = [], [], []
    for p in points:
        lo, hi = max([c for c in edges if c <= p] or [0.0]), min([c for c in edges if c > p] or [1e9])
        near = min((t for t in found if lo < t < hi and abs(t - p) <= MATCH_S), key=lambda t: abs(t - p), default=None)
        if near is not None:
            errors.append(round((near - p) * 1000))
            seen.append(round(near, 4))
            planned.append(p)
    return {"points": len(errors), "planned": len(points), "found_s": seen, "planned_s": planned,
            "median_abs_ms": int(statistics.median(abs(e) for e in errors)) if errors else None,
            "within_one_frame": sum(abs(e) <= 1000 / FPS + 1 for e in errors), "errors_ms": errors,
            "instrument": "optical flow"}
