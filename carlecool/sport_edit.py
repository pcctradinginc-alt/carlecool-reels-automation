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


def running_world(candidates, edition, recent, keep):
    """Use one of the two short running sessions even below the five-shot session minimum."""
    import hashlib

    sessions = {"rain-track-bw", "ridge-dusk"}
    groups = defaultdict(list)
    for video in candidates:
        if video.sport_session in sessions:
            groups[video.sport_session].append(video.id)
    if len(groups) < 2:
        return candidates
    retained = {key for key, ids in groups.items() if keep.intersection(ids)}
    if not retained:
        fresh = [key for key, ids in groups.items() if any(cid not in recent for cid in ids)]
        pool = sorted(fresh or groups)
        index = hashlib.sha256(str(edition).encode()).digest()[0] % len(pool)
        retained = {pool[index]}
    return [video for video in candidates if video.sport_session not in sessions - retained]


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
        "timed_words": len(details.get("word_cues") or ()) == 3,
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
    targets = {a for a in accents if start + .15 <= a <= start + shot.duration - .15}
    if hook is not None and start + .15 <= hook <= start + shot.duration - .15:
        targets.add(hook)
    anchor = hook or start + shot.duration / 2
    threshold = max(1.0, 1.5 * float(median(timeline)))
    # Look near the selected source window to avoid jumping to an unrelated play.
    impulses = [
        (float(value), (i + 1) / TIMELINE_FPS)
        for i, value in enumerate(timeline)
        if value >= threshold
        and shot.source_offset - .5 <= (i + 1) / TIMELINE_FPS <= shot.source_offset + shot.duration + .5
    ]
    # A beat near the hook can be unreachable at the edge of a short source.
    for target in sorted(targets, key=lambda t: (abs(t - anchor), t)):
        feasible = []
        for value, impulse in impulses:
            offset = round(impulse - (target - start), 3)
            if 0 <= offset <= duration - shot.duration:
                feasible.append((value, offset))
        if feasible:
            _, offset = max(feasible, key=lambda item: (item[0], -abs(item[1] - shot.source_offset)))
            return Shot(shot.source_index, offset, shot.duration), target
    return None
