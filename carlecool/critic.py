"""Storyboard choice + independent Visual Critic (owner's plan, package D, 27 Nov).

1. Three storyboards: render.py builds three candidate edits (different clip rotations, each
   ordered by the coherence engine) and `plan_score` measures them BEFORE rendering —
   coherence of the transitions, quality of the clip windows used, strength of the opening,
   variety of shot sizes, no repeated clips. `choose` picks one. Since 27 Dec the measured
   values only take part when score_audit.py proved them on the owner's later answers;
   what he asked for himself (reject reasons, a director's minimum shares) always acts.

2. The Visual Critic (`review`) judges the RENDERED video, separately from the director:
   does it look monotonous, incoherent, over-processed, choppy, does the loop jump? It
   only reads the finished file (frames sampled at 4 fps) and the edit plan. When it finds
   a serious problem, main.py renders the second-best storyboard once and keeps the
   better verdict. The technical checks (black / frozen frames, audio, size) stay in
   quality_gate.py.

The thresholds are starting values. Every verdict is stored in reel_facts.critic so it
can be calibrated against the owner's publish / discard decisions (decisions.py).
"""
from __future__ import annotations

import subprocess
from pathlib import Path

SAMPLE_FPS = 4
W, H = 54, 96
RETRY_BELOW = 0.55          # starting value; the flag is recorded, nothing acts on it
SIZES = ("wide", "medium", "close", "detail")


PLAN_WEIGHTS = {"coherence": 0.3, "quality": 0.2, "opening": 0.15, "variety": 0.15, "distinct": 0.05, "fresh": 0.1,
                "moment": 0.05}  # of the recorded total: fixed, so the same number means the same thing for ever
PROVEN_WEIGHT = 0.2   # in the choice, for a proven value without a weight above
STEER_WEIGHT = 0.12   # a director's minimum shares count like one reject reason of the owner


def human_moment(shots, dna) -> float:
    """Screen-time weighted 'candid human / cinematic moment' of the used windows (Shot DNA
    `moment`, a CLIP contrast against generic stock), mapped to 0..1; 0.5 = unknown."""
    vals = [((dna[s.source_index] or {}).get("moment"), s.duration) for s in shots if s.source_index < len(dna)]
    vals = [(m, d) for m, d in vals if m is not None]
    if not vals:
        return 0.5
    m = sum(m * d for m, d in vals) / sum(d for _, d in vals)
    return round(min(1.0, max(0.0, 0.5 + m * 10)), 4)  # cosine contrasts are small (±0.05)


def motif_freshness(shots, dna) -> float:
    """1.0 = every pair of different clips shows a different motif; each pair of clips
    with the same motif (CLIP cosine ≥ coherence.SAME_MOTIF) anywhere in the Reel costs."""
    from .coherence import SAME_MOTIF, _emb
    srcs = sorted({s.source_index for s in shots if s.source_index < len(dna)})
    embs = [(i, _emb(dna[i])) for i in srcs]
    embs = [(i, e) for i, e in embs if e is not None]
    if len(embs) < 2:
        return 0.5
    same = sum(1 for k, (_, a) in enumerate(embs) for _, b in embs[k + 1:] if float((a * b).sum()) >= SAME_MOTIF)
    return max(0.0, 1.0 - same / max(1, len(embs) - 1))


def reference_fit(dna, pool):
    """Relative match to this world's example frames. Missing observations stay neutral."""
    import math
    raw = {i: (dna[i] or {}).get("ref_score") for i in pool if i < len(dna)}
    known = [v for v in raw.values() if v is not None and math.isfinite(v)]
    if not known or max(known) - min(known) < .005:
        return {}
    mid = (max(known) + min(known)) / 2
    span = max(.08, max(known) - min(known))
    return {i: .5 + (v - mid) / span if v is not None and math.isfinite(v) else .5
            for i, v in raw.items()}


def _screen_time_mean(shots, values: dict) -> float | None:
    known = [(float(values[s.source_index]), s.duration) for s in shots if values.get(s.source_index) is not None]
    return round(sum(v * d for v, d in known) / sum(d for _v, d in known), 4) if known else None


