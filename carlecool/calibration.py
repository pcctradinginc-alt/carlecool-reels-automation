"""Critic calibration against the owner's verdicts (Phase 5, 27 Nov).

The Visual Critic's thresholds are starting values. Here they are checked against what
the owner actually did: published (good), discarded or "worse than the last video" (bad).
Nothing changes automatically until there are at least MIN_VERDICTS verdicts with a
critic score: with fewer, the result is reported as "insufficient" (no spurious fitting).
With enough, the retry threshold becomes the midpoint between the median critic score of
good and bad Reels — only if the critic actually separates them (else "not predictive").
"""
from __future__ import annotations

import json
import statistics
from pathlib import Path

PATH = Path("data/critic-calibration.json")
MIN_VERDICTS = 20


def calibrate(decisions: dict, verdicts: dict) -> dict:
    good, bad = [], []
    for d, lab, w in labelled(decisions, verdicts):
        score = d.get("critic")
        if score is None:
            continue
        (good if lab else bad).extend([float(score)] * w)
    n = len(good) + len(bad)
    out = {"n_good": len(good), "n_bad": len(bad), "min_verdicts": MIN_VERDICTS}
    if n < MIN_VERDICTS or not good or not bad:
        return dict(out, status="insufficient")
    mg, mb = statistics.median(good), statistics.median(bad)
    if mg <= mb:
        return dict(out, status="not predictive", median_good=mg, median_bad=mb)
    return dict(out, status="calibrated", median_good=mg, median_bad=mb, retry_below=round((mg + mb) / 2, 3))


def retry_threshold(default: float) -> float:
    try:
        data = json.loads(PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default
    return float(data["retry_below"]) if data.get("status") == "calibrated" else default


# Owner, 10 Dec ("Visual Critic stimmt nicht mit meinem Urteil überein"): the overall critic
# score was not predictive (bad Reels scored higher). Each storyboard part is checked on its
# own against the verdicts; a part that separates good from bad gets more weight, a part
# that points the wrong way gets less. Needs MIN_VERDICTS Reels with plan parts.
PLAN_PARTS = ("coherence", "quality", "opening", "variety", "distinct", "fresh", "moment")
FAVOURITE_WEIGHT = 3  # a favourite counts like three ordinary good Reels


def labelled(decisions: dict, verdicts: dict) -> list[tuple[dict, int, int]]:
    """(decision, label, weight) — owner, 10 Dec: "Veröffentlichung nicht automatisch mit hoher
    künstlerischer Qualität gleichsetzen". good = favourite (weight 3) or published and never
    called worse than the previous one; bad = discarded or "worse than previous" — even when
    it was published anyway; a revision request is neither."""
    worse = {int(v["issue"]) for v in (verdicts.get("verdicts") or []) if v.get("verdict") == "worse_than_previous"}
    better = {int(v["previous"]) for v in (verdicts.get("verdicts") or [])
              if v.get("verdict") == "worse_than_previous" and v.get("previous")}
    try:
        favs = {int(r["issue"]) for r in json.loads(Path("data/favourites.json").read_text(encoding="utf-8")).get("reels") or []}
    except (OSError, ValueError, KeyError, TypeError):
        favs = set()
    from .decisions import published_targets
    targets = published_targets()
    out = []
    for d in decisions.get("decisions") or []:
        n = int(d.get("issue", 0))
        if n in favs:
            out.append((d, 1, FAVOURITE_WEIGHT))
        elif d.get("decision") == "discarded" or n in worse:
            out.append((d, 0, 1))
        elif d.get("decision") == "published":
            # TikTok and Instagram counts double; one platform (esp. TikTok only) is a weaker yes
            from .decisions import strength
            out.append((d, 1, strength(n, targets) + (1 if n in better else 0)))
    return out


def plan_calibration(decisions: dict, verdicts: dict, world: str | None = None) -> dict:
    """Per storyboard part: does it separate good from bad Reels? `world` limits to one
    director world (lana / night / rubin): what is beautiful at night is not by day."""
    rows = [(d, lab, w) for d, lab, w in labelled(decisions, verdicts)
            if world is None or (d.get("variant") == "night" and world == "night")
            or (world != "night" and d.get("style") == world and d.get("variant") != "night")]
    out = {}
    for part in PLAN_PARTS:
        good, bad = [], []
        for d, lab, w in rows:
            val = (d.get("plan") or {}).get(part)
            if val is None:
                continue
            (good if lab else bad).extend([float(val)] * w)
        if len(good) + len(bad) < MIN_VERDICTS or not good or not bad:
            out[part] = {"status": "insufficient", "n": len(good) + len(bad), "multiplier": 1.0}
            continue
        gap = statistics.median(good) - statistics.median(bad)
        mult = 1.5 if gap > 0.02 else 0.5 if gap < -0.02 else 1.0
        out[part] = {"status": "predictive" if gap > 0.02 else "inverted" if gap < -0.02 else "neutral",
                     "gap": round(gap, 3), "n": len(good) + len(bad), "multiplier": mult}
    return out


def plan_multipliers(world: str = "") -> dict[str, float]:
    """The world's own multipliers where that world has enough verdicts, else the global ones."""
    try:
        data = json.loads(PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    glob = {k: float(v.get("multiplier", 1.0)) for k, v in (data.get("plan_parts") or {}).items()}
    own = (data.get("plan_parts_by_world") or {}).get(world) or {}
    for k, v in own.items():
        if v.get("status") != "insufficient":
            glob[k] = float(v.get("multiplier", 1.0))
    return glob


def calibrate_all(decisions: dict, verdicts: dict) -> dict:
    cal = calibrate(decisions, verdicts)
    cal["plan_parts"] = plan_calibration(decisions, verdicts)
    cal["plan_parts_by_world"] = {w: plan_calibration(decisions, verdicts, w) for w in ("lana", "night", "rubin")}
    return cal
