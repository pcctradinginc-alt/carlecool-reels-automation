"""Bounded, local quality checks; aesthetic signals are not objective ratings."""
from pathlib import Path
import subprocess
import re
import math
import os

from .media import TRUE_PEAK
from .validation import MIN_COVERAGE


def inspect_reel(path, details, expected_duration):
    from .media import probe_duration, probe_dimensions
    path = Path(path)
    errors, warnings = [], []
    width, height = probe_dimensions(path)
    duration = probe_duration(path)
    expected_size = (270, 480) if os.getenv("CARLECOOL_OFFLINE_SMOKE") == "1" else (1080, 1920)
    if (width, height) != expected_size:
        errors.append(f"required resolution must be {expected_size[0]}x{expected_size[1]}")
    if abs(duration - expected_duration) > 0.25:
        errors.append("duration mismatch")
    p = subprocess.run(["ffmpeg", "-hide_banner", "-v", "info", "-xerror", "-i", str(path),
                        "-map", "0:v:0", "-map", "0:a:0", "-vf",
                        "blackdetect=d=0.5:pix_th=0.10,freezedetect=n=-50dB:d=0.75",
                        "-af", "volumedetect", "-f", "null", "-"],
                       capture_output=True, text=True, timeout=120)
    if p.returncode:
        errors.append("audio/video decode failed")
    if "black_start:" in p.stderr:
        warnings.append("black sequence detected")
    if "freeze_start:" in p.stderr:
        warnings.append("static sequence detected")
    volume = re.findall(r"max_volume:\s*(-inf|[-\d.]+) dB", p.stderr)
    if not volume:
        errors.append("audio level measurement missing")
    elif float(volume[-1]) < -35:
        errors.append("audio unexpectedly quiet")
    plan = details.get("edit_plan") or []
    distinct = len({s["source_index"] for s in plan})
    if not plan or distinct < math.ceil(len(plan) * .75):
        warnings.append("actual montage has repeated sources")
    left = [t["shot"] for t in details.get("text_in_picture") or [] if t.get("action") == "unresolved"]
    if left:  # owner, 15 Dec: burned-in text that neither zoom nor pan could remove
        warnings.append("text in picture: shot " + ", ".join(str(n) for n in left))
    return {"errors": errors, "warnings": warnings, "distinct_sources": distinct,
            "shots": len(plan), "duration": duration, "resolution": [width, height]}

# ---- must-haves ----------------------------------------------------------------------------------
# A Reel of a story that asks for them (story["must"], today the BLUR CLUB EP) only goes to the owner when every one is
# measured and met. What cannot be measured is not met. The artistic judgement is no part of this: it stays the owner's.
CUTS_ON_MUSIC = 0.90        # share of the visible cuts within 80 ms of a musical accent
SEAM = 2.0                  # movement across the repeat against the movement beside it (validation.measure)


class Rejected(RuntimeError):
    """The Reel missed a must-have, also after its one repair."""


def _must(item, ok, detail, repair=""):
    return {"item": item, "ok": bool(ok), "detail": detail, "repair": "" if ok else repair}


