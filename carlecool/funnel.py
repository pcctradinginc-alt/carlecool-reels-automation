"""Search-and-rejection funnel per footage source (owner, 11 Dec).

Every run counts, per source, how much material passes each stage:

  searches, raw_hits            – is the source searched enough, how productive is it?
  licence_excluded              – legally unsuitable
  content_excluded              – word / picture gates (too strict?)
  scene_failed                  – theme / scene check of the finished clip
  download_errors               – technical problems
  quality_failed                – the material is really weak
  cap_reached                   – good material dropped by a limit (motif cap, slot limit)
  missing_cache                 – catalogued clip whose file is gone
  refetched                     – lost library files fetched again
  used                          – in the Reel
  accepted                      – in a Reel the owner published (from decisions, at report time)

data/source-funnel.json: {"version": 1, "runs": [{"run", "at", "kind", "theme", "counts": {source: {stage: n}}}]}
(last 120 runs). `python -m carlecool.funnel` commits it; `--report` prints the table.

Production funnel (audit, 13 Dec): per Reel, how much material was there at each step —
  catalogued        library clips catalogued in all
  reachable         library clips of this director with a file + fresh stock candidates
  on_theme          of those: passing the director / theme filters and the theme gate
  downloaded        clips actually fetched for this Reel (stock, library, archive, signature)
  accepted          after the visual checks (scene, theme gate, coherence, duplicates)
  rendered          clips in the final edit
  screen_time       seconds on screen per rendered clip
  owner             the owner's decision, joined at report time (`--production`)
stored as runs[].production and in reel_facts["production_funnel"].
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

PATH = Path(__file__).resolve().parent.parent / "data" / "source-funnel.json"
STAGES = ("searches", "raw_hits", "licence_excluded", "content_excluded", "scene_failed", "download_errors",
          "quality_failed", "cap_reached", "missing_cache", "refetched", "used", "accepted")
KEEP_RUNS = 120
_COUNTS: dict[str, dict[str, int]] = {}
META: dict = {}
PRODUCTION_STAGES = ("catalogued", "reachable", "on_theme", "downloaded", "accepted", "rendered")
PRODUCTION: dict = {}


def production(**stages) -> None:
    """Record production-funnel stages (numbers) or details (dicts) of this Reel."""
    for k, v in stages.items():
        if v is not None:
            PRODUCTION[k] = v


def production_record() -> dict:
    return {k: PRODUCTION[k] for k in PRODUCTION}

# id prefix → source (library ids, archive ids)
PREFIX = {"pxb-": "pixabay", "pl-": "prelinger", "nara-": "nara", "wm-": "wikimedia",
          "eu-": "europeana", "pt-": "peertube", "ov-": "openverse", "dvids-": "dvids", "nasa-": "nasa"}


def source_of(video_or_id) -> str:
    src = getattr(video_or_id, "source", None)
    if src:
        return str(src)
    cid = str(video_or_id)
    return next((s for p, s in PREFIX.items() if cid.startswith(p)), "coverr")


def note(source, stage: str, n: int = 1) -> None:
    if stage not in STAGES or not n:
        return
    if stage == "used" and not isinstance(source, str):
        META.setdefault("used_ids", []).append(str(getattr(source, "id", "")))
    src = (source if isinstance(source, str) and not any(source.startswith(p) for p in PREFIX)
           else source_of(source))
    c = _COUNTS.setdefault(src, {})
    c[stage] = c.get(stage, 0) + int(n)


def counts() -> dict:
    return {s: dict(c) for s, c in _COUNTS.items()}


def reset() -> None:
    _COUNTS.clear()
    META.clear()
    PRODUCTION.clear()


def load() -> dict:
    try:
        data = json.loads(PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("runs"), list):
            return data
    except (OSError, ValueError):
        pass
    return {"version": 1, "runs": []}


def save(kind: str = "reel") -> None:
    """Append this run (idempotent per run id); only in the workflow (never from tests)."""
    if not _COUNTS or (os.getenv("GITHUB_ACTIONS") != "true" and not META.get("force")):
        return
    data = load()
    run = os.getenv("GITHUB_RUN_ID") or "local"
    data["runs"] = [r for r in data["runs"] if not (r.get("run") == run and r.get("kind") == kind)]
    data["runs"].append({"run": run, "kind": kind, "theme": META.get("theme"),
                         "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "counts": counts(),
                         "used_ids": list(dict.fromkeys(META.get("used_ids") or [])),
                         **({"production": production_record()} if PRODUCTION else {})})
    data["runs"] = data["runs"][-KEEP_RUNS:]
    PATH.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def merge(remote: dict, local: dict) -> dict:
    seen = {(r.get("run"), r.get("kind")) for r in local.get("runs") or []}
    runs = [r for r in remote.get("runs") or [] if (r.get("run"), r.get("kind")) not in seen] + list(local.get("runs") or [])
    runs.sort(key=lambda r: r.get("at") or "")
    return {"version": 1, "runs": runs[-KEEP_RUNS:]}


def _published_ids() -> set[str]:
    try:
        from . import decisions
        return {str(v) for d in decisions.load().get("decisions") or [] if d.get("decision") == "published"
                for v in d.get("video_ids") or []}
    except Exception:
        return set()


def _accepted(runs: list[dict]) -> dict[str, int]:
    """Same window as the search counts: clips USED in these runs whose Reel was published."""
    published = _published_ids()
    out: dict[str, int] = {}
    for r in runs:
        for vid in r.get("used_ids") or []:
            if vid in published:
                s = source_of(vid)
                out[s] = out.get(s, 0) + 1
    return out


def totals(last: int = 30, kind: str | None = None) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    runs = [r for r in load()["runs"] if kind is None or r.get("kind") == kind][-last:]
    for r in runs:
        for s, c in (r.get("counts") or {}).items():
            t = out.setdefault(s, {})
            for k, v in c.items():
                t[k] = t.get(k, 0) + int(v)
    for s, n in _accepted(runs).items():
        out.setdefault(s, {})["accepted"] = n
    return out


def yield_rate(source: str, last: int = 30) -> float | None:
    """Used clips per raw hit over the last runs (None: too little data)."""
    t = totals(last, "reel").get(source) or {}
    raw = t.get("raw_hits", 0)
    return t.get("used", 0) / raw if raw >= 50 else None


def report(last: int = 30) -> str:
    t = totals(last)
    if not t:
        return "Noch keine Trichter-Daten."
    cols = [s for s in STAGES]
    lines = ["source".ljust(11) + " ".join(c[:9].rjust(9) for c in cols)]
    for s in sorted(t, key=lambda s: -t[s].get("raw_hits", 0)):
        lines.append(s.ljust(11) + " ".join(str(t[s].get(c, 0)).rjust(9) for c in cols))
    return "\n".join(lines)


def production_report(last: int = 30) -> str:
    """Per Reel: catalogued → reachable → on theme → downloaded → accepted → rendered,
    seconds on screen, and the owner's decision (decisions.json, joined by run id)."""
    try:
        from . import decisions
        owner = {str(d.get("run_id")): d.get("decision") for d in decisions.load().get("decisions") or []
                 if d.get("run_id")}
    except Exception:
        owner = {}
    runs = [r for r in load()["runs"] if r.get("kind") == "reel" and r.get("production")][-last:]
    if not runs:
        return "Noch keine Produktions-Trichter."
    cols = PRODUCTION_STAGES
    lines = ["run".ljust(12) + "theme".ljust(16) + " ".join(c[:10].rjust(10) for c in cols)
             + "  screen_s  owner"]
    for r in runs:
        p = r["production"]
        secs = sum((p.get("screen_time") or {}).values())
        lines.append(str(r.get("run"))[:11].ljust(12) + str(r.get("theme") or "")[:15].ljust(16)
                     + " ".join(str(p.get(c, "–")).rjust(10) for c in cols)
                     + f"  {secs:8.1f}  {owner.get(str(r.get('run')), 'offen')}")
    return "\n".join(lines)


def main() -> int:
    import sys
    if "--report" in sys.argv:
        print(report())
        return 0
    if "--production" in sys.argv:
        print(production_report())
        return 0
    if not PATH.is_file() or os.getenv("GITHUB_ACTIONS") != "true":
        print("Source funnel: nothing to record")
        return 0
    try:
        from .performance import commit_json
        commit_json(PATH, "funnel: search and rejection counts per source [skip ci]", merge_remote=merge)
        print("Source funnel recorded")
    except Exception as exc:
        from .health import note
        note("funnel", "source funnel not stored", "error", exc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
