"""Burned-in text (subtitles, captions, signs) inside the 9:16 window — zoomed or panned away.

Owner, 15 Dec (run 49517561942, Woodkid | Tennis): the Wikimedia clip "A Night at the
Crotona Park Public Tennis Courts" carried burned-in subtitles that were readable in the Reel
("kannst du sowas künftig durch Zoom vermeiden?").

Detection, pure numpy + FFmpeg (no model, no paid service): frames of the shot's own source
range at 480 px width; a text line is a short horizontal band (3 rows to 12 % of the height)
in which many rows each hold many THIN BRIGHT STROKES with sharp edges (rising edge into a
bright run that ends again within 6 px). Stadium lights, court lines, fences and crowds give
few such strokes per row; a line of lettering gives dozens. Calibrated on the Crotona clip
(text found in 79 of 91 sampled seconds) and four text-free Commons clips used before
(Grey Cup stadium, Arab horses, viaduct time-lapse, Half Dome time-lapse: 0 of 195).

Removal, per shot, inside the window the smart crop chose:
1. text only in the lower part (top edge ≥ 0.5 of the height) → the window shrinks from the
   bottom (a zoom in, keeping the 9:16 shape and the window's centre) until the text is out;
2. text only in the upper part (bottom edge ≤ 0.3) → the same from the top;
3. otherwise the window moves sideways to a free column range, if one exists;
4. a zoom is only allowed while the crop is not upscaled beyond the framed-presentation limit;
5. when none of that works (text across the middle), the shot moves to the nearest text-free
   moment of the same clip (timeline(): the whole clip at 1 frame/s).
What still cannot be removed is reported (render stats → quality warning → review mail).
"""
from __future__ import annotations

from dataclasses import dataclass
import subprocess

import numpy as np

W, H = 480, 270
FPS = 2.0
BRIGHT = 0.72
EDGE = 0.18
STROKE_PX = 6
ROW_STROKES = 8
MIN_ROWS = 3
MAX_BAND = 0.12
MARGIN = 0.025
LOWER = 0.5
UPPER = 0.3
MIN_HEIGHT = 0.6  # never keep less than 60 % of the source height


@dataclass(frozen=True)
class Band:
    top: float     # fractions of the source height / width
    bottom: float
    left: float
    right: float


def bands(frame: np.ndarray) -> list[Band]:
    """Text lines in one greyscale frame (values 0..1, shape (h, w))."""
    h, w = frame.shape
    bright = frame > BRIGHT
    sharp = np.abs(np.diff(frame, axis=1)) > EDGE
    starts = bright[:, 1:] & ~bright[:, :-1] & sharp
    ends = ~bright[:, 1:] & bright[:, :-1] & sharp
    near = np.zeros_like(starts)
    for k in range(1, STROKE_PX + 1):
        near[:, :-k] |= ends[:, k:]
    strokes = starts & near
    per_row = strokes.sum(axis=1)
    out: list[Band] = []
    r = 0
    while r < h:
        if per_row[r] >= ROW_STROKES:
            a = r
            while r < h and per_row[r] >= ROW_STROKES - 3:
                r += 1
            if MIN_ROWS <= r - a <= MAX_BAND * h:
                cols = np.flatnonzero(strokes[a:r].any(axis=0))
                out.append(Band(a / h, r / h, cols.min() / w, (cols.max() + 1) / w))
        r += 1
    return out


def decode(path, start: float, duration: float) -> np.ndarray:
    proc = subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", f"{max(0.0, start):.3f}", "-t", f"{max(duration, 0.5):.3f}",
         "-i", str(path), "-vf", f"fps={FPS},scale={W}:{H},format=gray", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
        capture_output=True, check=True, timeout=120)
    n = len(proc.stdout) // (W * H)
    if n < 1:
        raise ValueError("no frames decoded for the text check")
    return np.frombuffer(proc.stdout[:n * W * H], dtype=np.uint8).reshape(n, H, W).astype(np.float32) / 255.0


TIMELINE_FPS = 1.0
TIMELINE_MAX_S = 300


