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


def fetch(base_url: str | None = None, secret: str | None = None, *, session=None, now: int | None = None) -> list[dict]:
    base_url = (base_url if base_url is not None else os.getenv("APPROVAL_BASE_URL", "")).strip().rstrip("/")
    secret = secret if secret is not None else os.getenv("APPROVAL_LINK_SECRET", "")
    if not base_url.startswith("https://") or len(secret) < 32:
        return []
    expiry = str(int(now if now is not None else time.time()) + 600)
    mac = hmac.new(secret.encode(), f"go-stats/{expiry}".encode(), hashlib.sha256).hexdigest()
    if session is None:
        import requests as session
    r = session.get(f"{base_url}/go-stats/{expiry}/{mac}", timeout=20)
    r.raise_for_status()
    return [row for row in (r.json().get("rows") or []) if isinstance(row, dict)]


def merge(data: dict, rows: list[dict]) -> dict:
    """data["days"][day][platform][track or "all"] = clicks (the worker's totals overwrite)."""
    days = dict(data.get("days") or {})
    for row in rows:
        day, platform = str(row.get("day") or ""), PLATFORM.get(str(row.get("platform") or ""))
        if len(day) != 10 or platform is None:
            continue
        days.setdefault(day, {}).setdefault(platform, {})[str(row.get("track") or "") or "all"] = int(row.get("clicks") or 0)
    return {"version": 1, "days": dict(sorted(days.items()))}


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


def music_interest(clicks: dict, perf: dict, today: datetime | None = None) -> dict:
    """Per platform and window: clicks, views of the posts published in it, clicks per 1,000 views."""
    today = today or datetime.now(timezone.utc)
    out = {}
    for platform in ("tiktok", "instagram"):
        for days in WINDOW_DAYS:
            start = (today - timedelta(days=days)).date().isoformat()
            n = sum(sum(v.values()) for d, p in (clicks.get("days") or {}).items() if d >= start
                    for k, v in p.items() if k == platform)
            views = sum(_views(e, platform) for e in (perf.get("posts") or {}).values()
                        if str(e.get("at") or "")[:10] >= start)
            out.setdefault(platform, {})[f"{days}d"] = {
                "clicks": n, "views": int(views),
                "per_1000_views": round(1000 * n / views, 2) if views >= 200 else None}
    return out


def summary(interest: dict) -> str:
    tt = (interest or {}).get("tiktok", {}).get("7d") or {}
    ig = (interest or {}).get("instagram", {}).get("7d") or {}
    if not tt.get("clicks") and not ig.get("clicks"):
        return "Song-Klicks: noch keine (Bio-Link auf /go/tt bzw. /go/ig setzen)"
    def fmt(name, x):
        rate = f", {x['per_1000_views']}/1.000 Views" if x.get("per_1000_views") is not None else ""
        return f"{name} {x.get('clicks', 0)}{rate}"
    return "Song-Klicks 7 Tage: " + " · ".join([fmt("TikTok", tt), fmt("Instagram", ig)])
