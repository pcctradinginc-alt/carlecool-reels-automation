"""Director-specific clip scoring (Creative Director System V2).

Eight dimensions, each measured from data the pipeline really has. A dimension without a
measurement is None — it is left out and the remaining weights are renormalised; it never
counts as 0. `coverage` says which share of the director's weight was measured.

| dimension     | data (where it comes from)                                  | value 0..1                          |
|---------------|-------------------------------------------------------------|-------------------------------------|
| motion        | Shot DNA motion / subject_motion / camera_motion (shot_analysis.py) | mean of the normalised values |
| composition   | Shot DNA subject_x / subject_y (saliency centre), contrast  | 0.7 centrality + 0.3 contrast       |
| emotion       | Shot DNA `moment` (OpenCLIP human-moment contrast) and the payoff emotion score of storytelling (CLIP), when the semantic model ran | normalised mean |
| light_color   | Shot DNA mean Lab colour vs. the Reel's palette (direction.py) | 1 − ΔE / 60 to the nearest palette colour; NOIR: black-and-white source = 1 |
| authenticity  | footage source (archive / home movie vs. stock), Shot DNA `moment` | classification + moment         |
| narrative     | theme membership strength (topic_gate: title vs. query)      | title 1.0, query 0.6                |
| originality   | how often the clip was already in review mails (history)     | 1 / (1 + uses)                      |
| technical     | Shot DNA quality, sharpness, noise; source resolution        | mean of the normalised values       |

Normalisation anchors are the 10 % / 90 % quantiles of the 1,048 catalogued library clips
(13 Dec 2026). The weights are the owner's initial hypotheses (directors/*.json v2.scoring);
they are not yet validated against owner decisions (no V2 verdicts exist before the switch):
director_report.py collects the per-director outcomes that such a check needs.

How the score acts on a Reel (main._direct): (1) clips below a director's quality floor are
left out (Woodkid), (2) surplus clips with the lowest director score are left out, (3) the
opening and the payoff clip follow the director's dramaturgy fit, (4) archive / people
shares are steered towards the director's ranges, (5) the storyboard choice mixes it with
the critic's storyboard score (critic_audit.critic_weight: 0.3 critic while the critic is not
validated). It never admits an off-theme clip (topic_gate runs first) and the technical gates
stay binding.
"""
from __future__ import annotations

import math

from . import direction

NORM = {  # (q10, q90) of the footage library, 13 Dec 2026
    "motion": (3.88, 37.5), "subject_motion": (0.32, 3.78), "camera_motion": (0.01, 2.16),
    "quality": (0.395, 0.667), "sharpness": (265.0, 2807.0), "noise": (3.6, 11.6),
    "moment": (-0.08, 0.031), "contrast": (0.225, 0.733),
}
OPENINGS = ("motion", "composition", "nostalgia", "single_person")
PAYOFFS = ("energy", "monumental", "emotion", "embrace")
ENDINGS = ("loop_motion", "calm", "afterglow")
SOURCE_AUTHENTICITY = {"prelinger": 1.0, "nara": 1.0, "europeana": 1.0, "dvids": 1.0, "wikimedia": 0.9,
                       "peertube": 0.85, "openverse": 0.8, "owned": 0.8, "coverr": 0.5, "pixabay": 0.45}


def _n(key: str, value) -> float | None:
    if not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        return None
    lo, hi = NORM[key]
    return max(0.0, min(1.0, (float(value) - lo) / (hi - lo)))


def _mean(values) -> float | None:
    vals = [v for v in values if v is not None]
    return sum(vals) / len(vals) if vals else None


