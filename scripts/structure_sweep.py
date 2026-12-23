"""Sync V4: song events against synthetic songs with KNOWN breaks, drops, builds, stops and fills.

python scripts/structure_sweep.py [out.json]     (about half a minute, cases in parallel)

Every case also counts events that are not there (false). Synthetic only, no statement about
real mixes: those are checked with data/song-markers.json.
"""
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
SR = 22050


def song(bpm=96, bars=28, *, groove="hiphop", breaks=(), stops=(), builds=(), fills=(), intro=0, swing=0.0,
         keep_hats=False, noise=0.002, seed=0):
    """(signal, truth). breaks: (bar, bars); stops: (beat, beats); builds: (bar, bars) before a
    break end; fills: beat numbers. The pad plays on through a break, everything is off in a stop."""
    beat = 60 / bpm
    n = bars * 4
    y = np.zeros(int((n * beat + 1.0) * SR))
    rng = np.random.RandomState(seed)

    def add(t, wave):
        i = int(round(t * SR))
        w = wave[:max(0, len(y) - i)]
        y[i:i + len(w)] += w

    def env(sec, decay):
        x = np.arange(int(sec * SR)) / SR
        return x, np.exp(-x / decay)
    x, e = env(.22, .06)
    kick = .9 * np.sin(2 * np.pi * (52 * x + 6 * (1 - np.exp(-x / .02)))) * e
    x, e = env(.16, .04)
    snare = (.35 * rng.randn(len(x)) + .3 * np.sin(2 * np.pi * 190 * x)) * e
    x, e = env(.04, .01)
    hat = .16 * np.diff(rng.randn(len(x) + 1)) * e
    x, e = env(beat * .9, beat * .5)
    bass = .35 * np.sin(2 * np.pi * 65 * x) * e
    quiet = {b for a, l in breaks for b in range(a * 4, (a + l) * 4)} | set(range(intro * 4))
    silent = {b for a, l in stops for b in range(a, a + l)}
    pattern = {"hiphop": ({0, 2.5}, {1, 3}), "four": ({0, 1, 2, 3}, {1, 3}), "sparse": ({0}, {2})}[groove]
    for b in range(n):
        t = b * beat
        if b in silent:
            continue
        if b not in quiet:
            for k in pattern[0]:
                if int(k) == b % 4:
                    add(t + (k % 1) * beat, kick)
            if b % 4 in pattern[1]:
                add(t, snare)
            add(t, bass)
        if b not in quiet or keep_hats:
            add(t, hat), add(t + beat * (.5 + swing), hat)
        if b in fills:
            for k in range(8):
                add(t + k * beat / 8, snare * .9)
        x = np.arange(int(beat * SR)) / SR
        add(t, .05 * (np.sin(2 * np.pi * 220 * x) + np.sin(2 * np.pi * 277 * x)))
    for a, l in builds:
        x = np.arange(int(l * 4 * beat * SR)) / SR
        rise = (x / x[-1]) ** 2
        add(a * 4 * beat, .22 * rise * rng.randn(len(x)))
    y += noise * rng.randn(len(y))
    truth = []
    for a, l in breaks:
        truth += [("break_start", a * 4 * beat), ("break_end", (a + l) * 4 * beat), ("drop", (a + l) * 4 * beat)]
    truth += [("stop", a * beat) for a, l in stops] + [("build", a * 4 * beat) for a, l in builds]
    truth += [("fill", b * beat) for b in fills] + ([("drop", intro * 4 * beat)] if intro else [])
    return np.clip(y, -1, 1).astype(np.float32), sorted(truth, key=lambda e: e[1]), beat


CASES = {
    "steady hip-hop 96": dict(), "steady four 124": dict(bpm=124, groove="four", bars=36),
    "steady sparse 84": dict(bpm=84, groove="sparse"), "steady swing 90": dict(bpm=90, swing=.16),
    "break 4 bars 96": dict(breaks=[(12, 4)]), "break 2 bars 140": dict(bpm=140, bars=36, breaks=[(16, 2)]),
    "break 1 bar 90": dict(bpm=90, breaks=[(12, 1)]), "break with hats 100": dict(bpm=100, breaks=[(12, 4)], keep_hats=True),
    "two breaks 124": dict(bpm=124, groove="four", bars=40, breaks=[(8, 4), (24, 8)]),
    "break + build 124": dict(bpm=124, groove="four", bars=36, breaks=[(12, 8)], builds=[(16, 4)]),
    "stop 1 beat 96": dict(stops=[(47, 1)]), "stop 2 beats 124": dict(bpm=124, groove="four", bars=36, stops=[(62, 2)]),
    "stop 1 beat sparse 84": dict(bpm=84, groove="sparse", stops=[(44, 1)]),
    "stop + break 100": dict(bpm=100, stops=[(31, 1)], breaks=[(16, 4)]),
    "intro 4 bars 96": dict(intro=4), "fill 96": dict(fills=[47]), "noisy break 96": dict(breaks=[(12, 4)], noise=.02),
}


def measure(name):
    import contextlib
    import io
    from carlecool import analysis, song_structure
    y, truth, beat = song(**CASES[name])
    import librosa
    env = librosa.onset.onset_strength(y=y, sr=SR, hop_length=512, aggregate=np.median)
    _, frames = librosa.beat.beat_track(onset_envelope=env, sr=SR, hop_length=512, start_bpm=120, tightness=100, trim=False)
    with contextlib.redirect_stdout(io.StringIO()):
        beats, _ = analysis.attack_correction(y, SR, librosa.frames_to_time(frames, sr=SR, hop_length=512))
    found = song_structure.detect_events(y, SR, beats)
    certain = [e for e in found if not e.get("uncertain")]
    left, hits = list(certain), []
    for kind, t in truth:
        near = min((e for e in left if e["type"] == kind and abs(e["time_s"] - t) <= .75 * beat),
                   key=lambda e: abs(e["time_s"] - t), default=None)
        if near:
            left.remove(near)
            hits.append((kind, round((near["time_s"] - t) * 1000, 1)))
        else:
            hits.append((kind, None))
    return {"case": name, "expected": len(truth), "found": sum(h[1] is not None for h in hits), "errors_ms": hits,
            "false": [(e["type"], e["time_s"], e["confidence"]) for e in left],
            "uncertain": [(e["type"], e["time_s"], e["confidence"]) for e in found if e.get("uncertain")]}


def main(out=None):
    with ProcessPoolExecutor(4) as pool:
        rows = list(pool.map(measure, CASES))
    for r in rows:
        print(json.dumps(r, ensure_ascii=False))
    print(f"found {sum(r['found'] for r in rows)} of {sum(r['expected'] for r in rows)}, "
          f"false {sum(len(r['false']) for r in rows)}, uncertain {sum(len(r['uncertain']) for r in rows)}")
    if out:
        Path(out).write_text(json.dumps(rows, indent=1, ensure_ascii=False))
    return rows


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else None)
