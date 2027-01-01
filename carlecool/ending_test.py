"""Ending test (owner, 1 Jan 2027): every song of the EP ends once on its cover, once without it, in turn.

cover  the last 2.6 s show the song's cover with artist and title, as in the Reels before the EP; it is gone again on
       the last picture, so the loop stays as it is
plain  the film runs through into its own beginning

Nothing else differs. A Reel the owner rejected is never published and says nothing later, so its turn is not used up:
the song gets the same ending again. What counts is what the finished Reel shows, not what was planned.
`end_cover` in data/blur-club.json: "alternate", or "never" / "always" when the test is over.

Judged when the promotion of the EP is over, on posts TikTok really played out, song by song: average watch time on
day 2 (the measure the test was planned on), beside it the share that saw the end and the reactions. Report only.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import random
import statistics

ROOT = Path(__file__).resolve().parent.parent
DECISIONS = ROOT / "data" / "decisions.json"
VERDICTS = ROOT / "data" / "owner-verdicts.json"
ARMS = ("cover", "plain")
MODES = ("alternate", "never", "always")
MIN_VIEWS = 50      # fixed before the test, as in opening_test.py
ENOUGH = 12         # measured posts per ending before a result is named; fixed before the test


def _rows(path: Path, key: str) -> list[dict]:
    try:
        return [r for r in json.loads(path.read_text(encoding="utf-8")).get(key) or [] if isinstance(r, dict)]
    except (OSError, ValueError, AttributeError):
        return []


def rejected(previews) -> set:
    """Run ids of the Reels the owner threw away: from the daily list of decisions, and from today's rejections."""
    from .verdicts import is_rejection
    runs = {r.get("run_id") for r in _rows(DECISIONS, "decisions") if r.get("decision") == "discarded"}
    slots = {(r["slot"], str(r.get("track_id"))) for r in _rows(VERDICTS, "verdicts") if is_rejection(r) and r.get("slot")}
    return {p.get("run_id") for p in previews if p.get("run_id") in runs or (p.get("slot"), str(p.get("track_id"))) in slots}


def assign(previews, chapter: str, mode: str = "alternate") -> str:
    """The ending of the next Reel of this song: the one it had less often, else the other one than last time. Before the
    test every Reel of the EP ended without the cover, and those count."""
    wanted = os.getenv("CARLECOOL_ENDING", "").strip().lower()      # a revision keeps the ending of its Reel
    if wanted in ARMS:
        return wanted
    if mode != "alternate":
        return "cover" if mode == "always" else "plain"
    mine = [p for p in previews or () if p.get("theme") == "blur_club" and p.get("chapter") == chapter and p.get("kind") == "daily"]
    gone = rejected(mine)
    shown = [e for e in (str(p.get("ending") or "plain") for p in mine if p.get("run_id") not in gone) if e in ARMS]
    return min(ARMS, key=lambda a: (shown.count(a), shown[-1:] == [a], a))


def realised(details: dict) -> str:
    """What the finished Reel ends on; "title" (the artwork could not be loaded) belongs to neither side."""
    return "cover" if details.get("cover_endcard") else "title" if details.get("title_card") else "plain"


# ---------------------------------------------------------------- evaluation
def _posts(data: dict, platform: str, checkpoint: str) -> tuple[dict, int]:
    """{song: {ending: [{"watch", "completion", "reactions"}]}} and how many posts were hardly played out."""
    from .performance import _latest, _num, watch_seconds
    out, left_out = {}, 0
    for entry in (data.get("posts") or {}).values():
        ep = (entry.get("facts") or {}).get("ep") or {}
        arm, metrics = ep.get("ending", "plain"), _latest(entry, checkpoint).get(platform)
        if not ep.get("chapter") or arm not in ARMS or not metrics:
            continue
        views, watch = _num(metrics, "views") or 0.0, watch_seconds(metrics)
        if views < MIN_VIEWS or watch is None:
            left_out += 1
            continue
        out.setdefault(ep["chapter"], {a: [] for a in ARMS})[arm].append({
            "watch": watch, "completion": _num(metrics, "completionRate"),
            "reactions": 100 * sum(_num(metrics, k) or 0.0 for k in ("likes", "comments", "shares", "saves")) / views})
    return out, left_out


def _difference(songs: list[dict], pick=lambda rows: rows) -> float:
    """Cover minus plain, measured inside every song and then averaged: no song and no chapter can tip it."""
    return statistics.mean(statistics.median(pick(s["cover"])) - statistics.median(pick(s["plain"])) for s in songs)


def report(data: dict, platform: str = "tiktok", checkpoint: str = "d2") -> dict:
    posts, left_out = _posts(data, platform, checkpoint)
    if not posts:
        return {}
    middle = lambda rows, key: (lambda v: round(statistics.median(v), 4) if v else None)([r[key] for r in rows if r[key] is not None])  # noqa: E731
    both = {a: [r for song in posts.values() for r in song[a]] for a in ARMS}
    out = {"arms": {a: {"n": len(rows), "median_watch_s": middle(rows, "watch"), "median_completion": middle(rows, "completion"),
                        "median_reactions_per_100": middle(rows, "reactions")} for a, rows in both.items()},
           "songs": {song: {a: len(rows) for a, rows in arms.items()} for song, arms in sorted(posts.items())},
           "left_out": left_out, "enough": ENOUGH, "result": "running"}
    pairs = [{a: [r["watch"] for r in song[a]] for a in ARMS} for song in posts.values() if all(len(song[a]) >= 2 for a in ARMS)]
    if pairs:
        rng = random.Random(20270101)
        draws = sorted(_difference(pairs, lambda rows: rng.choices(rows, k=len(rows))) for _ in range(4000))
        out["difference_s"], out["interval_90"] = round(_difference(pairs), 2), [round(draws[200], 2), round(draws[3799], 2)]
        # no verdict before the planned number: looking early finds winners that are none
        if min(len(rows) for rows in both.values()) >= ENOUGH:
            lo, hi = out["interval_90"]
            out["result"] = "cover" if lo > 0 else "plain" if hi < 0 else "no_difference"
    return out


def summary(result: dict) -> str:
    number = lambda x: "–" if x is None else str(x).replace(".", ",")  # noqa: E731
    names = {"cover": "mit Cover", "plain": "ohne Cover"}
    verdict = {"running": "läuft noch", "cover": "mit Cover wird länger gesehen", "plain": "ohne Cover wird länger gesehen",
               "no_difference": "kein klarer Unterschied"}
    return "Cover am Ende: " + " / ".join(f"{names[a]} {r['n']} Posts, {number(r['median_watch_s'])} s Sehdauer"
                                          for a, r in result["arms"].items()) + f" ({verdict[result['result']]})"
