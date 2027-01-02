"""The finished Reel measured against its plan: the Quality side of the renderer.

Everything is read from the delivered MP4, decoded again: movements and cuts against the sound, the loop seam, the
opening, match cuts, the length. At most two targeted corrections follow (the sound against the picture), each with
a new check of the file. Nothing else is smoothed over; what fails or cannot be measured is reported.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

from . import beat_zoom, opening, sampling, song_structure, sync_plan, sync_v4, validation
from .cinematic import FPS
from .edit_plan import Brief, EditPlan
from .media import TRUE_PEAK, run


def measure_loop_seam(path: Path) -> float | None:
    """Movement across the loop seam of the finished Reel (formats.seam_ratio)."""
    import numpy as np
    from . import formats
    w, h, k = 96, 168, 4
    try:
        tail = subprocess.run(["ffmpeg", "-v", "error", "-sseof", f"-{(k + 1) / FPS:.4f}", "-i", str(path),
                               "-vf", f"scale={w}:{h},format=gray", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                              capture_output=True, timeout=60).stdout
        head = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-frames:v", str(k),
                               "-vf", f"scale={w}:{h},format=gray", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                              capture_output=True, timeout=60).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    size = w * h
    t_frames = [np.frombuffer(tail[i * size:(i + 1) * size], dtype=np.uint8).reshape(h, w)
                for i in range(len(tail) // size)][-k:]
    h_frames = [np.frombuffer(head[i * size:(i + 1) * size], dtype=np.uint8).reshape(h, w)
                for i in range(len(head) // size)][:k]
    if len(t_frames) < k or len(h_frames) < k:
        return None
    return formats.seam_ratio(t_frames + h_frames)


def measure_sync(path: Path, points: list[float], fps: float, cuts: list[float] | None = None) -> dict | None:
    """Audit 16 Dec: after rendering, the REAL distance between each planned picture impulse
    and its music accent, measured in the finished video at full frame rate."""
    from . import look as look_mod
    if not points:
        return None
    errors, found_s = [], []
    cuts = sorted(cuts or [])
    for p in points:
        lo = max([c for c in cuts if c <= p] or [0.0]) + 1.5 / fps
        hi = min([c for c in cuts if c > p] or [p + 1.0]) - 1.5 / fps
        found = look_mod.refine_impulse(path, p, lo=lo, hi=hi)  # None without clear evidence
        if found is not None:
            errors.append(round((found - p) * 1000))
            found_s.append(found)
    if not errors:
        return None
    frame_ms = 1000 / fps
    import statistics
    # found_s: impulse times in the export; validation compares them with the HEARD accents
    return {"points": len(errors), "planned": len(points), "found_s": found_s,
            "median_abs_ms": int(statistics.median(abs(e) for e in errors)),
            "within_one_frame": sum(1 for e in errors if abs(e) <= frame_ms + 1), "errors_ms": errors}


def check(brief: Brief, plan: EditPlan, retakes, shots: "ShotFacts", output: Path, mux,
          covered_from: float | None = None) -> dict:
    """What the finished file really shows. `mux(start)` joins picture and sound again from another song second. A movement
    under the card at the end (`covered_from`) is not seen, and the card's own fade is none: neither is measured."""
    points = [p for p in plan.points if covered_from is None or p < covered_from]
    cuts = [t for t, _ in _visible(plan, shots)]
    # Sync V4: the finished file is measured with the detector the movements were planned with
    v4_plan = bool(retakes.sync.report)
    sync = sync_plan.measure(output, points, cuts) if v4_plan else measure_sync(output, points, FPS, cuts)
    if sync:
        print(f"Motion sync measured in the Reel: {sync['within_one_frame']}/{sync['points']} "
              f"impulses within one frame of the beat (median {sync['median_abs_ms']} ms)"
              + (f"; {len(points)} planned, errors {sync['errors_ms']} ms" if v4_plan else "")
              + (f"; {len(plan.points) - len(points)} under the card at the end" if len(points) < len(plan.points) else ""))
    zooms = [dict(z, shot=i + 1) for i, found in sorted(plan.beat.items()) for z in found]
    seen = beat_zoom.measure(output, zooms)
    if seen:
        print(f"Zoom on the beat: {seen['measured']} of {seen['planned']} seen in the Reel, {seen['within_80ms']} within "
              f"80 ms (median {seen['median_abs_ms']} ms), shots {sorted(i + 1 for i in plan.beat)}")
        seen["shots"] = [{k: z[k] for k in ("shot", "accent_s", "amount")} for z in zooms]
    seam = measure_loop_seam(output)
    report = _director_check(brief, plan, retakes, shots, output, mux, dict(sync or {}, planned=len(points)), seam) if brief.v3 else None
    if plan.format is not None:
        print(f"Story format: {plan.format['format']} ({'applied' if plan.format.get('applied') else 'fallback'})"
              + (f"; loop seam {seam}" if seam is not None else ""))
    return {"motion_sync": sync, "loop_seam": seam, "v3": report, "beat_zoom": seen}


