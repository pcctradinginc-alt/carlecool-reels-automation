"""Sync V4, phase 2: song events (break, drop, build, stop, fill) and the cut rules on them.

An event is {time_s, type, strength, confidence, source} plus end_s for the types that last
(break_start, build, stop) and uncertain=True below SURE. source is "auto" (detected here) or
"manual" (data/song-markers.json, always first). Detection runs on the WHOLE song, because
"quiet" only means something against the rest of the song; the excerpt gets the events inside it.

How: per tracked beat the bass (< 150 Hz), the drums (percussive onset flux) and the whole level
in dB against the song's own active level, plus the change of the sound (mel spectrum). A run of
beats in which at least two of the three are clearly missing is a break (≥ 4 beats) or a stop
(1–3 beats, compared with the SAME beat of the bars before, so a groove that is sparse on "2"
is no stop). The return is moved onto the audible attack. Nothing is filled in: a song without
such places has no events. An estimate from the mix, not a transcription.
"""
from __future__ import annotations

import math

import numpy as np

TYPES = ("break_start", "break_end", "drop", "build", "stop", "fill")
SURE = 0.6               # only events from this confidence on change the edit
HOP = 256
BASS_DB, DRUM_DB, LEVEL_DB = 10.0, 8.0, 5.0   # this far below the active level = missing
STOP_DB = 12.0           # a stop falls at least this far below the same beat of the bars before
BREAK_BEATS = 4
DROP_RISE_DB = 5.0       # whole level, 4 beats after against 4 beats before
BUILD_RISE_DB = 5.0
REFINE_S = 0.12


def _event(kind, t, strength, confidence, source="auto", end=None) -> dict:
    out = {"time_s": round(float(t), 4), "type": kind, "strength": round(float(np.clip(strength, 0, 1)), 3),
           "confidence": round(float(np.clip(confidence, 0, 1)), 3), "source": source}
    if end is not None:
        out["end_s"] = round(float(end), 4)
    if out["confidence"] < SURE:
        out["uncertain"] = True
    return out


def _db(x) -> np.ndarray:
    return 20 * np.log10(np.asarray(x, dtype=float) + 1e-6)


def even_beats(beats) -> np.ndarray:
    """Where nothing plays the tracker wanders (a silent beat came 60 ms early). A beat more than
    4 % of its period off the middle of its neighbours is put on that middle; runs of such beats
    continue the spacing of the beats before."""
    b = np.asarray(beats, dtype=float).copy()
    for i in range(1, len(b) - 1):
        period = float(np.median(np.diff(b[max(0, i - 8):i + 1]))) if i >= 4 else float(b[i + 1] - b[i - 1]) / 2
        middle = (b[i - 1] + b[i + 1]) / 2
        if abs(b[i] - middle) > 0.04 * period:
            ahead = b[i - 1] + period
            b[i] = ahead if abs(ahead - b[i]) <= 0.15 * period else middle
    return b