def timeline(path) -> list[tuple[float, list[Band]]]:
    """(time, text bands) for the whole clip (first TIMELINE_MAX_S seconds), 1 frame/s."""
    proc = subprocess.run(
        ["ffmpeg", "-v", "error", "-t", str(TIMELINE_MAX_S), "-i", str(path), "-vf",
         f"fps={TIMELINE_FPS},scale={W}:{H},format=gray", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
        capture_output=True, check=True, timeout=300)
    size = W * H
    out = []
    for i in range(len(proc.stdout) // size):
        frame = np.frombuffer(proc.stdout[i * size:(i + 1) * size], dtype=np.uint8).reshape(H, W)
        out.append(((i + 0.5) / TIMELINE_FPS, bands(frame.astype(np.float32) / 255.0)))
    return out


def window(line: list[tuple[float, list[Band]]], start: float, duration: float) -> list[Band]:
    """Bands seen in [start, start + duration] (padded by half a sample on both sides)."""
    pad = 0.5 / TIMELINE_FPS
    found: list[Band] = []
    for t, bs in line:
        if start - pad <= t <= start + duration + pad:
            found += bs
    return found


def shot_bands(frames: np.ndarray) -> list[Band]:
    """Every text band seen in any sampled frame of the shot."""
    found: list[Band] = []
    for f in frames:
        found += bands(f)
    return found


@dataclass(frozen=True)
class Fix:
    action: str          # "none" | "zoom_bottom" | "zoom_top" | "shift" | "unresolved"
    height: float = 1.0  # kept fraction of the source height
    y: float = 0.0       # top of the kept part (fraction)
    x: float | None = None  # new left edge (fraction of the width) for "shift"


def plan(found: list[Band], left: float, right: float, width_frac: float, src_h: int, out_h: int,
         upscale_limit: float) -> Fix:
    """How to keep the text out of the window [left, right] (fractions of the source width;
    covers the whole pan). width_frac = the window width at full height."""
    inside = [b for b in found if b.right > left and b.left < right]
    if not inside:
        return Fix("none")
    lowest_height = max(MIN_HEIGHT, out_h / (max(1, src_h) * upscale_limit))
    top = min(b.top for b in inside)
    bottom = max(b.bottom for b in inside)
    if top >= LOWER and top - MARGIN >= lowest_height:
        return Fix("zoom_bottom", height=top - MARGIN, y=0.0)
    if bottom <= UPPER and 1 - bottom - MARGIN >= lowest_height:
        return Fix("zoom_top", height=1 - bottom - MARGIN, y=bottom + MARGIN)
    # sideways: the widest free column range that holds the window (pan collapsed to one spot)
    blocked = sorted((max(0.0, b.left - MARGIN), min(1.0, b.right + MARGIN)) for b in found)
    free, cursor = [], 0.0
    for a, z in blocked:
        if a > cursor:
            free.append((cursor, a))
        cursor = max(cursor, z)
    if cursor < 1.0:
        free.append((cursor, 1.0))
    centre = (left + right) / 2
    fits = [(a, z) for a, z in free if z - a >= width_frac]
    if fits:
        a, z = min(fits, key=lambda r: abs(min(max(centre - width_frac / 2, r[0]), r[1] - width_frac)
                                               + width_frac / 2 - centre))
        x = min(max(centre - width_frac / 2, a), z - width_frac)
        return Fix("shift", x=x)
    return Fix("unresolved")


TEXT_HEAVY = 0.35  # keyframes with unremovable text: TV hurdles clip 43 %, Crotona 70 %, four clean clips 0 %
KEYFRAMES = 40


def text_share(path) -> float | None:
    """Run 49619794737 (Sport | Running): a TV broadcast clip (lap clock, record graphics,
    sponsor bug, name inserts) had text in every window — zoom, pan and a new moment could not
    help. Screened right after the download on keyframes only (fast): the share of keyframes
    whose centre 9:16 window holds text that cannot be zoomed away. None = not measurable."""
    from .render import probe_dimensions
    try:
        src_w, src_h = probe_dimensions(path)
    except Exception:
        return None
    if src_w <= 0 or src_h <= 0:
        return None
    h = max(2, int(round(W * src_h / src_w / 2)) * 2)
    try:
        proc = subprocess.run(
            ["ffmpeg", "-v", "error", "-skip_frame", "nokey", "-i", str(path), "-vf",
             f"scale={W}:{h},format=gray", "-fps_mode", "vfr", "-frames:v", str(KEYFRAMES),
             "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, timeout=120)
    except (OSError, subprocess.SubprocessError):
        return None
    n = len(proc.stdout) // (W * h)
    if proc.returncode or n < 1:
        return None
    frames = np.frombuffer(proc.stdout[:n * W * h], dtype=np.uint8).reshape(n, h, W).astype(np.float32) / 255.0
    window = min(1.0, (h * 9 / 16) / W)
    left = (1 - window) / 2
    bad = sum(1 for f in frames
              if plan(bands(f), left, left + window, window, 10_000, 1, 1e9).action == "unresolved")
    return bad / n
