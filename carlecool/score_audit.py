"""Which creative scores may decide? One place, one rule (owner, 27 Dec: "Bewertungsalgorithmen reduzieren").

Until 27 Dec two modules answered this from the same decisions with different methods: critic_audit.py
(ROC-AUC) and calibration.py (distance of two medians, which multiplied weights by 0.5 or 1.5). Both also
mixed values whose meaning had changed: `plan.opening` was the opener's clip quality until 15 Dec and the
measured first frame after that, `plan.total` was put together in three ways. This module replaces both.

A score decides only when it is VALIDATED, for stock and for private material separately:
  1. only values of today's definition count, one Reel = one observation;
  2. the older third must point the right way, the newer two thirds must confirm it (MIN_TEST Reels,
     MIN_CLASS of each kind): what is found in the first part is tested on data it never saw;
  3. the lower end of the interval must be above 0.5 after correction for the number of scores tested at
     once (with a dozen scores one of them always looks good by chance) and for LOOKS, because the same
     growing data is tested again several times a day.
A report older than MAX_AGE_DAYS proves nothing any more.
Everything else is written down (report only) and changes nothing. "misleading" = the same test passed in
the wrong direction. The owner's explicit reasons in the reject form act on their own (critic.choose).

Two questions, two kinds of evidence:
  REEL_SCORES  did he publish the Reel or discard it?      (decisions.json, owner-verdicts.json)
  CLIP_SCORES  which clips of a Reel did he exchange?       (replaced-clips.json, compared inside one Reel)

    python -m carlecool.score_audit        # writes data/score-audit.json
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

PATH = Path("data/score-audit.json")
MIN_FIRST, MIN_TEST, MIN_CLASS = 20, 40, 10          # Reels: older part, newer part, of each kind in it
MIN_FIRST_REELS, MIN_TEST_REELS = 10, 15             # clip scores: Reels with an exchanged clip
ROUNDS = 2000
LOOKS = 10             # corrected for ten independent looks at the growing data (docs/scores.md: what that gives)
MAX_AGE_DAYS = 14      # as performance.model_gate: without the daily job nothing stays proven
CLIP_KEYS = ("moment", "quality", "ref_score", "sharpness", "noise", "blockiness")  # numbers kept of a private clip
FAVOURITE_WEIGHT = 3  # a favourite counts like three ordinary good Reels (only where weights are used)


def _plan(key, needs=None, without=None):
    def read(d):
        p = d.get("plan") or {}
        if (needs and needs not in p) or (without and without in p):
            return None
        return p.get(key)
    return read


def _first_frame(d):
    p = d.get("plan") or {}
    return p["first_frame"] if "first_frame" in p else p.get("opening") if "before_opening" in p else None


REEL_SCORES = {
    "coherence": _plan("coherence"), "quality": _plan("quality"), "variety": _plan("variety"),
    "distinct": _plan("distinct"), "fresh": _plan("fresh"), "moment": _plan("moment"),
    "opening": _plan("opening", without="before_opening"),      # quality of the first clip
    "first_frame": _first_frame,                                # opening.candidate_score, since 16 Dec
    "reference": _plan("reference"),                            # closeness to the reference pictures
    "clip_fit": _plan("clip_fit"),                              # the director's score of the clips, since 27 Dec
    "functions": _plan("functions"),                            # clips in the place they fit, since 27 Dec
    "storyboard": _plan("total", needs="picked"),               # fixed weights, since 27 Dec
    "critic": lambda d: d.get("critic"),                        # the finished video
}
# the scores that can choose between the three edits, and their key in critic.plan_score
PLAN_KEYS = dict({k: k for k in REEL_SCORES if k not in ("critic", "storyboard")}, storyboard="total")
CLIP_SCORES = ("moment", "quality", "ref_score", "director_fit", "learned_traits")


# ---- the owner's answers
def labelled(decisions: dict, verdicts: dict) -> list[tuple[dict, int, int]]:
    """(decision, label, weight) — owner, 10 Dec: "Veröffentlichung nicht automatisch mit hoher
    künstlerischer Qualität gleichsetzen". good = favourite (weight 3) or published and never
    rejected in the form; bad = discarded or rejected — even when it was published anyway;
    a revision request is neither. A Reel without an answer never appears here."""
    from .decisions import published_targets, strength
    from .run_class import training  # one-off test workflows are no training data (P0 13 Dec)
    from .verdicts import is_rejection
    # audit, 13 Dec: a rejection says nothing about the Reel before it (no "better" bonus)
    worse = {int(v["issue"]) for v in (verdicts.get("verdicts") or []) if is_rejection(v)}
    try:
        favs = {int(r["issue"]) for r in json.loads(Path("data/favourites.json").read_text(encoding="utf-8")).get("reels") or []}
    except (OSError, ValueError, KeyError, TypeError):
        favs = set()
    targets = published_targets()
    out = []
    for d in training(decisions.get("decisions") or []):
        n = int(d.get("issue", 0))
        if n in favs:
            out.append((d, 1, FAVOURITE_WEIGHT))
        elif d.get("decision") == "discarded" or n in worse:
            out.append((d, 0, 1))
        elif d.get("decision") == "published":
            # TikTok and Instagram counts double; one platform (esp. TikTok only) is a weaker yes
            out.append((d, 1, strength(n, targets)))
    return out


def is_private(clip_id) -> bool:
    return str(clip_id or "").startswith("scene-")


def source_of(ids) -> str:
    """"private" when at least half of the clips come from the owner's archive, else "stock"."""
    ids = list(ids or [])
    return "private" if ids and sum(map(is_private, ids)) * 2 >= len(ids) else "stock"


