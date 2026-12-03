"""Conservative song-level decisions from comparable organic posts."""
from collections import defaultdict
import math
import statistics

STRATEGIES = ("motion", "emotion", "music")
PLATFORMS = ("instagram", "tiktok")
MIN_VIEWS = 100
MIN_ROUNDS = 3
MIN_LIFT = 0.15


def _positive_number(value):
    return isinstance(value, (int, float)) and math.isfinite(value) and value > 0


def learn(data, previous=None):
    """Lock a common winner after repeated complete, two-platform test rounds.

    Compare views at the same age within each platform. Require a consistent
    lead beyond normal post-to-post variation on both platforms separately.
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

    rounds = defaultdict(list)
    for (track, batch), variants in groups.items():
        if any(len(variants.get(s, [])) != 1 for s in STRATEGIES):
            continue
        snapshots = {s: variants[s][0] for s in STRATEGIES}
        ages = [snapshot["age_hours"] for snapshot in snapshots.values()]
        if max(ages) - min(ages) > 8:
            continue
        scores = {
            platform: {s: (snapshot.get("platforms", {}).get(platform) or {}).get("views")
                       for s, snapshot in snapshots.items()}
            for platform in PLATFORMS
        }
        if all(_positive_number(views) and views >= MIN_VIEWS
               for scores_by_hook in scores.values() for views in scores_by_hook.values()):
            rounds[track].append((batch, scores))

    for track, comparisons in rounds.items():
        if track in decided or len(comparisons) < MIN_ROUNDS:
            continue
        for strategy in STRATEGIES:
            lifts = [
                [scores[platform][strategy] / scores[platform][other] - 1
                 for _, scores in comparisons]
                for platform in PLATFORMS for other in STRATEGIES if other != strategy
            ]
            if all(statistics.median(values) >= MIN_LIFT
                   and sum(value > 0 for value in values) * 4 >= len(values) * 3
                   for values in lifts):
                decided[track] = {"strategy": strategy, "rounds": len(comparisons),
                                  "minimum_median_lift": round(min(map(statistics.median, lifts)), 3),
                                  "batches": sorted(batch for batch, _ in comparisons)}
                break
    return decided
