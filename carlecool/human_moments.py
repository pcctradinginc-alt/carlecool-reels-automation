"""Documentary reunion selection."""
import math
import os


def is_family(clip_id):
    return str(clip_id).startswith("dvids-family-")

def private_master_ready():
    return bool(os.getenv("MASTER_S3_BUCKET", "").strip()) and (
        os.getenv("CARLECOOL_MASTER_STORE", "").strip().lower() != "actions-cache")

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