def plan_score(shots, dna: list[dict | None], *, fit=None, functions=None, clip_scores=None, steer=None) -> dict:
    """What is measured of a storyboard before rendering (0..1, higher = better), and their fixed mix.

    functions: the dramaturgic function of every shot (coherence.slot_functions); clip_scores: the
    director's score per clip; steer: bonus of the clips that a director's minimum shares ask for."""
    from .coherence import function_score, reel_coherence
    n = len(shots)
    if n == 0:
        return {"total": 0.0}
    total_len = sum(s.duration for s in shots) or 1.0
    quality = [((dna[s.source_index] or {}).get("quality"), s.duration) for s in shots
               if s.source_index < len(dna)]
    known = [(q, d) for q, d in quality if q is not None]
    q_mean = sum(q * d for q, d in known) / sum(d for _, d in known) if known else 0.5
    opener = (dna[shots[0].source_index] or {}).get("quality") if shots[0].source_index < len(dna) else None
    sizes = [(dna[s.source_index] or {}).get("shot_size") for s in shots if s.source_index < len(dna)]
    pairs = [(a, b) for a, b in zip(sizes, sizes[1:]) if a and b]
    variety = sum(1 for a, b in pairs if a != b) / len(pairs) if pairs else 0.5
    runs = max((len(list(g)) for _, g in __import__("itertools").groupby(sizes) if _), default=1)
    if runs >= 3:
        variety *= 0.6  # three or more of the same shot size in a row
    distinct = len({s.source_index for s in shots}) / n
    coh = reel_coherence(shots, dna)
    parts = {"coherence": coh if coh is not None else 0.5, "quality": q_mean,
             "opening": opener if opener is not None else 0.5, "variety": variety, "distinct": distinct,
             "fresh": motif_freshness(shots, dna), "moment": human_moment(shots, dna)}
    weights = dict(PLAN_WEIGHTS)
    if fit:
        elapsed = full = hook = 0.
        for shot in shots:
            value = fit.get(shot.source_index, .5)
            full += shot.duration * value
            hook += min(shot.duration, max(0., 3 - elapsed)) * value
            elapsed += shot.duration
        parts["reference"] = .65 * full / total_len + .35 * hook / min(3., total_len)
        weights["reference"] = .18
    norm = sum(weights.values()) or 1.0
    parts["total"] = round(sum(weights[k] * parts[k] for k in weights) / norm, 4)
    parts["seconds"] = round(total_len, 2)
    parts["functions"] = function_score(shots, dna, functions)
    parts["clip_fit"] = _screen_time_mean(shots, clip_scores or {})
    parts["steered"] = (round(sum(s.duration for s in shots if (steer or {}).get(s.source_index)) / total_len, 4)
                        if steer else None)
    return parts


def choose(boards: list[dict], *, boost: dict | None = None, source: str = "stock",
           report: dict | None = None) -> tuple[list[int], str]:
    """(numbers of the candidate edits, best first; why). `boards` = plan_score of each.

    Only three things may prefer one edit to another: the owner's own reject reasons
    (verdicts.feedback), the minimum shares of the director's profile, and values proven for this kind of
    material (score_audit). With none of them the first edit is taken, which follows the starting weights
    of the coherence engine; a tie goes to the earlier edit."""
    from . import score_audit
    weights, why = {}, []
    asked = {("first_frame" if k == "opening" and all(b.get("first_frame") is not None for b in boards) else k):
             float(f) - 1 for k, f in (boost or {}).items() if float(f) > 1}
    # his reason is certain, the value that stands for it is not: one that points the wrong way for this
    # material would do the opposite of what he asked for
    wrong = sorted(k for k in asked if "misleading" in (score_audit.status("reels", k, source, report),
                                                        score_audit.status("clips", k, source, report)))
    asked = {k: v for k, v in asked.items() if k not in wrong}
    if asked:
        weights.update(asked)
        why.append("owner: " + ", ".join(sorted(asked)))
    if wrong:
        why.append("not followed, misleading here: " + ", ".join(wrong))
    if any(b.get("steered") for b in boards):
        weights["steered"] = STEER_WEIGHT
        why.append("director's minimum shares")
    proven = [k for k in score_audit.PLAN_KEYS if score_audit.decides("reels", k, source, report)]
    for k in proven:
        key = score_audit.PLAN_KEYS[k]
        weights[key] = weights.get(key, 0.0) + PLAN_WEIGHTS.get(key, PROVEN_WEIGHT)
    if proven:
        why.append("proven: " + ", ".join(proven))

    def value(b):
        return round(sum(w * float(b[k]) for k, w in weights.items() if b.get(k) is not None), 6)
    order = sorted(range(len(boards)), key=lambda i: (-value(boards[i]), i))
    return order, "; ".join(why) or "first edit"


