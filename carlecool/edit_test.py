"""One-scene test (owner, 22 Dec 2026): one strong uncut scene against today's montage.

Two slots of a Berlin day make a pair with the same song, director, theme and hashtag set.
One Reel is today's montage ("montage"), the other one uncut take of 8–12 s with one look
("one_scene"). The arms swap their time of day every day. The test ends by itself when each
arm has `target` published Reels, or when every take has been in a review mail once.

data/edit-test.json holds the plan and the takes. The takes were checked by eye: the archive's
own scene cuts miss dissolves and soft cuts, so its lengths alone do not prove one take.
Publication stays the owner's decision for every single Reel.
"""
from __future__ import annotations

from datetime import date, datetime, time
import json
import os
from pathlib import Path
import statistics
import subprocess

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "data" / "edit-test.json"
STATE = ROOT / "data" / "state.json"
HISTORY = ROOT / "data" / "preview-history.json"
ARMS = ("montage", "one_scene")
MIN_S, MAX_S = 8.0, 12.0
FPS = 24
MAX_SLOW = 1.25     # 29.97 fps source at 24 fps: slowed without a repeated frame
GOAL_WATCH_S, GOAL_LIKES = 4.0, 20.0


def _read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def config() -> dict:
    if os.getenv("CARLECOOL_EDIT_TEST", "").strip().lower() == "off":
        return {}
    return _read(CONFIG)


def _before(record: dict, day: date | None) -> bool:
    """Only records from before the Berlin day count: a day's plan never changes during it."""
    if day is None:
        return True
    from .rotation import BERLIN
    try:
        return datetime.fromisoformat(str(record.get("at"))) < datetime.combine(day, time(0), tzinfo=BERLIN)
    except ValueError:
        return False


def published(day: date | None = None, state: dict | None = None) -> dict[str, int]:
    state = _read(STATE) if state is None else state
    arms = [(r.get("reel_facts") or {}).get("edit_arm") for r in state.get("published") or [] if _before(r, day)]
    return {a: arms.count(a) for a in ARMS}


def used_takes(previews: list[dict], day: date | None = None) -> set[str]:
    return {str(p["edit_take"]) for p in previews if p.get("edit_take") and _before(p, day)}


def open_takes(cfg: dict, previews: list[dict], day: date | None = None) -> list[dict]:
    used = used_takes(previews, day)
    return [t for t in cfg.get("takes") or [] if t["id"] not in used]


def active(day: date) -> bool:
    from . import project
    cfg = config()
    if not cfg.get("from") or day < date.fromisoformat(cfg["from"]) or project.mode() != project.REGULAR:
        return False    # also while another project is active: the test rests and goes on afterwards
    if min(published(day).values()) >= int(cfg["target"]):
        return False
    return bool(open_takes(cfg, _read(HISTORY).get("previews") or [], day))


def director(day: date, number: int) -> str | None:
    """The test's director for its two slots; None = the normal rotation."""
    cfg = config()
    return cfg["director"] if number in (cfg.get("slots") or ()) and active(day) else None


def assignment(slot_key: str | None) -> dict | None:
    """Arm, pair and theme of one regular slot; None = not a test slot."""
    if not slot_key:
        return None
    from .rotation import parse_key
    slot = parse_key(slot_key)
    cfg = config()
    if director(slot.day, slot.number) is None:
        return None
    first = cfg["slots"].index(slot.number)
    return {"arm": ARMS[(first + slot.day.toordinal()) % 2], "pair": slot.day.isoformat(),
            "director": cfg["director"], "theme": cfg["theme"]}


def manual(arm: str) -> dict | None:
    """Manual trial (workflow input `edit`): the arm without a pair; it never counts."""
    cfg = _read(CONFIG)
    if arm not in ARMS or not cfg:
        return None
    return {"arm": arm, "pair": None, "director": cfg["director"], "theme": cfg["theme"]}