def _visible(plan, shots) -> list[tuple[float, int | None]]:
    """(second, shot that begins there) of every cut people see: the cuts of the edit and the end of each art cut (None)."""
    starts = plan.starts
    return sorted([*((t, i + 1) for i, t in enumerate(plan.cut_times)), *((starts[i] + n / FPS, None) for i, n in shots.art.items())],
                  key=lambda c: c[0])


def _director_check(brief, plan, retakes, shots, output, mux, sync, seam) -> dict:
    """Creative Engine V3: the finished MP4 decoded again (validation.py, opening.py)."""
    measured = _measured(brief, plan, retakes, shots, output, mux, sync, seam)
    cuts, matches = plan.cut_times, plan.facts["matches"]
    strategy = opening.strategy_of((plan.format or {}).get("format"), brief.hook_strategy,
                                   bool(matches and matches[0][0] == 0))
    opened = opening.measure(output, FPS, cuts[0] if cuts else None,
                             (brief.v3.get("hook_strategy") or {}).get("openings"), strategy)
    found = sampling.measure_matches(output, [cuts[i] for i, _ in matches if i < len(cuts)], FPS) if matches else []
    verdict = measured.get("verdict") or {}
    print(f"Sound against the plan: {measured.get('audio_offset_vs_plan_ms')} ms, drift "
          f"{measured.get('audio_drift_ms')} ms (measured by: {measured.get('audio_offset_method')})")
    if sync_v4.enabled():
        print("Sync V4, finished file: " + ", ".join(f"{k} {measured.get(k)}" for k in (
            "audio_offset_vs_plan_ms", "audio_drift_ms", "cut_sync_within_80ms", "cut_measurement_coverage",
            "cuts_not_found_in_picture", "cuts_without_audible_accent", "motion_sync_within_80ms",
            "motion_events_planned", "motion_events_measured", "median_sync_error_ms")))
    print(f"V3 validation: {verdict.get('status')}; violations {verdict.get('violations') or 'none'}; "
          f"unmeasured {verdict.get('unmeasured') or 'none'}")
    print(f"Opening (first 2 s): score {opened.get('score')} {opened.get('flags') or ''}")
    return {"validation": measured, "opening": opened, "opening_candidates": plan.facts.get("opening_candidates", []),
            "sampling": {"effects": shots.effects, "skipped": plan.facts["effects_skipped"]},
            "corrections": shots.corrections,
            "match_cuts": {"planned": [{"cut": i + 1, "similarity": sc} for i, sc in matches], "measured": found},
            "twist": plan.twist}


