"""Adaptive search-term rotation (owner, 10 Dec).

Each run prefers terms that were searched longest ago (exploration) and, among those,
the terms that brought the most new usable material (exploitation). Terms with no hits
three runs in a row go to the back. Per term and provider the file records:

  searches, total_results, unique_results (not seen in recent Reels), selected (clips that
  made it into the Reel), last_searched; derived: duplicate_rate, selection_rate,
  search_yield (selected clips per request).

data/search-rotation.json: {"version": 2, "terms": {"<theme>|<term>": {"last": iso, "zero": n,
  "providers": {"coverr": {...}, "pixabay": {...}}}}}
Active only with CARLECOOL_SEARCH_ROTATION=on (the daily-reel render step).
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

PATH = Path(__file__).resolve().parent.parent / "data" / "search-rotation.json"
ZERO_STREAK = 3
THEME_KEY = ""                                 # "<director>/<theme>" of this run (set by main)
_RUN: dict[str, dict[str, dict[str, int]]] = {}  # term -> provider -> counters, this run
_SELECTED: dict[str, int] = {}                  # term -> clips of this term in the Reel
_BASE: dict | None = None
COUNTERS = ("searches", "total_results", "unique_results", "selected")


def enabled() -> bool:
    return os.getenv("CARLECOOL_SEARCH_ROTATION", "").strip().lower() in ("on", "true", "1")


def load() -> dict:
    try:
        data = json.loads(PATH.read_text(encoding="utf-8"))
        return data if isinstance(data.get("terms"), dict) else {"version": 2, "terms": {}}
    except (FileNotFoundError, ValueError, AttributeError):
        return {"version": 2, "terms": {}}


def metrics(entry: dict) -> dict:
    """Summed over providers + derived rates."""
    s = {c: 0 for c in COUNTERS}
    for p in (entry.get("providers") or {}).values():
        for c in COUNTERS:
            s[c] += int(p.get(c) or 0)
    s["duplicate_rate"] = round(1 - s["unique_results"] / s["total_results"], 3) if s["total_results"] else None
    s["selection_rate"] = round(s["selected"] / s["unique_results"], 3) if s["unique_results"] else None
    s["search_yield"] = round(s["selected"] / s["searches"], 3) if s["searches"] else None
    return s


_QUALITY: dict[str, dict] | None = None


def term_quality() -> dict[str, dict]:
    """Per search term (lower case), from data already kept elsewhere — no second store:
    the footage library (Shot DNA: relevance to the owner's references `ref_score`, image
    `quality`) and the owner's decisions (published +1 / discarded −1 per motif)."""
    global _QUALITY
    if _QUALITY is not None:
        return _QUALITY
    out: dict[str, dict] = {}
    try:
        from . import library
        for e in (library.load().get("clips") or {}).values():
            q = str(e.get("query") or "").lower()
            dna = e.get("dna") or {}
            if not q or dna.get("quality") is None:
                continue
            r = out.setdefault(q, {"clips": 0, "quality": 0.0, "relevance": 0.0, "published": 0})
            r["clips"] += 1
            r["quality"] += float(dna.get("quality") or 0)
            r["relevance"] += float(dna.get("ref_score") or 0)
    except Exception as exc:
        from .health import note
        note("search rotation", "clip quality per term not read", "warn", exc)
    for r in out.values():
        r["quality"] = round(r["quality"] / r["clips"], 3)
        r["relevance"] = round(r["relevance"] / r["clips"], 3)
    try:
        from . import decisions
        for motif, score in decisions.scores()[1].items():
            out.setdefault(motif, {"clips": 0, "quality": None, "relevance": None, "published": 0})["published"] = score
    except Exception as exc:
        from .health import note
        note("search rotation", "owner decisions per term not read", "warn", exc)
    _QUALITY = out
    return out


def _value(entry: dict, term: str = "") -> float:
    """Expected worth of searching the term again (higher = better):
    usable yield (Reel clips per request), novelty (1 − duplicate rate), the look of its
    library clips (Shot DNA quality and reference relevance) and the owner's verdict on
    Reels that used it. Unknown parts stay neutral, so new terms keep getting explored."""
    m = metrics(entry)
    q = term_quality().get(term.lower()) or {}
    value = 0.5 if not m["searches"] else min(1.0, m["search_yield"] or 0.0)
    if m["duplicate_rate"] is not None:
        value += 0.3 * (1 - m["duplicate_rate"])
    if q.get("quality") is not None:
        # centred on a typical library clip (quality ~0.55, reference relevance ~0.30)
        value += 0.4 * (q["quality"] - 0.55) + 1.0 * ((q["relevance"] or 0) - 0.30)
    value += 0.15 * max(-3, min(3, q.get("published") or 0))
    return value


