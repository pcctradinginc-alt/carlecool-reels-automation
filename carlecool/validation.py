"""Creative Engine V3: audiovisual validation of the FINISHED MP4 (decoded again, never the plan).

Measured: duration, A/V start and end, effective frame rate, the real cut positions, black
frames, unplanned frozen frames, loudness, true peak / clipping, unexpected silence, the loop
(audio length against the musical phrase, picture seam), and — from reel_check.measure_sync —
the real distance of each movement impulse to its music accent.

Rules (independent audit, 15 Dec 2026):
  * the reference is the EXPORTED audio: cuts are compared with the audible transients decoded
    from the delivered MP4, and the plan's music events with those transients (global offset,
    drift) — a plan that agrees with itself proves nothing about the export;
  * a planned cut not found in the picture, or with no audible accent near it, is
    "unverified" and lowers the coverage; it is never a hit and never silently dropped;
  * only cuts the renderer marked as intentional off-beat BEFORE rendering are left out;
  * no pass from a few hits: below MIN_COVERAGE of the checkable events the result is
    "unverified";
  * the musical loop is measured on the audio content across the seam (beat phase), the file
    length difference is reported separately as length_error_ms;
  * technical status (passed / failed / unverified) is separate from the owner's creative
    acceptance, which the mail asks for.
"""
from __future__ import annotations

import json
import re
import statistics
import subprocess
from pathlib import Path

import numpy as np

from .media import TRUE_PEAK

SMALL_W, SMALL_H = 36, 64
WINDOWS_MS = (40, 80, 120)
AUDIO_SR = 22050
MIN_COVERAGE = 0.8          # share of checkable events that must be measured for a "passed"
MATCH_WINDOW_S = 0.25       # an audible accent this close to a cut / planned event is its partner
MIN_RISE_DB = 6.0           # a transient rises at least this much within 30 ms
MIN_LEVEL_DBFS = -45.0      # and is audible at all (20 ms energy); noise in a silent track is no beat


def decode_audio(path: Path, sr: int = AUDIO_SR) -> np.ndarray:
    """The exported audio, mono float32 (empty when there is no audio stream)."""
    try:
        p = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:a:0", "-ac", "1", "-ar", str(sr),
                            "-f", "f32le", "-"], capture_output=True, timeout=300)
    except (OSError, subprocess.SubprocessError):
        return np.zeros(0, dtype=np.float32)
    return np.frombuffer(p.stdout, dtype="<f4").astype(np.float32)


