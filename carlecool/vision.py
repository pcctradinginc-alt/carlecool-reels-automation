"""Creative Engine V3: CPU image analysis for match cuts and the first frame (OpenCV + NumPy).

grab()         one decoded frame (RGB, small) of a video at a time
descriptor()   what a match cut compares: dominant shape (Hu moments of the largest contour),
               a circle (Hough), the brightness centroid, mean colour (Lab a/b), edge orientation
similarity()   0..1 between two descriptors (1 = same shape at the same place in the same colour)
first_frame()  the measurable properties of an opening frame (sharpness, contrast, brightness,
               subject clarity) — no claim about faces or expressions beyond what is measured

Pixels only: no file name or keyword ever counts as a visual match.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np

W, H = 72, 128  # 9:16, enough for shape and colour, ~0.1 s per decode


def grab(path: str | Path, t: float, w: int = W, h: int = H) -> np.ndarray | None:
    """The frame at `t` s, centre-cropped to 9:16 and scaled to w×h (RGB uint8)."""
    vf = f"scale=-2:{h * 2},crop='min(iw,ih*9/16)':ih,scale={w}:{h}:flags=area"
    try:
        out = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{max(0.0, t):.3f}", "-i", str(path),
                              "-frames:v", "1", "-vf", vf, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                             capture_output=True, timeout=60).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    if len(out) < w * h * 3:
        return None
    return np.frombuffer(out[:w * h * 3], dtype=np.uint8).reshape(h, w, 3)


def frames(path: str | Path, start: float, count: int, fps: float, w: int = W, h: int = H) -> list[np.ndarray]:
    """`count` consecutive frames from `start` at the video's own rate resampled to `fps`."""
    vf = f"fps={fps},scale=-2:{h * 2},crop='min(iw,ih*9/16)':ih,scale={w}:{h}:flags=area"
    try:
        out = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{max(0.0, start):.3f}", "-i", str(path),
                              "-frames:v", str(count), "-vf", vf, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                             capture_output=True, timeout=120).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    size = w * h * 3
    return [np.frombuffer(out[i * size:(i + 1) * size], dtype=np.uint8).reshape(h, w, 3)
            for i in range(len(out) // size)]


def _gray(rgb: np.ndarray) -> np.ndarray:
    return (rgb[..., 0] * 0.299 + rgb[..., 1] * 0.587 + rgb[..., 2] * 0.114).astype(np.uint8)


def descriptor(rgb: np.ndarray) -> dict:
    import cv2
    g = _gray(rgb)
    h, w = g.shape
    blur = cv2.GaussianBlur(g, (5, 5), 0)
    _, mask = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    # the subject is the minority phase of the Otsu split
    if mask.mean() > 127:
        mask = 255 - mask
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    hu, area, box = None, 0.0, None
    if contours:
        c = max(contours, key=cv2.contourArea)
        area = float(cv2.contourArea(c)) / (w * h)
        if area > 0.01:
            m = cv2.moments(c)
            raw = cv2.HuMoments(m).flatten()
            hu = (-np.sign(raw) * np.log10(np.abs(raw) + 1e-30))[:4]
            x, y, bw, bh = cv2.boundingRect(c)
            box = ((x + bw / 2) / w, (y + bh / 2) / h, bw / w, bh / h)
    circles = cv2.HoughCircles(blur, cv2.HOUGH_GRADIENT, dp=1.2, minDist=w, param1=90, param2=22,
                               minRadius=int(w * 0.15), maxRadius=int(w * 0.6))
    circle = None
    if circles is not None and len(circles[0]):
        cx, cy, r = circles[0][0]
        circle = (float(cx) / w, float(cy) / h, float(r) / w)
    yy, xx = np.mgrid[0:h, 0:w]
    wsum = g.astype(float).sum() + 1e-6
    centroid = (float((xx * g).sum() / wsum / w), float((yy * g).sum() / wsum / h))
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB).reshape(-1, 3).astype(float)
    colour = (float(lab[:, 1].mean()), float(lab[:, 2].mean()), float(lab[:, 0].mean()))
    gx, gy = cv2.Sobel(g, cv2.CV_32F, 1, 0), cv2.Sobel(g, cv2.CV_32F, 0, 1)
    ang = (np.degrees(np.arctan2(gy, gx)) % 180).ravel()
    mag = np.hypot(gx, gy).ravel()
    hist = np.histogram(ang, bins=8, range=(0, 180), weights=mag)[0]
    hist = hist / (hist.sum() + 1e-6)
    return {"hu": None if hu is None else hu.tolist(), "area": round(area, 4), "box": box, "circle": circle,
            "centroid": centroid, "colour": colour, "orient": hist.tolist()}


def similarity(a: dict, b: dict) -> float:
    """0..1. Shape and position dominate; colour and edge orientation support."""
    parts, weights = [], []
    if a.get("hu") and b.get("hu"):
        d = float(np.abs(np.asarray(a["hu"]) - np.asarray(b["hu"])).sum())
        parts.append(float(np.exp(-d / 2.0)))
        weights.append(0.25)
        if a.get("box") and b.get("box"):
            pa, pb = np.asarray(a["box"]), np.asarray(b["box"])
            parts.append(float(max(0.0, 1.0 - np.abs(pa - pb).sum() / 0.8)))
            weights.append(0.2)
    if a.get("circle") and b.get("circle"):
        ca, cb = np.asarray(a["circle"]), np.asarray(b["circle"])
        parts.append(float(max(0.0, 1.0 - np.abs(ca - cb).sum() / 0.5)))
        weights.append(0.3)
    elif a.get("circle") or b.get("circle"):
        parts.append(0.0)
        weights.append(0.15)
    ca, cb = np.asarray(a["centroid"]), np.asarray(b["centroid"])
    parts.append(float(max(0.0, 1.0 - np.abs(ca - cb).sum() / 0.4)))
    weights.append(0.1)
    la, lb = np.asarray(a["colour"]), np.asarray(b["colour"])
    parts.append(float(max(0.0, 1.0 - np.linalg.norm(la[:2] - lb[:2]) / 40.0 - abs(la[2] - lb[2]) / 255.0)))
    weights.append(0.1)
    oa, ob = np.asarray(a["orient"]), np.asarray(b["orient"])
    parts.append(float(np.minimum(oa, ob).sum()))
    weights.append(0.1)
    return round(float(np.dot(parts, weights) / sum(weights)), 4)


def first_frame(rgb: np.ndarray) -> dict:
    """Measured properties of a frame (0..1 each, higher = better for an opening)."""
    import cv2
    g = _gray(rgb).astype(np.float32)
    lap = float(cv2.Laplacian(g, cv2.CV_32F).var())
    sharp = min(1.0, lap / 400.0)
    contrast = min(1.0, float(g.std()) / 64.0)
    mean = float(g.mean())
    bright = max(0.0, 1.0 - abs(mean - 115.0) / 115.0)
    d = descriptor(rgb)
    # a clear subject: one dominant contour of 5–60 % of the frame, or a strong circle
    area = d["area"]
    subject = 1.0 if d["circle"] else max(0.0, min(1.0, area / 0.05) if area < 0.05 else
                                          (1.0 if area <= 0.6 else max(0.0, 1.0 - (area - 0.6) / 0.4)))
    return {"sharpness": round(sharp, 3), "contrast": round(contrast, 3), "brightness": round(bright, 3),
            "subject": round(subject, 3), "mean_luma": round(mean, 1), "black": mean < 16.0}
