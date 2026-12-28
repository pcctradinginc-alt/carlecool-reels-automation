"""Creative Engine V3: reproducible audio sweep with synthetic signals of KNOWN beat times.

python scripts/audio_sweep.py [out.json]

For every case: the detected tempo, the median / max distance of detected beats to the true
beats inside the excerpt, and the loop error = distance of the chosen excerpt length to the
nearest whole number of TRUE bars,
counted from the true beat at the excerpt start (local tempo, so a tempo change is judged
against the tempo the excerpt really has). Synthetic only — says nothing about real songs.
"""
import json
import sys
import tempfile
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from carlecool import analysis  # noqa: E402

SR = 22050
BPMS = (70, 80, 90, 92, 96, 100, 110, 120, 128, 140, 144, 150, 160, 175)


def synth(bpm, seconds=50, swing=0.0, weak=False, intro=0.0, break_at=None, offbeat=False, change=None):
    """Kick on 1, hat on 2–4 (or off-beats); returns (signal, true beat times)."""
    y = np.zeros(int(SR * seconds))
    beats, t, k = [], intro, 0
    while t < seconds - 0.1:
        cur = bpm if change is None or t < change[0] else change[1]
        beat = 60.0 / cur
        beats.append(t)
        if not (break_at and break_at[0] <= t < break_at[1]):
            pos = t + (swing * beat if (k % 2 == 1) else 0.0)
            if offbeat and k % 4 != 0:
                pos += beat / 2
            n = int(0.05 * SR)
            i = int(pos * SR)
            amp = (1.0 if k % 4 == 0 else .5) * (0.15 if weak else 1.0)
            if i + n < len(y):
                y[i:i + n] += np.sin(2 * np.pi * (60 if k % 4 == 0 else 180) * np.arange(n) / SR) \
                    * np.exp(-np.arange(n) / (0.01 * SR)) * amp
        t += beat
        k += 1
    y += np.random.RandomState(1).randn(len(y)) * (0.002 if not weak else 0.01)
    return y, np.asarray(beats)


def measure(name, y, truth, bpm, window=(9.0 + 1 / 30, 13.0)):
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "s.wav"
        with wave.open(str(p), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(SR)
            w.writeframes((np.clip(y, -1, 1) * 30000).astype(np.int16).tobytes())
        f = analysis.analyze_audio(str(p), sum(window) / 2, window=window)
    start, length = float(f.excerpt_start), float(f.reel_length)
    det = np.asarray(f.beats) + start
    # Half-open like the player: the beat ON the end is the first beat of the next repeat, and
    # AudioFeatures.beats leaves it out. Counting it reported one whole beat of "error" (96 BPM:
    # 624 ms). Its position is what loop_error_ms measures. One frame of slack at both ends.
    slack = 1 / 24
    inside = truth[(truth >= start - slack) & (truth < start + length - slack)]
    errs = [float(np.min(np.abs(det - t))) * 1000 for t in inside] if len(det) else []
    # loop error against the TRUE grid at the excerpt (also right after a tempo change):
    # the excerpt should span exactly n true bars from the true beat at its start
    k = int(np.argmin(np.abs(truth - start)))
    step = float(np.median(np.diff(truth[k:k + 9])))
    n = int(round(length / (4 * step)))
    end_true = truth[k + 4 * n] if k + 4 * n < len(truth) else truth[k] + 4 * n * step
    loop_err = abs(length - (end_true - truth[k])) * 1000
    return {"case": name, "true_bpm": bpm, "detected_bpm": round(float(f.bpm), 2), "excerpt_start": round(start, 3),
            "length_s": round(length, 3), "beat_median_ms": round(float(np.median(errs)), 1) if errs else None,
            "beat_max_ms": round(float(np.max(errs)), 1) if errs else None, "loop_error_ms": round(loop_err, 1)}


def main(out=None):
    rows = []
    for bpm in BPMS:
        y, truth = synth(bpm)
        rows.append(measure(f"straight {bpm}", y, truth, bpm))
    specials = [("swing 96", dict(swing=0.16), 96), ("half-time feel 140", dict(offbeat=False), 140),
                ("weak percussion 120", dict(weak=True), 120), ("4 s silent intro 110", dict(intro=4.0), 110),
                ("break 20–26 s 128", dict(break_at=(20, 26)), 128), ("syncopated 100", dict(offbeat=True), 100),
                ("tempo change 120→126 at 25 s", dict(change=(25, 126)), 120)]
    for name, kw, bpm in specials:
        y, truth = synth(bpm, **kw)
        rows.append(measure(name, y, truth, bpm))
    for r in rows:
        print(json.dumps(r))
    if out:
        Path(out).write_text(json.dumps(rows, indent=1))
    return rows


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else None)
