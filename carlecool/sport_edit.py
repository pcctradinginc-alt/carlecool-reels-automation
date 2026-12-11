"""Source-backed sports sequences and comparison against the reference edits."""
from collections import defaultdict
import json
from pathlib import Path
from urllib.parse import urlsplit


def session_key(video):
    if video.sport_session:
        return f"session:{video.sport_session}"
    if video.source in {"prelinger", "nara", "jfklibrary", "wikimedia", "dvids"} and video.page_url:
        page = urlsplit(video.page_url)
        if page.hostname and page.path.rstrip("/"):
            return f"film:{page.hostname.lower()}{page.path.rstrip('/')}"
    return None


def choose_session(videos, dna, excluded, *, required=None, minimum=5):
    """Prefer a documented session, then segments of a common source film."""
    groups = defaultdict(list)
    for i, video in enumerate(videos):
        key = session_key(video)
        if i not in excluded and key and (required is None or required == key):
            groups[key].append(i)

    def rank(key):
        indexes = groups[key]
        sizes = {(dna[i] or {}).get("shot_size") for i in indexes}
        return (key.startswith("session:"), "wide" in sizes and bool(sizes & {"close", "detail"}),
                len(indexes))

    eligible = [key for key, indexes in groups.items() if len(indexes) >= minimum]
    if not eligible:
        return None, set()
    key = max(eligible, key=rank)
    return key, set(groups[key])


def reference_report(details, session):
    """Compare measurable cut properties against the visual reference briefs."""
    refs = json.loads((Path(__file__).resolve().parents[1] / "data/sport-reference-edits.json").read_text())
    roles = details.get("payoff") or {}
    observed = {
        "documented_session": bool(session and session.startswith("session:")),
        "establishing": roles.get("establishing") is not None,
        "action_payoff": (details.get("payoff") or {}).get("clip") is not None,
        "reaction": roles.get("resolution") is not None,
        "hard_cuts": details["dissolves"] == 0,
        "motion_on_accent": roles.get("motion_accent_s") is not None,
    }
    return {
        "session": session,
        "observed": observed,
        "references": {ref["id"]: {key: observed[key] for key in ref["checks"]} for ref in refs},
    }


def align_action(shot, start, hook, accents, timeline, duration):
    """Align a distinct motion impulse. Frame differences cannot identify ball contact."""
    from statistics import median
    from .cinematic import Shot
    from .look import TIMELINE_FPS

    if timeline is None or len(timeline) < 4:
        return None
    targets = [a for a in [*accents, hook] if start + .15 <= a <= start + shot.duration - .15]
    if not targets:
        return None
    target = min(targets, key=lambda a: abs(a - (hook or start + shot.duration / 2)))
    threshold = max(1.0, 1.5 * float(median(timeline)))
    # Look near the selected source window to avoid jumping to an unrelated play.
    candidates = [
        (float(value), (i + 1) / TIMELINE_FPS - (target - start))
        for i, value in enumerate(timeline)
        if value >= threshold
        and shot.source_offset - .5 <= (i + 1) / TIMELINE_FPS <= shot.source_offset + shot.duration + .5
    ]
    feasible = [(value, offset) for value, offset in candidates if 0 <= offset <= duration - shot.duration]
    if not feasible:
        return None
    _, offset = max(feasible, key=lambda item: (item[0], -abs(item[1] - shot.source_offset)))
    return Shot(shot.source_index, round(offset, 3), shot.duration), target
