"""Critic audit (Creative Director System V2, owner brief 13 Dec 2026).

Question: does the Visual Critic (overall score and each storyboard part) separate the
Reels the owner kept from the ones he discarded or rejected? Measure: ROC-AUC (probability
that a random good Reel scores higher than a random bad one; 0.5 = coin toss), computed
with the Mann–Whitney U statistic on the labelled decisions (calibration.labelled: favourite or
published and never rejected = good; discarded / rejected = bad), plus a bootstrap 90 %
interval so a small sample is not over-read. Audit 13 Dec (F03): ONE observation per Reel —
the calibration weights (favourite ×3, both platforms ×2) are not copies of a Reel and would
inflate n and narrow the interval (pseudoreplication).

Consequence (critic_weight): a score counts as "validated" only with n ≥ MIN_N and the lower
bound of its interval above 0.5. An unvalidated score does not decide (UNVALIDATED_WEIGHT 0):
the storyboard is chosen by the director's measured clip scores; only when the owner's own
feedback activated a lever (verdicts.feedback boosts) does the storyboard score carry it,
with FEEDBACK_WEIGHT. The Visual Critic's overall score is recorded, never used to decide.

Usage: python -m carlecool.critic_audit  → data/critic-audit.json
"""
from __future__ import annotations

import json
import random
from datetime import datetime, timezone
from pathlib import Path

PATH = Path("data/critic-audit.json")
MIN_N = 40
VALIDATED_WEIGHT = 0.6
UNVALIDATED_WEIGHT = 0.0  # audit 13 Dec (F02): an unvalidated score does not decide at all
FEEDBACK_WEIGHT = 0.3  # ... except for the owner's own feedback levers (verdicts.feedback boosts)


def auc(good: list[float], bad: list[float]) -> float | None:
    """Mann–Whitney ROC-AUC with ties counted half; None without both classes."""
    if not good or not bad:
        return None
    wins = 0.0
    for g in good:
        for b in bad:
            wins += 1.0 if g > b else 0.5 if g == b else 0.0
    return wins / (len(good) * len(bad))


def interval(good: list[float], bad: list[float], rounds: int = 500, seed: int = 7) -> tuple | None:
    if len(good) < 3 or len(bad) < 3:
        return None
    rng = random.Random(seed)
    vals = sorted(auc([rng.choice(good) for _ in good], [rng.choice(bad) for _ in bad]) for _ in range(rounds))
    return round(vals[int(0.05 * rounds)], 3), round(vals[int(0.95 * rounds) - 1], 3)


def _split(rows, value) -> tuple[list[float], list[float]]:
    good, bad = [], []
    for d, lab, w in rows:
        v = value(d)
        if v is None:
            continue
        (good if lab else bad).append(float(v))  # one Reel = one observation (no weight copies)
    return good, bad


def _row(good, bad) -> dict:
    a = auc(good, bad)
    ci = interval(good, bad)
    n = len(good) + len(bad)
    validated = bool(a is not None and n >= MIN_N and ci and ci[0] > 0.5)
    return {"auc": None if a is None else round(a, 3), "ci90": ci, "n_good": len(good), "n_bad": len(bad),
            "status": ("validated" if validated else "insufficient" if n < MIN_N or a is None
                       else "not predictive")}


def audit(decisions: dict, verdicts: dict) -> dict:
    from .calibration import PLAN_PARTS, labelled
    rows = labelled(decisions, verdicts)
    out = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "min_n": MIN_N,
           "decisions": len(decisions.get("decisions") or []), "labelled": len(rows)}
    out["critic_score"] = _row(*_split(rows, lambda d: d.get("critic")))
    out["plan_total"] = _row(*_split(rows, lambda d: (d.get("plan") or {}).get("total")))
    out["plan_parts"] = {p: _row(*_split(rows, lambda d, p=p: (d.get("plan") or {}).get(p))) for p in PLAN_PARTS}
    by = {}
    for key in sorted({str(d.get("director") or d.get("style") or "") for d, _l, _w in rows} - {""}):
        sub = [(d, lab, w) for d, lab, w in rows if str(d.get("director") or d.get("style") or "") == key]
        by[key] = _row(*_split(sub, lambda d: d.get("critic")))
    out["critic_score_by_director"] = by
    out["critic_weight"] = critic_weight(out)
    return out


def critic_weight(report: dict | None = None) -> float:
    """Weight of the critic's storyboard score when a storyboard is chosen (rest: the
    director's measured clip scores)."""
    if report is None:
        try:
            report = json.loads(PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return UNVALIDATED_WEIGHT
    status = (report.get("plan_total") or {}).get("status")
    return VALIDATED_WEIGHT if status == "validated" else UNVALIDATED_WEIGHT


def main() -> int:
    decisions = json.loads(Path("data/decisions.json").read_text(encoding="utf-8"))
    from .verdicts import load
    report = audit(decisions, load())
    PATH.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    s = report["critic_score"]
    print(f"Critic score: ROC-AUC {s['auc']} (90 % {s['ci90']}), n {s['n_good']}+{s['n_bad']} → {s['status']}")
    p = report["plan_total"]
    print(f"Storyboard score: ROC-AUC {p['auc']} (90 % {p['ci90']}), n {p['n_good']}+{p['n_bad']} → {p['status']}")
    for part, row in report["plan_parts"].items():
        print(f"  {part:10} AUC {row['auc']} {row['ci90']} n {row['n_good']}+{row['n_bad']} {row['status']}")
    print(f"Critic weight in the storyboard choice: {report['critic_weight']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
