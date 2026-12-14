"""Per-director report (Creative Director System V2, owner brief 13 Dec 2026).

Sources (all existing, no new API):
  data/preview-history.json   delivered previews (director, theme, song, slot, version)
  data/owner-verdicts.json    rejections with reasons (and the director since V2)
  data/decisions.json         published / discarded decisions
  data/performance.json       platform numbers fetched by performance.yml (Zernio analytics)

Per director: deliveries, published, rejected, rejection reasons, themes and songs used, and
for TikTok and Instagram SEPARATELY: posts, median views, median completion rate, median
average watch time, shares / saves per 1,000 views. A value that was never measured is null
(never 0); the number of posts behind every median is given.

Usage: python -m carlecool.director_report [--since 2026-12-14] → data/director-report.json
"""
from __future__ import annotations

import json
import statistics
from collections import Counter
from pathlib import Path

PATH = Path("data/director-report.json")
PLATFORMS = ("tiktok", "instagram")


def _load(path: str) -> dict:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _median(vals):
    vals = [float(v) for v in vals if isinstance(v, (int, float))]
    return round(statistics.median(vals), 4) if vals else None


def _latest(entry: dict) -> dict:
    cps = entry.get("checkpoints") or {}
    for key in ("d28", "d7", "d2"):
        cp = cps.get(key) or {}
        if cp.get("valid", True) and cp.get("platforms"):
            return cp["platforms"]
    return {}


def _director(facts: dict) -> str | None:
    """Director of a Reel; V1 records name only the style ("lana" + variant "night" = NIGHT)."""
    if not facts:
        return None
    return facts.get("director") or ("night" if facts.get("variant") == "night" else facts.get("style"))


def platform_kpis(posts: list[dict]) -> dict:
    out = {}
    for platform in PLATFORMS:
        rows = [p for p in posts if platform in p["metrics"]]
        m = [p["metrics"][platform] for p in rows]
        views = [x.get("views") for x in m]
        def per_k(key):
            vals = [1000 * x[key] / x["views"] for x in m
                    if isinstance(x.get(key), (int, float)) and isinstance(x.get("views"), (int, float)) and x["views"] > 0]
            return _median(vals)
        completion = [x.get("completionRate") for x in m
                      if not (platform == "instagram" and x.get("completionRate") == 0)]  # Zernio placeholder
        out[platform] = {"posts": len(rows), "median_views": _median(views),
                         "median_completion": _median(completion),
                         "median_avg_watch_ms": _median([x.get("igReelsAvgWatchTime") for x in m]),
                         "shares_per_1000_views": per_k("shares"), "saves_per_1000_views": per_k("saves")}
    return out


def report(since: str | None = None) -> dict:
    history = (_load("data/preview-history.json").get("previews") or [])
    verdicts = _load("data/owner-verdicts.json").get("verdicts") or []
    decisions = _load("data/decisions.json").get("decisions") or []
    perf = (_load("data/performance.json").get("posts") or {})
    perf_rows = perf.values() if isinstance(perf, dict) else perf
    def recent(at):
        return since is None or str(at or "") >= since
    directors: dict[str, dict] = {}
    def row(name):
        return directors.setdefault(name, {"deliveries": 0, "regular": 0, "manual_tests": 0, "revisions": 0,
                                           "one_off_tests": 0, "unclassified": 0, "published": 0,
                                           "published_by_class": Counter(),
                                           "discarded": 0, "rejected": 0, "reasons": Counter(), "themes": Counter(),
                                           "songs": Counter(), "versions": Counter(), "posts": []})
    # P1 13 Dec: historical previews have no slot field — they were all counted as manual
    # tests (lana: 0 regular of 99). The run's real trigger decides now (run_class).
    from .run_class import classify
    column = {"regular": "regular", "manual": "manual_tests", "revision": "revisions", "test": "one_off_tests",
              "unknown": "unclassified"}
    for p in history:
        if not recent(p.get("at")):
            continue
        name = p.get("director") or p.get("style")
        if not name:
            continue
        r = row(name)
        cls = classify(p)
        r[column[cls]] += 1
        if cls == "revision":
            continue  # a revision is a new cut of a delivered Reel, not a new delivery
        r["deliveries"] += 1
        if p.get("theme"):
            r["themes"][p["theme"]] += 1
        if p.get("track_id"):
            r["songs"][str(p["track_id"])] += 1
        if p.get("director_version"):
            r["versions"][p["director_version"]] += 1
    for d in decisions:
        name = _director(d)
        if not name or not recent(d.get("at")):
            continue
        if d.get("decision") == "published":
            row(name)["published"] += 1
            row(name)["published_by_class"][classify(d)] += 1
        elif d.get("decision") == "discarded":
            row(name)["discarded"] += 1
    for v in verdicts:
        name = v.get("director")
        if not name or not recent(v.get("at")):
            continue
        r = row(name)
        r["rejected"] += 1
        for reason in v.get("reasons") or [v.get("reason")]:
            if reason:
                r["reasons"][reason] += 1
    for entry in perf_rows:
        facts = entry.get("facts") or {}
        name = _director(facts)
        if not name or not recent(entry.get("at")):
            continue
        metrics = _latest(entry)
        if metrics:
            row(name)["posts"].append({"metrics": {k: v for k, v in metrics.items() if k in PLATFORMS}})
    out = {}
    for name, r in sorted(directors.items()):
        decided = r["published"] + r["discarded"]
        out[name] = {"deliveries": r["deliveries"], "regular": r["regular"], "manual_tests": r["manual_tests"],
                     "revisions": r["revisions"], "one_off_tests": r["one_off_tests"],
                     "unclassified": r["unclassified"], "published": r["published"],
                     "published_by_class": dict(r["published_by_class"]), "discarded": r["discarded"], "rejected": r["rejected"],
                     "approval_rate": round(r["published"] / decided, 3) if decided else None,
                     "rejection_reasons": dict(r["reasons"].most_common()),
                     "themes": dict(r["themes"].most_common()), "songs_used": len(r["songs"]),
                     "versions": dict(r["versions"]), "platforms": platform_kpis(r["posts"])}
    from .kpi import records, success
    recs = [r for r in records() if not since or str(r.get("slot_key") or "") >= since]
    return {"since": since, "directors": out, "production_success": success(recs)}


def main(argv=None) -> int:
    import sys
    argv = list(sys.argv[1:] if argv is None else argv)
    since = argv[argv.index("--since") + 1] if "--since" in argv else None
    data = report(since)
    PATH.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    import os
    if os.getenv("GITHUB_ACTIONS") == "true":
        from .performance import commit_json
        # derived file, fully recomputed from the sources on every run
        commit_json(PATH, "director report [skip ci]", replace=True)
    for name, r in data["directors"].items():
        tt, ig = r["platforms"]["tiktok"], r["platforms"]["instagram"]
        print(f"{name:16} delivered {r['deliveries']:3} published {r['published']:3} rejected {r['rejected']:3} "
              f"| TikTok n={tt['posts']} views {tt['median_views']} | Instagram n={ig['posts']} views {ig['median_views']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
