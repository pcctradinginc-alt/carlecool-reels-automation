"""Balanced, random daily rotation across the artist's current 20 public tracks.

The repository persists only review metadata after Gmail accepts each email.
No video/audio bytes or email addresses are stored here.
"""
from __future__ import annotations

import base64
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import secrets
import time

import requests

from .soundcloud import Track

HISTORY_PATH = Path("data/preview-history.json")
HISTORY_LIMIT = 600


def _contents_bytes(item, **kw):  # >1 MB files (review.contents_bytes); defined before any __main__ use
    from .review import contents_bytes
    return contents_bytes(item, **kw)


def _entries(doc: dict) -> list[dict]:
    if not isinstance(doc, dict) or doc.get("version") != 1:
        raise ValueError("Unrecognized preview history version")
    entries = doc.get("previews")
    if not isinstance(entries, list) or any(not isinstance(x, dict) for x in entries):
        raise ValueError("Invalid preview history entries")
    return entries


def load_preview_history(path: Path = HISTORY_PATH) -> list[dict]:
    """Reject broken metadata rather than accidentally resetting rotation."""
    return _entries(json.loads(path.read_text(encoding="utf-8")))


def pick_preview_track(tracks: list[Track], previews: list[dict], *, rng=None) -> Track:
    """Uniform random choice among least-used tracks in the current rolling top 20.

    For a stable catalog of 20 tracks, the selection counts differ by at most
    one after a complete rotation. When newer uploads arrive, unused newcomers
    are naturally prioritized. Owner-requested revisions do not inflate counts.
    """
    current = list(tracks[:20])
    if not current:
        raise RuntimeError("No eligible public SoundCloud tracks")
    if len({t.id for t in current}) != len(current):
        raise ValueError("SoundCloud returned duplicate track IDs")
    counts = Counter(str(p.get("track_id")) for p in previews
                     if p.get("kind") != "revision" and p.get("track_id") is not None)
    least = min(counts[t.id] for t in current)
    pool = [t for t in current if counts[t.id] == least]
    return (rng or secrets.SystemRandom()).choice(pool)


def recent_video_ids(previews: list[dict], *, limit: int = 6) -> set[str]:
    """Exclude recently emailed stock clips, not just published ones."""
    return {str(v) for entry in previews[-limit:] for v in entry.get("video_ids", [])
            if isinstance(v, str) and not v.startswith("hf-ltx23-")}


# Owner, 6 Dec: "Es kommen zu oft die selben Bilder / Videos." The memory above counts
# MAILS; with 3–6 review mails a day, six mails lasted barely two days. A clip that was in
# any review mail is now locked for CLIP_LOCK_DAYS calendar days (all sources). When the
# material is too thin, the clip used LONGEST AGO is taken first (see oldest_first).
CLIP_LOCK_DAYS = 10
TEST_LOCK_DAYS = 10  # owner, 19 Dec: every used clip is locked for 10 days, tests included


def clip_lock_days() -> int:
    import os
    try:
        return max(0, int(os.getenv("CARLECOOL_CLIP_LOCK_DAYS", "") or CLIP_LOCK_DAYS))
    except ValueError:
        return CLIP_LOCK_DAYS