def required(details, seen):
    """The must-haves measured on the finished file. `seen`: social_ui.finished. `repair`: what may help, "clips" (without
    the shots that show text), "edit" (another arrangement of the shots) or "" (nothing a new edit could change)."""
    m = (details.get("v3") or {}).get("validation") or {}
    audio, twice, cuts = m.get("audio") or {}, m.get("twice") or {}, m.get("cuts_on_music") or {}
    out = []
    if seen.get("clean") is None:
        out.append(_must("text", False, f"text and app symbols could not be checked ({seen.get('error') or 'no reading'})"))
    else:
        out.append(_must("text", seen["clean"], "no text and no app symbols" if seen["clean"] else "; ".join(
            f"shot {f['shot']}: {f['what']}" for f in seen["found"]), "clips"))
    peak = m.get("true_peak_dbfs")
    faults = (["not measured"] if peak is None else [f"true peak {peak} dBTP"] * (peak > TRUE_PEAK)) + ["clipping"] * bool(audio.get("clipping"))
    faults += ["a gap in the sound"] * bool(m.get("unexpected_silence"))
    faults += [w for w in (m.get("verdict") or {}).get("violations") or () if w.startswith(("A/V", "audio offset", "audio drift"))]
    out.append(_must("sound", not faults, "; ".join(faults) or f"true peak {peak} dBTP, no clipping"))
    share, enough = cuts.get("share"), cuts.get("measured", 0) >= MIN_COVERAGE * cuts.get("visible", 0)
    ok = cuts.get("planned") == 0 or share is not None and enough and share >= CUTS_ON_MUSIC
    out.append(_must("cuts", ok, "not measured" if not cuts else f"{cuts.get('within_80ms')} of {cuts.get('visible')} visible cuts within "
                     f"80 ms of the music, {cuts.get('measured')} measured", "edit"))
    seam = details.get("loop_seam")
    faults = ["first and last shot do not join"] * (not details.get("loop_sealed"))
    faults += ["picture seam not measured"] if seam is None else [f"picture seam {seam}"] * (seam > SEAM)
    faults += list(twice.get("problems") or ()) + [f"not measured: {u}" for u in twice.get("unmeasured") or ()] + ["not played twice"] * (not twice)
    out.append(_must("loop", not faults, "; ".join(faults) or "clean repeat of picture and sound", "edit"))
    return out


def refuse(items):
    """The Reel is discarded; the reason goes into the log and the journal."""
    raise Rejected("Must-haves not met: " + "; ".join(f"{i['item']}: {i['detail']}" for i in items if not i["ok"]))


def deliverable(render, inspect, leave_out):
    """Renders, checks the must-haves, repairs once and checks again.
    render(rank) → details; inspect(details) → what is read in the finished picture; leave_out(clips) → "" or why the Reel
    cannot do without them. Returns the details of the file that lies there now, with its "must_haves"."""
    details = render(0)
    seen = inspect(details)
    items = required(details, seen)
    wrong = [i for i in items if not i["ok"]]
    if wrong and all(i["repair"] for i in wrong):
        shots = details.get("edit_plan") or []
        clips = {shots[f["shot"] - 1]["source_index"] for f in seen["found"]} if any(i["repair"] == "clips" for i in wrong) else set()
        why = leave_out(clips) if clips else ""
        reason = "; ".join(f"{i['item']}: {i['detail']}" for i in wrong)
        print(f"Quality gate: {reason}")
        if why:
            print(f"Quality gate: no repair, {why}")
        else:
            print("Quality gate: one repair, " + (f"without {len(clips)} clip(s) that show text" if clips else "another arrangement of the shots"))
            details = render(0 if clips else 1)
            items = required(details, inspect(details))
            details["gate_repair"] = {"reason": reason, "how": "clips" if clips else "edit", "helped": all(i["ok"] for i in items)}
    for i in items:
        print(f"Quality gate: {'✓' if i['ok'] else '✗'} {i['item']}: {i['detail']}")
    details["must_haves"] = items
    if not all(i["ok"] for i in items):
        refuse(items)
    return details


def clip_metrics(path):
    """Sample actual decoded frames; no paid model calls."""
    import cv2
    import numpy as np
    cap = cv2.VideoCapture(str(path))
    frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    sharp, light, motion = [], [], []
    previous = None
    try:
        for f in (.15, .5, .85):
            cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, int(frames*f)-1))
            ok, image = cap.read()
            if not ok:
                continue
            gray = cv2.cvtColor(cv2.resize(image, (320, 180)), cv2.COLOR_BGR2GRAY)
            sharp.append(float(cv2.Laplacian(gray, cv2.CV_64F).var()))
            light.append(float(gray.mean()))
            if previous is not None:
                motion.append(float(np.abs(gray.astype(float)-previous).mean()))
            previous = gray.astype(float)
    finally:
        cap.release()
    return {"samples": len(sharp), "sharpness": round(float(np.median(sharp)), 2) if sharp else None,
            "brightness": round(float(np.median(light)), 2) if light else None,
            "motion": round(float(np.median(motion)), 2) if motion else None}

