"""Sync V4, phase 3: what moves in a clip, and when — measured once, at the full frame rate.

One record per clip file:

    {"v": 3, "sha256": …, "duration": s, "fps": container rate, "real_fps": rate without repeated
     frames, "slowmo": how often the clip can be slowed at 24 fps without repeated frames,
     "impulses": [{"t", "strength", "confidence"}, …], "calm": [[from, to], …], "cuts": [t, …],
     "fit": "hit" | "flow" | "hold", "fits": {"hit": 0–1, "flow": 0–1, "hold": 0–1}}

The measurement is optical flow, not picture difference. Look at real clips first (23 Dec): the
strongest picture differences were missed cuts, dropped frames and a score board; a punch, a jump
or a turn runs over several frames. So

  * speed = how fast the subject moves against the camera, in picture heights per second (the
    same number for 24 and 60 fps);
  * an impulse is a moment of highest speed that stands clearly above the time around it;
  * a picture that no movement explains (the flow cannot turn one frame into the next) is a cut.

The check of the finished Reel uses the same detector (impulses), so nothing is planned that could
not be measured there. A clip without a clear impulse has an empty list; nothing is guessed.

Private clips: the records live in the private repository, separate from the immutable index and
bound to clip id + SHA-256 (docs/sync-v4.md). A record for other bytes is never used.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
from functools import lru_cache
from pathlib import Path

import numpy as np

VERSION = 3
SIZE = (96, 168)
MAX_SECONDS = 60.0          # longer stock clips: the first minute
REEL_FPS = 24.0
CUT_ERROR = 0.3             # part of the picture's contrast that no movement explains: 50 archive
CUT_LONE = 3.0              # clips: cuts 0.35–1.07, movement nearly always below 0.2; and alone
CUT_SURE = 0.6              # … or this much, however restless the picture around it is (montage)
CUT_AREA = 0.35             # and it changes this much of what the picture shows; one thing that jumps does not
CUT_MARGIN_S = 0.12
SMOOTH_S = 0.04             # speed curve: noise of single frames
MIN_SPEED = 0.35            # picture heights per second at the peak
MIN_RISE = 0.5              # the peak loses at least half of its speed on both sides …
SIDE_S = 0.5                # … within this time
MIN_ABOVE = 1.5             # and lies this far above the median of the time around it
MAX_WIDTH_S = 0.35          # width at three quarters of the height: a slow swell has no moment
CALM_SPEED = 0.12
CALM_MIN_S = 1.0


def decode(path: Path, seconds: float = MAX_SECONDS):
    """(frames, times) of the whole clip, small and grey, with the clip's own timestamps."""
    w, h = SIZE
    p = subprocess.run(["ffmpeg", "-hide_banner", "-t", f"{seconds:.2f}", "-i", str(path), "-an", "-vf",
                        f"scale={w}:{h},gblur=sigma=2,format=gray,showinfo", "-fps_mode", "passthrough",
                        "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, timeout=300)
    times = [float(x) for x in re.findall(r"pts_time:\s*(-?[\d.]+)", p.stderr.decode("utf-8", "replace"))]
    n = min(len(times), len(p.stdout) // (w * h))
    return np.frombuffer(p.stdout[:n * w * h], dtype=np.uint8).reshape(n, h, w), np.array(times[:n])


def fresh_frames(frames, between: bool = False) -> np.ndarray:
    """False for a repeated frame (24 fps material in a 60 fps file): hardly any change while the
    frames around it do change. A still picture has no repeated frames.
    `between` (finished Reel): only where the picture changes within two frames before AND after —
    the slow start of a movement is no repeated frame."""
    step = np.abs(np.diff(frames.astype(np.float32), axis=0)).mean(axis=(1, 2))
    out = np.ones(len(frames), dtype=bool)
    for i, value in enumerate(step):
        usual = float(np.percentile(step[max(0, i - 7):i + 8], 90))
        out[i + 1] = usual < 1.0 or value >= 0.15 * usual      # below 1 grey level: coding noise only
        if between and not out[i + 1]:
            sides = (step[max(0, i - 2):i], step[i + 1:i + 3])
            out[i + 1] = any(not len(s) or value >= 0.15 * float(s.max()) for s in sides)
    return out


def motion(frames, times, ways: list | None = None):
    """(middle of each step, subject speed in heights / s, unexplained change, unexplained area). `ways` collects the
    direction (right, down) the moving part takes against the camera in each step, in heights / s."""
    import cv2
    h, w = frames.shape[1:]
    g = frames.astype(np.float32)
    # brightness and contrast of every frame alike: light changes are no movement
    g = (g - g.mean(axis=(1, 2), keepdims=True)) / (g.std(axis=(1, 2), keepdims=True) + 4.0)
    g = np.clip(g * 40 + 128, 0, 255).astype(np.uint8)
    flow = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_FAST)
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    speed, error, area = (np.zeros(len(g) - 1) for _ in range(3))
    for i, (a, b) in enumerate(zip(g, g[1:])):
        v = flow.calc(b, a, None)
        camera = np.median(v.reshape(-1, 2), axis=0)
        fast = np.hypot(v[..., 0] - camera[0], v[..., 1] - camera[1])
        speed[i] = np.percentile(fast, 90) / h
        if ways is not None:
            ways.append((v[fast >= speed[i] * h].mean(axis=0) - camera) / h / max(1e-3, float(times[i + 1] - times[i])))
        moved = cv2.remap(a, xs + v[..., 0], ys + v[..., 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        rest = np.abs(moved.astype(np.float32) - b)[4:-4, 4:-4] / 40
        # empty (black or even) parts say nothing: compare with the part that shows something
        shown = (np.abs(a.astype(np.float32) - np.median(a)) > 5) | (np.abs(b.astype(np.float32) - np.median(b)) > 5)
        shown = shown[4:-4, 4:-4] | (rest > 0.25)
        error[i], area[i] = rest.mean(), (rest > 0.25).sum() / max(1, shown.sum())
    return (times[1:] + times[:-1]) / 2, speed / np.maximum(np.diff(times), 1e-3), error, area


def find_cuts(mid, error, area) -> list[float]:
    out = []
    for i in np.flatnonzero((error >= CUT_ERROR) & (area >= CUT_AREA)):
        around = np.r_[error[max(0, i - 6):i], error[i + 1:i + 7]]
        if len(around) and (error[i] >= CUT_SURE or error[i] >= CUT_LONE * float(np.median(around))) and error[i] >= error[max(0, i - 2):i + 3].max():
            out.append(round(float(mid[i]), 3))
    return out


def smooth(mid, speed, cuts=()) -> np.ndarray:
    """Speed curve without single-frame noise; the jump at a cut is not speed."""
    if not len(mid):
        return speed
    ok = np.array([not any(abs(m - c) < 0.05 for c in cuts) for m in mid])
    clean = speed if ok.all() or not ok.any() else np.interp(mid, mid[ok], speed[ok])
    weight = np.exp(-0.5 * ((mid[:, None] - mid[None, :]) / SMOOTH_S) ** 2)
    return weight @ clean / weight.sum(axis=1)


def impulses(mid, curve, cuts=(), error=None) -> list[dict]:
    """Clear moments of highest speed. `error`: where no movement explains the picture (flashes,
    montage), the speed is no measurement and nothing is reported."""
    out = []
    for i in range(1, len(mid) - 1):
        top = float(curve[i])
        if top < MIN_SPEED or top < curve[i - 1] or top <= curve[i + 1]:
            continue
        lo = max([c for c in cuts if c <= mid[i]] or [-1.0])
        hi = min([c for c in cuts if c > mid[i]] or [1e9])
        if mid[i] - lo < CUT_MARGIN_S or hi - mid[i] < CUT_MARGIN_S:
            continue
        left = np.flatnonzero((mid >= max(lo, mid[i] - SIDE_S)) & (mid < mid[i]))
        right = np.flatnonzero((mid <= min(hi, mid[i] + SIDE_S)) & (mid > mid[i]))
        if len(left) < 2 or len(right) < 2 or max(curve[left].max(), curve[right].max()) > top:
            continue
        if error is not None and float(error[np.abs(mid - mid[i]) <= 0.1].mean()) >= CUT_ERROR:
            continue
        rise = 1 - max(float(curve[left].min()), float(curve[right].min())) / top
        around = np.r_[left, right]
        above = top / max(1e-6, float(np.median(curve[around])))
        a = b = i
        while a > 0 and curve[a - 1] >= 0.75 * top:
            a -= 1
        while b < len(mid) - 1 and curve[b + 1] >= 0.75 * top:
            b += 1
        if rise < MIN_RISE or above < MIN_ABOVE or mid[b] - mid[a] > MAX_WIDTH_S:
            continue
        # vertex of the parabola through the three highest points: finer than the frame grid
        y0, y1, y2 = curve[i - 1:i + 2]
        shift = 0.5 * (y0 - y2) / (y0 - 2 * y1 + y2) if y0 - 2 * y1 + y2 < 0 else 0.0
        at = mid[i] + shift * (mid[i + 1] - mid[i - 1]) / 2
        out.append({"t": round(float(at), 4), "strength": round(min(1.0, top / 2.0), 2),
                    "confidence": round(0.4 + 0.3 * min(1.0, (rise - MIN_RISE) / 0.35)
                                        + 0.3 * min(1.0, (above - MIN_ABOVE) / 2.0), 2)})
    return out


EVENT_SPEED = 0.3           # picture heights per second on the moving side of a stop or a start
EVENT_CHANGE = 0.35         # the still side has at most this share of that speed
EVENT_TURN = -0.5           # cosine between the way before and after: at least 120 degrees
EVENT_GAP_S = 0.3


def events(mid, curve, ways, cuts=(), error=None) -> list[dict]:
    """What a dancer does besides the fast strokes (`impulses`): [{"t", "kind", "strength"}] with
    "land" (a way down ends: a jump, a foot on the floor), "stop", "start" and "turn" (the way reverses: a swing, the top
    of a jump, a change of direction). One moment is one event, the clearest one counts."""
    ways, found = np.asarray(ways, dtype=float).reshape(-1, 2), []
    for i in range(2, len(mid) - 2):
        if any(abs(c - mid[i]) < 0.25 for c in cuts):
            continue
        a = (mid >= mid[i] - 0.21) & (mid < mid[i] - 0.02)
        b = (mid > mid[i] + 0.02) & (mid <= mid[i] + 0.21)
        if a.sum() < 3 or b.sum() < 3 or (error is not None and float(error[a | b].mean()) >= CUT_ERROR):
            continue
        before, after = float(curve[a].mean()), float(curve[b].mean())
        top, low = max(before, after), min(before, after)
        one, two = ways[a].mean(axis=0), ways[b].mean(axis=0)
        kind = None
        if top >= EVENT_SPEED and low <= EVENT_CHANGE * top:
            kind = "start" if after > before else "land" if one[1] > 0.7 * float(np.hypot(*one)) else "stop"
            clear = 1 - low / top
        elif low >= 0.5 * EVENT_SPEED and top >= EVENT_SPEED:
            straight = min(float(np.hypot(*one)) / before, float(np.hypot(*two)) / after)
            cosine = float(one @ two) / max(1e-6, float(np.hypot(*one)) * float(np.hypot(*two)))
            if cosine <= EVENT_TURN and straight >= 0.4:
                kind, clear = "turn", -cosine * straight
        if kind:
            found.append({"t": round(float(mid[i]), 4), "kind": kind, "strength": round(min(1.0, top) * min(1.0, clear), 2)})
    out: list[dict] = []
    for e in sorted(found, key=lambda e: -e["strength"]):
        if all(abs(e["t"] - o["t"]) >= EVENT_GAP_S for o in out):
            out.append(e)
    return sorted(out, key=lambda e: e["t"])


def _runs(flags, times, shortest: float) -> list[list[float]]:
    out, start = [], None
    for i, on in enumerate(list(flags) + [False]):
        if on and start is None:
            start = i
        elif not on and start is not None:
            a, b = float(times[start]), float(times[min(i, len(times) - 1)])
            if b - a >= shortest:
                out.append([round(a, 2), round(b, 2)])
            start = None
    return out


def analyse(frames, times) -> dict:
    """The measured part of a record, from decoded frames."""
    if len(frames) < 6:
        raise ValueError("No frames")
    span = float(times[-1] - times[0])
    duration = span + float(np.median(np.diff(times)))
    fps = (len(frames) - 1) / max(1e-6, span)
    keep = fresh_frames(frames)
    share = float(keep.mean())
    if share >= 0.92:                       # single dropped frames are no lower frame rate
        keep, share = np.ones(len(frames), dtype=bool), 1.0
    times = times - times[0]
    mid, speed, error, area = motion(frames[keep], times[keep])
    # a cut is seen when the new picture appears, however long the old one was repeated
    cuts = find_cuts(times[keep][1:] - float(np.median(np.diff(times))) / 2, error, area)
    curve = smooth(mid, speed, cuts)
    found = impulses(mid, curve, cuts, error)
    calm = _runs(curve < CALM_SPEED, mid, CALM_MIN_S)
    quiet = min(1.0, sum(b - a for a, b in calm) / duration)
    best = max((i["confidence"] * (0.6 + 0.4 * i["strength"]) for i in found), default=0.0)
    fit = "hit" if best >= 0.45 else ("hold" if quiet >= 0.6 else "flow")
    return {"duration": round(duration, 3), "fps": round(fps, 2), "real_fps": round(fps * share, 2),
            "slowmo": round(max(1.0, fps * share / REEL_FPS), 2), "impulses": found, "calm": calm,
            "cuts": cuts, "speed": round(float(np.median(curve)), 3), "fit": fit,
            "fits": {"hit": round(best, 2), "hold": round(quiet, 2),
                     "flow": round((1.0 - quiet) * (1.0 - 0.5 * best), 2)}}


def file_sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def measure(path: Path) -> dict:
    """The record of one file."""
    return {"v": VERSION, "sha256": file_sha(path), **analyse(*decode(Path(path)))}


def valid(record, sha256: str | None = None) -> bool:
    return (isinstance(record, dict) and record.get("v") == VERSION and record.get("fit") in ("hit", "flow", "hold")
            and isinstance(record.get("impulses"), list) and (sha256 is None or record.get("sha256") == sha256))


KNOWN: dict[str, dict] = {}     # SHA-256 → record: private records of this run and measured files


def register(records) -> None:
    for r in records:
        if valid(r):
            KNOWN[r["sha256"]] = r


def for_file(path: Path) -> dict | None:
    """Record of this file: stored, measured earlier in this run, or measured now."""
    sha = file_sha(path)
    if sha not in KNOWN:
        try:
            KNOWN[sha] = measure(path)
        except (OSError, ValueError, ImportError, subprocess.SubprocessError) as exc:
            print("Clip motion not measured:", type(exc).__name__)
            return None
    return KNOWN[sha]


@lru_cache(maxsize=64)
def _at_reel_rate(path: str):
    frames, times = decode(Path(path))
    if len(frames) < 6:
        return None
    times = times - times[0]
    ticks = np.arange(0.0, float(times[-1]) + 1e-6, 1 / REEL_FPS)
    right = np.clip(np.searchsorted(times, ticks), 1, len(times) - 1)
    near = np.where(ticks - times[right - 1] <= times[right] - ticks, right - 1, right)
    ways: list = []
    mid, speed, error, _ = motion(frames[near], ticks, ways)
    return mid, speed, error, np.array(ways)


def happenings(path) -> list[dict]:
    """The events (landing, stop, start, turn) of a whole clip at the Reel's 24 frames."""
    data = _at_reel_rate(str(path))
    if data is None:
        return []
    mid, speed, error, ways = data
    cuts = (for_file(Path(path)) or {}).get("cuts") or ()
    return events(mid, smooth(mid, speed, cuts), ways, cuts, error)


def shown(path, offset: float, length: float) -> list[dict]:
    """Impulses still clear when only this window is shown, at the Reel's 24 frames: a movement at
    60 fps can blur or shift there, and next to a cut the calm before it is missing. Times are
    times in the clip."""
    data = _at_reel_rate(str(path))
    if data is None:
        return []
    mid, speed, error, _ = data
    inside = (mid >= offset) & (mid <= offset + length)
    if inside.sum() < 5:
        return []
    half = 0.5 / REEL_FPS
    return impulses(mid[inside], smooth(mid[inside], speed[inside]), [offset - half, offset + length - half], error[inside])


@lru_cache(maxsize=32)
def _frames(path: str):
    frames, times = decode(Path(path))
    return (frames, times - times[0]) if len(frames) >= 6 else None


@lru_cache(maxsize=4096)
def preview(path: str, offset: float, length: float, speed: float = 1.0) -> tuple[dict, ...]:
    """The impulses of exactly the frames the Reel will show for this window (render.py: -ss, tempo,
    fps=24:start_time=0). Which frames a 30 or 60 fps clip loses depends on the offset, and with
    them the moment of the movement. `lead`: how far the peak stands above every other movement
    within SIDE_S — a rival nearly as fast could overtake it once grade and grain are on it."""
    data = _frames(path)
    if data is None:
        return ()
    frames, times = data
    usable = np.flatnonzero(times >= offset - 5e-4)
    count = int(round(length * REEL_FPS))
    if len(usable) < 5 or count < 6:
        return ()
    slot = np.floor((times[usable] - offset) / speed * REEL_FPS + 0.5).astype(int)
    pick = usable[np.clip(np.searchsorted(slot, np.arange(count), side="right") - 1, 0, None)]
    shown_at = np.arange(count) / REEL_FPS
    fresh = np.r_[True, np.diff(pick) > 0]
    mid, rate, error, _ = motion(frames[pick][fresh], shown_at[fresh])
    half = 0.5 / REEL_FPS
    curve = smooth(mid, rate)
    out = []
    for i in impulses(mid, curve, [-half, length - half], error):
        rivals = curve[(np.abs(mid - i["t"]) > 0.1) & (np.abs(mid - i["t"]) <= SIDE_S)]
        peaks = [float(c) for a, c, b in zip(rivals, rivals[1:], rivals[2:]) if c >= a and c >= b]
        out.append(dict(i, lead=round(1 - max(peaks, default=0.0) / float(curve[np.argmin(np.abs(mid - i["t"]))]), 2)))
    return tuple(out)


# ---- private store: motion/<digest>.json, each batch written once
def put_batch(client, bucket, records: dict) -> str | None:
    """Write one batch of records; the name is its content, so a repeat changes nothing."""
    from .scene_store import ID, PREFIX, read_json
    if not records:
        return None
    if any(not ID.fullmatch(cid) or not valid(r) for cid, r in records.items()):
        raise ValueError("Invalid motion record")
    body = json.dumps({"version": VERSION, "clips": records}, sort_keys=True, separators=(",", ":")).encode()
    key = f"{PREFIX}motion/v{VERSION}-{hashlib.sha256(body).hexdigest()[:32]}.json"
    client.put_object(Bucket=bucket, Key=key, Body=body, ContentType="application/json")
    if read_json(client, bucket, key).get("clips", {}).keys() != records.keys():
        raise RuntimeError("Motion batch verification failed")
    return key


def load_all(client, bucket, clips: dict) -> dict:
    """{clip id: record} for the clips of the catalogue; records of other bytes are left out."""
    from . import scene_bundle
    listed = [obj for obj in scene_bundle.listing(client, bucket, "motion/")
              if re.search(rf"/motion/v{VERSION}-[0-9a-f]{{32}}\.json$", obj["Key"])]
    out = {}
    for batch in scene_bundle.read_all(client, bucket, listed):
        for cid, record in (batch.get("clips") or {}).items():
            if cid in clips and valid(record, clips[cid].get("sha256")):
                out[cid] = record
    return out