def _frames(path: Path):
    import numpy as np
    try:
        p = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vf",
                            f"fps={SAMPLE_FPS},scale={W}:{H},format=rgb24", "-f", "rawvideo", "-"],
                           capture_output=True, timeout=180)
    except (OSError, subprocess.SubprocessError):
        return None
    size = W * H * 3
    count = len(p.stdout) // size
    if count < 4:
        return None
    return np.frombuffer(p.stdout[:count * size], dtype=np.uint8).reshape(count, H, W, 3).astype(np.float32) / 255


def _audio_checks(path: Path) -> dict:
    """True peak after the AAC encode and audio vs video duration (technical, measured)."""
    import re
    out = {}
    try:
        p = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-af", "ebur128=peak=true",
                            "-f", "null", "-"], capture_output=True, text=True, timeout=300)
        peaks = re.findall(r"Peak:\s*(-?[\d.]+|-inf) dBFS", p.stderr)
        if peaks and peaks[-1] != "-inf":
            out["true_peak_dbtp"] = float(peaks[-1])
        dur = re.findall(r"Duration: (\d+):(\d+):([\d.]+)", p.stderr)
        if dur:
            h, m, s = dur[0]
            out["container_s"] = int(h) * 3600 + int(m) * 60 + float(s)
    except (OSError, subprocess.SubprocessError):
        pass
    return out


def compression_ssim(path: Path, kbps: int = 3000) -> float | None:
    """SSIM of a simulated platform re-encode (~TikTok 1080p at 3 Mbit/s) vs the master."""
    import re
    import tempfile
    try:
        with tempfile.TemporaryDirectory() as tmp:
            sim = Path(tmp) / "sim.mp4"
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(path), "-an", "-c:v", "libx264", "-preset",
                            "veryfast", "-b:v", f"{kbps}k", "-maxrate", f"{kbps}k", "-bufsize", f"{2 * kbps}k",
                            str(sim)], check=True, capture_output=True, timeout=600)
            p = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(sim), "-i", str(path), "-lavfi",
                                "[0:v]scale=540:960[a];[1:v]scale=540:960[b];[a][b]ssim", "-f", "null", "-"],
                               capture_output=True, text=True, timeout=600)
            m = re.findall(r"All:([\d.]+)", p.stderr)
            return float(m[-1]) if m else None
    except (OSError, subprocess.SubprocessError):
        return None