def order(theme_key: str, words: list[str]) -> list[str]:
    """Never searched first, then oldest search; dead terms (zero streak) last. Stable."""
    if not enabled():
        return list(words)
    terms = load()["terms"]

    def key(w):
        e = terms.get(f"{theme_key}|{w}") or {}
        return (int(e.get("zero") or 0) >= ZERO_STREAK, str(e.get("last") or ""))
    return sorted(words, key=key)


def pick(theme_key: str, words: list[str], n: int) -> list[str]:
    """n terms: the 2n longest-unsearched, of which the n with the best yield."""
    if n <= 0:
        return []
    aged = order(theme_key, words)
    if not enabled():
        return aged[:n]
    terms = load()["terms"]
    window = aged[:2 * n]
    best = sorted(window, key=lambda w: -_value(terms.get(f"{theme_key}|{w}") or {}, w))[:n]
    return [w for w in window if w in best]  # keep the mixed (round-robin) order


def note_hits(term: str, hits: int, provider: str = "coverr", unique: int | None = None) -> None:
    """A provider really searched `term` (terms a provider never reached stay unmarked)."""
    from . import funnel
    funnel.note(provider, "searches")
    funnel.note(provider, "raw_hits", int(hits))
    if not THEME_KEY:
        return
    c = _RUN.setdefault(term, {}).setdefault(provider, {k: 0 for k in COUNTERS})
    c["searches"] += 1
    c["total_results"] += int(hits)
    c["unique_results"] += int(hits if unique is None else unique)


def note_selected(videos) -> None:
    """Clips that made it into the Reel, credited to the search term that found them."""
    for v in videos:
        q = getattr(v, "query", "") or ""
        if q in _RUN:
            _SELECTED[q] = _SELECTED.get(q, 0) + 1
            prov = getattr(v, "source", "") if getattr(v, "source", "") in _RUN[q] else next(iter(_RUN[q]))
            _RUN[q][prov]["selected_run"] = _RUN[q][prov].get("selected_run", 0) + 1


def updated(data: dict, now: str | None = None) -> dict:
    now = now or datetime.now(timezone.utc).isoformat(timespec="seconds")
    terms = json.loads(json.dumps(data.get("terms") or {}))
    for w, provs in _RUN.items():
        k = f"{THEME_KEY}|{w}"
        e = terms.setdefault(k, {})
        e["last"] = now
        hits = sum(p["total_results"] for p in provs.values())
        e["zero"] = (int(e.get("zero") or 0) + 1) if hits == 0 else 0
        store = e.setdefault("providers", {})
        for prov, c in provs.items():
            s = store.setdefault(prov, {x: 0 for x in COUNTERS})
            for x in ("searches", "total_results", "unique_results"):
                s[x] = int(s.get(x) or 0) + c[x]
            s["selected"] = int(s.get("selected") or 0) + int(c.get("selected_run") or 0)
            s["last_searched"] = now
    return {"version": 2, "terms": terms}


def merge(remote: dict, local: dict) -> dict:
    """Newest entry per term wins (another run may have written main meanwhile)."""
    terms = dict((remote or {}).get("terms") or {})
    for k, e in ((local or {}).get("terms") or {}).items():
        if str(e.get("last") or "") >= str((terms.get(k) or {}).get("last") or ""):
            terms[k] = e
    return {"version": 2, "terms": terms}


def save() -> None:
    """Idempotent within a run: always applied to the file as it was at the first save."""
    global _BASE
    if not enabled() or not _RUN:
        return
    if _BASE is None:
        _BASE = load()
    PATH.write_text(json.dumps(updated(_BASE), indent=1, sort_keys=True) + "\n", encoding="utf-8")


def report(theme_key: str | None = None, top: int = 20) -> list[tuple[str, dict]]:
    """Best terms with all measures (yield, duplicate rate, library quality / relevance, verdicts)."""
    rows = []
    for k, e in load()["terms"].items():
        if theme_key and not k.startswith(theme_key + "|"):
            continue
        term = k.split("|", 1)[1]
        rows.append((k, dict(metrics(e), **(term_quality().get(term.lower()) or {}), value=round(_value(e, term), 3))))
    return sorted(rows, key=lambda r: -r[1]["value"])[:top]


def main() -> int:
    """`python -m carlecool.search_rotation` (workflow, always): commit the rotation file."""
    if not PATH.is_file() or os.getenv("GITHUB_ACTIONS") != "true":
        print("Search rotation: nothing to record")
        return 0
    try:
        from .performance import commit_json
        commit_json(PATH, "search: record searched terms of this run [skip ci]", merge_remote=merge)
        print("Search rotation recorded")
    except Exception as exc:  # never fail the run for bookkeeping
        from .health import note
        note("search rotation", "not stored", "error", exc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
