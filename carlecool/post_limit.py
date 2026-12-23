"""At most MAX_POSTS posts per platform in any 24 hours (owner, 22 Dec 2026).

Audit 22 Dec: with six or more posts in the preceding 24 hours 21 of 22 TikToks stayed under
50 views, with five or fewer 1 of 90. The limit is fixed in the code on purpose: no variable
switches it off. Every post counts, manual tests too. Posts made by hand in the TikTok or
Instagram app are not in the journal and cannot be counted.

A blocked approval uploads nothing and reserves nothing; the review issue stays open and the
owner starts it again. Nothing is ever posted later on its own.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

MAX_POSTS = 3
WINDOW = timedelta(hours=24)
NAMES = {"tiktok": "TikTok", "instagram": "Instagram"}
NOT_POSTED = ("failed", "cancelled", "canceled", "rejected")


class PostLimitReached(RuntimeError):
    pass


def platforms(target: str) -> tuple[str, ...]:
    return ("tiktok", "instagram") if target == "both" else (target,)


def _counts_for(record: dict, platform: str) -> bool:
    """Unknown or uncertain outcomes count: the post may be live."""
    if platform not in platforms(str(record.get("target") or "instagram")):
        return False
    return str((record.get("platform_status") or {}).get(platform) or "").lower() not in NOT_POSTED


def recent(state: dict, platform: str, now: datetime | None = None) -> list[datetime]:
    """Times of the posts on this platform in the last 24 hours, oldest first."""
    now = now or datetime.now(timezone.utc)
    records = list(state.get("published") or []) + list(state.get("reconciled") or [])
    if state.get("pending"):
        records.append(state["pending"])
    times = [datetime.fromisoformat(r["at"]) for r in records if r.get("at") and _counts_for(r, platform)]
    return sorted(t for t in times if t > now - WINDOW)


def blocked(state: dict, target: str, now: datetime | None = None) -> dict[str, datetime]:
    """{platform: time of its next free place} for every platform of `target` at its limit."""
    out = {}
    for platform in platforms(target):
        times = recent(state, platform, now)
        if len(times) >= MAX_POSTS:
            out[platform] = times[-MAX_POSTS] + WINDOW
    return out


def check(state: dict, target: str, now: datetime | None = None) -> None:
    """Raise before anything is reserved or uploaded."""
    full = blocked(state, target, now)
    if full:
        raise PostLimitReached(
            f"Post limit: {MAX_POSTS} posts in 24 hours reached; next free place "
            + ", ".join(f"{p} {t.isoformat(timespec='minutes')}" for p, t in full.items()))


def notice(state: dict, issue: int, target: str, now: datetime | None = None) -> str | None:
    """Text for the outcome mail; None = the limit is not reached."""
    from .rotation import BERLIN
    full = blocked(state, target, now)
    if not full:
        return None
    # rounded up to the next minute: at the printed time the place really is free
    free = (max(full.values()) + timedelta(seconds=59)).astimezone(BERLIN)
    lines = [f"Das Limit von {MAX_POSTS} Posts in 24 Stunden ist erreicht: "
             + " und ".join(NAMES[p] for p in full) + ". Es wurde nichts hochgeladen.",
             f"Der nächste Platz ist frei ab {free:%d.%m.%Y, %H:%M} Uhr (Berlin).",
             f"Der Reel bleibt offen und wird nicht von selbst veröffentlicht. Schreibe dann als Kommentar "
             f"in Freigabe #{issue}: /publish {target}",
             "Der Link in der Freigabe-Mail funktioniert dafür nicht noch einmal."]
    open_now = [p for p in platforms(target) if p not in full]
    if open_now:
        lines.append(f"{NAMES[open_now[0]]} allein geht sofort: /publish {open_now[0]}")
    return "\n".join(lines)
