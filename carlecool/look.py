"""Style-specific editing language, decided per shot from the music (see style.LOOKS).

* Lana: soft dissolves into quiet passages (never on the hook: the drop stays a hard cut
  on the beat), subtle slow motion on quiet shots (only from ≥ 29 fps sources, so frames
  are never duplicated), warm light leaks at the start of some shots.
* Rubin: hard restrained cuts, a punch-in (closer framing) on the loudest passages, a
  slight per-shot exposure variation like real film stock.

Dissolve timing: the transition STARTS on the cut (on the beat) and lasts `dissolve` s;
the outgoing shot is rendered that much longer, so the total length is unchanged.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
import re
import subprocess

DEFAULT_ENERGY = 0.55  # no beat data: treat as a medium passage


def shot_energy(features, start: float, duration: float) -> float:
    beats = list(getattr(features, "beats", ()) or ())
    energy = list(getattr(features, "beat_energy", ()) or ())
    values = [float(e) for t, e in zip(beats, energy) if start - 1e-3 <= float(t) < start + duration]
    if not values and beats and energy:
        nearest = min(range(min(len(beats), len(energy))), key=lambda i: abs(float(beats[i]) - start))
        values = [float(energy[nearest])]
    return sum(values) / len(values) if values else DEFAULT_ENERGY


def reel_is_bw(seed: str, share: float) -> bool:
    """Whole-Reel black and white for `share` of the Reels (stable per run key)."""
    byte = int.from_bytes(hashlib.sha256(f"{seed}|bw-reel".encode()).digest()[:2], "big") / 65535
    return share >= 1.0 or byte < share  # V2: NOIR WATER is black and white in every Reel


def plan_look(look: dict | None, features, starts: list[float], durations: list[float],
              seed: str = "", mono: list[bool | None] | None = None,
              slowable: list[bool] | None = None) -> list[dict]:
    """Per shot: dissolve_in (s), slowmo factor, leak, punch_in, brightness offset.

    Creative Director System V2: `slowmo_share` [lo, hi] and `bw_share_range` [lo, hi] are
    screen-time shares the plan reaches (quietest shots slowed first; black and white on the
    shots chosen by the run seed, counting sources that are already black and white —
    `mono`). Without them the legacy thresholds apply unchanged. `slowable` (14 Dec): shots
    whose source has the extra frames for real slow motion (≥ 29 fps) get it first — a 24/25 fps
    source is never slowed (no duplicated frames), so the share would otherwise stay unreached."""
    n = len(starts)
    plan = [{"dissolve_in": 0.0, "slowmo": 1.0, "leak": False, "punch_in": False, "brightness": 0.0,
             "bw": False} for _ in range(n)]
    if not look or n == 0:
        return plan
    hook = float(getattr(features, "hook_at", 0.0) or 0.0)
    absolute = [shot_energy(features, s, d) for s, d in zip(starts, durations)]
    # Reel excerpts sit around the hook, so absolute energy is high almost everywhere;
    # "quiet" and "peak" are therefore relative to this Reel (rank 0 = quietest shot).
    order = sorted(range(n), key=lambda k: (absolute[k], k))
    rank = [0.0] * n
    for pos, k in enumerate(order):
        rank[k] = pos / max(1, n - 1)
    for i in range(n):
        e = min(absolute[i], rank[i])
        dissolve = float(look.get("dissolve") or 0.0)
        if (i > 0 and dissolve > 0 and e < float(look.get("dissolve_below") or 0)
                and abs(starts[i] - hook) > 0.1
                and durations[i] >= 2 * dissolve and durations[i - 1] >= 2 * dissolve):
            plan[i]["dissolve_in"] = dissolve
        if (float(look.get("slowmo") or 1.0) > 1.0 and not look.get("slowmo_share")
                and e < float(look.get("slowmo_below") or 0)):
            plan[i]["slowmo"] = float(look["slowmo"])
        threshold = look.get("punch_in_above")
        if threshold is not None and rank[i] >= float(threshold) and 0 < i < n - 1:
            plan[i]["punch_in"] = True
        jitter = float(look.get("exposure_jitter") or 0.0)
        if jitter:
            byte = hashlib.sha256(f"{seed}|{i}".encode()).digest()[0]
            plan[i]["brightness"] = round((byte / 255.0 * 2 - 1) * jitter, 4)
        if (look.get("light_leaks") and i % max(2, int(look.get("leak_every") or 3)) == 1
                and not (look.get("leak_inside") and i == n - 1)):
            plan[i]["leak"] = True
    # Black and white (owner, 27 Nov: "entweder schwarzweiß oder farbe"): never mixed
    # inside one Reel. The style's B/W share of the reference images becomes the share of
    # Reels that are completely black and white; all others stay completely in colour.
    total = sum(durations) or 1.0
    if look.get("slowmo_share") and float(look.get("slowmo") or 1.0) > 1.0 and n > 2:
        lo, hi = (float(x) for x in look["slowmo_share"])
        target = (lo + hi) / 2 * total
        got = 0.0
        can = list(slowable or [True] * n) + [True] * n
        for k in sorted(range(1, n - 1), key=lambda k: (not can[k], min(absolute[k], rank[k]), k)):
            if got >= target or got + durations[k] > hi * total + 1e-6:
                continue
            plan[k]["slowmo"] = float(look["slowmo"])
            got += durations[k]
    rng = look.get("bw_share_range")
    if rng and float(rng[1]) > 0 and n > 1:
        lo, hi = float(rng[0]), float(rng[1])
        mono = list(mono or [None] * n) + [None] * n
        have = sum(d for d, m in zip(durations, mono) if m)
        target = max(lo, min(hi, (lo + hi) / 2)) * total
        order = sorted(range(1, n - 1), key=lambda k: hashlib.sha256(f"{seed}|bw|{k}".encode()).hexdigest())
        for k in order:
            if have >= target or mono[k] or have + durations[k] > hi * total + 1e-6:
                continue
            plan[k].update(bw=True, leak=False, bw_contrast=float(look.get("bw_contrast") or 1.08))
            have += durations[k]
    share = float(look.get("bw_share") or 0.0) or (0.2 if look.get("bw_shots") else 0.0)
    if share > 0 and not rng and reel_is_bw(seed, share):
        for i in range(n):
            plan[i].update(bw=True, leak=False, bw_contrast=float(look.get("bw_contrast") or 1.08))
    # The bookends form the loop seam (see seal_loop): keep them untouched, real-time.
    for i in {0, n - 1}:
        plan[i].update(slowmo=1.0, leak=False, punch_in=False, brightness=0.0)
    return plan


def probe_fps(path: Path) -> float:
    """Source frame rate (0.0 if unknown); ffprobe when present, else FFmpeg's stream line."""
    try:
        p = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                            "stream=avg_frame_rate,r_frame_rate", "-of", "csv=p=0", str(path)],
                           capture_output=True, text=True, timeout=30)
        for token in p.stdout.replace("\n", ",").split(","):
            if "/" in token:
                num, den = token.split("/", 1)
                if float(den or 0) > 0 and float(num) > 0:
                    return float(num) / float(den)
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    try:
        p = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(path)], capture_output=True, text=True, timeout=30)
        match = re.search(r"(\d+(?:\.\d+)?) fps", p.stderr)
        return float(match.group(1)) if match else 0.0
    except (OSError, subprocess.SubprocessError):
        return 0.0