# ---- statistics
def auc(good, bad) -> float | None:
    """Probability that a random good one scores higher than a random bad one; 0.5 = coin toss."""
    if not len(good) or not len(bad):
        return None
    return float(_wins(good, bad).mean())


def _wins(good, bad):
    import numpy as np
    g, b = np.asarray(good, dtype=float)[:, None], np.asarray(bad, dtype=float)[None, :]
    return (g > b) + 0.5 * (g == b)


def _bounds(values, tail: float) -> tuple[float, float]:
    import numpy as np
    return tuple(round(float(q), 3) for q in np.quantile(values, [tail, 1 - tail]))


def _strict_bounds(value: float, values, tests: int) -> tuple[float, float]:
    """(lower bound for a proof, upper bound for a warning) around `value`: 5 % divided by the number of scores.
    The lower one is divided by LOOKS too: a false proof changes the production, a false warning only leaves a
    score out. Such thin tails cannot be read off ROUNDS draws: the spread of the draws and the normal curve
    give them."""
    from statistics import NormalDist, stdev
    spread = stdev(float(v) for v in values)
    reach = [NormalDist().inv_cdf(1 - 0.05 / n) * spread for n in (tests * LOOKS, tests)]
    return round(value - reach[0], 3), round(value + reach[1], 3)


def _reel_bootstrap(good, bad, seed=7):
    import numpy as np
    rng, wins = np.random.default_rng(seed), _wins(good, bad)
    return [wins[rng.integers(0, len(good), len(good))][:, rng.integers(0, len(bad), len(bad))].mean()
            for _ in range(ROUNDS)]


def _verdict(first: float | None, low: float, high: float) -> str:
    if first is not None and first > 0.5 and low > 0.5:
        return "validated"
    if first is not None and first < 0.5 and high < 0.5:
        return "misleading"
    return "not predictive"