def _measured(brief, plan, retakes, shots, output, mux, sync, seam) -> dict:
    features, starts, length = brief.features, plan.starts, brief.length
    seen = _visible(plan, shots)
    cuts = [t for t, _ in seen]
    holds = [(starts[i], starts[i] + n / FPS) for i, n in shots.art.items()]     # a still picture on purpose
    for i, eff in plan.effects.items():
        if eff["kind"] == "freeze":
            holds.append((starts[i] + eff["hold_from_frame"] / FPS, starts[i] + plan.shots[i].duration))
        elif eff["kind"] == "stutter":
            holds.append((starts[i], starts[i] + plan.shots[i].duration))
    events = sorted({round(float(t), 4) for name in ("beats", "kicks", "downbeats")
                     for t in (getattr(features, name, ()) or ())})
    # off-beat cuts are marked from the PLAN (> 120 ms from every planned music event),
    # before the export is looked at; only these are left out of the sync check
    marked = events + list(retakes.sync.heard or ())    # Sync V4: a cut placed on a heard accent is checked too
    offbeat = {k for k, c in enumerate(cuts) if not marked or min(abs(c - e) for e in marked) > 0.12}
    part = brief.work / "song_part.wav"   # the song as planned, not as muxed
    run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{float(features.excerpt_start):.4f}", "-t",
         f"{length:.4f}", "-i", str(brief.audio), "-vn", str(part)])
    song = validation.decode_audio(part)

    def look() -> dict:
        return validation.measure(
            output, fps=FPS, planned_cuts=cuts, music_events=events, motion=sync,
            planned_holds=holds, planned_length=float(length),
            unmeasurable_cuts={k for k, (_, i) in enumerate(seen) if i is not None and plan.look[i]["dissolve_in"] > 0},
            gate=brief.v3.get("quality_gate"), loop_seam=seam, offbeat_cuts=offbeat,
            beat_period=(60.0 / float(features.bpm)) if getattr(features, "bpm", 0) else None,
            motion_required=bool((brief.v3.get("motion_sync") or {}).get("required")),
            loop_planned=bool((plan.format or {}).get("format") == "impossible_loop"
                              or "loop" in str(brief.story.get("dramaturgy") or "") or plan.loop_sealed),
            loop_rendered=bool(plan.loop_sealed), song=song, dense=sync_v4.enabled())
    try:
        measured = _sound_in_place(look, mux, float(features.excerpt_start), shots.corrections)
        if brief.story.get("loop"):
            measured["twice"] = _twice(brief, output, features)
            parts = [brief.work / f"clip_{i:03}.mp4" for i in range(len(plan.shots))]
            measured["cuts_on_music"] = cuts_on_music(output, plan.cut_times, events, measured.get("cuts_found_s") or [], parts,
                                                      [(starts[i] + n / FPS, i, n) for i, n in shots.art.items()])
        measured["render_attempts"] = 1 + sum(1 for c in shots.corrections if c.get("fix") == "audio re-muxed")
        return measured
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        return {"error": f"{type(exc).__name__}: {exc}"[:200],
                "verdict": {"status": "unmeasured", "violations": [], "unmeasured": ["all"]}}


def cuts_on_music(output: Path, cuts, events, found, parts, art=()) -> dict:
    """Every visible cut of the finished file against the music there: the accent heard next to it, else the planned beat.
    `art`: (second, shot, frame in it) where an art cut ends and the film below comes back; people see that as a cut too.

    `found`: cuts the detectors saw. A cut they miss (two dark pictures) is looked up in the file itself: its frame has to
    be the first one of the next shot and the one before the last one of the shot before. Two shots that look the same
    there show no cut; it counts as invisible and not as met."""
    import numpy as np
    whole = validation.decode_gray(output, FPS).astype(np.float32)
    heard = [t for t, _ in validation.band_accents(validation.decode_audio(output))]
    sides = [(cut, (parts[k], -1), (parts[k + 1], 0)) for k, cut in enumerate(cuts)]
    sides = sorted([*sides, *((t, (parts[i], n - 1), (parts[i], n)) for t, i, n in art)], key=lambda s: s[0])
    out = {"planned": len(sides), "visible": 0, "measured": 0, "within_80ms": 0, "errors_ms": []}
    for cut, *pair in sides:
        seen = min((t for t in found if abs(t - cut) <= 0.12), key=lambda t: abs(t - cut), default=None)
        if seen is None:
            n = round(cut * FPS)
            unlike = lambda a, b: float(np.abs(a - b).mean())  # noqa: E731
            try:
                before, after = (validation.decode_gray(p, FPS)[frame].astype(np.float32) for p, frame in pair)
            except IndexError:
                before = None
            if before is None or not 0 < n < len(whole):
                out["visible"] += 1
                continue
            step = unlike(before, after)
            if step < 4.0:
                continue
            if unlike(whole[n], after) < 0.4 * step and unlike(whole[n - 1], before) < 0.4 * step:
                seen = n / FPS
        out["visible"] += 1
        if seen is None:
            continue
        near = [t for t in heard if abs(t - seen) <= validation.MATCH_WINDOW_S] or list(events)
        if near:
            error = min((seen - t for t in near), key=abs)
            out["measured"] += 1
            out["within_80ms"] += abs(error) <= 0.08
            out["errors_ms"].append(round(error * 1000, 1))
    out["share"] = round(out["within_80ms"] / out["measured"], 3) if out["measured"] else None
    return out