def distinct_fps(path: Path, start: float, seconds: float) -> float:
    """Different pictures per second in this window. Half of the archive's 60 fps files hold 24-30 real
    pictures with repeats in between (24 Dec: 289 of 585); slowed down they stutter."""
    from .clip_motion import decode, fresh_frames
    try:
        frames, times = decode(Path(path))
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0.0
    if len(frames) < 6:
        return 0.0
    times = times - times[0]
    inside = (times >= start - 1e-3) & (times <= start + seconds + 1e-3)
    if inside.sum() < 6:
        return 0.0
    share = float(fresh_frames(frames)[inside].mean())
    span = float(times[inside][-1] - times[inside][0]) or 1e-3
    # single dropped frames are no lower frame rate (as in clip_motion)
    return (int(inside.sum()) - 1) / span * (1.0 if share >= 0.92 else share)


def slowmo_factor(wanted: float, src_fps: float, fps: int) -> float:
    """Slow down only as far as the source's extra frames allow (no duplicated frames)."""
    if wanted <= 1.0 or src_fps < 29:
        return 1.0
    return round(min(wanted, src_fps / fps), 3)


def make_light_leak(width: int, height: int, dest: Path, colours=()) -> Path | None:
    """Warm amber/rose glow from the upper corner, alpha ≤ ~0.4 (Pillow; None if missing). `colours` (#rrggbb, from the
    source outwards): a softer leak of a theme with its own palette."""
    try:
        from PIL import Image
        import numpy as np
    except ImportError:
        return None
    w, h = max(2, width // 4), max(2, height // 4)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    d = np.sqrt(((xx - w * 0.92) / (w * 0.9)) ** 2 + ((yy - h * 0.08) / (h * 0.55)) ** 2)
    alpha = np.clip(1.0 - d, 0, 1) ** 1.6 * 0.42
    mix = np.clip(yy / h * 1.6, 0, 1)[..., None]
    amber, rose = np.array([255, 170, 80], np.float32), np.array([255, 110, 120], np.float32)
    rgb = amber * (1 - mix) + rose * mix
    if colours:
        own = np.array([[int(c[k:k + 2], 16) for k in (1, 3, 5)] for c in colours], np.float32)
        rgb = np.stack([np.interp(d, np.linspace(0.1, 0.8, len(own)), own[:, k]) for k in range(3)], axis=-1)
        alpha = alpha * 0.8
    rgba = np.dstack([rgb, alpha[..., None] * 255]).astype(np.uint8)
    dest.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(rgba, "RGBA").resize((width, height), Image.BICUBIC).save(dest)
    return dest


def film_gate_on(look: dict | None, seed: str) -> bool:
    """Owner, 8 Dec (Lana demo reel): Super 8 film-gate frame on about `film_gate_share` of Reels."""
    share = float((look or {}).get("film_gate_share") or 0)
    if share <= 0:
        return False
    import hashlib
    return int(hashlib.sha1(f"gate|{seed}".encode()).hexdigest()[:8], 16) / 0xFFFFFFFF < share


def make_film_gate(width: int, height: int, dest: Path) -> Path | None:
    """Black projector-gate mask: a rounded, soft-edged window with a gentle inner vignette
    (alpha 0 in the middle, 255 outside the window). Pillow + numpy; None if missing."""
    try:
        from PIL import Image
        import numpy as np
    except ImportError:
        return None
    w, h = max(8, width // 2), max(8, height // 2)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    mx, my = w * 0.06, h * 0.075          # black margin around the window
    r = w * 0.07                          # corner radius
    hw, hh = w / 2 - mx - r, h / 2 - my - r
    qx = np.maximum(np.abs(xx - w / 2) - hw, 0)
    qy = np.maximum(np.abs(yy - h / 2) - hh, 0)
    dist = np.sqrt(qx ** 2 + qy ** 2) - r  # < 0 inside the rounded window
    soft = w * 0.018
    edge = np.clip((dist + soft) / (2 * soft), 0, 1)          # soft gate edge
    nx, ny = (xx - w / 2) / (w / 2), (yy - h / 2) / (h / 2)
    vignette = np.clip((nx ** 2 + ny ** 2 - 0.45) / 1.2, 0, 1) * 0.45
    alpha = np.maximum(edge, vignette)
    rgba = np.dstack([np.zeros((h, w, 3), np.float32), alpha[..., None] * 255]).astype(np.uint8)
    dest.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(rgba, "RGBA").resize((width, height), Image.BICUBIC).save(dest)
    return dest


def join_graph(durations: list[float], dissolves: list[float]) -> tuple[str, str]:
    """filter_complex joining N parts: xfade where dissolves[i] > 0 (into part i), else concat.

    Part i is expected to be durations[i] + dissolves[i+1] long. Returns (graph, out label).
    """
    n = len(durations)
    lines = [f"[{i}:v]settb=AVTB,setpts=PTS-STARTPTS,fps=24,settb=1/24,setsar=1,format=yuv420p[p{i}]" for i in range(n)]
    cur, pos = "p0", float(durations[0])
    for i in range(1, n):
        out = f"j{i}"
        if dissolves[i] > 0:
            lines.append(f"[{cur}][p{i}]xfade=transition=fade:duration={dissolves[i]:.3f}:offset={pos:.3f}[{out}]")
        else:
            lines.append(f"[{cur}][p{i}]concat=n=2:v=1:a=0,settb=1/24[{out}]")  # same timebase for a later xfade
        cur, pos = out, pos + float(durations[i])
    lines.append(f"[{cur}]format=yuv420p[joined]")  # xfade may hand out 4:4:4
    return ";".join(lines), "joined"


def motion_score(path: Path, *, seconds: float = 8.0, size: tuple[int, int] = (48, 84)) -> float:
    """Mean absolute frame difference (0–255) of a tiny greyscale preview; −1 if unknown."""
    import numpy as np
    w, h = size
    try:
        p = subprocess.run(["ffmpeg", "-v", "error", "-t", f"{seconds:.1f}", "-i", str(path), "-vf",
                            f"fps=6,scale={w}:{h},format=gray", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                           capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return -1.0
    count = len(p.stdout) // (w * h)
    if count < 3:
        return -1.0
    frames = np.frombuffer(p.stdout[:count * w * h], dtype=np.uint8).reshape(count, h, w).astype(np.float32)
    return float(np.mean(np.abs(np.diff(frames, axis=0))))


def match_motion(shots, energies: list[float], motion: list[float], source_durations: list[float],
                 locked: set[int]):
    """Give the loudest passages the most moving clips and the quiet ones the calm clips.

    Only re-pairs sources among the unlocked interior shots (bookends and signature shots
    stay); never puts the same source in two adjacent shots; offsets are re-derived so
    each source still advances through its footage.
    """
    from .cinematic import Shot
    free = [i for i in range(len(shots)) if i not in locked]
    if len(free) < 2 or any(m < 0 for m in (motion[shots[i].source_index] for i in free)):
        return list(shots)
    pool = sorted((shots[i].source_index for i in free), key=lambda src: -motion[src])
    order = sorted(free, key=lambda i: -energies[i])
    assigned: dict[int, int] = {}
    for i in order:
        neighbours = {shots[j].source_index for j in (i - 1, i + 1) if j in locked and 0 <= j < len(shots)}
        neighbours |= {assigned[j] for j in (i - 1, i + 1) if j in assigned}
        pick = next((k for k, src in enumerate(pool) if src not in neighbours), 0)
        assigned[i] = pool.pop(pick)
    out = list(shots)
    used: dict[int, float] = {}
    for i in range(len(out)):
        src = assigned.get(i, out[i].source_index)
        length = out[i].duration
        if i in assigned:
            room = max(0.0, source_durations[src] - length)
            offset = used.get(src, 0.0)
            offset = offset if offset <= room else 0.0
            out[i] = Shot(src, round(offset, 3), length)
        used[src] = out[i].source_offset + max(0.5, length)
    return out


def frame_exact(shots, total_frames: int, fps: int):
    """Shot durations as whole frames that add up EXACTLY to the Reel length.

    Rounding each shot separately lost up to a few frames (video 95 ms shorter than the
    audio in a 31.6 s test), which shows as a freeze at the loop point.
    """
    from .cinematic import Shot
    edges, t = [0], 0.0
    for shot in shots[:-1]:
        t += shot.duration
        edges.append(min(total_frames - (len(shots) - len(edges)), max(edges[-1] + 1, round(t * fps))))
    edges.append(total_frames)
    return [Shot(s.source_index, s.source_offset, (b - a) / fps) for s, a, b in zip(shots, edges, edges[1:])]


def seal_loop(shots, source_durations: list[float]):
    """Last shot = the footage directly BEFORE the first shot (same clip).

    When TikTok/Instagram jump from the end back to 0:00 the motion simply continues:
    no visible cut at the loop point. Returns (shots, sealed).
    """
    from .cinematic import Shot
    if len(shots) < 3:
        return list(shots), False
    first, last = shots[0], shots[-1]
    # The storyboard may have moved the closing shot to another clip (bookend clip used
    # up); the loop needs the opening clip there, unless it would sit next to itself.
    if first.source_index != last.source_index and shots[-2].source_index == first.source_index:
        # Reel #112 ("loop jumps at the restart"): move that opener shot earlier instead of
        # giving up the seamless loop — swap it with an interior shot of another clip.
        shots = _move_opener_off_penultimate(list(shots), source_durations)
        if shots[-2].source_index == first.source_index:
            print("Loop seam: not sealed (the opening clip is needed right before the end)")
            return list(shots), False
    dur = source_durations[first.source_index]
    if dur < first.duration + last.duration + 0.05:
        print(f"Loop seam: not sealed (opening clip {dur:.1f}s < {first.duration + last.duration:.1f}s needed)")
        return list(shots), False
    start = min(max(first.source_offset, last.duration), dur - first.duration)
    out = list(shots)
    out[0] = Shot(first.source_index, round(start, 4), first.duration)
    out[-1] = Shot(first.source_index, round(start - last.duration, 4), last.duration)
    return out, True


def _move_opener_off_penultimate(shots, source_durations):
    """Swap the second-to-last shot (opening clip) with the latest interior shot of another
    clip whose footage fits both lengths, without placing a clip next to itself."""
    from .cinematic import Shot
    n = len(shots)
    opener = shots[0].source_index
    pen = shots[n - 2]
    for j in range(n - 3, 1, -1):
        other = shots[j]
        if other.source_index == opener:
            continue
        a = Shot(opener, pen.source_offset, other.duration)         # opener moves to slot j
        b = Shot(other.source_index, other.source_offset, pen.duration)  # other moves to n-2
        if a.source_offset + a.duration > source_durations[opener] + 1e-6:
            a = Shot(opener, max(0.0, source_durations[opener] - a.duration), a.duration)
        if b.source_offset + b.duration > source_durations[b.source_index] + 1e-6:
            b = Shot(b.source_index, max(0.0, source_durations[b.source_index] - b.duration), b.duration)
        if a.duration > source_durations[opener] or b.duration > source_durations[b.source_index]:
            continue
        trial = list(shots)
        trial[j], trial[n - 2] = a, b
        idx = [s.source_index for s in trial]
        if any(x == y for x, y in zip(idx, idx[1:])) or idx[n - 2] == idx[n - 1] and idx[n - 1] == opener:
            continue
        return trial
    return shots


def strongest_opening(pool: list[int], motion: list[float], dims: list[tuple[int, int]],
                      durations: list[float], *, min_seconds: float = 6.0,
                      style_fit: dict[int, float] | None = None, prefer_motion: bool = False) -> int | None:
    """Opening clip: lively, sharp, well matched to the cover — and long enough to also
    close the loop (seal_loop takes the footage just before the opening shot).

    `pool` is in cover-ranking order (best match first). With style-gate scores:
    40 % style fit + 30 % motion + 15 % cover + 15 % sharpness (a lively clip that misses
    the style, like "Street in Mexico City", must not open). Without: 45/35/20 as before.
    """
    usable = [i for i in pool if durations[i] >= min_seconds] or list(pool)
    if not usable:
        return None
    if style_fit and all(i in style_fit for i in usable) and len(usable) > 2:
        # Reel #46 opened on a modern "Speedboat": lively and sharp, but far from the owner's
        # references. Only the best-fitting third (at least 2) may open the Reel.
        keep = max(2, len(usable) // 3)
        best = set(sorted(usable, key=lambda i: style_fit[i], reverse=True)[:keep])
        usable = [i for i in usable if i in best]
    if len(usable) == 1:
        return usable[0]

    def ranks(values: list[float]) -> dict[int, float]:
        order = sorted(range(len(usable)), key=lambda k: values[k])
        return {usable[k]: pos / (len(usable) - 1) for pos, k in enumerate(order)}

    move = ranks([max(0.0, motion[i]) for i in usable])
    cover = {i: 1 - pos / (len(usable) - 1) for pos, i in enumerate(usable)}
    sharp = ranks([float(min(dims[i][0], dims[i][1] * 9 / 16) if dims[i][0] > dims[i][1] else dims[i][0])
                   for i in usable])
    if style_fit and all(i in style_fit for i in usable):
        fit = ranks([style_fit[i] for i in usable])
        w = (0.3, 0.5, 0.1, 0.1) if prefer_motion else (0.4, 0.3, 0.15, 0.15)  # hook strategy "motion"
        return max(usable, key=lambda i: (w[0] * fit[i] + w[1] * move[i] + w[2] * cover[i] + w[3] * sharp[i],
                                          -usable.index(i)))
    return max(usable, key=lambda i: (0.45 * move[i] + 0.35 * cover[i] + 0.2 * sharp[i], -usable.index(i)))


TIMELINE_FPS = 6


def impulse_time(index: int, fps: float = None) -> float:
    """Audit 16 Dec: ONE time for a movement impulse, used by every sync method.

    timeline[i] is the change between sampled frames i and i + 1, so the impulse lies
    between i / fps and (i + 1) / fps: its unbiased estimate is the middle. (align_motion used
    i / fps and align_action (i + 1) / fps — the same impulse landed 1.000 s vs 1.167 s,
    four frames apart at 24 fps.) refine_impulse then finds the exact frame."""
    return (index + 0.5) / (fps or TIMELINE_FPS)


def residual_motion(frames, *, normalise: bool = True):
    """Subject movement between consecutive grey frames (n, h, w) → (n - 1,).

    Audit 16 Dec: plain frame differences also rise for camera pans, fast zooms and light
    changes. Each frame is normalised (mean / contrast: light changes cancel), the global
    shift between the two frames is estimated by phase correlation and compensated (pans and
    tilts cancel), and only what still differs — the moving subject — is measured."""
    import numpy as np
    f = np.asarray(frames, dtype=np.float32)
    if len(f) < 2:
        return np.zeros(0, dtype=np.float32)
    if normalise:
        mu = f.mean(axis=(1, 2), keepdims=True)
        sd = f.std(axis=(1, 2), keepdims=True) + 1e-3
        f = (f - mu) / sd
    h, w = f.shape[1:]
    my, mx = max(1, h // 8), max(1, w // 8)
    win = np.outer(np.hanning(h), np.hanning(w)).astype(np.float32)
    spec = np.fft.rfft2(f * win)
    out = np.empty(len(f) - 1, dtype=np.float32)
    for i in range(len(f) - 1):
        cross = spec[i + 1] * np.conj(spec[i])
        corr = np.fft.irfft2(cross / (np.abs(cross) + 1e-6), s=(h, w))
        dy, dx = np.unravel_index(int(np.argmax(corr)), corr.shape)
        dy = dy - h if dy > h // 2 else dy
        dx = dx - w if dx > w // 2 else dx
        dy, dx = int(np.clip(dy, -my, my)), int(np.clip(dx, -mx, mx))
        moved = np.roll(f[i], (dy, dx), axis=(0, 1))
        a = moved[my:h - my, mx:w - mx]
        b = f[i + 1][my:h - my, mx:w - mx]
        out[i] = float(np.abs(b - a).mean())
    return out * 16.0 if normalise else out  # ≈ the grey-level scale of the former plain difference


def motion_timeline(path: Path, *, size: tuple[int, int] = (48, 84)):
    """Subject movement per frame step at 6 fps over the whole clip (numpy array)."""
    import numpy as np
    w, h = size
    try:
        p = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vf",
                            f"fps={TIMELINE_FPS},scale={w}:{h},format=gray", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                           capture_output=True, timeout=120)
    except (OSError, subprocess.SubprocessError):
        return None
    count = len(p.stdout) // (w * h)
    if count < 3:
        return None
    frames = np.frombuffer(p.stdout[:count * w * h], dtype=np.uint8).reshape(count, h, w).astype(np.float32)
    return residual_motion(frames)


REFINE_BEFORE, REFINE_AFTER = 0.3, 0.3
# Evidence an impulse needs (independent audit, 15 Dec 2026: argmax picked a "movement" from a
# grey still and from a steady pan). Residual motion is in units of the frame's own contrast.
MIN_CONTRAST = 3.0        # grey levels of std: below this the picture has no structure to move
MIN_IMPULSE = 0.08        # absolute residual movement of the peak
MIN_PROMINENCE = 4.0      # peak above the window's median, in robust noise units (MAD) ...
MIN_RATIO = 2.0           # ... and at least twice the window's median (rendered step print / grain
                          # gives a periodic background; smoke audit 15 Dec)
MAX_RIVAL = 0.6           # another peak ≥ 60 % of the best, > 2 frames away → ambiguous
MAX_RETURN = 0.5          # picture back to the earlier frame two frames later → a flash, not movement


def impulse_evidence(frames, times) -> dict:
    """Is there ONE clear movement impulse in these frames? {"t": seconds | None, "why": ...}.

    `times` are the decoded frame timestamps; the impulse lies between frame i and i+1 (their
    midpoint). Rejected: no structure (still / uniform), too weak, not prominent above the
    window's own noise, two comparable peaks (ambiguous), or a picture that returns to the
    earlier frame (flash / flicker)."""
    import numpy as np
    f = np.asarray(frames, dtype=np.float32)
    if len(f) < 4 or len(times) != len(f):
        return {"t": None, "why": "too few frames"}
    if float(f.std(axis=(1, 2)).mean()) < MIN_CONTRAST:
        return {"t": None, "why": "no picture structure"}
    m = residual_motion(f)
    b = int(np.argmax(m))
    peak = float(m[b])
    if peak < MIN_IMPULSE:
        return {"t": None, "why": f"movement too weak ({peak:.3f})"}
    med = float(np.median(m))
    mad = 1.4826 * float(np.median(np.abs(m - med))) + 1e-3
    if (peak - med) / mad < MIN_PROMINENCE or peak < MIN_RATIO * med:
        return {"t": None, "why": f"not prominent ({(peak - med) / mad:.1f} MAD, {peak / max(med, 1e-6):.1f}× median)"}
    far = [float(v) for i, v in enumerate(m) if abs(i - b) > 2]
    if far and max(far) >= MAX_RIVAL * peak:
        return {"t": None, "why": "ambiguous: a second comparable peak"}
    for a, c in ((b - 1, b + 1), (b, b + 2)):
        if 0 <= a and c < len(f):
            back = float(residual_motion(f[[a, c]])[0])
            if back < MAX_RETURN * peak:
                return {"t": None, "why": "picture returns (flash / flicker)"}
    return {"t": round(float(times[b] + times[b + 1]) / 2, 4), "why": "clear impulse",
            "strength": round(peak, 3), "prominence_mad": round((peak - med) / mad, 1)}


def refine_impulse(path: Path, around: float, *, size: tuple[int, int] = (96, 168),
                   lo: float | None = None, hi: float | None = None) -> float | None:
    """The impulse near `around` (seconds) at the clip's FULL frame rate, from the DECODED
    frame timestamps (audit 16 Dec: 6 fps alone is a 167 ms grid). lo / hi keep the search
    inside one shot (a cut is not a movement). None when the window cannot be decoded or
    holds no clear impulse (impulse_evidence) — never a guessed time."""
    import re
    import numpy as np
    w, h = size
    start = max(0.0, around - REFINE_BEFORE, lo if lo is not None else 0.0)
    end = around + REFINE_AFTER if hi is None else min(around + REFINE_AFTER, hi)
    if end - start < 0.1:
        return None
    try:
        # -ss / -to on the INPUT with -copyts: showinfo prints the source's own timestamps
        p = subprocess.run(["ffmpeg", "-hide_banner", "-copyts", "-ss", f"{start:.3f}", "-to", f"{end:.3f}",
                            # a light blur: film grain differs every frame and would read as movement
                            "-i", str(path), "-vf", f"scale={w}:{h},gblur=sigma=2,format=gray,showinfo",
                            "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    count = len(p.stdout) // (w * h)
    times = [float(x) for x in re.findall(r"pts_time:\s*(-?[\d.]+)", p.stderr.decode("utf-8", "replace"))]
    if count < 4 or len(times) < count:
        return None
    frames = np.frombuffer(p.stdout[:count * w * h], dtype=np.uint8).reshape(count, h, w)
    return impulse_evidence(frames, times[:count])["t"]


def most_active(shots, timelines: dict, source_durations: list[float], locked: set[int]):
    """Move each free shot's offset to the window of its clip with the most movement
    (mean frame change over the shot length). Each source keeps distinct windows: a later
    shot of the same clip never re-uses footage an earlier shot already showed."""
    import numpy as np
    from .cinematic import Shot
    out = list(shots)
    taken: dict[int, list[tuple[float, float]]] = {}
    for i, sh in enumerate(shots):
        if i in locked:
            taken.setdefault(sh.source_index, []).append((sh.source_offset, sh.source_offset + sh.duration))
    for i, sh in enumerate(shots):
        tl = timelines.get(sh.source_index)
        room = source_durations[sh.source_index] - sh.duration
        if i in locked or tl is None or len(tl) < 4 or room <= 0.3:
            continue
        width = max(1, int(round(sh.duration * TIMELINE_FPS)))
        csum = np.concatenate([[0.0], np.cumsum(tl)])
        best, best_off = -1.0, sh.source_offset
        for start in range(0, max(1, len(tl) - width + 1)):
            off = start / TIMELINE_FPS
            if off > room:
                break
            if any(off < b and off + sh.duration > a for a, b in taken.get(sh.source_index, ())):
                continue
            score = (csum[min(len(tl), start + width)] - csum[start]) / width
            if score > best:
                best, best_off = score, off
        out[i] = Shot(sh.source_index, round(best_off, 3), sh.duration)
        taken.setdefault(sh.source_index, []).append((best_off, best_off + sh.duration))
    return out


def align_motion(shots, kicks: list[float], timelines: dict, source_durations: list[float],
                 locked: set[int], *, gain: float = 1.5):
    """Owner, 28 Nov: a movement impulse in the picture (a landing, a turn, a wave) lands on a
    kick. For each free shot with a kick inside, the source offset is moved so the strongest
    movement peak of the clip falls on that kick — only when the peak clearly stands out."""
    import numpy as np
    from .cinematic import Shot
    out, t = list(shots), 0.0
    for i, sh in enumerate(shots):
        start, end = t, t + sh.duration
        t = end
        tl = timelines.get(sh.source_index)
        inside = [k - start for k in kicks if start + 0.15 < k < end - 0.1]
        if i in locked or tl is None or not inside or len(tl) < 4:
            continue
        rel = inside[0]
        room = source_durations[sh.source_index] - sh.duration
        if room <= 0.2:
            continue
        peak_idx = int(np.argmax(tl))
        if tl[peak_idx] < gain * float(np.median(tl) + 1e-6):
            continue
        peak_t = impulse_time(peak_idx)
        offset = min(max(0.0, peak_t - rel), room)
        if abs((offset + rel) - peak_t) < 0.2:
            out[i] = Shot(sh.source_index, round(offset, 3), sh.duration)
    return out
