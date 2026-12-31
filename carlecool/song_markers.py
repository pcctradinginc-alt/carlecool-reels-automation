"""Sync V4: the owner's own markers per song (data/song-markers.json). They come before anything
the analysis finds.

    "<track id>": {"title": …, "bpm": 96.0, "first_downbeat_s": 0.31,
                   "breaks": [[62.5, 72.5]], "drops": [72.5], "stops": [[41.2, 41.8], 88.0]}

All times are seconds of the SONG, not of the Reel. null = not filled in, the analysis decides.
A list replaces what the analysis found for that kind; an empty list says "there is none". A stop
may be one time (it lasts one beat) or [from, to]. Times are used exactly as written.

"steady": true (with "bpm") says that the song was made at ONE tempo from the first to the last bar (a drum machine,
a DAW). The beat tracker does not know that: it follows every hit, and on [0x] of the BLUR CLUB EP it followed the
dotted quarters (95.7 instead of 141 BPM), so eight bars were cut 0.9 s too long and the loop jumped. For such a song
the exact tempo is measured over ALL its accents at once (steady_grid) and the beats stand exactly on that grid.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np

PATH = Path(__file__).resolve().parent.parent / "data" / "song-markers.json"
NEAR_BPM = 2.0                      # the exact tempo is looked for this close to the written one
STEADY_FIT = 0.5                    # accents on the half or quarter beats of one tempo; scattered ones reach about 0.1
FIELDS = ("bpm", "first_downbeat_s", "breaks", "drops", "stops")


def _time(v) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0:
        raise ValueError(f"not a time in seconds: {v!r}")
    return float(v)


def _span(v) -> list[float]:
    if not isinstance(v, (list, tuple)) or len(v) != 2 or not _time(v[0]) < _time(v[1]):
        raise ValueError(f"not a span [from, to]: {v!r}")
    return [float(v[0]), float(v[1])]


def check(entry: dict) -> dict:
    """The filled-in values of one song; ValueError names the first wrong one."""
    out: dict = {}
    if entry.get("bpm") is not None:
        out["bpm"] = _time(entry["bpm"])
        if not 40 <= out["bpm"] <= 220:
            raise ValueError(f"bpm outside 40–220: {out['bpm']}")
    if entry.get("first_downbeat_s") is not None:
        out["first_downbeat_s"] = _time(entry["first_downbeat_s"])
    if entry.get("steady") is not None:
        if not isinstance(entry["steady"], bool):
            raise ValueError("steady must be true or false")
        if entry["steady"] and "bpm" not in out:
            raise ValueError("steady needs the bpm")
        out["steady"] = entry["steady"]
    for key in ("breaks", "drops", "stops"):
        if entry.get(key) is None:
            continue
        if not isinstance(entry[key], list):
            raise ValueError(f"{key} must be a list")
        one = {"breaks": _span, "drops": _time,
               "stops": lambda v: _span(v) if isinstance(v, (list, tuple)) else _time(v)}[key]
        out[key] = [one(v) for v in entry[key]]
    return out


def load(track_id, path: Path | None = None) -> dict:
    """Markers of one song, {} without any. A wrong entry is reported and not used at all: half of
    a mistyped entry would be worse than the analysis."""
    try:
        data = json.loads((path or PATH).read_text(encoding="utf-8"))
        entry = (data.get("songs") or {}).get(str(track_id)) or {}
        out = check(entry)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, AttributeError, TypeError) as exc:
        print(f"Song markers not used for this song: {exc}")
        return {}
    if out:
        print("Song markers (manual): " + ", ".join(sorted(out)))
    return out


def steady_grid(accents, bpm: float) -> tuple[float, float, float] | None:
    """(exact BPM, second of the first beat, fit 0–1) of a song with one tempo near `bpm`, from all its accents
    [(s, rise in dB)]; None when they do not stand on one grid.

    How well a tempo explains the accents is the length of their mean vector on a circle of one beat, and of a half and
    a quarter beat. Over two minutes a tempo that is 0.1 BPM wrong has already turned away from them."""
    if len(accents) < 32:
        return None
    t = np.array([a[0] for a in accents], dtype=float)
    w = np.minimum([a[1] for a in accents], 20.0)
    w = w / w.sum()

    def vectors(tempo):         # one row per 1, 2 and 4 steps in a beat
        return np.array([np.exp(-2j * np.pi * k * np.multiply.outer(np.asarray(tempo) / 60.0, t)) @ w for k in (1, 2, 4)])
    best = float(bpm)
    for reach, step in ((NEAR_BPM, 0.02), (0.05, 0.001)):
        tempi = np.arange(best - reach, best + reach + step / 2, step)
        best = float(tempi[int(np.argmax(np.abs(vectors(tempi)).sum(axis=0)))])
    v = vectors(best)
    fit = float(np.abs(v[1:]).max())
    if fit < STEADY_FIT:
        return None
    turn = np.arange(0.0, 1.0, 0.001)      # where in the beat the grid stands: all three circles agree there
    agree = sum((z * np.exp(2j * np.pi * k * turn)).real for k, z in zip((1, 2, 4), v))
    return round(best, 3), round(float(turn[int(np.argmax(agree))]) * 60.0 / best, 4), round(fit, 3)


def beat_grid(tracked, markers: dict, seconds: float) -> tuple[np.ndarray, int]:
    """(beats, index of the first beat that is a "one") from the markers.

    With bpm the grid runs from first_downbeat_s (else from the first tracked beat) in both
    directions; a tracked beat within 12 % of a beat is followed, so a rounded bpm cannot drift
    away over the song. Without bpm the tracked beats stay and only the "one" is set.
    A song with one tempo ("grid" from steady_grid) has its beats exactly on the grid."""
    tracked = np.asarray(tracked, dtype=float)
    first = markers.get("first_downbeat_s")
    if "grid" in markers:
        period, beat = 60.0 / markers["grid"][0], markers["grid"][1]
        beats = np.arange(beat % period, seconds, period)
        return beats, 0 if first is None else int(np.argmin(np.abs(beats - first))) % 4
    if "bpm" not in markers:
        k = int(np.argmin(np.abs(tracked - first)))
        return tracked, k % 4
    period = 60.0 / markers["bpm"]
    anchor = first if first is not None else (float(tracked[0]) if len(tracked) else 0.0)

    def follow(sign: int) -> list[float]:
        out, t = [], anchor
        while True:
            t += sign * period
            if not 0 <= t < seconds:
                return out
            if len(tracked):
                near = float(tracked[int(np.argmin(np.abs(tracked - t)))])
                if abs(near - t) <= 0.12 * period:
                    t = near
            out.append(t)
    before = follow(-1)[::-1]
    return np.array(before + [anchor] + follow(1)), len(before) % 4


def merge(found: list[dict], markers: dict, period: float) -> list[dict]:
    """Detected events with the manual ones in their place (source "manual", confidence 1)."""
    from .song_structure import TYPES, _event
    out = list(found)
    if "breaks" in markers:
        out = [e for e in out if e["type"] not in ("break_start", "break_end")]
        for a, b in markers["breaks"]:
            out += [_event("break_start", a, 1, 1, "manual", end=b), _event("break_end", b, 1, 1, "manual")]
    if "drops" in markers:
        # a build leads into a drop: without its drop it has no meaning any more
        out = [e for e in out if e["type"] != "drop" and not (
            e["type"] == "build" and not any(abs(e["end_s"] - d) <= period for d in markers["drops"]))]
        out += [_event("drop", d, 1, 1, "manual") for d in markers["drops"]]
    if "stops" in markers:
        out = [e for e in out if e["type"] != "stop"]
        for v in markers["stops"]:
            a, b = v if isinstance(v, list) else (v, v + period)
            out.append(_event("stop", a, 1, 1, "manual", end=b))
    return sorted(out, key=lambda e: (e["time_s"], TYPES.index(e["type"])))


def template(songs: dict[str, str], existing: dict | None = None) -> dict:
    """The file with every song of the pool and empty values. What is filled in stays."""
    old = (existing or {}).get("songs") or {}
    out = {k: dict(v) for k, v in old.items()}
    for track, title in songs.items():
        out[track] = {"title": title, **{f: None for f in FIELDS}, **{
            k: v for k, v in (old.get(track) or {}).items() if k != "title"}}
    return {"version": 1, "note": "Song seconds. null = not filled in (analysis decides), [] = none in this song. "
                                  "See docs/sync-v4.md.", "songs": out}