def _srgb_to_lab(rgb) -> tuple[float, float, float]:
    def lin(c):
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(c) for c in rgb)
    x = (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    z = (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883

    def f(t):
        return t ** (1 / 3) if t > 0.008856 else 7.787 * t + 16 / 116
    return 116 * f(y) - 16, 500 * (f(x) - f(y)), 200 * (f(y) - f(z))


def palette_lab(plan: dict) -> list[tuple[float, float, float]]:
    world = (direction.profile(plan.get("director")).get("bildwelten") or {}).get(plan.get("bildwelt") or "") or {}
    return [_srgb_to_lab(direction._rgb(h)) for h in (world.get("palette") or {}).values()]


def features(video, dna: dict | None, plan: dict, *, topic_strength: float | None = None,
             uses: int | None = None, emotion_score: float | None = None) -> dict[str, float | None]:
    """The eight measured dimensions of one clip for this Reel's plan."""
    dna = dna or {}
    f: dict[str, float | None] = {}
    f["motion"] = _mean([_n("motion", dna.get("motion")), _n("subject_motion", dna.get("subject_motion")),
                         _n("camera_motion", dna.get("camera_motion"))])
    sx, sy = dna.get("subject_x"), dna.get("subject_y")
    central = (max(0.0, 1.0 - math.hypot(float(sx) - 0.5, float(sy) - 0.5) / 0.15)
               if isinstance(sx, (int, float)) and isinstance(sy, (int, float)) else None)
    contrast = _n("contrast", dna.get("contrast"))
    f["composition"] = (None if central is None else
                        (0.7 * central + 0.3 * contrast) if contrast is not None else central)
    f["emotion"] = _mean([_n("moment", dna.get("moment")),
                          None if emotion_score is None else max(0.0, min(1.0, float(emotion_score)))])
    lab = dna.get("lab")
    bw_world = ((plan.get("look") or {}).get("bw_share") == 1.0)
    if isinstance(lab, (list, tuple)) and len(lab) >= 3:
        if bw_world:
            chroma = math.hypot(float(lab[1]), float(lab[2]))
            f["light_color"] = max(0.0, min(1.0, 1.0 - chroma / 40.0))
        else:
            pal = palette_lab(plan)
            if pal:
                dist = min(math.dist((float(lab[0]), float(lab[1]), float(lab[2])), p) for p in pal)
                f["light_color"] = max(0.0, min(1.0, 1.0 - dist / 60.0))
            else:
                f["light_color"] = None
    else:
        f["light_color"] = None
    src = getattr(video, "source", "") or ""
    base = SOURCE_AUTHENTICITY.get(src)
    mom = _n("moment", dna.get("moment"))
    f["authenticity"] = None if base is None else (base if mom is None else 0.7 * base + 0.3 * mom)
    f["narrative"] = topic_strength
    f["originality"] = None if uses is None else 1.0 / (1.0 + max(0, int(uses)))
    height = int(dna.get("height") or getattr(video, "height", 0) or 0)
    res = None if not height else (1.0 if height >= 1080 else 0.6 if height >= 720 else 0.3)
    noise = _n("noise", dna.get("noise"))
    f["technical"] = _mean([_n("quality", dna.get("quality")), _n("sharpness", dna.get("sharpness")),
                            None if noise is None else 1.0 - noise, res])
    return f


def score(weights: dict[str, int], feats: dict[str, float | None]) -> dict:
    """Weighted score over the measured dimensions; coverage = measured share of the weight."""
    known = {k: w for k, w in weights.items() if feats.get(k) is not None and w}
    total = sum(known.values())
    if not total:
        return {"score": None, "coverage": 0.0, "parts": {}}
    value = sum(w * float(feats[k]) for k, w in known.items()) / total
    return {"score": round(value, 4), "coverage": round(total / max(1, sum(weights.values())), 3),
            "parts": {k: round(float(feats[k]), 3) for k in known}}


def opening_fit(kind: str, f: dict, people: bool | None) -> float | None:
    if kind == "motion":
        return _mix([(f.get("motion"), 0.7), (f.get("originality"), 0.3)])
    if kind == "composition":
        return _mix([(f.get("composition"), 0.5), (f.get("technical"), 0.3), (f.get("light_color"), 0.2)])
    if kind == "nostalgia":
        return _mix([(f.get("authenticity"), 0.5), (f.get("light_color"), 0.3), (f.get("emotion"), 0.2)])
    if kind == "single_person":
        return _mix([(None if people is None else float(people), 0.6), (f.get("emotion"), 0.4)])
    return None


def payoff_fit(kind: str, f: dict, people: bool | None, dna: dict | None = None) -> float | None:
    if kind == "energy":
        return _mix([(f.get("motion"), 0.8), (f.get("light_color"), 0.2)])
    if kind == "monumental":
        wide = None if not dna or not dna.get("shot_size") else (1.0 if dna["shot_size"] == "wide" else 0.4)
        return _mix([(f.get("composition"), 0.4), (f.get("technical"), 0.3), (wide, 0.3)])
    if kind == "emotion":
        return _mix([(f.get("emotion"), 0.7), (f.get("authenticity"), 0.3)])
    if kind == "embrace":
        return _mix([(f.get("emotion"), 0.6), (None if people is None else float(people), 0.4)])
    return None


def ending_fit(kind: str, f: dict) -> float | None:
    if kind == "loop_motion":
        return f.get("motion")
    if kind == "calm":
        m = f.get("motion")
        return _mix([(None if m is None else 1.0 - m, 0.6), (f.get("composition"), 0.4)])
    if kind == "afterglow":
        m = f.get("motion")
        return _mix([(None if m is None else 1.0 - m, 0.4), (f.get("light_color"), 0.3), (f.get("emotion"), 0.3)])
    return None


def _mix(pairs) -> float | None:
    known = [(v, w) for v, w in pairs if v is not None]
    total = sum(w for _v, w in known)
    return round(sum(v * w for v, w in known) / total, 4) if total else None
