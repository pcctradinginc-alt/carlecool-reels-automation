"""Comparisons within the same song (audit, 13 Dec).

The general model (performance._compare) needs 30 different songs per side; the owner has
about 12 songs, so it can never decide. Here every song is its own control: for a factor
level L, each song that has posts with L AND with another level contributes ONE paired
difference log(median L / median others). The differences are then summarised over songs
(median, sign agreement, bootstrap interval over songs). Platforms stay separate.

REPORT ONLY: the result is written to data/performance-model.json ("within_song") and shown
in the review mail as a recommendation; production choices do not change automatically.
`clean_pairs` counts post pairs of a song that differ ONLY in this factor (the controlled
variables in CONTROLS are equal) — the evidence that is not confounded by other tests.
"""
from __future__ import annotations

import math
import random
import statistics

FACTORS = ("length_bucket", "excerpt", "hook_strategy", "text_hook", "opening_source", "theme", "director")
CONTROLS = ("length_bucket", "excerpt", "hook_strategy", "text_hook", "theme")
METRICS = ("relative", "watch")   # weighted score vs platform median; watch time / video length
MIN_SONGS = 6                     # songs with both sides before anything is called a recommendation
MIN_LIFT = 0.15
AGREE = 0.75                      # share of songs pointing the same way


def _value(row: dict, metric: str) -> float | None:
    v = row.get("relative") if metric == "relative" else (row.get("parts") or {}).get(metric)
    return float(v) if v is not None and float(v) > 0 else None


def _clean_pairs(rows: list[dict], factor: str, level: str) -> int:
    controls = [c for c in CONTROLS if c != factor]
    n = 0
    for i, a in enumerate(rows):
        for b in rows[i + 1:]:
            la, lb = str(a["facts"].get(factor)), str(b["facts"].get(factor))
            if (la == level) != (lb == level) and all(a["facts"].get(c) == b["facts"].get(c) for c in controls):
                n += 1
    return n


def compare(rows: list[dict], factor: str, metric: str = "relative", seed: int = 20261213) -> dict:
    """{level: summary} for one platform's observation rows (performance.observations)."""
    songs: dict[str, list[dict]] = {}
    for r in rows:
        if r.get("track_id") and r["facts"].get(factor) is not None and _value(r, metric) is not None:
            songs.setdefault(str(r["track_id"]), []).append(r)
    levels = sorted({str(r["facts"][factor]) for group in songs.values() for r in group})
    out = {}
    for level in levels:
        diffs, clean = [], 0
        for group in songs.values():
            mine = [_value(r, metric) for r in group if str(r["facts"][factor]) == level]
            other = [_value(r, metric) for r in group if str(r["facts"][factor]) != level]
            if mine and other:
                diffs.append(math.log(statistics.median(mine) / statistics.median(other)))
                clean += _clean_pairs(group, factor, level)
        if not diffs:
            continue
        lift = math.exp(statistics.median(diffs)) - 1
        same_way = sum(d > 0 for d in diffs) if lift >= 0 else sum(d < 0 for d in diffs)
        rng = random.Random(f"{seed}|{factor}|{level}|{metric}")
        draws = sorted(statistics.median(rng.choices(diffs, k=len(diffs))) for _ in range(2000))
        lo, hi = math.exp(draws[int(.05 * len(draws))]) - 1, math.exp(draws[int(.95 * len(draws)) - 1]) - 1
        enough = len(diffs) >= MIN_SONGS
        recommend = enough and same_way / len(diffs) >= AGREE and (lo >= MIN_LIFT or hi <= -MIN_LIFT)
        out[level] = {"songs": len(diffs), "lift": round(lift, 3), "interval_90": [round(lo, 3), round(hi, 3)],
                      "same_direction": f"{same_way}/{len(diffs)}", "clean_pairs": clean,
                      "enough_songs": enough, "recommend": ("more" if lift > 0 else "less") if recommend else None}
    return out


def report(rows: list[dict]) -> dict:
    """Per platform, per factor, per metric."""
    result = {}
    for platform in sorted({r["platform"] for r in rows}):
        mine = [r for r in rows if r["platform"] == platform]
        result[platform] = {m: {f: c for f in FACTORS if (c := compare(mine, f, m))} for m in METRICS}
    return result


def summary(model: dict, platform: str = "tiktok") -> str:
    """Recommendations (only) for the review mail, else the clearest signal so far."""
    block = ((model or {}).get("within_song") or {}).get(platform) or {}
    recs, lead = [], None
    for factor, levels in (block.get("relative") or {}).items():
        for level, info in levels.items():
            if info.get("recommend"):
                recs.append(f"{factor}={level} {info['lift']:+.0%} ({info['same_direction']} Songs)")
            elif info.get("songs", 0) >= 3 and info.get("lift", 0) > 0 and (lead is None or abs(info["lift"]) > abs(lead[2]["lift"])) \
                    and info["same_direction"].split("/")[0] == info["same_direction"].split("/")[1]:
                lead = (factor, level, info)
    if recs:
        return "Innerhalb der Songs (Empfehlung, nicht automatisch): " + "; ".join(recs[:3])
    if lead:
        f, lv, i = lead
        return (f"Innerhalb der Songs: noch keine Empfehlung; deutlichstes Signal {f}={lv} {i['lift']:+.0%} "
                f"in {i['same_direction']} Songs (nötig {MIN_SONGS})")
    return "Innerhalb der Songs: noch keine Empfehlung"
