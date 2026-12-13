"""Song clicks: does a Reel make people want the whole song? (audit, 13 Dec)

The bio link of each platform points to the approval worker (`/go/tt`, `/go/ig`; optionally
`/go/tt/<track id>` where a per-song link is possible). The worker counts clicks per day,
platform and optional track — nothing personal — and redirects to the song page. The daily
performance job fetches the counts with a short-lived signed request and stores them in
data/song-clicks.json.

Attribution: a shared bio link only tells WHEN and WHERE people clicked, not which Reel made
them click. `music_interest()` therefore stays on platform level: clicks per 1,000 views of
the posts published in the same window. Track-level numbers only exist for /go/<p>/<track>.
Real song starts are not visible here (that needs the streaming service's own statistics).

Audit, 13 Dec: a failed or missing measurement is NOT zero clicks. Every successful fetch
(also one with no rows = genuinely no clicks) records `measured_at`; the first one
`measured_since`. Windows without a fresh measurement report `clicks: None` and a status,
windows reaching back before the first measurement are marked `partial`.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

PATH = Path("data/song-clicks.json")
PLATFORM = {"tt": "tiktok", "ig": "instagram", "yt": "youtube", "bio": "bio"}
WINDOW_DAYS = (7, 28)
STALE_DAYS = 2  # the performance job runs daily; older counts are no current measurement


def fetch(base_url: str | None = None, secret: str | None = None, *, session=None,
          now: int | None = None) -> list[dict] | None:
    """Worker rows; None = not configured (no measurement). Errors raise (no measurement)."""
    base_url = (base_url if base_url is not None else os.getenv("APPROVAL_BASE_URL", "")).strip().rstrip("/")
    secret = secret if secret is not None else os.getenv("APPROVAL_LINK_SECRET", "")
    if not base_url.startswith("https://") or len(secret) < 32:
        return None
    expiry = str(int(now if now is not None else time.time()) + 600)
    mac = hmac.new(secret.encode(), f"go-stats/{expiry}".encode(), hashlib.sha256).hexdigest()
    if session is None:
        import requests as session
    r = session.get(f"{base_url}/go-stats/{expiry}/{mac}", timeout=20)
    r.raise_for_status()
    return [row for row in (r.json().get("rows") or []) if isinstance(row, dict)]


def merge(data: dict, rows: list[dict], measured_at: str | None = None) -> dict:
    """data["days"][day][platform][track or "all"] = clicks (the worker's totals overwrite).
    `measured_at` (UTC ISO) marks a successful fetch, also one without rows."""
    days = dict(data.get("days") or {})
    for row in rows:
        day, platform = str(row.get("day") or ""), PLATFORM.get(str(row.get("platform") or ""))
        if len(day) != 10 or platform is None:
            continue
        days.setdefault(day, {}).setdefault(platform, {})[str(row.get("track") or "") or "all"] = int(row.get("clicks") or 0)
    out = {"version": 1, "days": dict(sorted(days.items()))}
    since, last = data.get("measured_since"), data.get("measured_at")
    if measured_at:
        since, last = min(filter(None, (since, measured_at))), measured_at
    out.update({k: v for k, v in (("measured_since", since), ("measured_at", last)) if v})
    return out


def merge_files(remote: dict, local: dict) -> dict:
    """Two click files (concurrent runs): the worker's totals only grow, so the larger count
    per day / platform / track wins; measured_since is the earliest, measured_at the latest."""
    days: dict = {}
    for src in (remote or {}, local or {}):
        for day, plats in (src.get("days") or {}).items():
            for plat, tracks in (plats or {}).items():
                cell = days.setdefault(day, {}).setdefault(plat, {})
                for track, n in (tracks or {}).items():
                    cell[track] = max(int(cell.get(track, 0)), int(n or 0))
    out = {"version": 1, "days": dict(sorted(days.items()))}
    since = [x for x in ((remote or {}).get("measured_since"), (local or {}).get("measured_since")) if x]
    last = [x for x in ((remote or {}).get("measured_at"), (local or {}).get("measured_at")) if x]
    if since:
        out["measured_since"] = min(since)
    if last:
        out["measured_at"] = max(last)
    return out


def load(path: Path = PATH) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _views(entry: dict, platform: str) -> float:
    best = 0.0
    for cp in (entry.get("checkpoints") or {}).values():
        if not cp.get("valid", True):
            continue
        m = (cp.get("platforms") or {}).get(platform) or {}
        best = max(best, float(m.get("views") or m.get("impressions") or 0))
    return best


def measurement(clicks: dict, today: datetime | None = None, failed: str | None = None) -> str:
    """ok | failed | stale | missing — only "ok" numbers are measurements."""
    today = today or datetime.now(timezone.utc)
    last = str(clicks.get("measured_at") or "")
    if failed:
        return "failed"
    if not last:
        return "missing"
    try:
        age = today - datetime.fromisoformat(last)
    except ValueError:
        return "missing"
    return "ok" if age <= timedelta(days=STALE_DAYS) else "stale"


def music_interest(clicks: dict, perf: dict, today: datetime | None = None, failed: str | None = None) -> dict:
    """Per platform and window: clicks, views of the posts published in it, clicks per 1,000 views.
    Without a current measurement the clicks are None (unknown), never 0."""
    today = today or datetime.now(timezone.utc)
    status = measurement(clicks, today, failed)
    since = str(clicks.get("measured_since") or "")[:10]
    out = {"status": status}
    for platform in ("tiktok", "instagram"):
        for days in WINDOW_DAYS:
            start = (today - timedelta(days=days)).date().isoformat()
            if status != "ok":
                out.setdefault(platform, {})[f"{days}d"] = {"clicks": None, "views": None,
                                                            "per_1000_views": None, "status": status}
                continue
            partial = start < since
            n = sum(sum(v.values()) for d, p in (clicks.get("days") or {}).items() if d >= start
                    for k, v in p.items() if k == platform)
            views = sum(_views(e, platform) for e in (perf.get("posts") or {}).values()
                        if str(e.get("at") or "")[:10] >= start)
            out.setdefault(platform, {})[f"{days}d"] = {
                "clicks": n, "views": int(views), "status": "partial" if partial else "ok",
                # a window reaching back before the first measurement has no fair rate
                "per_1000_views": round(1000 * n / views, 2) if views >= 200 and not partial else None}
    return out


def summary(interest: dict) -> str:
    status = (interest or {}).get("status", "missing")
    if status != "ok":
        return {"failed": "Song-Klicks: Messung fehlgeschlagen (Worker nicht erreichbar) — keine Zahl, nicht 0",
                "stale": "Song-Klicks: keine aktuelle Messung (letzter Abruf älter als 2 Tage)",
                }.get(status, "Song-Klicks: nicht gemessen (Worker / APPROVAL_LINK_SECRET fehlt)")
    tt = (interest or {}).get("tiktok", {}).get("7d") or {}
    ig = (interest or {}).get("instagram", {}).get("7d") or {}
    def fmt(name, x):
        rate = f", {x['per_1000_views']}/1.000 Views" if x.get("per_1000_views") is not None else ""
        return f"{name} {x.get('clicks', 0)}{rate}"
    return "Song-Klicks 7 Tage: " + " · ".join([fmt("TikTok", tt), fmt("Instagram", ig)])