def partner_song(previews: list[dict], pair: str | None) -> str | None:
    """Song of the pair's first Reel, once that one was delivered."""
    hit = next((p for p in reversed(previews) if pair and p.get("edit_pair") == pair), None)
    return str(hit["track_id"]) if hit else None


def playable(take: dict) -> float:
    """Longest Reel this take can fill without a cut or a repeated frame."""
    slow = min(MAX_SLOW, float(take["fps"]) / FPS)
    return round((float(take["end"]) - float(take["start"])) * max(1.0, slow) - 0.05, 3)


def window(takes: list[dict]) -> tuple[float, float]:
    return MIN_S, max(MIN_S, min(MAX_S, max(playable(t) for t in takes)))


def choose_take(takes: list[dict], length: float) -> dict | None:
    """The shortest take that is long enough: long takes stay free for slow songs."""
    fit = [t for t in takes if playable(t) >= length - 1e-6]
    return min(fit, key=lambda t: (playable(t), t["id"])) if fit else None


def cut_take(source: Path, take: dict, length: float, target: Path) -> Path:
    """The take as one file of the Reel's length, slowed evenly only when it is too short."""
    have = float(take["end"]) - float(take["start"])
    need = length + 0.04
    slow = max(1.0, need / have)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{float(take['start']):.3f}", "-i", str(source),
                    "-an", "-vf", f"setpts={slow:.6f}*(PTS-STARTPTS),fps={FPS}",
                    "-frames:v", str(int(need * FPS) + 1), "-c:v", "libx264", "-preset", "veryfast",
                    "-qp", "0", "-pix_fmt", "yuv420p", str(target)], check=True, capture_output=True, timeout=300)
    return target


# one look: nothing that changes the picture inside the take
PLAIN_LOOK = {"cut_rules": None, "dissolve": 0.0, "light_leaks": False, "bw_share": 0.0, "bw_shots": False,
              "bw_share_range": None, "slowmo": 1.0, "slowmo_share": None, "step_print": False,
              "punch_in_above": None, "transitions": None, "match_transitions": False,
              "group_interlude": False, "burst_to_hold": False, "film_gate_share": 0.0}


# ---------------------------------------------------------------- evaluation
def report(data: dict, platform: str = "tiktok", checkpoint: str = "d2") -> dict:
    """Both arms on the same platform at the same age. Description, not a proof: ten Reels
    per arm only show a large difference."""
    from .performance import _latest, _num, watch_seconds
    arms: dict[str, list[dict]] = {}
    for entry in (data.get("posts") or {}).values():
        arm = (entry.get("facts") or {}).get("edit_arm")
        metrics = _latest(entry, checkpoint).get(platform)
        if arm in ARMS and metrics:
            arms.setdefault(arm, []).append(metrics)
    out = {}
    for arm, rows in arms.items():
        views = [_num(m, "views") or 0.0 for m in rows]
        watch = [w for w in map(watch_seconds, rows) if w is not None]
        likes = sum(_num(m, "likes") or 0.0 for m in rows)
        per_1000 = round(1000 * likes / sum(views), 1) if sum(views) else None
        median_watch = round(statistics.median(watch), 2) if watch else None
        out[arm] = {"n": len(rows), "median_views": round(statistics.median(views)),
                    "median_watch_s": median_watch, "likes_per_1000": per_1000,
                    "goal": (None if median_watch is None or per_1000 is None
                             else median_watch >= GOAL_WATCH_S and per_1000 >= GOAL_LIKES)}
    return out


def summary(result: dict) -> str:
    def number(x):
        return "–" if x is None else str(x).replace(".", ",")
    names = {"one_scene": "eine Szene", "montage": "Montage"}
    return "Ein-Szenen-Test: " + " / ".join(
        f"{names[a]} {r['n']} Posts, {number(r['median_watch_s'])} s Sehdauer, "
        f"{number(r['likes_per_1000'])} Likes pro 1.000 Views" + (" (Ziel erreicht)" if r["goal"] else "")
        for a, r in sorted(result.items()))
