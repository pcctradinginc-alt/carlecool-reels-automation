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
| authenticity  | the picture first: CLIP candid-vs-staged contrast (0.45), Shot DNA `moment` (0.3); the footage source only as a prior (0.25) | mix of the measured parts |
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
             uses: int | None = None, emotion_score: float | None = None,
             authenticity_score: float | None = None) -> dict[str, float | None]:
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
    # P1 13 Dec: authenticity is judged on the picture (candid vs. staged, CLIP) and the clip's
    # own candid-moment score; the provider is only a prior (was 70 %, a Pixabay clip of a real
    # family scored below any archive reel of a parade)
    f["authenticity"] = _mix([(None if authenticity_score is None else max(0.0, min(1.0, float(authenticity_score))), 0.45),
                              (mom, 0.3), (base, 0.25)])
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
        score = _mix([(f.get("emotion"), 0.6), (None if people is None else float(people), 0.4)])
        # Prefer legible reactions in a near tie. Framing alone is no evidence of emotion.
        if people and f.get("emotion") is not None and (dna or {}).get("shot_size") in ("close", "detail"):
            return min(1., score + .04)
        return score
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


# ------------------------------------------------------------------ CLIP probes
# Audit 13 Dec (F07, F15, F16): the directors' emotions (v2.emotions) and reference films
# (v2.references) are measured on the clip's OpenCLIP image embedding (Shot DNA), as a
# contrast against generic stock prompts. An ESTIMATE of what the picture shows — CLIP sees
# neither feelings nor authenticity — used for ranking and the emotion share, never as proof.

EMOTION_PROBES = {
    "sport": ("an athlete focused before the start", "a player straining under pressure",
              "an exhausted athlete breathing after the finish", "a team celebrating a decisive point"),
    "dexter_navy": ("young friends celebrating euphorically at night", "teenagers skating freely through the city",
                    "a rebellious crowd jumping at a concert", "friends laughing spontaneously on a rooftop",
                    "an adventurous road trip of young friends"),
    "woodkid": ("a lone figure standing in a majestic landscape", "a dignified elegant person in slow motion",
                "a vulnerable lonely person in dramatic light", "a solemn monumental scene of fate",
                "a timeless graceful dancer"),
    "anthony_mandler": ("a nostalgic home movie memory of a family summer", "a couple in love on an open road",
                        "a wistful look out of a car window at sunset", "people longing for freedom on a highway",
                        "a personal memory of a hometown"),
    "diamond_visuals": ("a confident street performer moving to music", "a dancer in mid-turn",
                        "an athlete accelerating on a city court", "a playful streetwear portrait in motion"),
    "visual_sampling": ("a playful repeating mechanical movement", "a surprising optical illusion",
                        "a spinning circular object in rhythm", "a nostalgic vintage television picture"),
}
REFERENCE_PROMPTS = {  # visual descriptions of the reference films (no artist name: CLIP would read text)
    "sport": {"impact": ("an athlete lit from behind by stadium floodlights against deep shadows",
                         "low angle close-up of shoes pushing off wet ground",
                         "a single runner centred between parallel lines on a track",
                         "a tightly framed face with sweat in hard side light")},
    "dexter_navy": {"urban": ("neon-lit night street in saturated red and blue light, handheld film still",
                              "fisheye close-up of a young person at night under coloured light",
                              "psychedelic colour-shifted city lights with long exposure trails",
                              "smoky club with strobe light and coloured haze",
                              "friends on a rooftop at night in front of the city skyline")},
    "woodkid": {"royal_color": ("elegant woman in a vintage dress in saturated royal colours, cinematic film still",
                                "american flag and a classic car in warm golden light, 1960s film look",
                                "slow-motion portrait in rich red and deep blue, glamorous film still"),
                "noir_water": ("black and white slow motion of a lone figure in a vast landscape",
                               "monumental black and white architecture under a dramatic sky",
                               "black and white underwater slow motion, ethereal and solemn")},
    "anthony_mandler": {"ride": ("open desert highway at sunset with a motorcycle, warm film grain",
                                 "american roadside motel and gas station in faded 1970s colours",
                                 "a free spirit with hair in the wind on the open road"),
                        "anthem": ("1960s american family home movie, faded kodachrome",
                                   "glamorous couple at a party with fireworks, vintage film look",
                                   "american flag and a crowd in nostalgic 16mm film"),
                        "tropico": ("california palm trees and pool in hazy golden light",
                                    "vintage hollywood boulevard at dusk, film grain",
                                    "dreamy sunlit california beach in faded colours")},
    "diamond_visuals": {"street_editorial": ("a street dancer in a concrete courtyard, graphic hard light",
                            "low angle close-up of moving sneakers", "a rapper performing in a real city street"),
                        "contrast": ("a graceful ballet dancer in a rehearsal studio",
                            "an old school hip hop performer gesturing rhythmically", "a close-up of moving feet"),
                        "night_haze": ("a half-lit face at night in blue and orange light",
                            "a silhouette in backlit haze", "motion-blurred lights behind a sharp person"),
                        "club_red": ("a blurred dancing crowd in red club light",
                            "a dj at the decks in a dark club", "a dancer's silhouette in red backlight"),
                        "mono_graphic": ("a black and white silhouette against a bright background",
                            "a black and white close-up of a face in hard side light",
                            "a lone figure in a dark industrial hall")},
    "visual_sampling": {"sampler": ("a spinning vinyl record on a turntable seen from above, film still",
                                    "rotating brass gears of a vintage machine in close-up",
                                    "a carousel turning at night in saturated colour",
                                    "a vintage television set glowing in a dark room")},
}
AUTHENTIC_PROMPTS = ("candid documentary footage of real people", "an unstaged home movie moment",
                     "handheld footage of a real event, natural light")
