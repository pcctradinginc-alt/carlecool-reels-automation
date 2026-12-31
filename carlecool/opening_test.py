"""Opening test (owner, 23 Dec 2026): today's opening against the strongest picture at once.

Why: on TikTok people watch a median of 1.9 s, whatever the length of the Reel, and the opening
is named in 25 of the owner's 29 explained rejections.

usual  today's opening, unchanged (hook strategy "music", the format's own opener)
peak   the clip that would carry the climax opens the Reel, at its strongest measured moment

Every other rule is the same in both arms: song part, first cut on the music, no text hook,
length plan. A story format that brings its own opener (a steady clip, a teased action) cannot
carry the peak opening, so that arm uses Perfect Sync instead. The arm is balanced within each
director. The test ends by itself when both arms have `target` published Reels.

Judged by the average watch time on TikTok on day 2, only on posts TikTok really played out.
Report only: nothing here changes later Reels. The owner still approves every Reel.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import random
import statistics

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "data" / "opening-test.json"
STATE = ROOT / "data" / "state.json"
ARMS = ("usual", "peak")
STRATEGY = "peak"
OWN_OPENER = ("impossible_loop", "unfinished_action")   # formats that choose the first shot
MIN_VIEWS = 50   # fixed before the test: posts TikTok hardly showed say nothing about the opening
NEAR_S = 0.3     # the finished opening may be moved this much (loop seam, text in the picture)


def _read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def published(state: dict | None = None) -> dict[str, int]:
    state = _read(STATE) if state is None else state
    arms = [(r.get("reel_facts") or {}).get("opening_arm") for r in state.get("published") or []]
    return {a: arms.count(a) for a in ARMS}


def active() -> bool:
    from . import project
    cfg = _read(CONFIG)
    if project.mode() != project.REGULAR:
        return False            # the test rests and goes on afterwards
    if not cfg.get("on") or os.getenv("CARLECOOL_OPENING_TEST", "").strip().lower() == "off":
        return False
    return min(published().values()) < int(cfg["target"])


def forced_elsewhere() -> bool:
    """A manual factor or a revision: this Reel keeps what was asked for and does not count."""
    return any(os.getenv(k, "").strip() for k in
               ("CARLECOOL_HOOK", "CARLECOOL_EXPERIMENT", "CARLECOOL_FORMAT", "REVISE_COMMAND"))


def assign(previews: list[dict], director: str | None, run_key: str) -> str | None:
    """Arm of this Reel: the one this director had less often, then the rarer one overall."""
    if not director or forced_elsewhere() or not active():
        return None
    done = [p for p in previews if p.get("opening_arm") in ARMS]
    mine = [p for p in done if p.get("director") == director]

    def rank(arm):
        return (sum(p["opening_arm"] == arm for p in mine), sum(p["opening_arm"] == arm for p in done),
                hashlib.sha256(f"{run_key}|opening|{arm}".encode()).hexdigest())
    return min(ARMS, key=rank)


def realised(arm: str | None, details: dict) -> bool:
    """A peak Reel counts only when the finished edit really opens on the planned moment."""
    if arm != "peak":
        return arm == "usual"
    peak, plan = details.get("opening_peak") or {}, details.get("edit_plan") or []
    return bool(plan and peak.get("chosen") and peak.get("clip") == plan[0]["source_index"]
                and abs(float(plan[0]["source_offset"]) - float(peak["offset"])) <= NEAR_S)


# ---------------------------------------------------------------- evaluation
def _interval(a: list[float], b: list[float], n: int = 4000) -> list[float]:
    """90 % bootstrap interval of the difference of the medians (b − a)."""
    rng = random.Random(20261223)
    diffs = sorted(statistics.median(rng.choices(b, k=len(b))) - statistics.median(rng.choices(a, k=len(a)))
                   for _ in range(n))
    return [round(diffs[int(n * 0.05)], 2), round(diffs[int(n * 0.95) - 1], 2)]


def report(data: dict, platform: str = "tiktok", checkpoint: str = "d2") -> dict:
    from .performance import _latest, _num, watch_seconds
    target = int(_read(CONFIG).get("target") or 20)
    arms: dict[str, dict] = {}
    for entry in (data.get("posts") or {}).values():
        arm = (entry.get("facts") or {}).get("opening_arm")
        metrics = _latest(entry, checkpoint).get(platform)
        if arm not in ARMS or not metrics:
            continue
        row = arms.setdefault(arm, {"watch": [], "views": [], "left_out": 0})
        views, watch = _num(metrics, "views") or 0.0, watch_seconds(metrics)
        if views < MIN_VIEWS or watch is None:
            row["left_out"] += 1
            continue
        row["watch"].append(watch)
        row["views"].append(views)
    if not arms:
        return {}
    out: dict = {"arms": {a: {"n": len(r["watch"]), "left_out": r["left_out"],
                              "median_watch_s": round(statistics.median(r["watch"]), 2) if r["watch"] else None,
                              "median_views": round(statistics.median(r["views"])) if r["views"] else None}
                          for a, r in arms.items()}, "target": target, "result": "running"}
    usual, peak = (arms.get(a, {}).get("watch") or [] for a in ARMS)
    if len(usual) >= 5 and len(peak) >= 5:
        out["difference_s"] = round(statistics.median(peak) - statistics.median(usual), 2)
        out["interval_90"] = _interval(usual, peak)
        # no verdict before the planned number: looking early finds winners that are none
        if min(len(usual), len(peak)) >= target * 0.8:
            lo, hi = out["interval_90"]
            out["result"] = "peak" if lo > 0 else "usual" if hi < 0 else "no_difference"
    return out


def summary(result: dict) -> str:
    def number(x):
        return "–" if x is None else str(x).replace(".", ",")
    names = {"usual": "bisheriger Einstieg", "peak": "stärkstes Bild zuerst"}
    verdict = {"running": "läuft noch", "peak": "stärkstes Bild hält länger",
               "usual": "bisheriger Einstieg hält länger", "no_difference": "kein klarer Unterschied"}
    return "Anfangs-Test: " + " / ".join(
        f"{names[a]} {r['n']} Posts, {number(r['median_watch_s'])} s Sehdauer"
        for a, r in sorted(result["arms"].items(), key=lambda x: ARMS.index(x[0]))) \
        + f" ({verdict[result['result']]})"
