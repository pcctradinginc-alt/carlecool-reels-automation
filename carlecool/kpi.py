"""Production success rate per director and theme (owner, 14 Dec: "Erfolgsquote pro Director
und Thema als Kennzahl").

Source: the production journal (data/production/<slot>.json, written by every regular run).
- per director: due regular slots and how many ended with a delivered approval mail;
- per theme: production attempts (decisions.attempts, since 14 Dec) and how many led to the
  delivered Reel. Older records without attempts count their final theme once.
"""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

JOURNAL = Path(__file__).resolve().parent.parent / "data" / "production"
DELIVERED = ("EMAIL_SENT",)


def records(folder: Path = JOURNAL) -> list[dict]:
    out = []
    for f in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        try:
            rec = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(rec, dict):
            out.append(dict(rec, slot_key=f.stem))
    return out


def _rate(ok: int, n: int):
    return round(ok / n, 3) if n else None


def success(recs: list[dict]) -> dict:
    directors = defaultdict(lambda: {"slots": 0, "delivered": 0, "failed_or_open": 0})
    themes = defaultdict(lambda: {"attempts": 0, "delivered": 0})
    for rec in recs:
        director = rec.get("director") or "unknown"
        done = rec.get("status") in DELIVERED
        d = directors[director]
        d["slots"] += 1
        d["delivered" if done else "failed_or_open"] += 1
        dec = rec.get("decisions") or {}
        attempts = dec.get("attempts") or {}
        last = str(dec.get("attempt") or "")
        if attempts:
            for n, a in attempts.items():
                if not a.get("theme"):
                    continue
                t = themes[f"{director}/{a['theme']}"]
                t["attempts"] += 1
                t["delivered"] += int(done and n == last and not str(a.get("outcome") or "").startswith("failed"))
        elif dec.get("theme"):
            t = themes[f"{director}/{dec['theme']}"]
            t["attempts"] += 1
            t["delivered"] += int(done)
    for v in directors.values():
        v["success_rate"] = _rate(v["delivered"], v["slots"])
    for v in themes.values():
        v["success_rate"] = _rate(v["delivered"], v["attempts"])
    total = sum(v["slots"] for v in directors.values())
    return {"slots": total, "delivered": sum(v["delivered"] for v in directors.values()),
            "success_rate": _rate(sum(v["delivered"] for v in directors.values()), total),
            "directors": dict(directors), "themes": dict(sorted(themes.items()))}
