"""Search-term rotation (owner, 10 Dec): each run searches the terms of its theme that
were searched longest ago; terms that brought no hits three runs in a row go to the back.

data/search-rotation.json: {"version": 1, "terms": {"<theme>|<term>": {"last": iso, "zero": n}}}
Active only with CARLECOOL_SEARCH_ROTATION=on (the daily-reel render step); without it
the order stays the run-key rotation (tests, local runs).
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

PATH = Path(__file__).resolve().parent.parent / "data" / "search-rotation.json"
ZERO_STREAK = 3
_SEARCHED: dict[str, str] = {}   # term -> theme key, this run
_HITS: dict[str, int] = {}       # term -> hits over all providers, this run
THEME_KEY = ""                   # "<director>/<theme>" of this run (set by main)


def enabled() -> bool:
    return os.getenv("CARLECOOL_SEARCH_ROTATION", "").strip().lower() in ("on", "true", "1")


def load() -> dict:
    try:
        data = json.loads(PATH.read_text(encoding="utf-8"))
        return data if isinstance(data.get("terms"), dict) else {"version": 1, "terms": {}}
    except (FileNotFoundError, ValueError, AttributeError):
        return {"version": 1, "terms": {}}


def order(theme_key: str, words: list[str]) -> list[str]:
    """Never searched first, then oldest search; dead terms (zero streak) last. Stable, so
    the incoming (run-key rotated) order breaks ties."""
    if not enabled():
        return list(words)
    terms = load()["terms"]

    def key(w):
        e = terms.get(f"{theme_key}|{w}") or {}
        return (int(e.get("zero") or 0) >= ZERO_STREAK, str(e.get("last") or ""))
    return sorted(words, key=key)


def note_hits(term: str, hits: int) -> None:
    """A provider really searched `term` (terms a provider never reached stay unmarked)."""
    if not THEME_KEY:
        return
    _SEARCHED[term] = THEME_KEY
    _HITS[term] = _HITS.get(term, 0) + int(hits)


def updated(data: dict, now: str | None = None) -> dict:
    now = now or datetime.now(timezone.utc).isoformat(timespec="seconds")
    terms = dict(data.get("terms") or {})
    for w, theme_key in _SEARCHED.items():
        k = f"{theme_key}|{w}"
        e = dict(terms.get(k) or {})
        e["last"] = now
        e["zero"] = (int(e.get("zero") or 0) + 1) if _HITS.get(w, 0) == 0 else 0
        terms[k] = e
    return {"version": 1, "terms": terms}


def merge(remote: dict, local: dict) -> dict:
    """Newest entry per term wins (another run may have written main meanwhile)."""
    terms = dict((remote or {}).get("terms") or {})
    for k, e in ((local or {}).get("terms") or {}).items():
        if str(e.get("last") or "") >= str((terms.get(k) or {}).get("last") or ""):
            terms[k] = e
    return {"version": 1, "terms": terms}


def save() -> None:
    if not enabled() or not _SEARCHED:
        return
    PATH.write_text(json.dumps(updated(load()), indent=1, sort_keys=True) + "\n", encoding="utf-8")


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
        print("ERROR: search rotation not stored:", type(exc).__name__)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
