"""Creative Engine V3: visual sampling techniques, planned on the storyboard and rendered by
FFmpeg in render.py (per-shot filters). Which duo may use which technique: v3 editing_grammar.

stutter       a short movement fragment repeats on the music's subdivision (beat, ½, ¼), starting
              on a beat; only where the fragment really moves (motion timeline above the clip's
              median) — no musical AND visual basis, no stutter
reverse       a steady, directional movement runs backwards (formats.steadiness)
freeze        the picture holds on a musical pause (a beat whose energy falls clearly below the
              excerpt's median) to the end of the shot
split_screen  from a beat on, the frame splits into two 9:8 bands: the shot's own clip on top,
              a second clip of the Reel below, both in motion
match_cut     the order of free shots is changed so consecutive shots share shape / position /
              colour, measured on decoded frames (vision.similarity), never on names

Every plan carries its musical reason; render.py verifies the rendered result (verify_*).
recursive_zoom and collage are named in v3.TECHNIQUES but not built yet: plan() reports them
as "not implemented" when a duo asks for them, it never pretends.
"""
from __future__ import annotations

import statistics

import numpy as np

IMPLEMENTED = ("stutter", "reverse", "freeze", "split_screen", "match_cut")
MATCH_MIN = 0.62          # a cut counts as a match cut from this similarity on
STUTTER_REPEATS = 3       # at most 1 + 3 plays of the fragment; at least 1 + 1 (what fits in the shot)
MIN_FRAGMENT_FRAMES = 4
FREEZE_MAX_S = 0.8
PAUSE_RATIO = 0.55        # beat energy below 55 % of the median = a musical pause
REVERSE_MAX_S = 2.5
STEADY_MIN = 0.9


def _beats_in(beats, a, b):
    return [t for t in beats if a <= t <= b]


def subdivision(bpm: float, fps: int) -> float:
    """Fragment length: half a beat, or a whole beat when half a beat is under 4 frames."""
    beat = 60.0 / max(40.0, float(bpm or 120.0))
    half = beat / 2
    return half if half * fps >= MIN_FRAGMENT_FRAMES else beat


def pauses(features) -> list[float]:
    beats = [float(b) for b in (getattr(features, "beats", ()) or ())]
    energy = [float(e) for e in (getattr(features, "beat_energy", ()) or ())]
    if len(energy) < 4 or len(energy) != len(beats):
        return []
    med = statistics.median(energy)
    return [b for b, e in zip(beats, energy) if med > 0 and e < PAUSE_RATIO * med]