def transients(y: np.ndarray, sr: int = AUDIO_SR) -> list[tuple[float, float]]:
    """Audible accents (time of the attack in s, rise in dB), from the decoded audio itself.

    Energy in a centred 20 ms window every 1 ms (one period of a 50 Hz kick, so a steady tone
    does not flicker); a transient is a local maximum of the rise over the last 40 ms of at
    least MIN_RISE_DB, within 30 dB of the loudest moment and louder than MIN_LEVEL_DBFS. Its
    time is the half-rise point of the ENERGY (for a centred window that is the onset itself,
    not the peak). Only the strong accents are kept (rise ≥ half of the 90th percentile), so
    hats and noise do not stand in for the beat."""
    hop = max(1, sr // 1000)
    half = max(1, int(0.010 * sr))
    if len(y) < 2 * half + 50 * hop:
        return []
    c = np.concatenate([[0.0], np.cumsum(np.asarray(y, dtype=np.float64) ** 2)])
    centres = np.arange(half, len(y) - half, hop)
    energy = (c[centres + half] - c[centres - half]) / (2 * half) + 1e-10
    level = 10 * np.log10(energy)
    n = len(level)
    loud = float(level.max())
    look_back = 40
    floor = np.array([level[max(0, i - look_back):i + 1].min() for i in range(n)])
    rise = level - floor
    cands = []
    for i in range(1, n - 1):
        lo, hi = max(0, i - 40), min(n, i + 41)
        if (rise[i] >= MIN_RISE_DB and level[i] >= max(loud - 30, MIN_LEVEL_DBFS)
                and rise[i] == rise[lo:hi].max()):
            j0 = max(0, i - look_back) + int(np.argmin(level[max(0, i - look_back):i + 1]))
            seg = energy[j0:i + 1]
            mid = seg[0] + 0.5 * (seg.max() - seg[0])
            j = j0 + int(np.argmax(seg >= mid))
            cands.append((float(centres[j]) / sr, float(rise[i])))
    if not cands:
        return []
    strong = 0.5 * float(np.percentile([r for _, r in cands], 90))
    out: list[tuple[float, float]] = []
    for t, r in cands:
        if r >= max(MIN_RISE_DB, strong) and (not out or t - out[-1][0] >= 0.06):
            out.append((round(t, 4), round(r, 1)))
    return out


def errors_to_plan(found: list[float], planned: list[float], heard: list[float]) -> list[float]:
    """Sync V4: distance (ms) of each movement to the accent it was planned on, as heard in the file."""
    return [round((t - a) * 1000, 1) for t, p in zip(found, planned)
            for a in [_nearest(heard, p, 0.05)] if a is not None]


# Sync V4: kick, snare body and snare crack / attack, each listened to on its own
ACCENT_BANDS = ((35.0, 130.0), (150.0, 500.0), (1800.0, 6000.0))
BAND_BELOW_DB = 22.0        # a band hit this far below the loudest moment of the mix is not heard
BAND_STEP_DB = 6.0          # louder after the attack than in the 60 ms before: a hit, not the flicker of noise
STEP_AFTER_S = 0.05


def _level_curve(x: np.ndarray, sr: int) -> tuple[np.ndarray, int]:
    """Level in dB (20 ms energy), one value per ms, starting 10 ms into the signal."""
    hop, half = max(1, sr // 1000), max(1, int(0.010 * sr))
    c = np.concatenate([[0.0], np.cumsum(np.asarray(x, dtype=np.float64) ** 2)])
    at = np.arange(half, len(x) - half, hop)
    return 10 * np.log10((c[at + half] - c[at - half]) / (2 * half) + 1e-10), hop


def band_accents(y: np.ndarray, sr: int = AUDIO_SR) -> list[tuple[float, float]]:
    """Accents of a dense mix (time of the attack in s, rise in dB), Sync V4 only.

    `transients` needs the WHOLE mix to get 6 dB louder within 40 ms. In a mastered song with a steady
    bass and samples a kick or snare rarely does that (measured on the ten songs, 24 Dec: 7-46 % of the
    beats). Here the same detector, with the same limits, listens to the mix and to three bands. Hits
    of several bands within 60 ms are one accent; its time is that of the brightest one (a low band
    shows the attack late and soft)."""
    y = np.asarray(y, dtype=np.float32)
    full = transients(y, sr)
    if len(y) < sr // 4:
        return full
    spec, freqs = np.fft.rfft(y), np.fft.rfftfreq(len(y), 1 / sr)
    loudest = float(_level_curve(y, sr)[0].max())

    def heard(sound, found, rank):
        level, hop = _level_curve(sound, sr)
        power = np.concatenate([[0.0], np.cumsum(np.asarray(sound, dtype=np.float64) ** 2)])

        def mean_db(t0, t1):
            i, j = max(0, int(t0 * sr)), min(len(sound), int(t1 * sr))
            return 10 * np.log10((power[j] - power[i]) / max(1, j - i) + 1e-10)
        for t, r in found:
            i = max(0, int((t - 0.010) * sr / hop))
            if float(level[i:i + 40].max(initial=-100.0)) >= loudest - BAND_BELOW_DB \
                    and mean_db(t, t + STEP_AFTER_S) - mean_db(t - 0.065, t - 0.005) >= BAND_STEP_DB:
                yield t, r, rank
    hits = list(heard(y, full, len(ACCENT_BANDS)))
    for rank, (lo, hi) in enumerate(ACCENT_BANDS):
        # half-octave edges: a steep filter would ring before the attack
        octaves = np.log2(np.maximum(freqs, 1e-3))
        low = np.clip((octaves - np.log2(lo)) * 2 + 1, 0, 1)
        high = np.clip(1 - (octaves - np.log2(hi)) * 2, 0, 1)
        band = np.fft.irfft(spec * np.sin(low * np.pi / 2) ** 2 * np.sin(high * np.pi / 2) ** 2, len(y))
        hits += heard(band, transients(band, sr), rank)
    groups: list[list] = []
    for hit in sorted(hits):
        if groups and hit[0] - groups[-1][0][0] < 0.06:
            groups[-1].append(hit)
        else:
            groups.append([hit])
    return [(max(g, key=lambda h: h[2])[0], max(h[1] for h in g)) for g in groups]


def _nearest(times: list[float], t: float, window: float = MATCH_WINDOW_S) -> float | None:
    if not times:
        return None
    best = min(times, key=lambda x: abs(x - t))
    return best if abs(best - t) <= window else None


def audio_vs_plan(audible: list[float], planned: list[float], duration: float | None) -> dict:
    """Global offset and drift of the exported audio against the plan's music events."""
    pairs = [(e, a - e) for e in planned if (duration is None or 0 <= e <= duration)
             for a in [_nearest(audible, e)] if a is not None]
    inside = [e for e in planned if duration is None or 0 <= e <= duration]
    out = {"plan_events": len(inside), "plan_events_heard": len(pairs),
           "audio_offset_vs_plan_ms": None, "audio_drift_ms": None}
    if len(pairs) >= 3:
        ts = np.array([p[0] for p in pairs])
        ds = np.array([p[1] for p in pairs]) * 1000
        out["audio_offset_vs_plan_ms"] = round(float(np.median(ds)), 1)
        if ts.max() - ts.min() > 0.5:
            slope = float(np.polyfit(ts, ds, 1)[0])
            out["audio_drift_ms"] = round(slope * float(ts.max() - ts.min()), 1)
    return out


def offset_to_source(y: np.ndarray, source: np.ndarray, sr: int = AUDIO_SR, reach: float = 0.5) -> dict:
    """Where the exported sound sits against the song itself. `source`: the song from the planned
    start on. Offset (ms, + = too late) of the whole Reel and drift between its first and last third, by
    cross-correlation; None when the two do not match clearly."""
    def lag(a, b):
        n = min(len(a), len(b))
        if n < sr // 2:
            return None
        a, b = np.asarray(a[:n], dtype=np.float64), np.asarray(b[:n], dtype=np.float64)
        power = np.sqrt((a ** 2).sum() * (b ** 2).sum())
        if power < 1e-6:
            return None
        size = 1 << int(np.ceil(np.log2(2 * n)))
        corr = np.fft.irfft(np.fft.rfft(a, size) * np.conj(np.fft.rfft(b, size)), size)
        k = int(reach * sr)
        near = np.r_[corr[-k:], corr[:k + 1]] / power
        best = int(np.argmax(near))
        return None if near[best] < 0.5 else (best - k) / sr * 1000
    third = min(len(y), len(source)) // 3
    whole, first, last = lag(y, source), lag(y[:third], source[:third]), lag(y[2 * third:], source[2 * third:])
    return {"audio_offset_vs_plan_ms": None if whole is None else round(whole, 1),
            "audio_drift_ms": None if None in (first, last) else round(last - first, 1)}


def musical_loop(audible: list[float], audio_duration: float | None, beat_period: float | None) -> dict:
    """The export played twice: is the beat across the seam where the bar expects it?

    seam interval = (end of the file as played − last accent) + first accent; error = its distance to the
    nearest whole number of beat periods (the plan's period, else the accents' own spacing)."""
    if not audible or audio_duration is None or len(audible) < 4:
        return {"loop_audio_error_ms": None, "loop_evidence": "too few audible accents"}
    period = beat_period
    if not period:
        diffs = np.diff(audible)
        diffs = diffs[(diffs > 0.2) & (diffs < 1.5)]
        period = float(np.median(diffs)) if len(diffs) >= 2 else None
    if not period:
        return {"loop_audio_error_ms": None, "loop_evidence": "no beat period"}
    seam = (audio_duration - audible[-1]) + audible[0]
    k = max(1, round(seam / period))
    return {"loop_audio_error_ms": round(abs(seam - k * period) * 1000, 1), "loop_beat_period_s": round(period, 4),
            "loop_seam_interval_s": round(seam, 4), "loop_evidence": "audible accents across the seam"}


# ---- the Reel played twice, as the platforms do (story "loop")
JOINT_S = 0.5               # sound looked at on both sides of the repeat
JOINT_BEATS = 12            # beats before and after the repeat whose accents give the grid
GRID_FIT = 0.35             # accents that stand on quarter beats at all; below, there is nothing to compare
LEVEL_JUMP_DB = 3.0         # louder or quieter across the repeat than the song itself is there
CLICK = 3.0                 # a step this many times higher than any other within 0.1 s
LIGHT_STEP = 8.0            # grey levels (0-255) more than between two neighbouring frames there: a visible jump of light


def _grid_shift(before, after, period: float) -> float | None:
    """How far (s) the accents after the repeat stand beside the quarter-beat grid of those before it."""
    def vector(hits):
        weights = np.array([min(r, 20.0) for _, r in hits])
        return (np.exp(-8j * np.pi * np.array([t for t, _ in hits]) / period) @ weights) / weights.sum()
    if len(before) < 4 or len(after) < 4:
        return None
    a, b = vector(before), vector(after)
    if min(abs(a), abs(b)) < GRID_FIT:
        return None
    return float(-np.angle(b * np.conj(a)) / (8 * np.pi) * period)


def played_twice(path: Path, *, fps: int, period: float | None, song: np.ndarray | None = None) -> dict:
    """The finished file played twice, and what an eye and an ear would notice at the repeat.

    sound: does the second round begin whole bars after the first one, are its accents on the same grid, does the level
    move as in the song itself (`song`: JOINT_S before and after the start of the excerpt), is there a click?
    picture: is there a cut, a jump of light or colour, does the movement keep its speed?
    `musical_loop` compares only the last clear hit with the first one and expects whole beats between them; a groove
    that ends on an off-beat hit fails there although the repeat is exact. Both are reported."""
    from . import clip_motion
    out: dict = {"problems": [], "unmeasured": []}

    def judge(key, value, ok, words):
        out[key] = value
        if value is None:
            out["unmeasured"].append(words)
        elif not ok(value):
            out["problems"].append(f"{words}: {value}")
    colour = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vf", f"fps={fps},scale={SMALL_W}:{SMALL_H}:flags=area",
                             "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, timeout=300).stdout
    size = SMALL_W * SMALL_H * 3
    count = len(colour) // size
    seconds, frame_ms = count / fps, 1000.0 / fps
    # ---- sound
    y = decode_audio(path)
    n = int(round(seconds * AUDIO_SR))
    if period and count and len(y) > AUDIO_SR:
        once = np.zeros(n, dtype=np.float32)
        once[:min(n, len(y))] = y[:n]
        twice = np.concatenate([once, once])
        hits = band_accents(twice)
        bars = seconds / (4 * period)
        length_ms = round(abs(bars - round(bars)) * 4 * period * 1000, 1)
        near = JOINT_BEATS * period
        shift = _grid_shift([h for h in hits if seconds - near <= h[0] < seconds - 0.02],
                            [h for h in hits if seconds - 0.02 <= h[0] < seconds + near], period)
        out["bars"], out["grid_shift_ms"] = round(bars, 3), None if shift is None else round(shift * 1000, 1)
        judge("beat_error_ms", length_ms if shift is None else round(max(length_ms, abs(shift * 1000)), 1),
              lambda x: x <= frame_ms + 0.5, "beat across the repeat (ms)")
        step = np.abs(np.diff(twice[n - AUDIO_SR // 10:n + AUDIO_SR // 10]))
        middle = AUDIO_SR // 10 - 1
        usual = float(np.delete(step, np.arange(middle - 24, middle + 25)).max())
        here = float(step[middle - 24:middle + 25].max())
        out["click"] = round(here / max(usual, 1e-4), 2)
        if here > 0.02 and out["click"] > CLICK:
            out["problems"].append(f"click at the repeat: ×{out['click']}")
        if song is not None and len(song) >= 1.9 * JOINT_S * AUDIO_SR:
            def jump(x, at):
                k = int(0.1 * AUDIO_SR)
                level = lambda part: 10 * np.log10(float(np.mean(np.asarray(part, dtype=np.float64) ** 2)) + 1e-9)  # noqa: E731
                return level(x[at:at + k]) - level(x[at - k:at])
            here, there = float(jump(twice, n)), float(jump(song, len(song) // 2))
            # a smaller step than the song itself makes there is a smooth repeat; more than it, or the other way, is a jump
            judge("level_jump_db", round(here - min(max(here, min(there, 0.0)), max(there, 0.0)), 1), lambda x: abs(x) <= LEVEL_JUMP_DB,
                  "level at the repeat against the song (dB)")
    else:
        out["unmeasured"].append("sound at the repeat")
    # ---- picture
    k = min(count // 2, fps)
    if k < 6:
        out["unmeasured"].append("picture at the repeat")
        return out
    raw = np.frombuffer(colour[:count * size], dtype=np.uint8).reshape(count, SMALL_H, SMALL_W, 3).astype(np.float32)
    joint = np.concatenate([raw[-k:], raw[:k]])
    mean = joint.mean(axis=(1, 2))                                   # per frame: red, green, blue
    steps = np.abs(np.diff(mean, axis=0)).max(axis=1)
    beside = np.delete(steps, k - 1)
    judge("light_step", round(float(steps[k - 1] - np.percentile(beside, 90)), 1), lambda x: x <= LIGHT_STEP,
          "jump of light or colour at the repeat")
    frames, times = clip_motion.decode(path)
    if len(frames) >= 12:
        pair = np.concatenate([frames[-min(k, len(frames) // 2):], frames[:min(k, len(frames) // 2)]])
        middle = len(pair) // 2 - 1
        mid, speed, error, area = clip_motion.motion(pair, np.arange(len(pair)) / fps)
        judge("picture_error", round(float(error[middle]), 2), lambda x: middle not in {
            int(np.argmin(np.abs(mid - c))) for c in clip_motion.find_cuts(mid, error, area)}, "cut at the repeat")
        curve = clip_motion.smooth(mid, np.where(np.arange(len(mid)) == middle, np.nan_to_num(np.median(speed[[middle - 1, middle + 1]])), speed))
        a, b = float(np.median(curve[middle - 5:middle])), float(np.median(curve[middle + 1:middle + 6]))
        out["speed_ratio"] = round(max(a, b, 0.05) / max(min(a, b), 0.05), 1)
    else:
        out["unmeasured"].append("movement at the repeat")
    return out


def decode_gray(path: Path, fps: int) -> np.ndarray:
    out = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vf",
                          f"fps={fps},scale={SMALL_W}:{SMALL_H}:flags=area,format=gray",
                          "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, timeout=300).stdout
    n = len(out) // (SMALL_W * SMALL_H)
    return np.frombuffer(out[:n * SMALL_W * SMALL_H], dtype=np.uint8).reshape(n, SMALL_H, SMALL_W).astype(np.float32)


def detect_cuts(frames: np.ndarray, fps: int) -> list[float]:
    """Times (s) of the first frame of each new shot: a difference spike that is a local maximum."""
    if len(frames) < 3:
        return []
    d = np.abs(np.diff(frames, axis=0)).mean(axis=(1, 2))
    floor = max(4.0 * float(np.median(d)), 10.0)
    cuts = []
    for i in range(len(d)):
        left = d[i - 1] if i > 0 else 0.0
        right = d[i + 1] if i + 1 < len(d) else 0.0
        if d[i] > floor and d[i] >= left and d[i] >= right:
            cuts.append(round((i + 1) / fps, 4))
    return cuts


STILL_CHANGE, STILL_S = 0.25, 0.3     # mean change of the grey picture below it, this long: a frozen picture


def stands_still(path: Path, fps: int) -> bool:
    """Would `measure` call a part of this (rendered) shot a frozen picture?"""
    run = longest = 0
    for step in np.abs(np.diff(decode_gray(path, fps), axis=0)).mean(axis=(1, 2)):
        run = run + 1 if step < STILL_CHANGE else 0
        longest = max(longest, run)
    return longest >= int(STILL_S * fps)


def flow_cuts(path: Path) -> list[float] | None:
    """Sync V4: cuts as clip_motion finds them, a new picture that no movement explains. On the twelve proof
    Reels (real clips, 23 Dec) it sees all 123 planned cuts and 80 other changes; the pixel difference
    above sees 119 and 143 others. None when the file cannot be measured that way."""
    from . import clip_motion
    frames, times = clip_motion.decode(path)
    if len(frames) < 6:
        return None
    times = times - times[0]
    fresh = clip_motion.fresh_frames(frames, between=True)
    mid, _, error, area = clip_motion.motion(frames[fresh], times[fresh])
    half = float(np.median(np.diff(times))) / 2      # a cut is the first frame of the new shot
    return [round(t + half, 4) for t in clip_motion.find_cuts(mid, error, area)]


def _probe(path: Path) -> dict:
    try:
        p = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                            "stream=codec_type,start_time,duration,nb_frames,r_frame_rate,width,height",
                            "-of", "json", str(path)], capture_output=True, text=True, timeout=60)
        return json.loads(p.stdout or "{}")
    except (OSError, subprocess.SubprocessError, ValueError):
        return {}


def _probe_fallback(path: Path) -> dict:
    """Without ffprobe: first-frame pts of each stream (showinfo / ashowinfo) and decoded lengths."""
    out = {"streams": []}
    for kind, flt, sel in (("video", "showinfo", "0:v:0"), ("audio", "ashowinfo", "0:a:0")):
        try:
            p = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(path), "-map", sel,
                                "-af" if kind == "audio" else "-vf", flt, "-f", "null", "-"],
                               capture_output=True, text=True, timeout=300)
        except (OSError, subprocess.SubprocessError):
            continue
        pts = [float(x) for x in re.findall(r"pts_time:\s*(-?[\d.]+)", p.stderr)]
        if not pts:
            continue
        if kind == "video":
            step = (pts[-1] - pts[0]) / max(1, len(pts) - 1)
            dur = pts[-1] - pts[0] + step
        else:
            ns = [int(x) for x in re.findall(r"nb_samples:\s*(\d+)", p.stderr)]
            rate = re.findall(r"\srate:(\d+) nb_samples", p.stderr)  # not the header's "bitrate:"
            dur = sum(ns) / int(rate[0]) if ns and rate else None
        out["streams"].append({"codec_type": kind, "start_time": pts[0], "duration": dur, "measured_by": flt})
    return out


def audio_stats(path: Path) -> dict:
    """Integrated loudness, true peak, sample peak and silences (FFmpeg ebur128 / astats / silencedetect)."""
    try:
        p = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-vn", "-filter_complex",
                            "ebur128=peak=true,astats=metadata=0:reset=0,silencedetect=n=-50dB:d=0.4",
                            "-f", "null", "-"], capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.SubprocessError):
        return {}
    err = p.stderr
    out: dict = {}
    m = re.findall(r"I:\s+(-?[\d.]+) LUFS", err)
    if m:
        out["integrated_lufs"] = float(m[-1])
    m = re.findall(r"Peak:\s+(-?[\d.]+|-inf) dBFS", err)
    if m and m[-1] != "-inf":
        out["true_peak_dbfs"] = float(m[-1])
    m = re.findall(r"Peak level dB:\s+(-?[\d.]+|-inf)", err)
    if m and m[-1] != "-inf":
        out["sample_peak_db"] = max(float(x) for x in m if x != "-inf")
    out["silences"] = [round(float(x), 3) for x in re.findall(r"silence_start:\s+(-?[\d.]+)", err)]
    out["clipping"] = bool(out.get("sample_peak_db") is not None and out["sample_peak_db"] >= -0.01)
    return out


def _within(errors: list[float], ms: int) -> float | None:
    return None if not errors else round(sum(1 for e in errors if abs(e) <= ms) / len(errors), 3)


def _stats(errors: list[float], prefix: str) -> dict:
    out = {f"{prefix}_within_{w}ms": _within(errors, w) for w in WINDOWS_MS}
    if errors:
        a = sorted(abs(e) for e in errors)
        out[f"{prefix}_median_abs_ms"] = round(statistics.median(a), 1)
        out[f"{prefix}_p90_abs_ms"] = round(float(np.percentile(a, 90)), 1)
        out[f"{prefix}_max_abs_ms"] = round(a[-1], 1)
        out[f"{prefix}_signed_bias_ms"] = round(statistics.mean(errors), 1)
    return out


def measure(path: Path, *, fps: int, planned_cuts: list[float], music_events: list[float],
            motion: dict | None, planned_holds: list[tuple[float, float]], planned_length: float,
            unmeasurable_cuts: set[int] = frozenset(), gate: dict | None = None,
            loop_seam: float | None = None, loop_planned: bool = False, loop_rendered: bool = False,
            motion_required: bool = False, offbeat_cuts: set[int] = frozenset(),
            beat_period: float | None = None, audible: list[tuple[float, float]] | None = None,
            song: np.ndarray | None = None, dense: bool = False) -> dict:
    """`song`: the song from the planned start on. With it the offset and drift of the sound are measured
    against the song itself, not estimated from the accents heard (`audio_offset_method`).
    `dense` (Sync V4): listen with the ear for dense mixes (band_accents)."""
    path = Path(path)
    frames = decode_gray(path, fps)
    frame_ms = 1000.0 / fps
    info = _probe(path)
    if not info.get("streams"):
        info = _probe_fallback(path)
    streams = {s.get("codec_type"): s for s in info.get("streams") or []}
    v, a = streams.get("video") or {}, streams.get("audio") or {}

    def f(x):
        try:
            return float(x)
        except (TypeError, ValueError):
            return None
    vdur = f(v.get("duration")) or (len(frames) / fps if len(frames) else None)
    adur = f(a.get("duration"))
    out: dict = {"frames_decoded": int(len(frames)), "video_duration_s": vdur, "audio_duration_s": adur,
                 "width": v.get("width"), "height": v.get("height")}
    if v.get("width") and v.get("height"):
        out["aspect_9_16"] = abs(v["width"] / v["height"] - 9 / 16) < 0.01
    out["av_start_offset_ms"] = (None if f(v.get("start_time")) is None or f(a.get("start_time")) is None
                                 else round((f(a["start_time"]) - f(v["start_time"])) * 1000, 1))
    out["av_end_offset_ms"] = None if vdur is None or adur is None else round(
        ((f(a.get("start_time")) or 0) + adur - (f(v.get("start_time")) or 0) - vdur) * 1000, 1)
    out["effective_fps"] = round(len(frames) / vdur, 3) if vdur else None

    # ---- audible accents in the DELIVERED audio (times on the video clock)
    if audible is None:
        audible = (band_accents if dense else transients)(decode_audio(path))
    a_shift = (out["av_start_offset_ms"] or 0.0) / 1000.0
    heard = [round(t + a_shift, 4) for t, _ in audible]
    out["audible_accents"] = len(heard)
    out.update(audio_vs_plan(heard, list(music_events), vdur), audio_offset_method="accents")
    if song is not None:
        # the nearest accent is no proof of an offset (24 Dec: corrections of up to 160 ms on correct files)
        exact = offset_to_source(decode_audio(path), song)
        if exact["audio_offset_vs_plan_ms"] is not None:
            exact["audio_offset_vs_plan_ms"] = round(exact["audio_offset_vs_plan_ms"] + a_shift * 1000, 1)
            out.update(exact, audio_offset_method="song")

    # ---- cuts: found in the picture, then against what is HEARD at that moment
    found = detect_cuts(frames, fps)
    if dense:
        # the more exact eye first; the pixel difference only for a planned cut that one does not see
        # (flat pictures without texture give the optical flow nothing to follow)
        exact = flow_cuts(path) or []
        missed = [t for c in planned_cuts if _nearest(exact, c, 0.12) is None
                  for t in [_nearest(found, c, 0.12)] if t is not None]
        found = sorted({*exact, *missed})
    cut_errors, offbeat, no_picture, no_audio, matched = [], 0, 0, 0, 0
    for k, c in enumerate(planned_cuts):
        if k in offbeat_cuts:
            offbeat += 1        # marked intentional before rendering
            continue
        if k in unmeasurable_cuts:
            no_picture += 1     # dissolve: no single cut frame
            continue
        near = _nearest(found, c, 0.12)
        if near is None:
            no_picture += 1
            continue
        matched += 1
        accent = _nearest(heard, near)
        if accent is None:
            no_audio += 1
            continue
        cut_errors.append(round((near - accent) * 1000, 1))
    checkable = len(planned_cuts) - offbeat
    out["cuts_found_s"] = found
    out.update({"cuts_planned": len(planned_cuts), "cuts_found_in_picture": len(found), "cuts_matched": matched,
                "cuts_intentionally_off_grid": offbeat, "cuts_unmeasurable": no_picture + no_audio,
                "cuts_not_found_in_picture": no_picture, "cuts_without_audible_accent": no_audio,
                "cuts_checked_against_audio": len(cut_errors),
                # backwards-compatible name (mail, manifest)
                "cuts_checked_against_music": len(cut_errors)})
    out.update(_stats(cut_errors, "cut_sync"))
    out["cut_measurement_coverage"] = round(len(cut_errors) / checkable, 3) if checkable else None

    # ---- movement impulses (reel_check.measure_sync: full-frame-rate impulse search in the finished file)
    # An impulse found in the export is compared with the accent HEARD there; a planned point
    # without a measurable impulse, or without an audible accent, stays unverified.
    found_motion = (motion or {}).get("found_s")
    planned_at = (motion or {}).get("planned_s")
    if planned_at is not None:
        # Sync V4: against the accent it was PLANNED on, as heard in this file; never against another
        # sound that happens to be near. A planned accent nobody hears here stays unverified.
        here = [t + a_shift for t, _ in band_accents(decode_audio(path))]
        m_err = errors_to_plan(found_motion, planned_at, here)
    elif found_motion is not None:
        m_err = [round((t - a) * 1000, 1) for t in found_motion for a in [_nearest(heard, t)] if a is not None]
    else:
        m_err = list((motion or {}).get("errors_ms") or [])
    planned_points = int((motion or {}).get("planned", len(m_err)))
    out.update(_stats(m_err, "motion_sync"))
    out.update({"motion_events_planned": planned_points, "motion_events_measured": len(m_err),
                "motion_unmeasurable_share": None if not planned_points
                else round(1 - len(m_err) / planned_points, 3)})
    all_err = cut_errors + m_err
    out["median_sync_error_ms"] = round(statistics.median(abs(e) for e in all_err), 1) if all_err else None
    out["p90_sync_error_ms"] = round(float(np.percentile([abs(e) for e in all_err], 90)), 1) if all_err else None
    out["max_sync_error_ms"] = round(max(abs(e) for e in all_err), 1) if all_err else None
    out["signed_sync_bias_ms"] = round(statistics.mean(all_err), 1) if all_err else None

    # ---- picture faults
    if len(frames):
        means = frames.mean(axis=(1, 2))
        out["black_frames"] = int((means < 10).sum())
        d = np.abs(np.diff(frames, axis=0)).mean(axis=(1, 2)) if len(frames) > 1 else np.array([])

        def planned(t):
            return any(a0 - 0.5 / fps <= t <= a1 + 0.5 / fps for a0, a1 in planned_holds)
        dup = [i for i in range(len(d)) if d[i] < STILL_CHANGE and not planned((i + 1) / fps)]
        out["duplicate_frames_unplanned"] = len(dup)
        runs, run = [], 0
        for i in range(len(d)):
            if i in set(dup):
                run += 1
            else:
                if run >= int(STILL_S * fps):
                    runs.append(run)
                run = 0
        if run >= int(STILL_S * fps):
            runs.append(run)
        out["unplanned_freezes"] = len(runs)
    out.update({"audio": audio_stats(path)})
    out["true_peak_dbfs"] = out["audio"].get("true_peak_dbfs")
    silences = [s for s in out["audio"].get("silences") or [] if 0.2 < s < (vdur or 0) - 0.5]
    out["unexpected_silence"] = bool(silences)

    # ---- loop: audio content across the seam; file length only reported
    out["length_error_ms"] = None if vdur is None else round(abs(vdur - planned_length) * 1000, 1)
    # the player wraps when the PICTURE ends: that is the seam the beat has to cross
    # always with the same ear, V4 or not: the dense one also hears accents between the beats
    at_seam = [round(t + a_shift, 4) for t, _ in transients(decode_audio(path))] if dense else heard
    out.update(musical_loop(at_seam, vdur if vdur is not None else adur, beat_period))
    loop_err = out["loop_audio_error_ms"]
    av_end_ok = out["av_end_offset_ms"] is not None and abs(out["av_end_offset_ms"]) <= frame_ms + 0.5
    seam_ok = loop_seam is not None and loop_seam <= 2.0
    out["loop"] = {"planned": bool(loop_planned), "rendered": bool(loop_rendered),
                   "measured": loop_err is not None and loop_seam is not None,
                   "audio_seam_ok": loop_err is not None and loop_err <= frame_ms + 0.5,
                   "picture_seam_ok": seam_ok, "av_end_ok": av_end_ok,
                   "verified": bool(loop_rendered and seam_ok and av_end_ok and loop_err is not None
                                    and loop_err <= frame_ms + 0.5),
                   "seam_ratio": loop_seam, "evidence": out.get("loop_evidence")}
    out["verdict"] = verdict(out, gate or {}, frame_ms, motion_required=motion_required, loop_planned=loop_planned)
    return out


def verdict(m: dict, gate: dict, frame_ms: float, *, motion_required: bool = False,
            loop_planned: bool = False) -> dict:
    """Technical status of the delivered file: passed / failed / unverified.

    failed = a measured value misses the duo's quality_gate; unverified = nothing failed but a
    required measurement is missing or covers too little (never counted as a pass). `status`
    keeps the old words for the mail (ok / limited / unverified). The creative acceptance is
    the owner's and is not decided here."""
    fails, unmeasured = [], []

    def check(key, ok, label):
        if m.get(key) is None:
            unmeasured.append(label)
        elif not ok(m[key]):
            fails.append(f"{label}: {m[key]}")
    planned_cuts = (m.get("cuts_planned") or 0) - (m.get("cuts_intentionally_off_grid") or 0)
    if planned_cuts:
        check("cut_sync_within_80ms", lambda x: x >= gate.get("cut_within_80ms", 0.9), "cuts ±80 ms")
        cov = m.get("cut_measurement_coverage")
        if not m.get("cuts_checked_against_audio"):
            unmeasured.append("cuts against audio (no cut with an audible accent)")
        elif cov is not None and cov < MIN_COVERAGE:
            unmeasured.append(f"cuts against audio (coverage {cov:.0%} < {MIN_COVERAGE:.0%})")
    if m.get("motion_events_planned"):
        check("motion_sync_within_80ms", lambda x: x >= gate.get("motion_within_80ms", 0.8), "motion ±80 ms")
        share = 1 - (m.get("motion_unmeasurable_share") or 0)
        if m.get("motion_events_measured") and share < MIN_COVERAGE:
            unmeasured.append(f"motion (coverage {share:.0%} < {MIN_COVERAGE:.0%})")
    if planned_cuts or m.get("motion_events_planned"):
        check("median_sync_error_ms", lambda x: x <= gate.get("median_abs_ms", 45), "median sync error")
    lim = gate.get("av_offset_frames", 1) * frame_ms + 0.5
    check("av_start_offset_ms", lambda x: abs(x) <= lim, "A/V start")
    check("av_end_offset_ms", lambda x: abs(x) <= lim, "A/V end")
    if m.get("plan_events"):
        check("audio_offset_vs_plan_ms", lambda x: abs(x) <= lim, "audio offset vs plan")
        if m.get("audio_drift_ms") is not None and abs(m["audio_drift_ms"]) > lim:
            fails.append(f"audio drift vs plan: {m['audio_drift_ms']}")
    loop = m.get("loop") or {}
    if loop_planned or loop.get("planned"):
        check("loop_audio_error_ms", lambda x: x <= gate.get("loop_audio_frames", 1) * frame_ms + 0.5,
              "musical loop")
        if loop.get("rendered") and loop.get("picture_seam_ok") is False:
            fails.append(f"loop picture seam: {loop.get('seam_ratio')}")
    if motion_required and m.get("motion_sync_within_80ms") is None:
        fails.append("motion sync required by the duo, no movement measured")
    if m.get("black_frames"):
        fails.append(f"black frames: {m['black_frames']}")
    if m.get("unplanned_freezes"):
        fails.append(f"unplanned frozen picture: {m['unplanned_freezes']}×")
    if (m.get("audio") or {}).get("clipping"):
        fails.append("audio clipping")
    if m.get("true_peak_dbfs") is not None and m["true_peak_dbfs"] > TRUE_PEAK:
        fails.append(f"true peak: {m['true_peak_dbfs']}")
    if m.get("unexpected_silence"):
        fails.append("unexpected silence")
    technical = "failed" if fails else ("unverified" if unmeasured else "passed")
    status = {"failed": "limited", "unverified": "unverified", "passed": "ok"}[technical]
    return {"technical": technical, "status": status, "creative": "awaiting owner review",
            "violations": fails, "unmeasured": unmeasured}


def sync_facts(details: dict) -> dict | None:
    """The compact sync result of one rendered edit for reel_facts: it travels with the approval
    into data/state.json, so V3 and V4 Reels can be compared later. Numbers and fixed labels
    only (no file names, clips or links). None = nothing was measured for this edit."""
    m = (details.get("v3") or {}).get("validation") or {}
    if not m:
        return None
    engine = details.get("sync_engine") or {}
    ver = m.get("verdict") or {}
    share = m.get("motion_unmeasurable_share")
    dropped: dict[str, int] = {}
    for d in engine.get("dropped") or []:
        dropped[d["stage"]] = dropped.get(d["stage"], 0) + 1
    structure = details.get("song_structure") or {}
    marks = [c["error_ms"] for c in structure.get("protected_cuts") or []]
    kinds: dict[str, int] = {}
    for e in structure.get("events") or []:
        name = e["type"] + (" (uncertain)" if e.get("uncertain") else "")
        kinds[name] = kinds.get(name, 0) + 1
    zoom = details.get("beat_zoom") or {}
    return {
        **({"beat_zoom": {k: zoom.get(k) for k in ("planned", "measured", "within_80ms", "median_abs_ms")}} if zoom else {}),
        "structure": {"events": kinds, "protected_cuts": len(marks), "measured": sum(m is not None for m in marks),
                      "within_one_frame": sum(m is not None and abs(m) <= 1000 / 24 + 0.5 for m in marks)}
        if structure else None,
        "engine": engine.get("version", "v3"),
        "cut_within_80ms": m.get("cut_sync_within_80ms"), "cut_median_ms": m.get("cut_sync_median_abs_ms"),
        "cut_coverage": m.get("cut_measurement_coverage"),
        "motion_within_80ms": m.get("motion_sync_within_80ms"), "motion_median_ms": m.get("motion_sync_median_abs_ms"),
        "motion_coverage": None if share is None else round(1 - share, 3),
        "motion_planned": m.get("motion_events_planned"), "motion_measured": m.get("motion_events_measured"),
        "motion_dropped": dropped, "median_ms": m.get("median_sync_error_ms"),
        "technical": ver.get("technical"), "violations": list(ver.get("violations") or []),
        "unmeasured": list(ver.get("unmeasured") or []),
    }
