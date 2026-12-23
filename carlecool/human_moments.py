"""Documentary reunion selection."""
import math


def is_family(clip_id):
    return str(clip_id).startswith("dvids-family-")

def event_window(duration, score, *, length=9.0):
    """Rank contiguous windows with three temporal samples, not a single frame.
    Semantic proxy, not proof of authenticity or an actual emotional arc.
    """
    if not math.isfinite(duration) or duration < length:
        return None, -1.0
    end = duration - length
    best = (None, -1.0)
    for start in sorted({round(end * i / 5, 2) for i in range(6)}):
        values = [score(start + length * frac) for frac in (.15, .5, .85)]
        if any(not math.isfinite(v) or v <= 0 for v in values):
            continue
        value = .7 * sum(values) / 3 + .3 * min(values)
        if value > best[1]:
            best = (start, value)
    return best


KINDNESS_QUERIES = (
    "friends comforting each other hand on shoulder",
    "person helping someone to their feet",
    "volunteers handing out meals",
    "adult kneeling to speak to a child",
    "friends sharing a meal and embracing",
    "person helping an older neighbor carry groceries",
)
KINDNESS_ARCHIVE_QUERIES = ("community volunteers serving meals", "neighbors helping each other")
KINDNESS_PROMPTS = (
    "one person resting a hand on another person's shoulder while listening",
    "one person reaching out a hand to help another person stand up",
    "a volunteer handing a meal directly to another person",
    "an adult kneeling to listen to a child at eye level",
    "two people embracing each other in an ordinary street or doorway",
)
NEUTRAL_PROMPTS = (
    "a smiling person posing alone for the camera",
    "people standing in a group without interacting",
    "an advertisement with models posed for the camera",
    "a staged handshake at a ceremony",
    "a person walking alone in a street",
)


def kindness_queries(run_key: str) -> tuple[str, str]:
    """Rotate a small search allocation across different visible gestures."""
    from hashlib import sha256
    start = int.from_bytes(sha256(run_key.encode()).digest()[:2], "big") % len(KINDNESS_QUERIES)
    return KINDNESS_QUERIES[start], KINDNESS_QUERIES[(start + 1) % len(KINDNESS_QUERIES)]


def kindness_scores(dna, model, excluded):
    """Reward an observable interaction over posed smiles or an unrelated crowd."""
    from .storytelling import emotion_scores
    action = emotion_scores(dna, model, KINDNESS_PROMPTS)
    neutral = emotion_scores(dna, model, NEUTRAL_PROMPTS)
    return [round(positive - negative, 4)
            if i not in excluded and positive is not None and negative is not None
            and positive - negative >= .015 else None
            for i, (positive, negative) in enumerate(zip(action, neutral))]


def owner_stock(theme, edition, excluded):
    """Offer fresh owner footage before thumbnail-ranked stock, under normal selection caps."""
    from itertools import zip_longest
    from random import Random
    from .video import fallback_videos
    from .theme_gate import clip_reason
    from .stylegate import archive_unwanted, minor_icon

    pools = []
    rng = Random(str(edition))
    for group, themes in (("kindness", ("kindness", "homecoming_kindness")),
                          ("homecoming", ("family_homecoming", "homecoming_kindness"))):
        if theme not in themes:
            continue
        pool = [v for v in fallback_videos(excluded, **{group: True})
                if v.id not in excluded and not clip_reason(v)
                and not (v.homecoming and (archive_unwanted(v) or minor_icon(v)))]
        rng.shuffle(pool)
        pools.append(pool)
        print(f"Own clips first, {theme}: {len(pool)} fresh local {group} candidates")
    # Both collections count as owned. Alternate them before the shared source cap.
    return [v for pair in zip_longest(*pools) for v in pair if v is not None]