def _twice(brief, output: Path, features) -> dict:
    """The finished file as the platforms show it, twice in a row (validation.played_twice)."""
    start, joint = float(features.excerpt_start), brief.work / "song_joint.wav"
    around = None
    if start >= validation.JOINT_S:         # the song at the place where the Reel starts: what the repeat should sound like
        run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{start - validation.JOINT_S:.4f}", "-t",
             f"{2 * validation.JOINT_S:.4f}", "-i", str(brief.audio), "-vn", str(joint)])
        around = validation.decode_audio(joint)
    found = validation.played_twice(output, fps=FPS, period=60.0 / float(features.bpm) if features.bpm else None, song=around)
    print("Played twice: " + ("clean repeat" if not found["problems"] else "; ".join(found["problems"]))
          + f" (beat {found.get('beat_error_ms')} ms, level {found.get('level_jump_db')} dB, picture {found.get('picture_error')}, "
          f"light {found.get('light_step')}, movement ×{found.get('speed_ratio')})")
    return found


def _sound_in_place(look, mux, start: float, corrections: list) -> dict:
    """Independent audit (P0.4): at most two TARGETED corrections, each a new export of the delivered file and a
    new check of it. Correctable here: the audio sitting against the plan (global offset) or ending off the
    picture, and peaks the encoder lifted over the limit (one gain for the whole sound, no limiter). Everything
    else stays a reported failure for the owner — never smoothed over."""
    measured, watched, trim = look(), ("audio_offset_vs_plan_ms", "av_end_offset_ms", "av_start_offset_ms", "true_peak_dbfs"), 0.0
    for attempt in (1, 2):
        fixable = [v for v in (measured.get("verdict") or {}).get("violations") or []
                   if v.startswith(("audio offset vs plan", "A/V end", "A/V start", "true peak"))]
        # only a measurement against the song itself may move the sound; an estimate from the
        # accents heard stays a reported failure
        exact = measured.get("audio_offset_method") == "song"
        if not exact:
            fixable = [v for v in fixable if not v.startswith("audio offset vs plan")]
        if not fixable:
            break
        shift = (measured.get("audio_offset_vs_plan_ms") or 0.0) / 1000.0 if exact else 0.0
        before = {k: measured.get(k) for k in watched}
        start = max(0.0, start + shift)
        over = max(0.0, (measured.get("true_peak_dbfs") if measured.get("true_peak_dbfs") is not None else -99.0) - TRUE_PEAK)
        trim -= round(over + 0.1, 2) if over else 0.0
        mux(start, trim) if trim else mux(start)
        measured = look()
        technical = (measured.get("verdict") or {}).get("technical")
        corrections.append({"pass": attempt, "reason": fixable, "fix": "audio re-muxed",
                            "excerpt_start_shift_ms": round(shift * 1000, 1), "gain_trim_db": round(trim, 2), "before": before,
                            "after": {k: measured.get(k) for k in before}, "technical_after": technical})
        print(f"Correction pass {attempt}: {', '.join(fixable)} → audio re-muxed "
              f"({shift * 1000:+.0f} ms, {trim:+.1f} dB), new check: {technical}")
    return measured


def song_report(plan: EditPlan, checked: dict) -> dict | None:
    """Breaks and drops of the song against the cuts found in the file."""
    events = plan.facts["song_events"]
    return song_structure.report(events, plan.protected, plan.facts["structure_notes"], [0.0, *plan.cut_times],
                                 ((checked["v3"] or {}).get("validation") or {}).get("cuts_found_s")) if events else None