def plan(storyboard, features, timelines: dict, source_durations, techniques, *, fps: int,
         locked: set[int] = frozenset(), max_share: float = 0.5, force: str | None = None,
         anchors: dict[int, float] | None = None, no_freeze: set[int] = frozenset()) -> dict:
    """{"effects": {slot: effect}, "skipped": {technique: reason}}. `force`: a twist that must get
    one effect of that kind if the material allows it (counted inside the budget).
    `anchors` {slot: output time}: shots whose movement impulse was put on the music. A stutter
    there starts AT the impulse (the impulse stays on its accent and repeats on the
    subdivision), a freeze and a split only after it; a reverse never.
    `no_freeze`: the climax. Owner, 22 Dec: never a frozen picture in the strongest moment."""
    anchors = dict(anchors or {})
    from .formats import starts as _starts, steadiness
    n = len(storyboard)
    out: dict[int, dict] = {}
    skipped: dict[str, str] = {}
    wanted = [t for t in techniques if t not in ("match_cut",)]
    for t in wanted:
        if t not in IMPLEMENTED:
            skipped[t] = "not implemented in this version"
    budget = max(1 if (wanted or force) else 0, int(max_share * n))
    st = _starts(storyboard)
    beats = [float(b) for b in (getattr(features, "beats", ()) or ())]
    bpm = float(getattr(features, "bpm", 120.0) or 120.0)
    free = [i for i in range(1, n - 1) if i not in locked]
    order = list(dict.fromkeys(([force] if force else []) + [t for t in ("stutter", "freeze", "reverse", "split_screen")
                                                                   if t in wanted]))
    quiet = pauses(features)
    for tech in order:
        placed = False
        why: dict[str, int] = {}

        def no(reason):
            why[reason] = why.get(reason, 0) + 1
        if len(out) >= budget:
            no("effect budget used")
        for i in free:
            if i in out or len(out) >= budget:
                continue
            sh = storyboard[i]
            a, b = st[i], st[i] + sh.duration
            tl = timelines.get(sh.source_index)
            anchor = anchors.get(i)
            if tech == "stutter":
                frag = subdivision(bpm, fps)
                on = [t for t in _beats_in(beats, a + 0.04, b - frag * 2 - 0.04)]
                if anchor is not None:
                    on = [anchor] if a <= anchor <= b - frag * 2 else []
                if not on:
                    no("no beat with room for the repeats")
                    continue
                if tl is None or len(tl) < 4:
                    no("no motion timeline")
                    continue
                k = int(round((on[0] - a) * fps))
                src_t = sh.source_offset + k / fps
                from .look import TIMELINE_FPS
                lo = int(src_t * TIMELINE_FPS)
                hi = max(lo + 1, int((src_t + frag) * TIMELINE_FPS))
                seg = np.asarray(tl[lo:hi], dtype=float)
                if anchor is None and (seg.size == 0 or seg.max() <= float(np.median(tl))):
                    no("no movement in the fragment")  # an anchored impulse is movement by definition
                    continue
                room = b - on[0]
                repeats = max(1, min(STUTTER_REPEATS, int(room / frag + 1e-6) - 1))
                out[i] = {"kind": "stutter", "start_frame": k, "size": int(round(frag * fps)),
                          "repeats": repeats, "beat_s": round(on[0], 3), "fragment_s": round(frag, 3),
                          "reason": f"fragment of {frag * 1000:.0f} ms repeated from the beat at {on[0]:.2f} s"}
            elif tech == "freeze":
                if i in no_freeze:
                    no("climax stays in motion")
                    continue
                p = [t for t in quiet if a + 0.3 <= t <= b - 0.1 and b - t <= FREEZE_MAX_S
                     and (anchor is None or t > anchor + 0.1)]
                if not p:
                    no("no musical pause in the shot")
                    continue
                k = int(round((p[0] - a) * fps))
                out[i] = {"kind": "freeze", "hold_from_frame": k, "pause_s": round(p[0], 3),
                          "reason": f"musical pause at {p[0]:.2f} s (beat energy below {int(PAUSE_RATIO * 100)} % of median)"}
            elif tech == "reverse":
                if anchor is not None:
                    no("movement is on the music")
                    continue
                if sh.duration > REVERSE_MAX_S or tl is None or steadiness(tl) < STEADY_MIN:
                    no("movement not steady enough" if tl is not None else "no motion timeline")
                    continue
                out[i] = {"kind": "reverse", "reason": f"steady directional movement (steadiness {steadiness(tl):.2f})"}
            elif tech == "split_screen":
                partner = next((storyboard[j] for j in range(n) if abs(j - i) >= 2
                                and storyboard[j].source_index != sh.source_index
                                and source_durations[storyboard[j].source_index] >= sh.duration + 0.2), None)
                on = [t for t in _beats_in(beats, a + 0.2, b - 0.4) if anchor is None or t > anchor + 0.1]
                if partner is None or not on:
                    no("no second clip" if partner is None else "no beat for the split")
                    continue
                out[i] = {"kind": "split_screen", "partner": partner.source_index,
                          "partner_offset": round(min(partner.source_offset,
                                                      source_durations[partner.source_index] - sh.duration - 0.1), 3),
                          "split_at_s": round(on[0] - a, 3), "beat_s": round(on[0], 3),
                          "reason": f"second picture enters on the beat at {on[0]:.2f} s"}
            if i in out:
                placed = True
                break
        if not placed and tech not in skipped:
            skipped[tech] = ("no shot with the musical and visual basis: "
                             + ", ".join(f"{k} ×{v}" for k, v in sorted(why.items(), key=lambda kv: -kv[1]))
                             if why else "no free shot (loop seam / format slots)")
    return {"effects": out, "skipped": skipped}


def filters(effect: dict, fps: int, frames: int, width: int, height: int) -> list[str]:
    """FFmpeg filters for the shot's chain, appended after fps=<fps> (frame-exact)."""
    kind = effect["kind"]
    if kind == "stutter":
        return [f"loop=loop={effect['repeats']}:size={effect['size']}:start={effect['start_frame']}",
                f"setpts=N/{fps}/TB"]
    if kind == "reverse":
        return [f"trim=end_frame={frames}", "reverse", f"setpts=N/{fps}/TB"]
    if kind == "freeze":
        k = max(1, min(frames - 1, int(effect["hold_from_frame"])))
        return [f"trim=end_frame={k}", f"tpad=stop_mode=clone:stop={frames - k}", f"setpts=N/{fps}/TB"]
    return []


def split_overlays(effect: dict, source, partner_source, shot_offset: float, fps: int, width: int,
                   height: int, grade: list[str]) -> list[tuple[list[str], str, str]]:
    """Two overlay inputs (top: own clip band, bottom: partner band) from the split beat on."""
    band = height // 2
    t = float(effect["split_at_s"])
    prep = (f"scale={width}:{band}:force_original_aspect_ratio=increase:flags=lanczos,crop={width}:{band},"
            f"fps={fps},setsar=1" + ("," + ",".join(grade) if grade else ""))
    return [(["-ss", f"{shot_offset:.3f}", "-i", str(source)], prep,
             f"overlay=0:0:enable='gte(t,{t:.4f})'"),
            (["-ss", f"{float(effect['partner_offset']):.3f}", "-i", str(partner_source)], prep,
             f"overlay=0:{band}:enable='gte(t,{t:.4f})'")]


# ------------------------------------------------------------------ match cuts

