"""Conservative song-level decisions from comparable organic posts."""
from collections import defaultdict
import math
import statistics

STRATEGIES = ("motion", "emotion", "music")
PLATFORMS = ("instagram", "tiktok")
# Audit 16 Dec: 100 views per variant on BOTH platforms and three full rounds were out of reach
# (of nine measurable Instagram posts one had 100 views). Each platform now learns on its
# own: 30 views per variant on that platform, two complete rounds.
MIN_VIEWS = 30
MIN_ROUNDS = 2
MIN_LIFT = 0.15


def _positive_number(value):
    return isinstance(value, (int, float)) and math.isfinite(value) and value > 0


def _platform_winner(comparisons):
    """comparisons: [(batch, {strategy: views})] of one platform → decision or None."""
    if len(comparisons) < MIN_ROUNDS:
        return None
    for strategy in STRATEGIES:
        lifts = [[views[strategy] / views[other] - 1 for _, views in comparisons]
                 for other in STRATEGIES if other != strategy]
        if all(statistics.median(values) >= MIN_LIFT
               and sum(value > 0 for value in values) * 4 >= len(values) * 3
               for values in lifts):
            return {"strategy": strategy, "rounds": len(comparisons),
                    "minimum_median_lift": round(min(map(statistics.median, lifts)), 3),
                    "batches": sorted(batch for batch, _ in comparisons)}
    return None


def learn(data, previous=None):
    """Per song and platform: the opening that leads in repeated complete test rounds.

    Views are compared at the same age (40–60 h) within one platform. TikTok and Instagram
    learn independently; the song's `strategy` is set once the decided platforms agree (one
    decided platform is enough while the other is still open). A set strategy stays.
    """
    decided = dict(previous or {})
    groups = defaultdict(lambda: defaultdict(list))
    for post in (data.get("posts") or {}).values():
        facts = post.get("facts") or {}
        track, batch, strategy = post.get("track_id"), facts.get("hook_batch"), facts.get("hook_strategy")
        snapshot = (post.get("checkpoints") or {}).get("d2") or {}
        age = snapshot.get("age_hours")
        if (not track or not batch or strategy not in STRATEGIES
                or snapshot.get("valid") is False or not _positive_number(age) or not 40 <= age <= 60):
            continue
        groups[str(track), batch][strategy].append(snapshot)

    rounds = defaultdict(lambda: defaultdict(list))  # track → platform → [(batch, views)]
    for (track, batch), variants in groups.items():
        if any(len(variants.get(s, [])) != 1 for s in STRATEGIES):
            continue
        snapshots = {s: variants[s][0] for s in STRATEGIES}
        ages = [snapshot["age_hours"] for snapshot in snapshots.values()]
        if max(ages) - min(ages) > 8:
            continue
        for platform in PLATFORMS:
            views = {s: (snapshot.get("platforms", {}).get(platform) or {}).get("views")
                     for s, snapshot in snapshots.items()}
            if all(_positive_number(v) and v >= MIN_VIEWS for v in views.values()):
                rounds[track][platform].append((batch, views))

    for track, by_platform in rounds.items():
        if (decided.get(track) or {}).get("strategy"):
            continue
        platforms = {p: w for p in PLATFORMS if (w := _platform_winner(by_platform.get(p, [])))}
        if not platforms:
            continue
        winners = {w["strategy"] for w in platforms.values()}
        entry = {"platforms": platforms, "strategy": winners.pop() if len(winners) == 1 else None}
        if entry["strategy"]:
            entry["rounds"] = max(w["rounds"] for w in platforms.values())
        decided[track] = entry
    return decided
