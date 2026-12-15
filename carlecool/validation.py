"""Creative Engine V3: audiovisual validation of the FINISHED MP4 (decoded again, never the plan).

Measured: duration, A/V start and end, effective frame rate, the real cut positions, black
frames, unplanned frozen frames, loudness, true peak / clipping, unexpected silence, the loop
(audio length against the musical phrase, picture seam), and — from render.measure_sync —
the real distance of each movement impulse to its music accent.

Rules (audit brief, section 17):
  * a planned cut that is not found in the picture (dissolve, measured match cut) is
    "unmeasurable", never a hit;
  * a cut the plan put off the grid on purpose (> 120 ms from any music event) is reported
    as intentional, not as an error;
  * every threshold comes from the duo's v3 quality_gate; a Reel that misses one is marked
    "limited" with the reasons (the mail shows them), never silently passed.
"""
from __future__ import annotations

import json
import re
import statistics
import subprocess
from pathlib import Path

import numpy as np

SMALL_W, SMALL_H = 36, 64
WINDOWS_MS = (40, 80, 120)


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
            motion_required: bool = False) -> dict:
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

    # ---- cuts: planned vs found in the picture, then against the music
    found = detect_cuts(frames, fps)
    cut_errors, intentional, unmeasured, matched = [], 0, 0, 0
    for k, c in enumerate(planned_cuts):
        if k in unmeasurable_cuts:
            unmeasured += 1
            continue
        near = min(found, key=lambda x: abs(x - c)) if found else None
        if near is None or abs(near - c) * 1000 > 120:
            unmeasured += 1
            continue
        matched += 1
        target = min(music_events, key=lambda e: abs(e - c)) if music_events else None
        if target is None or abs(target - c) * 1000 > 120:
            intentional += 1  # the plan put it off the grid (phrase / snap rules)
            continue
        cut_errors.append((near - target) * 1000)
    out.update({"cuts_planned": len(planned_cuts), "cuts_found_in_picture": len(found), "cuts_matched": matched,
                "cuts_unmeasurable": unmeasured, "cuts_intentionally_off_grid": intentional,
                "cuts_checked_against_music": len(cut_errors)})
    out.update(_stats(cut_errors, "cut_sync"))
    out["cut_measurement_coverage"] = round(matched / len(planned_cuts), 3) if planned_cuts else None

    # ---- movement impulses (render.measure_sync: full-frame-rate impulse search in the finished file)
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
        dup = [i for i in range(len(d)) if d[i] < 0.25 and not planned((i + 1) / fps)]
        out["duplicate_frames_unplanned"] = len(dup)
        runs, run = [], 0
        for i in range(len(d)):
            if i in set(dup):
                run += 1
            else:
                if run >= int(0.3 * fps):
                    runs.append(run)
                run = 0
        if run >= int(0.3 * fps):
            runs.append(run)
        out["unplanned_freezes"] = len(runs)
    out.update({"audio": audio_stats(path)})
    silences = [s for s in out["audio"].get("silences") or [] if 0.2 < s < (vdur or 0) - 0.5]
    out["unexpected_silence"] = bool(silences)

    # ---- loop
    loop_err = None if vdur is None else round(abs(vdur - planned_length) * 1000, 1)
    out["loop_audio_error_ms"] = loop_err
    seam_ok = loop_seam is not None and loop_seam <= 2.0
    out["loop"] = {"planned": bool(loop_planned), "rendered": bool(loop_rendered),
                   "measured": loop_seam is not None and loop_err is not None,
                   "verified": bool(loop_rendered and seam_ok and loop_err is not None and loop_err <= frame_ms + 0.5),
                   "seam_ratio": loop_seam}
    out["verdict"] = verdict(out, gate or {}, frame_ms, motion_required=motion_required)
    return out


def verdict(m: dict, gate: dict, frame_ms: float, *, motion_required: bool = False) -> dict:
    """Thresholds of the duo's quality_gate; missing measurements are listed, never passed.

    motion_required (the duo's v3 motion_sync.required): a Reel of a duo that promises picture
    on the beat is "limited" when no movement could be measured at all."""
    fails, unmeasured = [], []

    def check(key, ok, label):
        if m.get(key) is None:
            unmeasured.append(label)
        elif not ok(m[key]):
            fails.append(f"{label}: {m[key]}")
    check("cut_sync_within_80ms", lambda x: x >= gate.get("cut_within_80ms", 0.9), "cuts ±80 ms")
    check("motion_sync_within_80ms", lambda x: x >= gate.get("motion_within_80ms", 0.8), "motion ±80 ms")
    check("median_sync_error_ms", lambda x: x <= gate.get("median_abs_ms", 45), "median sync error")
    lim = gate.get("av_offset_frames", 1) * frame_ms + 0.5
    check("av_start_offset_ms", lambda x: abs(x) <= lim, "A/V start")
    check("av_end_offset_ms", lambda x: abs(x) <= lim, "A/V end")
    check("loop_audio_error_ms", lambda x: x <= gate.get("loop_audio_frames", 1) * frame_ms + 0.5, "musical loop")
    if motion_required and m.get("motion_sync_within_80ms") is None:
        fails.append("motion sync required by the duo, no movement measured")
    if m.get("black_frames"):
        fails.append(f"black frames: {m['black_frames']}")
    if m.get("unplanned_freezes"):
        fails.append(f"unplanned frozen picture: {m['unplanned_freezes']}×")
    if (m.get("audio") or {}).get("clipping"):
        fails.append("audio clipping")
    if m.get("unexpected_silence"):
        fails.append("unexpected silence")
    return {"status": "ok" if not fails else "limited", "violations": fails, "unmeasured": unmeasured}
