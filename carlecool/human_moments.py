"""Documentary reunion selection; clearance is explicit, never inferred."""
from datetime import date, datetime, timezone
import json
import math
import os
from pathlib import Path
import re

PATH = Path("data/human-moment-clearances.json")

def clearance(clip_id, *, today=None, path=None):
    if not re.fullmatch(r"dvids-family-[0-9]+", str(clip_id)):
        return None
    try:
        data = json.loads((path or PATH).read_text(encoding="utf-8"))
        if data.get("version") != 1:
            return None
        row = data["assets"][clip_id]
        today = today or datetime.now(timezone.utc).date()
        if (not all(row.get(k) is True for k in (
                "commercial_music_promotion", "all_identifiable_people_cleared",
                "guardian_permission_verified", "no_endorsement_or_insignia",
                "reviewed_documentary_segment"))
                or not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", row.get("clearance_ref", ""))
                or date.fromisoformat(row["expires"]) < today
                or type(row["start_s"]) not in (int, float)
                or not math.isfinite(row["start_s"]) or row["start_s"] < 0):
            return None
        return row
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None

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