def beat_table(y: np.ndarray, sr: int, beats: np.ndarray) -> dict:
    """Bass, drums, level and brightness (dB) and the mel spectrum of every beat."""
    import librosa
    spec = np.abs(librosa.stft(np.asarray(y, dtype=np.float32), n_fft=1024, hop_length=HOP))
    freqs = librosa.fft_frequencies(sr=sr, n_fft=1024)
    bass = np.sqrt((spec[freqs < 150] ** 2).sum(axis=0))
    level = np.sqrt((spec ** 2).sum(axis=0))
    high = np.sqrt((spec[freqs >= 2000] ** 2).sum(axis=0))
    flux = np.maximum(0.0, np.diff(spec, axis=1, prepend=spec[:, :1])).sum(axis=0)
    mel = librosa.feature.melspectrogram(S=spec ** 2, sr=sr, n_mels=32)
    # a frame is centred on its time: start half a window late, so the hit before is not included
    edges = np.append(beats, beats[-1] + float(np.median(np.diff(beats))))
    idx = np.clip(np.round((edges + 0.01) * sr / HOP).astype(int), 0, spec.shape[1] - 1)

    def per_beat(v, f):     # without the last tenth: the next hit belongs to the next beat
        return np.array([f(v[..., a:max(a + 1, b - (b - a) // 10)]) for a, b in zip(idx, idx[1:])])
    rms = lambda v: float(np.sqrt(np.mean(v ** 2)))
    return {"bass": _db(per_beat(bass, rms)), "level": _db(per_beat(level, rms)), "high": _db(per_beat(high, rms)),
            "drums": _db(per_beat(flux, lambda v: float(np.mean(np.sort(v)[-3:])))),
            "mel": np.array([np.log(mel[:, a:max(a + 1, b)].mean(axis=1) + 1e-6) for a, b in zip(idx, idx[1:])]),
            "flux": flux, "idx": idx}


def attack_near(y: np.ndarray, sr: int, t: float, window: float = REFINE_S) -> float | None:
    """The audible attack nearest to t (half-rise point), None when nothing clearly rises there."""
    step = max(1, sr // 1000)
    a, b = int((t - window - 0.03) * sr), int((t + window) * sr)
    if a < 0 or b > len(y):
        return None
    seg = np.asarray(y[a:b], dtype=float)
    n = len(seg) // step
    env = np.sqrt(np.mean(seg[:n * step].reshape(n, step) ** 2, axis=1))
    env = np.convolve(env, np.ones(5) / 5, mode="same")
    back = 25
    rise = np.array([env[i] - env[max(0, i - back):i + 1].min() for i in range(n)])
    p = int(np.argmax(rise))
    base = float(env[max(0, p - back):p + 1].min())
    if env[p] < 2.0 * base + 1e-4 or rise[p] < 0.1 * float(np.abs(y).max()) / 3:
        return None
    j0 = max(0, p - back) + int(np.argmin(env[max(0, p - back):p + 1]))
    j = j0 + int(np.argmax(env[j0:p + 1] >= base + 0.5 * (env[p] - base)))
    return (a + j * step) / sr


def _runs(flags) -> list[tuple[int, int]]:
    out, start = [], None
    for i, f in enumerate(list(flags) + [False]):
        if f and start is None:
            start = i
        elif not f and start is not None:
            out.append((start, i))
            start = None
    return out


def detect_events(y: np.ndarray, sr: int, beats) -> list[dict]:
    """All events of the song in song seconds, sorted. Empty with too few beats or in silence."""
    beats = even_beats(beats)
    n = len(beats)
    if n < 16 or len(y) < 4 * sr or float(np.max(np.abs(y))) < 1e-3:
        return []
    t = beat_table(y, sr, beats)
    ref = {k: float(np.percentile(t[k], 70)) for k in ("bass", "drums", "level", "high")}
    gap = {k: np.clip(ref[k] - t[k], 0, 40) for k in ref}      # dB below the active level
    missing = np.stack([gap["bass"] >= BASS_DB, gap["drums"] >= DRUM_DB, gap["level"] >= LEVEL_DB])
    quiet = missing.sum(axis=0) >= 2
    for a, b in _runs(quiet):
        # a rising noise or synth fills the level again before the beat is back: the break lasts
        # until the bass returns
        if b - a >= BREAK_BEATS:
            while b < n and gap["bass"][b] >= BASS_DB:
                quiet[b] = True
                b += 1
    events: list[dict] = []
    seconds = len(y) / sr

    def change(i: int) -> float:
        """Change of the sound at beat i: distance of the mel shapes before / after (0..1)."""
        a, b = t["mel"][max(0, i - 4):i], t["mel"][i:i + 4]
        if not len(a) or not len(b):
            return 0.0
        a, b = a.mean(axis=0), b.mean(axis=0)
        a, b = a - a.mean(), b - b.mean()
        return float(np.clip(1 - (a @ b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9), 0, 1))

    def certainty(a: int, b: int) -> float:
        """How clearly, and in how many of the three measures, the music is missing in a..b."""
        parts = [np.mean(gap["bass"][a:b]) / (2 * BASS_DB), np.mean(gap["drums"][a:b]) / (2 * DRUM_DB),
                 np.mean(gap["level"][a:b]) / (2 * LEVEL_DB)]
        return 0.25 + 0.75 * float(np.mean(np.clip(parts, 0, 1)))

    def at(i: int, attack: bool) -> tuple[float, float]:
        """(time of beat i on its audible attack, confidence factor)."""
        if i >= n:
            return seconds, 1.0
        near = attack_near(y, sr, float(beats[i])) if attack else None
        return (near, 1.0) if near is not None else (float(beats[i]), 0.85 if attack else 1.0)

    drops: set[int] = set()
    calm: list[tuple[int, int]] = []

    def drop(i: int, confidence: float) -> None:
        if i >= n - 1 or i in drops:
            return
        rise = float(np.mean(t["level"][i:i + 4]) - np.mean(t["level"][max(0, i - 4):i]))
        # after a loud build only the bass jumps
        low = float(np.max(t["bass"][i:i + 4]) - np.max(np.maximum(t["bass"][max(0, i - 4):i], ref["bass"] - 25)))
        rise = max(rise, low / 2)
        full = min(gap["bass"][i:i + 4].min(), 40.0) < BASS_DB / 2 and gap["level"][i:i + 4].min() < LEVEL_DB / 2
        if rise < DROP_RISE_DB or not full:
            return
        when, sure = at(i, True)
        drops.add(i)
        events.append(_event("drop", when, 0.4 + rise / 30, sure * min(1.0, confidence + 0.2 * change(i))))

    for a, b in _runs(quiet):
        if b - a >= BREAK_BEATS:
            calm.append((a, b))
            sure = certainty(a, b)
            size = float(np.mean(gap["level"][a:b])) / 20
            end, sure_end = at(b, True)
            if a > 0:                                     # a quiet intro is no break, its end can be a drop
                start, _ = at(a, False)
                events.append(_event("break_start", start, size, min(1.0, sure + 0.15 * change(a)), end=end))
            if b < n:
                if a > 0:
                    events.append(_event("break_end", end, size, sure * sure_end))
                drop(b, sure)
        elif a >= 8 and b < n:
            before = np.array([[t[k][i - 4], t[k][i - 8]] for i in range(a, b) for k in ("level",)])
            fall = float(np.min(before.min(axis=1) - t["level"][a:b]))
            if fall < STOP_DB or gap["level"][b] > 2 * LEVEL_DB:
                continue                                  # the groove is sparse here in every bar
            end, sure_end = at(b, True)
            # the last hit rings into the stop: the beat where the music is missing is its start
            events.append(_event("stop", beats[a], fall / 30, sure_end * (0.35 + 0.65 * min(1.0, fall / (2 * STOP_DB))),
                                 end=end))
    # an entry without a break before it: the level of whole bars jumps
    for i in range(4, n - 4):
        if any(a <= i <= b for a, b in calm) or any(abs(i - d) < 8 for d in drops):
            continue
        jump = float(np.median(t["level"][i:i + 8]) - np.median(t["level"][max(0, i - 8):i]))
        bass = float(np.max(t["bass"][i:i + 4]) - np.max(t["bass"][max(0, i - 4):i]))
        if jump >= DROP_RISE_DB and bass >= BASS_DB / 2:
            best = max(range(i, min(n - 1, i + 4)), key=lambda k: t["level"][k] - t["level"][k - 1])
            if not quiet[best] and not any(abs(best - d) < 8 for d in drops):
                drop(best, 0.35 + jump / 40)
    # a rise into a drop: level or brightness grows over the bars before it
    for d in sorted(drops):
        options = []
        for length in (16, 8, 4):
            a = d - length
            if a < 0:
                continue
            best = 0.0
            for k in ("level", "high", "drums"):
                seg = np.maximum(t[k][a:d], ref[k] - 25)      # below that it is noise, not music
                order = np.corrcoef(np.arange(length), seg)[0, 1] if np.std(seg) > 0.3 else 0.0
                rise = float(np.mean(seg[-max(2, length // 4):]) - np.mean(seg[:max(2, length // 4)]))
                if rise >= BUILD_RISE_DB and order >= 0.8:
                    best = max(best, float(order) * min(1.0, 0.5 + rise / (4 * BUILD_RISE_DB)))
            if best > 0:
                options.append((round(best, 2), length))
        if options:     # the clearest rise; a longer one only when it is as clear
            best, length = max(options)
            when, _ = at(d, True)
            events.append(_event("build", beats[d - length], best, best, end=when))
    events += _fills(t, beats, quiet, drops)
    return sorted(events, key=lambda e: (e["time_s"], TYPES.index(e["type"])))


def _fills(t, beats, quiet, drops) -> list[dict]:
    """A beat with clearly more hits than the same beat of the four bars before it, directly
    before a new bar of the same pattern or a drop (roll, tom fill)."""
    peak = float(np.percentile(t["flux"], 99)) + 1e-9
    hits = []
    for a, b in zip(t["idx"], t["idx"][1:]):
        seg = t["flux"][a:max(a + 3, b)]
        hits.append(sum(1 for i in range(1, len(seg) - 1)
                        if seg[i] >= seg[i - 1] and seg[i] > seg[i + 1] and seg[i] > 0.25 * peak))
    out = []
    for i in range(16, len(hits) - 1):
        usual = float(np.median([hits[i - 4 * k] for k in range(1, 5)]))
        after = float(np.median([hits[min(len(hits) - 1, i + 4)], usual]))
        if quiet[i] or hits[i] < max(4, usual + 3) or hits[i] < 2 * max(1.0, after):
            continue
        if out and i - out[-1][0] < 4:
            continue
        out.append((i, hits[i] - usual))
    return [_event("fill", beats[i], more / 8, min(0.9, 0.35 + 0.07 * more)) for i, more in out]


def in_excerpt(events, start: float, length: float) -> tuple[dict, ...]:
    """Events inside the excerpt, times from its start. A break or build already running when the
    excerpt begins starts at 0; what ends after the excerpt ends with it."""
    out = []
    for e in events:
        a = e["time_s"] - start
        b = e["end_s"] - start if "end_s" in e else None
        if b is not None and a < 0 < b:
            a = 0.0
        if not -0.02 <= a < length - 1e-3:
            continue
        item = dict(e, time_s=round(max(0.0, a), 4))
        if b is not None:
            item["end_s"] = round(min(b, length), 4)
        out.append(item)
    return tuple(out)


# ---------------------------------------------------------------- cut rules
FRAME = 1 / 24


def sure(events, *kinds) -> list[dict]:
    return [e for e in events or () if e["type"] in kinds and e["confidence"] >= SURE]


def on_heard(events, heard, reach: float = 0.25) -> tuple[dict, ...]:
    """The end of a break and a drop at the moment they are heard. The analysis finds them from loudness, up to an
    eighth beside the stroke; a cut placed there would be visibly off the music."""
    def nearest(t: float) -> float:
        near = min(heard or (), key=lambda h: abs(h - t), default=t)
        return round(near, 4) if abs(near - t) <= reach else t
    return tuple(dict(e, time_s=nearest(float(e["time_s"]))) if e["type"] in ("break_end", "drop") else e for e in events)


def calm_spans(events, length: float) -> list[tuple[float, float]]:
    """(from, to) of every sure break inside the Reel."""
    out = []
    for e in sure(events, "break_start"):
        ends = [x["time_s"] for x in events if x["type"] in ("break_end", "drop") and x["time_s"] > e["time_s"]]
        out.append((max(0.0, float(e["time_s"])), min([*ends, length])))
    return out


def pins(events, length: float, minimum: float) -> list[float]:
    """Cuts no later step may remove: end of a break and drop. One too close to the start or the
    end of the Reel for the director's shortest shot is left out (the start itself is a cut)."""
    out: list[float] = []
    for e in sorted(sure(events, "break_end", "drop"), key=lambda e: (e["type"] != "drop", -e["strength"])):
        t = round(e["time_s"] / FRAME) * FRAME
        if minimum - 1e-6 <= t <= length - minimum + 1e-6 and all(abs(t - p) >= minimum - 1e-6 for p in out):
            out.append(t)
    return sorted(out)


def pinned(t: float, protected) -> bool:
    return any(abs(t - p) <= FRAME / 2 + 1e-6 for p in protected or ())


def _edges(intervals) -> list[float]:
    out = [0.0]
    for d in intervals:
        out.append(out[-1] + d)
    return out


def _intervals(edges) -> list[float]:
    total = edges[-1]
    out = [round(b - a, 4) for a, b in zip(edges, edges[1:])]
    out[-1] = round(total - sum(out[:-1]), 4)
    return out


def _place(edges: list[float], t: float, mn: float, mx: float, protected, fixed=()) -> bool:
    """Put a cut at t. Free cuts closer than mn are removed; when that would make a shot longer
    than mx they move away instead. False (edges unchanged) when it does not fit."""
    if pinned(t, edges):
        return True
    trial = sorted(edges + [t])
    for side in (-1, 1):
        for _ in range(len(trial)):
            i = trial.index(t)
            j = i + side
            if not 0 <= j < len(trial) or abs(trial[j] - t) >= mn - 1e-6:
                break
            if j in (0, len(trial) - 1) or pinned(trial[j], protected) or pinned(trial[j], fixed):
                return False
            if abs(trial[j + side] - t) <= mx + 1e-6:
                del trial[j]
            else:
                trial[j] = round((t + side * mn) / FRAME) * FRAME
                if abs(trial[j] - t) < mn - 1e-6:
                    trial[j] += side * FRAME
                break
    d = [b - a for a, b in zip(trial, trial[1:])]
    old = [b - a for a, b in zip(edges, edges[1:])]
    if min(d) < min(mn, min(old)) - 1e-6 or max(d) > max(mx, max(old)) + 1e-6:
        return False
    edges[:] = trial
    return True


def add_pins(intervals, protected, mn: float, mx: float) -> tuple[list[float], list[float]]:
    """(intervals with a cut on every protected time, the times that could be placed)."""
    edges, done = _edges(intervals), []
    for p in protected or ():
        if _place(edges, p, mn, mx, done):
            done.append(p)
    return _intervals(edges), done


def _on_beat(t, beats, tolerance):
    near = min(beats, key=lambda b: abs(b - t), default=None)
    return round((near if near is not None and abs(near - t) <= tolerance else t) / FRAME) * FRAME


def build_steps(a: float, b: float, beats, mn: float, mx: float) -> list[float]:
    """Cuts inside a build, each shot no longer than the one before (8 beats: 4, 2, 1, 1)."""
    inside = [x for x in beats if a - 0.05 <= x < b - 0.05]
    if len(inside) < 4:
        return []
    beat = (b - a) / len(inside)
    least, most = max(1, math.ceil(mn / beat - 1e-6)), int(mx / beat + 1e-6)
    left, steps = len(inside), []
    if most < least or left < 2 * least:     # not even two shots fit: the build stays one shot
        return []
    while left >= least:
        step = min(most, max(least, left // 2))
        steps.append(step)
        left -= step
    for i in range(left):            # beats that do not fill a shot lengthen the first shots
        steps[i % len(steps)] += 1
    steps.sort(reverse=True)
    if steps[0] > most or len(steps) < 2:
        return []
    out, k = [], 0
    for s in steps[:-1]:
        k += s
        out.append(round(inside[k] / FRAME) * FRAME)
    return out


def apply_rules(intervals, events, beats, mn: float, mx: float, protected=(), limit: int | None = None):
    """(intervals, notes). Break: one long shot (as few as mx allows). Build: shots get shorter.
    Stop: no cut until the music is back. Length, protected cuts and mn / mx stay; a rule that
    does not fit is left out and noted."""
    edges, notes = _edges(intervals), []
    total = edges[-1]
    beats = [float(b) for b in (() if beats is None else beats)]
    period = float(np.median(np.diff(beats))) if len(beats) > 2 else 0.5
    builds = [(e["time_s"], e["end_s"]) for e in sure(events, "build") if e.get("end_s")]

    def attempt(kind, a, b, wanted, start_cut, more=False) -> bool:
        """Replace the free cuts in (a, b) by `wanted`; `more`: another try follows, no note yet."""
        trial = [x for x in edges if not (a + FRAME < x < b - FRAME) or pinned(x, protected) or x in (0.0, total)]
        for t in ([a] if start_cut else []) + wanted:
            if t > FRAME and t < total - FRAME:
                _place(trial, t, mn, mx, protected, fixed=wanted)
        d = [q - p for p, q in zip(trial, trial[1:])]
        old = [q - p for p, q in zip(edges, edges[1:])]
        ok = min(d) >= min(mn, min(old)) - 1e-6 and max(d) <= max(mx, max(old)) + 1e-6 \
            and all(pinned(p, trial) for p in protected) and (limit is None or len(d) <= max(limit, len(old)))
        if ok:
            edges[:] = trial
        if not ok and more:
            return False
        notes.append({"rule": kind, "from_s": round(a, 3), "to_s": round(b, 3), "applied": bool(ok),
                      **({} if ok else {"why": "does not fit the shot lengths or the number of clips"})})
        return bool(ok)

    for e in sure(events, "break_start"):
        a, b = e["time_s"], min(e.get("end_s", total), total)
        inner = [x for x, y in builds if a < x < b]
        b = min([b] + inner)
        if b - a < mn:
            continue
        fewest = max(1, math.ceil((b - a) / mx - 1e-6))
        for parts in range(fewest, fewest + 3):     # cuts on beats can make one part too long
            wanted = [_on_beat(a + (b - a) * k / parts, beats, period / 2) for k in range(1, parts)]
            if b < total - FRAME:
                wanted.append(round(b / FRAME) * FRAME)      # the calm part ends where the build or the drop is
            if attempt("break", a, b, wanted, start_cut=True, more=parts < fewest + 2):
                break
    for a, b in builds:
        b = min(b, total)
        wanted = build_steps(a, b, beats, mn, mx)
        if wanted:
            attempt("build", a, b, wanted, start_cut=True)
    for e in sure(events, "stop"):
        a, b = e["time_s"], min(e.get("end_s", e["time_s"]), total)
        # the picture of the last hit stays: also no cut on the first silent beat
        trial = [x for x in edges if not a - 2 * FRAME < x < b - FRAME or pinned(x, protected) or x in (0.0, total)]
        d = [q - p for p, q in zip(trial, trial[1:])]
        ok = max(d) <= max(mx, max(q - p for p, q in zip(edges, edges[1:]))) + 1e-6
        if ok:
            edges[:] = trial
            _place(edges, round(b / FRAME) * FRAME, mn, mx, protected)      # new picture with the music
        notes.append({"rule": "stop", "from_s": round(a, 3), "to_s": round(b, 3), "applied": bool(ok),
                      **({} if ok else {"why": "the held shot would exceed the director's maximum"})})
    return _intervals(edges), notes


def guard(before, after, protected):
    """`after` when every protected cut of `before` is still there, else `before`. For optional
    re-shaping steps (entry cut, burst, held payoff): they never cost the end of a break or a drop."""
    if not protected:
        return after
    have, now = _edges(before), _edges(after)
    lost = [p for p in protected if pinned(p, have) and not pinned(p, now)]
    if lost:
        print(f"Song structure: optional cut change left out, it would lose the cut at {lost[0]:.2f} s")
    return before if lost else after


def strongest_at(board, slot: int, timelines: dict, durations, locked, *, swap: bool = True):
    """The shot on a drop shows the strongest movement: the most moving stretch of a free clip.
    The clip changes places with the one that held the slot; both lengths stay."""
    from .cinematic import Shot
    from .look import TIMELINE_FPS

    def best(source, length):
        line = timelines.get(source)
        room = durations[source] - length
        if line is None or len(line) < 4 or room < 0:
            return None
        width = max(1, int(round(length * TIMELINE_FPS)))
        total = np.concatenate([[0.0], np.cumsum(line)])
        options = [((total[min(len(line), a + width)] - total[a]) / width, a / TIMELINE_FPS)
                   for a in range(max(1, len(line) - width + 1)) if a / TIMELINE_FPS <= room + 1e-6]
        return max(options, key=lambda o: (o[0], -o[1])) if options else None

    def neighbours_ok(b):
        return all(x.source_index != y.source_index for x, y in zip(b, b[1:]))
    if slot in locked or not 0 < slot < len(board) - 1:
        return list(board)
    here = board[slot]
    choices = []
    for j, other in enumerate(board):
        if j != slot and (not swap or j in locked or j in (0, len(board) - 1)):
            continue
        found = best(other.source_index, here.duration)
        if found is None or durations[here.source_index] < other.duration:
            continue
        out = list(board)
        out[slot] = Shot(other.source_index, round(found[1], 4), here.duration)
        if j != slot:
            out[j] = Shot(here.source_index, round(min(here.source_offset, durations[here.source_index] - other.duration), 4),
                          other.duration)
            if neighbours_ok(board) and not neighbours_ok(out):
                continue
        choices.append((float(found[0]), j == slot, out))
    return max(choices, key=lambda c: (c[0], c[1]))[2] if choices else list(board)


def report(events, protected, notes, board_edges, found=None) -> dict:
    """What the Reel did with the song's events; `found`: cuts decoded from the finished file.
    A protected cut that is not visible there counts as not measured, never as a hit."""
    cuts = []
    for p in protected:
        near = min(found or (), key=lambda c: abs(c - p), default=None)
        seen = near is not None and abs(near - p) <= 0.12
        cuts.append({"at_s": round(p, 4), "in_plan": pinned(p, board_edges),
                     "error_ms": round((near - p) * 1000, 1) if seen else None})
    return {"events": [dict(e) for e in events], "protected_cuts": cuts, "rules": notes}