def judge_reels(rows: list[tuple[float, int]], tests: int = 1) -> dict:
    """rows = (value, label), oldest first."""
    good, bad = [v for v, lab in rows if lab], [v for v, lab in rows if not lab]
    out = {"n_good": len(good), "n_bad": len(bad), "right": None, "ci90": None, "status": "insufficient"}
    if len(good) < 3 or len(bad) < 3:
        return out
    out.update(right=round(auc(good, bad), 3), ci90=_bounds(_reel_bootstrap(good, bad), 0.05))
    cut = max(MIN_FIRST, len(rows) // 3)
    old, new = rows[:cut], rows[cut:]
    g, b = [v for v, lab in new if lab], [v for v, lab in new if not lab]
    if len(new) < MIN_TEST or min(len(g), len(b)) < MIN_CLASS:
        return out
    first = auc([v for v, lab in old if lab], [v for v, lab in old if not lab])
    low, high = _strict_bounds(auc(g, b), _reel_bootstrap(g, b), tests)
    return dict(out, older=None if first is None else round(first, 3), newer=round(auc(g, b), 3),
                newer_bounds=(low, high), status=_verdict(first, low, high))


def judge_clips(reels: list[tuple[list[float], list[float]]], tests: int = 1) -> dict:
    """reels = (values of the kept clips, values of the exchanged clips) per Reel, oldest first. Only clips
    of the same Reel are compared: director, theme and song are then equal for both."""
    import numpy as np
    reels = [(k, x) for k, x in reels if k and x]
    out = {"reels": len(reels), "exchanged": sum(len(x) for _, x in reels), "right": None, "ci90": None,
           "status": "insufficient"}
    if len(reels) < 5:
        return out
    won = np.array([_wins(k, x).sum() for k, x in reels])
    pairs = np.array([len(k) * len(x) for k, x in reels], dtype=float)

    def share(i):
        return float(won[i].sum() / pairs[i].sum())

    def bootstrap(i):
        rng = np.random.default_rng(7)
        return [share(rng.choice(i, len(i))) for _ in range(ROUNDS)]
    every = np.arange(len(reels))
    out.update(right=round(share(every), 3), ci90=_bounds(bootstrap(every), 0.05))
    cut = max(MIN_FIRST_REELS, len(reels) // 3)
    old, new = every[:cut], every[cut:]
    if len(new) < MIN_TEST_REELS:
        return out
    low, high = _strict_bounds(share(new), bootstrap(new), tests)
    return dict(out, older=round(share(old), 3), newer=round(share(new), 3), newer_bounds=(low, high),
                status=_verdict(share(old), low, high))


# ---- the audit
def _exchanged(replaced: dict) -> list[tuple[dict, list[str], list[str]]]:
    """(first record of the Reel, kept ids, exchanged ids), oldest Reel first."""
    by: dict[int, tuple[dict, list[str], list[str]]] = {}
    for c in replaced.get("clips") or []:
        row = by.setdefault(int(c["issue"]), (c, [], []))
        row[1].extend(k for k in c.get("kept_ids") or [] if k not in row[1])
        row[2].append(str(c["id"]))
    return [(c, [k for k in kept if k not in gone], gone) for _, (c, kept, gone) in sorted(by.items())]


def _clip_value(name: str, cid: str, record: dict, library: dict, floors: dict) -> float | None:
    # a private scene is not in the public library: its numbers were kept with the exchange (replaced.record)
    entry = library.get(cid) or {"dna": (record.get("values") or {}).get(cid)}
    dna = entry.get("dna") or {}
    if name == "learned_traits":
        from .replaced import trait_penalty
        return -trait_penalty(dna, floors) if dna and floors else None
    if name == "director_fit":
        from . import direction, theme_gate
        from .library import v2_fit
        director, theme = record.get("director"), record.get("theme")
        if not director or not direction.is_v2(director) or cid not in library:
            return None
        return v2_fit(dict(entry, id=cid), director, theme, None, theme_gate.topic_rule(director, theme), uses=0)["score"]
    value = dna.get(name)
    return float(value) if isinstance(value, (int, float)) else None


def audit(decisions: dict, verdicts: dict, replaced: dict | None = None, library: dict | None = None) -> dict:
    from .replaced import learned_floors
    rows = sorted(labelled(decisions, verdicts), key=lambda r: int(r[0].get("issue") or 0))
    out = {"version": 1, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "decisions": len(decisions.get("decisions") or []), "labelled": len(rows), "reels": {}, "clips": {}}
    for name, value in REEL_SCORES.items():
        out["reels"][name] = {}
        for source in ("stock", "private"):
            seen = [(float(v), lab) for d, lab, _w in rows if source_of(d.get("video_ids")) == source
                    and isinstance(v := value(d), (int, float))]
            out["reels"][name][source] = judge_reels(seen, len(REEL_SCORES))
    reels = _exchanged(replaced or {})
    out["clips"] = {name: {} for name in CLIP_SCORES}
    for source, wanted in (("stock", False), ("private", True)):
        def known(ids, record):
            return [c for c in ids if is_private(c) == wanted and (c in (library or {}) or c in (record.get("values") or {}))]
        # weaknesses learned from the exchanges before the first Reel they are tested on, never from later ones
        usable = [r["issue"] for r, kept, gone in reels if known(kept, r) and known(gone, r)]
        first_test = usable[cut] if len(usable) > (cut := max(MIN_FIRST_REELS, len(usable) // 3)) else float("inf")
        floors = learned_floors([c for c in (replaced or {}).get("clips") or [] if c["issue"] < first_test])
        for name in CLIP_SCORES:
            def values(ids, record):
                found = [_clip_value(name, c, record, library or {}, floors) for c in known(ids, record)]
                return [v for v in found if v is not None]
            out["clips"][name][source] = judge_clips([(values(kept, r), values(gone, r)) for r, kept, gone in reels],
                                                     len(CLIP_SCORES))
    return out


@lru_cache(maxsize=1)
def load() -> dict:
    try:
        data = json.loads(PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def status(kind: str, name: str, source: str, report: dict | None = None) -> str:
    report = load() if report is None else report
    return (((report.get(kind) or {}).get(name) or {}).get(source) or {}).get("status") or "insufficient"


def fresh(report: dict, now: datetime | None = None) -> bool:
    try:
        age = (now or datetime.now(timezone.utc)) - datetime.fromisoformat(str(report.get("at")))
    except (TypeError, ValueError):
        return False
    return age.days < MAX_AGE_DAYS


def decides(kind: str, name: str, source: str, report: dict | None = None) -> bool:
    """May this score change what production does? Without a report, or with an old one: no."""
    report = load() if report is None else report
    return status(kind, name, source, report) == "validated" and fresh(report)


def proven(report: dict) -> list[str]:
    return [f"{name} ({source})" for kind in ("reels", "clips") for name, by in (report.get(kind) or {}).items()
            for source in by if decides(kind, name, source, report)]


def lines(report: dict) -> list[str]:
    out = []
    for kind in ("reels", "clips"):
        for name, by in report[kind].items():
            for source, r in by.items():
                n = f"{r['n_good']}+{r['n_bad']}" if kind == "reels" else f"{r['exchanged']} in {r['reels']} Reels"
                out.append(f"{kind:5} {name:15} {source:7} {n:>16}  right {r['right']} {r['ci90']} → {r['status']}")
    return out


def main() -> int:
    from . import decisions, library, replaced, verdicts
    report = audit(decisions.load(), verdicts.load(), replaced.load(), library.load().get("clips") or {})
    PATH.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    load.cache_clear()
    print("\n".join(lines(report)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