def _when(entry: dict) -> datetime | None:
    try:
        at = datetime.fromisoformat(str(entry.get("at") or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def locked_video_ids(previews: list[dict], *, days: int | None = None,
                     now: datetime | None = None) -> set[str]:
    """Stock clips from review mails of the last `days` days (default CLIP_LOCK_DAYS)."""
    days = clip_lock_days() if days is None else days
    if days <= 0:
        return set()
    now = now or datetime.now(timezone.utc)
    out: set[str] = set()
    from .run_class import classify
    for entry in previews:
        at = _when(entry)
        # Owner, 14 Dec (run 49255458811: 1029 locked clips, motorsport without material): a
        # manual / one-off test locks its clips for TEST_LOCK_DAYS only, regular Reels for `days`
        limit = days if classify(entry) in ("regular", "revision", "unknown") else min(days, TEST_LOCK_DAYS)
        if at is None or (now - at).total_seconds() > limit * 86400:
            continue
        out.update(str(v) for v in entry.get("video_ids", [])
                   if isinstance(v, str) and not v.startswith("hf-ltx23-"))
    return out


def last_used(previews: list[dict]) -> dict[str, str]:
    """Clip id → ISO time of its latest review mail (sortable)."""
    out: dict[str, str] = {}
    for entry in previews:
        at = _when(entry)
        stamp = at.astimezone(timezone.utc).isoformat() if at else ""
        for v in entry.get("video_ids", []):
            if isinstance(v, str) and stamp >= out.get(v, ""):
                out[v] = stamp
    return out


def oldest_first(videos: list, used: dict[str, str]) -> list:
    """Never-used clips first, then the clip whose last use lies furthest back (stable)."""
    return sorted(videos, key=lambda v: used.get(getattr(v, "id", v), ""))


def newest(entries: list[dict]) -> list[dict]:
    """The last HISTORY_LIMIT Reels of each project: a long EP phase never pushes the others' history out."""
    left: dict = {}
    keep = []
    for entry in reversed(entries):
        left[entry.get("project")] = left.get(entry.get("project"), HISTORY_LIMIT) - 1
        if left[entry.get("project")] >= 0:
            keep.append(entry)
    return keep[::-1]


def record_preview_delivery(metadata: dict, *, run_id: int, kind: str = "daily",
                            token: str, repo: str, session=None) -> bool:
    """Optimistically append once to GitHub after SMTP delivery succeeds.

    A duplicate run ID is a no-op; a concurrent write is re-read and retried.
    Raise on write failure so the Actions run never reports false durability.
    """
    if not token or not repo or not repo.count("/") == 1:
        raise RuntimeError("GitHub write access required for durable preview history")
    if kind not in ("daily", "test", "revision"):
        raise ValueError("Unknown preview kind")
    if not isinstance(run_id, int) or run_id <= 0:
        raise ValueError("GitHub run ID must be positive")
    video_ids = metadata.get("video_ids", [])
    used_sources = metadata.get("used_sources")
    if used_sources is not None:
        used = set(used_sources)
        video_ids = [video_id for i, video_id in enumerate(video_ids) if i in used]
    else:
        # Legacy metadata may record usage only on each licence entry, or omit it.
        footage = metadata.get("footage_sources") or []
        if footage and all("used" in source and "id" in source for source in footage):
            rendered = {str(source["id"]) for source in footage if source["used"] is True}
            video_ids = [video_id for video_id in video_ids if str(video_id) in rendered]
    new_entry = {
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "kind": kind,
        "run_id": run_id,
        "track_id": str(metadata["track_id"]),
        "video_ids": [str(v) for v in video_ids],
        "sha256": str(metadata["sha256"]),
    }
    import os
    if os.getenv("GITHUB_EVENT_NAME"):  # P0 13 Dec: regular production vs. manual test (run_class)
        new_entry["trigger"] = os.getenv("GITHUB_EVENT_NAME", "")[:40]
    facts = metadata.get("reel_facts") or {}
    if facts.get("director"):  # Creative Director rotation (owner, 27 Nov)
        new_entry["style"] = str(facts["director"])
    elif facts.get("style") in ("lana", "rubin"):  # style rotation (owner, 25 Nov)
        new_entry["style"] = "night" if facts.get("variant") == "night" else facts["style"]
    if new_entry.get("style") and facts.get("theme"):
        new_entry["theme"] = facts["theme"]  # theme rotation (owner, 26 Nov)
    if facts.get("trend_bucket"):
        new_entry["trend_bucket"] = str(facts["trend_bucket"])  # 70/20/10 rotation
    if facts.get("trend_id"):
        new_entry["trend_id"] = str(facts["trend_id"])
    if facts.get("hook_strategy"):
        new_entry["hook_strategy"] = str(facts["hook_strategy"])  # balanced hook test (owner, 1 Dec)
    if facts.get("hook_line"):
        new_entry["hook_line"] = str(facts["hook_line"])[:120]  # text variation (owner, 30 Nov)
    if facts.get("excerpt"):
        new_entry["excerpt"] = str(facts["excerpt"])  # song-part A/B/C test (owner, 28 Nov)
    if metadata.get("length_bucket") in ("very_short", "short", "narrative", "long"):
        new_entry["length_bucket"] = metadata["length_bucket"]  # length A/B test per song
    # Creative Director System V2: director-, theme-, song- and world history per director
    direction = facts.get("direction") or {}
    if facts.get("director"):
        new_entry["director"] = str(facts["director"])
    for key in ("bildwelt", "dominant_colour"):
        if direction.get(key):
            new_entry[key] = str(direction[key])
    if direction.get("version"):
        new_entry["director_version"] = str(direction["version"])
    for key in ("edit_arm", "edit_pair", "edit_take"):  # one-scene test (edit_test.py)
        if facts.get(key):
            new_entry[key] = str(facts[key])
    for key in ("chapter", "variant", "carry", "colour_world", "ending", "art"):  # BLUR CLUB: the next Reel takes another variant
        if (facts.get("ep") or {}).get(key):
            new_entry[key] = str(facts["ep"][key])
    if new_entry.get("chapter") and metadata.get("blur_club_mix"):  # ... and makes up for a world that fell behind
        new_entry["worlds"] = {k.removesuffix("_share"): round(float(v), 3) for k, v in metadata["blur_club_mix"].items()
                               if k.endswith("_share")}
    if facts.get("opening_arm"):  # opening test (opening_test.py): balances the arms
        new_entry["opening_arm"] = str(facts["opening_arm"])
    if facts.get("slot"):
        new_entry["slot"] = str(facts["slot"])
    if isinstance(facts.get("music"), dict):  # measured classes of the song part really used
        new_entry["music"] = {k: v for k, v in facts["music"].items()
                              if k in ("tempo", "sound", "drive", "space", "bpm", "percussive", "dynamics",
                                       "timbre_hz", "energy")}
    from . import project
    if project.exclusive():     # no turn of the regular rotation (project.of_project)
        new_entry["project"] = project.EP
    # Only the canonical repository-relative path is used; no user-controlled URL.
    from .review import github_request
    for attempt in range(4):
        current = github_request("GET", "contents/data/preview-history.json?ref=main",
                                 token=token, repo=repo, session=session)
        document = json.loads(_contents_bytes(current, token=token, session=session).decode("utf-8"))
        entries = _entries(document)
        if any(x.get("run_id") == run_id for x in entries):
            return False
        # Keep full rounds of metadata for long-term balancing.
        updated = {"version": 1, "previews": newest(entries + [new_entry])}
        payload = {
            "message": f"history: record private preview run {run_id}",
            "content": base64.b64encode((json.dumps(updated, ensure_ascii=False, indent=2)
                                          + "\n").encode("utf-8")).decode("ascii"),
            "sha": current["sha"],
            "branch": "main",
        }
        try:
            github_request("PUT", "contents/data/preview-history.json",
                           json_body=payload, token=token, repo=repo, session=session)
            return True
        except requests.HTTPError as exc:
            if exc.response is None or exc.response.status_code not in (409, 422) or attempt == 3:
                raise
            time.sleep(min(2 ** attempt, 4))
    raise RuntimeError("History update failed after concurrent writes")