def match_order(storyboard, videos, source_durations, *, locked: set[int] = frozenset(), rounds: int = 2,
                grab=None, describe=None, compare=None):
    """Swap free shots so consecutive shots look alike at the cut (decoded frames). Returns
    (storyboard, [(cut index, similarity)], descriptors cache). Durations stay with their slot."""
    from .cinematic import Shot
    from . import vision
    grab = grab or vision.grab
    describe = describe or vision.descriptor
    compare = compare or vision.similarity
    n = len(storyboard)
    cache: dict = {}

    def desc(sh, at_end: bool):
        t = sh.source_offset + (sh.duration - 0.04 if at_end else 0.02)
        key = (sh.source_index, round(t, 2))
        if key not in cache:
            frame = grab(videos[sh.source_index], t)
            cache[key] = None if frame is None else describe(frame)
        return cache[key]

    def score(board, i):
        if board[i].source_index == board[i + 1].source_index:
            return 0.0  # two moments of one clip: a jump cut, not a match cut
        a, b = desc(board[i], True), desc(board[i + 1], False)
        return 0.0 if a is None or b is None else compare(a, b)

    board = list(storyboard)
    free = [i for i in range(1, n - 1) if i not in locked]
    for _ in range(rounds):
        improved = False
        for x in free:
            for y in free:
                if y <= x:
                    continue
                trial = list(board)
                for p, q in ((x, y), (y, x)):
                    src = board[q]
                    room = max(0.0, source_durations[src.source_index] - board[p].duration)
                    trial[p] = Shot(src.source_index, round(min(src.source_offset, room), 4), board[p].duration)
                if any(trial[i].source_index == trial[i + 1].source_index for i in range(n - 1)):
                    continue
                touched = sorted({c for s in (x, y) for c in (s - 1, s) if 0 <= c < n - 1})
                before = sum(score(board, c) for c in touched)
                after = sum(score(trial, c) for c in touched)
                if after > before + 0.05:
                    board, improved = trial, True
        if not improved:
            break
    pairs = [(i, score(board, i)) for i in range(n - 1)]
    return board, [(i, s) for i, s in pairs if s >= MATCH_MIN]


def measure_matches(path, cut_times: list[float], fps: int) -> list[dict]:
    """Similarity across each cut of the FINISHED Reel (last frame before, first frame after)."""
    from . import vision
    out = []
    for t in cut_times:
        a = vision.grab(path, max(0.0, t - 1.0 / fps))
        b = vision.grab(path, t + 0.25 / fps)
        if a is None or b is None:
            out.append({"cut_s": round(t, 3), "similarity": None})
            continue
        out.append({"cut_s": round(t, 3), "similarity": vision.similarity(vision.descriptor(a), vision.descriptor(b))})
    return out


# ------------------------------------------------------------------ verification on the rendered shot

def verify(effect: dict, part_frames: list[np.ndarray], fps: int) -> dict:
    """Did the effect really render? Checked on the shot's decoded frames."""
    f = [x.astype(np.float32) for x in part_frames]
    kind = effect["kind"]
    if len(f) < 3:
        return {"verified": None, "why": "shot not decodable"}

    def diff(i, j):
        return float(np.abs(f[i] - f[j]).mean())
    if kind == "stutter":
        k, s = int(effect["start_frame"]), int(effect["size"])
        pairs = [(k + d, k + s + d) for d in range(s) if k + s + d < len(f)]
        if not pairs:
            return {"verified": None, "why": "fragment outside the shot"}
        rep = statistics.median(diff(i, j) for i, j in pairs)
        ref = statistics.median(diff(i, i + 1) for i in range(len(f) - 1)) + 1e-3
        return {"verified": rep < 0.5 * ref or rep < 1.0, "repeat_diff": round(rep, 2), "frame_diff": round(ref, 2)}
    if kind == "freeze":
        k = int(effect["hold_from_frame"])
        held = [diff(i, i + 1) for i in range(k, len(f) - 1)]
        return {"verified": bool(held) and max(held) < 1.0, "held_frames": len(held) + 1}
    if kind == "reverse":
        return {"verified": None, "why": "checked against the source in render.verify_reverse"}
    if kind == "split_screen":
        t = int(round(float(effect["split_at_s"]) * fps))
        if t >= len(f):
            return {"verified": None, "why": "split after the shot end"}
        h = f[t].shape[0] // 2
        seam = float(np.abs(f[t][h - 1] - f[t][h]).mean())
        inner = float(np.abs(f[t][h // 2] - f[t][h // 2 + 1]).mean()) + 1e-3
        return {"verified": seam > 2 * inner, "seam_jump": round(seam, 2)}
    return {"verified": None}


def global_shift(frames_: list[np.ndarray]) -> float:
    """Mean horizontal+vertical phase-correlation shift between neighbouring frames (signed sum)."""
    import cv2
    g = [cv2.cvtColor(x, cv2.COLOR_RGB2GRAY).astype(np.float32) for x in frames_]
    shifts = []
    for a, b in zip(g, g[1:]):
        (dx, dy), _ = cv2.phaseCorrelate(a, b)
        shifts.append(dx + dy)
    return float(np.mean(shifts)) if shifts else 0.0