def review(path: Path, details: dict, *, compression: bool = True) -> dict:
    """Verdict on the rendered Reel. Technical errors (objective, measured) and aesthetic
    indicators (starting values, to be calibrated on the owner's verdicts) are kept apart:
    {"score", "technical", "aesthetic", "issues", "retry", "measures"}."""
    import numpy as np
    issues: list[str] = []
    measures: dict[str, float] = {}
    frames = _frames(Path(path))
    plan = details.get("edit_plan") or []
    if frames is not None:
        mx, mn = frames.max(axis=3), frames.min(axis=3)
        sat = np.where(mx > 0, (mx - mn) / np.maximum(mx, 1e-6), 0)
        lum = frames @ np.array([0.299, 0.587, 0.114], np.float32)
        clipped = float(((lum > 0.985) | (lum < 0.02)).mean())
        measures.update(saturation=round(float(sat.mean()), 3), clipped=round(clipped, 3))
        if clipped > 0.25:
            issues.append("over-processed: crushed blacks / blown highlights")
        if float(sat.mean()) > 0.62:
            issues.append("over-processed: oversaturated")
        luma = frames @ np.array([0.299, 0.587, 0.114], np.float32)
        lab_means = frames.reshape(len(frames), -1, 3).mean(axis=1)
        # monotony: the picture hardly changes over the whole Reel
        spread = float(np.std(luma.reshape(len(luma), -1).mean(axis=1)) + np.std(lab_means, axis=0).mean())
        measures["visual_spread"] = round(spread, 4)
        step = SAMPLE_FPS  # frames one second apart
        change = float(np.abs(luma[step:] - luma[:-step]).mean()) if len(luma) > step else 0.0
        measures["change_per_second"] = round(change, 4)
        if spread < 0.02 and change < 0.04:
            issues.append("monotonous: the picture barely changes")
        # the first two seconds decide: does the picture move / change at all?
        first = luma[: 2 * SAMPLE_FPS]
        opening = float(np.abs(np.diff(first, axis=0)).mean()) if len(first) > 1 else 0.0
        measures["opening_change"] = round(opening, 4)
        if opening < 0.01:
            issues.append("weak opening: the first two seconds hardly move")
        # colour continuity at the cuts (Lab-ish mean of the frame before vs after each cut)
        cuts, t = [], 0.0
        for s in plan[:-1]:
            t += float(s.get("duration") or 0)
            cuts.append(int(round(t * SAMPLE_FPS)))
        jumps = [float(np.abs(lab_means[c] - lab_means[c - 1]).mean()) for c in cuts if 0 < c < len(lab_means)]
        if jumps:
            measures["cut_colour_jump"] = round(float(np.median(jumps)), 4)
            if float(np.median(jumps)) > 0.18:
                issues.append("colour jumps at most cuts")
        # loop: last frame vs first frame
        jump = float(np.abs(luma[-1] - luma[0]).mean())
        measures["loop_jump"] = round(jump, 3)
        if jump > 0.22 and not details.get("loop_sealed"):
            issues.append("loop jumps at the restart")
    else:
        issues.append("critic could not read the video")
    if plan:
        short = sum(1 for s in plan if float(s.get("duration") or 0) < 0.45)
        if short:
            issues.append(f"choppy: {short} shot(s) under 0.45 s")
        srcs = [s.get("source_index") for s in plan]
        if any(a == b for a, b in zip(srcs, srcs[1:])):
            issues.append("the same clip twice in a row")
    coh = details.get("coherence")
    material = details.get("material_coherence")
    material_limited = False
    if coh is not None:
        measures["coherence"] = coh
        if material is not None:
            measures["material_coherence"] = material
        if coh < 0.45:
            if material is not None and coh >= material - 0.01:
                # the order is already at least as good as the clips allow: re-editing cannot
                # help — the MATERIAL does not fit together (a job for the library builder)
                issues.append("material does not fit together (the edit is already the best order)")
                material_limited = True
            else:
                issues.append("incoherent: scenes do not belong together")
    technical: list[str] = []
    audio = _audio_checks(Path(path))
    measures.update(audio)
    if audio.get("true_peak_dbtp") is not None and audio["true_peak_dbtp"] > -0.5:
        technical.append(f"true peak {audio['true_peak_dbtp']} dBTP after AAC (limit −0.5)")
    expected = details.get("duration")
    if expected and audio.get("container_s") and abs(audio["container_s"] - float(expected)) > 1 / 24 + 0.02:
        technical.append("audio / video length mismatch")
    if compression:
        ssim = compression_ssim(Path(path))
        if ssim is not None:
            measures["platform_ssim"] = round(ssim, 4)
            if ssim < 0.90:
                technical.append(f"platform compression visibly degrades the picture (SSIM {ssim:.3f})")
    if frames is None:
        technical.append("critic could not read the video")
        issues = [i for i in issues if i != "critic could not read the video"]
    score = max(0.0, 1.0 - 0.18 * len(issues))
    if coh is not None:
        score = 0.7 * score + 0.3 * min(1.0, coh / 0.75)
    score = round(score, 3)
    serious = any(i.startswith(("incoherent", "monotonous", "over-processed", "the same clip")) for i in issues)
    return {"score": score, "technical": technical, "aesthetic": issues, "issues": technical + issues,
            "retry": (serious or score < RETRY_BELOW) and not material_limited,
            "material_limited": material_limited, "measures": measures}
