"""Emotion threshold calibrated on real clips (P0, 13 Dec 2026).

The emotion share of a Reel counts clips whose picture "shows emotion". Until now that was
a fixed cut at the middle of the library's moment range (normalised 0.5), never checked
against real footage. Here the threshold is learned from the footage library itself:

  labels   the clip's own title (written by the photographer / archive, not by us):
           positive = names a human emotional moment (hug, embrace, kiss, laughing, crying,
           celebrating, reunion, wedding, family …); negative = names a scene without one
           (aerial, landscape, building, traffic, empty street, texture …) and no positive word.
  score    Shot DNA `moment` (OpenCLIP candid-moment contrast) and, when the model is
           available, the director emotion probe (director_scoring.EMOTION_PROBES).
  result   per score: ROC-AUC with a bootstrap 90 % interval and the threshold with the
           highest true-positive rate at a false-positive rate of at most MAX_FPR (a clip
           without emotion counted as emotional would let the emotion minimum pass falsely,
           so the cut is set for credibility, not for the most hits); the Youden cut
           (best TPR − FPR) is reported alongside.

A threshold is only USED when the score separates the labels (lower interval bound > 0.55,
at least MIN_PER_CLASS clips per class); otherwise the previous fixed cut stays. The title
labels are weak (a title can lie); this is a calibration of an estimate, not a measurement
of feelings.

Usage: python -m carlecool.emotion_calibration  → data/emotion-calibration.json
"""
from __future__ import annotations

import json
import random
import re
from datetime import datetime, timezone
from pathlib import Path

PATH = Path("data/emotion-calibration.json")
LIBRARY = Path("data/footage-library.json")
MIN_PER_CLASS = 15
MIN_LOWER_AUC = 0.55
MAX_FPR = 0.2
DEFAULTS = {"moment": -0.0245, "probe": 0.5}  # the uncalibrated cuts (normalised 0.5)

POSITIVE = re.compile(r"\b(hug|hugs|hugging|embrac\w*|kiss\w*|laugh\w*|smil\w*|cry|crying|tears|celebrat\w*|"
                      r"cheer\w*|joy\w*|happy|happiness|love|lovers|couple|famil\w*|friends|friendship|reunion|"
                      r"danc\w*|mother|father|grandm\w*|grandp\w*|child|children|kids|baby|wedding|together|"
                      r"emotional|tender)\b")
NEGATIVE = re.compile(r"\b(aerial|drone|landscape|building|buildings|architecture|skyline|traffic|road|"
                      r"highway|empty|abstract|texture|background|timelapse|time lapse|sunset|ocean|waves|"
                      r"mountain|mountains|forest|car|cars|city|cityscape|street|machine|factory|clouds|sky)\b")


def label(title: str) -> int | None:
    t = (title or "").lower()
    if POSITIVE.search(t):
        return 1
    if NEGATIVE.search(t):
        return 0
    return None


def _auc(pos: list[float], neg: list[float]) -> float | None:
    if not pos or not neg:
        return None
    wins = sum((p > n) + 0.5 * (p == n) for p in pos for n in neg)
    return wins / (len(pos) * len(neg))


def _interval(pos, neg, rounds: int = 400, seed: int = 13) -> list[float] | None:
    if not pos or not neg:
        return None
    rng = random.Random(seed)
    vals = sorted(_auc([rng.choice(pos) for _ in pos], [rng.choice(neg) for _ in neg]) for _ in range(rounds))
    return [round(vals[int(0.05 * rounds)], 3), round(vals[int(0.95 * rounds) - 1], 3)]


def youden(pos: list[float], neg: list[float]) -> tuple[float, float, float] | None:
    """(threshold, true-positive rate, false-positive rate) with the best TPR − FPR."""
    if not pos or not neg:
        return None
    best = None
    for th in sorted(set(pos) | set(neg)):
        tpr = sum(p >= th for p in pos) / len(pos)
        fpr = sum(n >= th for n in neg) / len(neg)
        if best is None or tpr - fpr > best[1] - best[2] + 1e-12:
            best = (th, tpr, fpr)
    return best