STAGED_PROMPTS = ("a staged stock video with actors posing", "a polished commercial advertisement",
                  "a studio product shot", "a computer generated graphic")
GENERIC_PROMPTS = ("generic stock footage", "a posed commercial advertisement", "a computer generated graphic",
                   "an empty static shot with nothing happening")
PROBE_GAIN = 8.0  # cosine contrast → 0..1 (difference +0.0625 = 1.0, 0 = 0.5, -0.0625 = 0.0)


def probe_scores(dna_list, clip, positive, negative=GENERIC_PROMPTS) -> list[float | None]:
    """0..1 per clip: how much more the picture matches `positive` than generic stock."""
    from .storytelling import emotion_scores
    if clip is None or not positive:
        return [None] * len(dna_list)
    pos = emotion_scores(dna_list, clip, tuple(positive))
    neg = emotion_scores(dna_list, clip, tuple(negative))
    return [None if p is None or n is None else round(max(0.0, min(1.0, 0.5 + PROBE_GAIN * (p - n))), 4)
            for p, n in zip(pos, neg)]


def reference_prompts(director: str | None, bildwelt: str | None) -> tuple[str, ...]:
    worlds = REFERENCE_PROMPTS.get(director or "") or {}
    if bildwelt and bildwelt in worlds:
        return worlds[bildwelt]
    return tuple(p for ps in worlds.values() for p in ps)


# ------------------------------------------------------------------ narrative function
# P1 13 Dec: every slot of the edit has a dramaturgic function (coherence.slot_functions:
# hook, establishing, development, accent, contrast, atmosphere, climax, resolution, loop);
# the clip in it is judged for THAT function, not only for itself.

def function_fit(function: str, f: dict, people: bool | None = None, dna: dict | None = None,
                 dramaturgy: dict | None = None) -> float | None:
    dram = dramaturgy or {}
    m = f.get("motion")
    calm = None if m is None else 1.0 - m
    wide = None if not dna or not dna.get("shot_size") else (1.0 if dna["shot_size"] == "wide" else 0.3)
    if function == "hook":
        return opening_fit(dram.get("opening"), f, people) or _mix([(m, 0.5), (f.get("composition"), 0.5)])
    if function == "establishing":
        return _mix([(wide, 0.5), (f.get("composition"), 0.3), (f.get("narrative"), 0.2)])
    if function == "accent":
        return _mix([(m, 0.7), (f.get("composition"), 0.3)])
    if function == "climax":
        return payoff_fit(dram.get("payoff"), f, people, dna) or _mix([(m, 0.5), (f.get("emotion"), 0.5)])
    if function in ("atmosphere", "contrast"):
        return _mix([(calm, 0.5), (f.get("light_color"), 0.5)])
    if function == "resolution":
        return _mix([(f.get("emotion"), 0.5), (calm, 0.3), (f.get("narrative"), 0.2)])
    if function == "loop":
        return ending_fit(dram.get("ending"), f) or m
    return _mix([(f.get("narrative"), 0.6), (f.get("originality"), 0.4)])  # development


def narrative_score(board, functions: list[str], clip_features: dict, clip_people: dict | None = None,
                    dna: list | None = None, dramaturgy: dict | None = None) -> float | None:
    """Duration-weighted fit of each shot's clip to its slot function (None = not measurable)."""
    vals = []
    for i, shot in enumerate(board):
        if i >= len(functions):
            break
        f = clip_features.get(shot.source_index)
        if not f:
            continue
        d = dna[shot.source_index] if dna and shot.source_index < len(dna) else None
        v = function_fit(functions[i], f, (clip_people or {}).get(shot.source_index), d, dramaturgy)
        if v is not None:
            vals.append((v, shot.duration))
    total = sum(d for _v, d in vals)
    return round(sum(v * d for v, d in vals) / total, 4) if total else None