def strict_cut(pos: list[float], neg: list[float], max_fpr: float = MAX_FPR) -> tuple[float, float, float] | None:
    """(threshold, TPR, FPR): the lowest threshold whose false-positive rate is ≤ max_fpr."""
    if not pos or not neg:
        return None
    for th in sorted(set(pos) | set(neg)):
        fpr = sum(n >= th for n in neg) / len(neg)
        if fpr <= max_fpr + 1e-12:
            return th, sum(p >= th for p in pos) / len(pos), fpr
    return None


def evaluate(rows: list[tuple[float, int]]) -> dict:
    pos = [v for v, y in rows if y == 1]
    neg = [v for v, y in rows if y == 0]
    auc, ci = _auc(pos, neg), _interval(pos, neg)
    yj = youden(pos, neg)
    cut = strict_cut(pos, neg)
    used = bool(cut and ci and len(pos) >= MIN_PER_CLASS and len(neg) >= MIN_PER_CLASS and ci[0] > MIN_LOWER_AUC)
    return {"n_positive": len(pos), "n_negative": len(neg), "auc": None if auc is None else round(auc, 3),
            "auc_ci90": ci, "threshold": None if not cut else round(cut[0], 5),
            "tpr": None if not cut else round(cut[1], 3), "fpr": None if not cut else round(cut[2], 3),
            "max_fpr": MAX_FPR, "youden_threshold": None if not yj else round(yj[0], 5), "used": used}


def library_items(path: Path = LIBRARY) -> list[dict]:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    items = doc.get("clips") or doc.get("items") or doc
    return list(items.values()) if isinstance(items, dict) else [x for x in items if isinstance(x, dict)]


def calibrate(items: list[dict], clip=None, director: str | None = None) -> dict:
    labelled = [(x, label(x.get("title") or "")) for x in items]
    labelled = [(x, y) for x, y in labelled if y is not None]
    out = {"method": "title-labelled library clips; threshold = highest TPR at FPR <= 0.2; bootstrap 90 % AUC interval",
           "created": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    rows = [(float(x["dna"]["moment"]), y) for x, y in labelled
            if isinstance((x.get("dna") or {}).get("moment"), (int, float))]
    out["moment"] = evaluate(rows)
    if clip is not None:
        from . import director_scoring
        probes = {}
        for name, prompts in director_scoring.EMOTION_PROBES.items():
            if director and name != director:
                continue
            dna = [x.get("dna") for x, _y in labelled]
            vals = director_scoring.probe_scores(dna, clip, prompts)
            probes[name] = evaluate([(v, y) for v, (_x, y) in zip(vals, labelled) if v is not None])
        out["probe"] = probes
    return out


def _load() -> dict:
    try:
        return json.loads(PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def threshold(kind: str, director: str | None = None) -> float:
    """The calibrated cut when the calibration separates the labels, else the fixed default."""
    doc = _load()
    entry = doc.get(kind) or {}
    if kind == "probe":
        entry = entry.get(director or "") or {}
    if entry.get("used") and isinstance(entry.get("threshold"), (int, float)):
        return float(entry["threshold"])
    return DEFAULTS[kind]


def main() -> int:
    from .semantic import load_clip, semantic_enabled
    clip = load_clip() if semantic_enabled() else None
    result = calibrate(library_items(), clip)
    PATH.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    m = result["moment"]
    print(f"Emotion calibration (moment): AUC {m['auc']} {m['auc_ci90']} on {m['n_positive']}+{m['n_negative']} "
          f"clips, threshold {m['threshold']} ({'used' if m['used'] else 'not used: fixed default'})")
    for name, p in (result.get("probe") or {}).items():
        print(f"  probe {name}: AUC {p['auc']} {p['auc_ci90']}, threshold {p['threshold']} "
              f"({'used' if p['used'] else 'not used'})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
