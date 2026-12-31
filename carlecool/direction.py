"""Creative Director System V2: per-Reel direction plan and its measurable rules.

A v2 director (directors/<name>.json with a "v2" block) is turned into ONE plan per Reel:

* Bildwelt – exactly one image world per Reel (Woodkid: ROYAL COLOR or NOIR WATER; Mandler:
  RIDE, NATIONAL ANTHEM or TROPICO; Dexter / The Blaze: one). A theme may restrict the worlds
  ("bildwelten"); the least used world of this director goes first.
* Dominant colour – Dexter Navy fixes one dominant colour of his palette per Reel (least used
  first); the others use the base colour of their world. The colour becomes an FFmpeg tint.
* Look – the director's look, overridden by the world (NOIR WATER = 100 % black and white),
  plus the shares the renderer must reach: slow motion and black and white as screen-time
  ranges (look.plan_look), and the cap of special transitions per 20 s (edit.py).
* Cut rules – average / minimum / maximum shot length, enforced on the beat grid by
  `shape_cuts` before the storyboard is built.

`compliance` measures what the finished edit really did (shot lengths, slow motion, black
and white, archive share, people and emotion where measured, special transitions) — the
review mail, the reel facts and the delivery check read it. Unknown measurements stay None.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

from . import directors

SCORING_KEYS = ("motion", "composition", "emotion", "light_color", "authenticity", "narrative",
                "originality", "technical")
VOCABULARY = Path(__file__).resolve().parent.parent / "data" / "topic-vocabulary.json"
ARCHIVE_SOURCES = ("prelinger", "nara", "europeana", "wikimedia", "dvids", "peertube", "openverse",
                   "archive", "beeldengeluid")
def is_archive(video) -> bool:
    """Archive footage: an archive provider, or owned footage declared as archive material."""
    return getattr(video, "source", "") in ARCHIVE_SOURCES or bool(getattr(video, "archival", False))


SPECIAL_KINDS = ("dissolve", "flash", "punch_in", "light_leak", "whip_pan")  # counted per 20 s (cap_specials)


def is_v2(name: str | None) -> bool:
    return bool((directors.get(name) or {}).get("v2"))


def v2_names() -> list[str]:
    return [n for n, d in directors.load_all().items() if d.get("v2")]


def profile(name: str | None) -> dict:
    return dict((directors.get(name) or {}).get("v2") or {})


def version(name: str | None) -> str | None:
    return (directors.get(name) or {}).get("version")


def _hex_ok(value: str) -> bool:
    return isinstance(value, str) and len(value) == 7 and value[0] == "#" and all(
        c in "0123456789abcdefABCDEF" for c in value[1:])


def validate(name: str) -> list[str]:
    """Errors of one v2 profile (empty = valid). Checked by tests and at the start of a Reel."""
    doc = directors.get(name) or {}
    v2 = doc.get("v2") or {}
    errors = []
    if not v2:
        return [f"{name}: no v2 block"]
    weights = v2.get("scoring") or {}
    if set(weights) != set(SCORING_KEYS):
        errors.append(f"{name}: scoring keys {sorted(weights)}")
    elif sum(int(v) for v in weights.values()) != 100:
        errors.append(f"{name}: scoring weights sum to {sum(weights.values())}, not 100")
    cut = v2.get("cut") or {}
    lo, hi = (cut.get("avg") or [0, 0])
    if not (0 < float(cut.get("min") or 0) <= lo <= hi <= float(cut.get("max") or 0)):
        errors.append(f"{name}: cut ranges inconsistent {cut}")
    for key in ("slowmo", "bw", "archive"):
        rng = cut.get(key)
        if rng is not None and not (0 <= rng[0] <= rng[1] <= 1):
            errors.append(f"{name}: cut.{key} {rng}")
    worlds = v2.get("bildwelten") or {}
    if not worlds:
        errors.append(f"{name}: no bildwelten")
    for wname, world in worlds.items():
        pal = world.get("palette") or {}
        if not pal or not all(_hex_ok(h) for h in pal.values()):
            errors.append(f"{name}/{wname}: palette")
        if world.get("base") not in pal:
            errors.append(f"{name}/{wname}: base colour not in palette")
    vocab = topics()
    for tname, theme in (doc.get("themes") or {}).items():
        if not theme.get("topics"):
            errors.append(f"{name}/{tname}: no topics")
        unknown = [t for t in theme.get("topics") or () if t not in vocab]
        if unknown:
            errors.append(f"{name}/{tname}: unknown topics {unknown}")
        if theme.get("require") not in ("title", "title_or_query"):
            errors.append(f"{name}/{tname}: require must be title or title_or_query")
        for w in theme.get("bildwelten") or ():
            if w not in worlds:
                errors.append(f"{name}/{tname}: unknown bildwelt {w}")
        if not theme.get("words"):
            errors.append(f"{name}/{tname}: no search words")
    groups = doc.get("theme_groups") or {}
    if groups:
        members = [m for group in groups.values() for m in group.get("motifs", ())]
        active = {t for t, info in (doc.get("themes") or {}).items() if info.get("rotation") != "off"}
        if set(members) != active or len(members) != len(set(members)):
            errors.append(f"{name}: theme_groups must partition the automatic themes exactly once")
        if any(not group.get("label") or not group.get("motifs") for group in groups.values()):
            errors.append(f"{name}: empty theme group")
    dram = v2.get("dramaturgy") or {}
    from . import director_scoring
    for part, known in (("opening", director_scoring.OPENINGS), ("payoff", director_scoring.PAYOFFS),
                        ("ending", director_scoring.ENDINGS)):
        if dram.get(part) not in known:
            errors.append(f"{name}: dramaturgy.{part} {dram.get(part)!r}")
    rules = {"avg_ok", "min_ok", "max_ok", "slowmo_ok", "bw_ok", "archive_ok", "people_ok", "emotion_ok",
             "special_ok", "special_min_ok"}
    if not v2.get("identity_checks") or not set(v2["identity_checks"]) <= rules:
        errors.append(f"{name}: identity_checks {sorted(set(v2.get('identity_checks') or {}) - rules) or 'missing'}")
    allowed = set((v2.get("transitions") or {}).get("allowed") or ())
    if not allowed or not allowed <= set(TRANSITIONS):
        errors.append(f"{name}: transitions {sorted(allowed - set(TRANSITIONS))}")
    return errors


# The transitions the renderer can really make (render.py / reach.py primitives).
TRANSITIONS = {
    "hard_cut": "cut on the beat grid",
    "motion_match": "consecutive shots with matching movement direction (coherence order, measured)",
    "dissolve": "film dissolve (look.dissolve)",
    "zoom": "push-in / zoom accent on an energetic shot (punch_in / reach zoom)",
    "speed_ramp": "slow motion on a calm stretch, real time on the beat",
    "flash": "exposure flash on a strong beat cut (reach.py)",
    "light_leak": "analogue light leak on a cut (look.light_leaks)",
    "whip_pan": "whip pan into a shot after a sideways camera move (reach.whip_filter, measured direction)",
}


def topics() -> dict[str, list[str]]:
    try:
        return json.loads(VOCABULARY.read_text(encoding="utf-8"))["topics"]
    except (OSError, ValueError, KeyError):
        return {}


def _tie(*parts) -> str:
    return hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()


def _history(previews: list[dict], director: str, field: str) -> dict[str, int]:
    from .run_class import selection_history  # manual tests do not shift the regular rotation
    used: dict[str, int] = {}
    for p in selection_history(previews):
        if p.get("director") == director and p.get(field):
            used[p[field]] = used.get(p[field], 0) + 1
    return used


def choose_bildwelt(director: str, theme: str | None, previews: list[dict], run_key: str) -> str | None:
    v2 = profile(director)
    worlds = list(v2.get("bildwelten") or {})
    if not worlds:
        return None
    info = (directors.get(director) or {}).get("themes", {}).get(theme or "", {})
    allowed = [w for w in info.get("bildwelten") or () if w in worlds] or worlds
    used = _history(previews, director, "bildwelt")
    return min(allowed, key=lambda w: (used.get(w, 0), _tie(run_key, "bildwelt", w)))


def choose_colour(director: str, bildwelt: str | None, previews: list[dict], run_key: str) -> tuple[str, str] | None:
    v2 = profile(director)
    world = (v2.get("bildwelten") or {}).get(bildwelt or "") or {}
    palette = world.get("palette") or {}
    if not palette:
        return None
    if v2.get("palette_policy") == "dominant_per_reel":
        base = world.get("base")
        options = [c for c in palette if c != base] or list(palette)
        used = _history(previews, director, "dominant_colour")
        name = min(options, key=lambda c: (used.get(c, 0), _tie(run_key, "colour", c)))
    else:
        name = world.get("base") or next(iter(palette))
    return name, palette[name]


def _rgb(hex_colour: str) -> tuple[float, float, float]:
    return tuple(int(hex_colour[i:i + 2], 16) / 255.0 for i in (1, 3, 5))


def tint_filter(hex_colour: str, strength: float) -> str:
    """FFmpeg colorbalance that pulls shadows / mids towards the colour (bounded ±strength)."""
    r, g, b = _rgb(hex_colour)
    mean = (r + g + b) / 3
    off = [max(-1.0, min(1.0, (c - mean) * 2)) * strength for c in (r, g, b)]
    s = [round(x, 3) for x in off]
    m = [round(x * 0.6, 3) for x in off]
    return (f"colorbalance=rs={s[0]}:gs={s[1]}:bs={s[2]}:rm={m[0]}:gm={m[1]}:bm={m[2]}")


def reel_plan(director: str, theme: str | None, previews: list[dict], run_key: str,
              feedback: dict | None = None, bildwelt: str | None = None) -> dict:
    """The one direction plan of this Reel (stored in reel_facts.direction). `bildwelt`: fixed by the theme.
    `feedback` (verdicts.feedback for this director): "Falsche Farbwelt" / "zu künstlich"
    weaken the colour tint, "Zu viele Effekte" lowers the special-transition cap."""
    feedback = feedback or {}
    if not is_v2(director):
        return {}
    v2 = profile(director)
    bildwelt = bildwelt or choose_bildwelt(director, theme, previews, run_key)
    world = (v2.get("bildwelten") or {}).get(bildwelt or "") or {}
    colour = choose_colour(director, bildwelt, previews, run_key)
    cut = dict(v2.get("cut") or {})
    bw = world.get("bw", cut.get("bw"))
    theme_cfg = (directors.get(director) or {}).get("themes", {}).get(theme or "", {})
    # a theme may ask for one stronger colour (blur_club joins club, ballet and street takes)
    strength = float(theme_cfg.get("tint") or 0) or (0.07 if v2.get("palette_policy") == "dominant_per_reel" else 0.04)
    strength *= float(feedback.get("tint_factor") or 1.0)
    grade = list(world.get("grade") or [])
    if colour and not (bw and bw[0] >= 1.0):
        grade.append(tint_filter(colour[1], strength))
    look = dict(world.get("look") or {})
    if theme_cfg.get("group_interlude"):
        look["group_interlude"] = True
    trans = dict(v2.get("transitions") or {})
    if not trans.get("dissolve"):
        look.update(dissolve=0.0)
    if "light_leak" not in trans.get("allowed", ()):
        look.update(light_leaks=False)
    if "zoom" not in trans.get("allowed", ()):
        look.update(punch_in_above=None)
    if cut.get("slowmo"):
        look["slowmo_share"] = list(cut["slowmo"])
    if bw is not None:
        if bw[0] >= 1.0:
            look.update(bw_share=1.0, bw_share_range=None)
        else:
            look.update(bw_share=0.0, bw_share_range=list(bw))
            if theme_cfg.get("tint"):  # one colour for every shot: no single grey one in between
                look.update(bw_share_range=None)
    cap = list(trans.get("special_per_20s") or [0, 99])
    if feedback.get("effects_cut") and cap[1] < 99:
        # audit 13 Dec (F11): the owner's "fewer effects" lowers the cap, never below the profile minimum
        cap = [cap[0], max(cap[0], cap[1] - int(feedback["effects_cut"]))]
    look["special_per_20s"] = cap
    look["transitions"] = list(trans.get("allowed") or [])
    return {"director": director, "version": version(director), "identity": v2.get("identity"),
            "bildwelt": bildwelt, "bildwelt_label": world.get("label"),
            "dominant_colour": colour[0] if colour else None, "colour_hex": colour[1] if colour else None,
            "grade": grade, "look": look, "cut": cut, "transitions": trans,
            "dramaturgy": dict(v2.get("dramaturgy") or {}), "scoring": dict(v2.get("scoring") or {}),
            "search_extra": list(world.get("search_extra") or []),
            "wanted": list(world.get("wanted") or []) + list(theme_cfg.get("wanted") or []),
            "quality_floor": dict(v2.get("quality_floor") or {}),
            "identity_checks": dict(v2.get("identity_checks") or {}),
            "feedback": {k: feedback[k] for k in ("effects_cut", "tint_factor", "signals", "story", "weak_ending",
                                                  "pace_factor") if k in feedback}}


# ---------------------------------------------------------------- cut rules

def _snap(t: float, hits: list[float], window: float) -> float:
    if not hits:
        return t
    near = min(hits, key=lambda h: abs(h - t))
    return near if abs(near - t) <= window else t


def group_interlude(intervals: list[float], cut: dict, beats, payoff: int | None,
                    source_cap: float) -> list[float]:
    """Hold the group, take two brief glimpses, then land on the unchanged payoff."""
    end = payoff if payoff is not None else (len(intervals) + 1) // 2
    if end < 4 or end >= len(intervals) - 1:
        return intervals
    start = sum(intervals[:end - 3])
    stop = sum(intervals[:end])
    minimum = float(cut["min"])
    cap = min(source_cap, float(cut["max"]))
    # Keep the new cuts on the song's beats. Only redistribute the three lead-in shots.
    target = (stop - start) / 5
    hits = sorted(set(b for b in beats if start < b < stop))
    choices = []
    for i, a in enumerate(hits):
        hold = a - start
        if not intervals[end - 3] < hold <= cap or hold < minimum:
            continue
        for b in hits[i + 1:]:
            left, right = b - a, stop - b
            if (min(left, right) >= minimum and
                    max(left, right) <= min(hold, intervals[end]) * .75):
                choices.append(((left - target) ** 2 + (right - target) ** 2, [hold, left, right]))
    if not choices:
        return intervals
    return intervals[:end - 3] + min(choices)[1] + intervals[end:]


def paced(cut: dict, pace_factor: float | None) -> dict:
    """The owner's "zu schnell" / "zu langsam" (verdicts.feedback pace_factor) moves the average
    target INSIDE the director's range (P1 13 Dec: shape_cuts used to undo it): slower =
    upper part of the range, faster = lower part; three signals = the outer half."""
    if not cut or not cut.get("avg") or not pace_factor or abs(float(pace_factor) - 1.0) < 1e-6:
        return cut
    lo, hi = float(cut["avg"][0]), float(cut["avg"][1])
    shift = max(-1.0, min(1.0, (float(pace_factor) - 1.0) / 0.21))
    span = (hi - lo) / 2
    avg = [round(lo + span * shift, 3), hi] if shift > 0 else [lo, round(hi + span * shift, 3)]
    return dict(cut, avg=avg)


def shape_cuts(intervals: list[float], cut: dict, hits=(), *, fps: int = 24, protected=()) -> list[float]:
    """Reshape a beat-grid cut plan to the director's shot-length rules.

    1. Shots longer than `max` are split (at the musical hit nearest to the middle).
    2. Shots shorter than `min` are merged into the shorter neighbour.
    3. While the average is above the range, the longest shot that can be split into two
       shots ≥ min is split; while it is below, the shortest adjacent pair whose sum ≤ max
       is merged. Cuts stay on the hits where possible; the total length never changes.
    `protected` (Sync V4): cuts that are neither removed nor moved.
    """
    from .song_structure import pinned
    if not cut or not intervals:
        return list(intervals)
    lo, hi = float(cut["avg"][0]), float(cut["avg"][1])
    mn, mx = float(cut["min"]), float(cut["max"])
    window = float(cut.get("snap_s") or 0.08)
    total = sum(intervals)
    edges = [0.0]
    for d in intervals:
        edges.append(edges[-1] + d)
    edges[-1] = total
    hits = sorted(float(h) for h in hits or () if 0 < float(h) < total)
    frame = 1.0 / fps

    def durations():
        return [b - a for a, b in zip(edges, edges[1:])]

    def split(i: int) -> bool:
        a, b = edges[i], edges[i + 1]
        if b - a < 2 * mn:
            return False
        mid = (a + b) / 2
        t = _snap(mid, [h for h in hits if a + mn <= h <= b - mn], (b - a) / 2 - mn)
        t = round(t / frame) * frame
        if not (a + mn - 1e-6 <= t <= b - mn + 1e-6):
            t = round(mid / frame) * frame
        edges.insert(i + 1, t)
        return True

    def merge(i: int) -> None:  # remove the edge between shot i and i + 1
        del edges[i + 1]

    for _ in range(200):  # 1. max
        d = durations()
        long = [i for i, x in enumerate(d) if x > mx + 1e-6]
        if not long or not split(long[0]):
            break
    for _ in range(200):  # 2. min
        d = durations()
        short = [i for i, x in enumerate(d) if x < mn - 1e-6]
        if not short or len(d) < 2:
            break
        i = short[0]
        if i == 0:
            j = 0
        elif i == len(d) - 1:
            j = i - 1
        else:
            j = i - 1 if d[i - 1] <= d[i + 1] else i
            if pinned(edges[j + 1], protected):
                j = i if j == i - 1 else i - 1
        if pinned(edges[j + 1], protected):
            break
        if d[j] + d[j + 1] > mx + 1e-6 and len(d) > 2:
            # merging would break the maximum: move the cut instead so both reach the minimum
            a, b = edges[j], edges[j + 2]
            if b - a >= 2 * mn:
                edges[j + 1] = round(((a + b) / 2) / frame) * frame
                continue
        merge(j)
    for _ in range(200):  # 3. average
        d = durations()
        avg = total / len(d)
        if avg > hi + 1e-6:
            order = sorted(range(len(d)), key=lambda k: -d[k])
            if not any(split(k) for k in order):
                break
        elif avg < lo - 1e-6 and len(d) > 1:
            pairs = sorted((d[k] + d[k + 1], k) for k in range(len(d) - 1) if d[k] + d[k + 1] <= mx + 1e-6
                           and not pinned(edges[k + 1], protected))
            if not pairs:
                break
            merge(pairs[0][1])
        else:
            break
    out = [round(x, 4) for x in durations()]
    out[-1] = round(total - sum(out[:-1]), 4)
    return out


def burst_to_hold(intervals: list[float], cut: dict, beats, downbeats,
                  hook: float, available: float) -> list[float]:
    """Trade three interior shots for two beat inserts and a held downbeat.

    Keep both outer cuts fixed. Prefer the hook, then the centre if no hook
    is known. Never invent a beat or shorten the opening pair or last shot.
    """
    from itertools import accumulate

    edges = [0., *accumulate(intervals)]
    target = hook if 0 < hook < edges[-1] else edges[-1] / 2
    minimum = float(cut["min"])
    maximum = min(float(cut["max"]), available)
    candidates = []
    for i in range(2, len(intervals) - 3):
        start, end = edges[i], edges[i + 3]
        for hit in downbeats:
            hold = end - hit
            if not max(2.5, minimum) <= hold <= maximum:
                continue
            for beat in beats:
                if not start < beat < hit:
                    continue
                a, b = beat - start, hit - beat
                if minimum <= min(a, b) and max(a, b) <= min(1.5, hold / 2):
                    candidates.append((abs(hit - target), abs(a - b), i, a, b, hold))
    out = list(intervals)
    if candidates:
        _, _, i, a, b, hold = min(candidates)
        out[i:i + 3] = [a, b, hold]
    return out


WHIP_MOTION = 1.2  # px per sample (128 px wide flow): a clearly moving camera
WHIP_ANGLE = 30.0  # degrees from horizontal


def whip_candidate(dna: dict | None) -> bool:
    """A whip pan only continues a real horizontal camera move of the outgoing clip."""
    if not dna:
        return False
    motion, angle = dna.get("camera_motion"), dna.get("camera_direction")
    if motion is None or angle is None:
        return False
    a = abs(float(angle)) % 180.0
    return float(motion) >= WHIP_MOTION and min(a, 180.0 - a) <= WHIP_ANGLE


def match_transitions(board, dna, shot_look, reach_fx, allowed):
    """Use existing edge samples and optical flow. Return outgoing pan signs and dark cuts."""
    pans, dark = {}, set()
    for i in range(1, len(board) - 1):
        x, y = board[i - 1].source_index, board[i].source_index
        if x == y or max(x, y) >= len(dna):
            continue
        a, b = dna[x] or {}, dna[y] or {}
        end = (a.get("edge_out") or {}).get("luma")
        start = (b.get("edge_in") or {}).get("luma")
        # A local dip on both sides, not just two consistently dark clips.
        if (end is not None and start is not None and max(end, start) <= .16
                and (a.get("luma") or 0) >= end + .08
                and (b.get("luma") or 0) >= start + .08):
            dark.add(i)
            reach_fx[i]["flash"] = 0.
            shot_look[i]["punch_in"] = False
            continue
        if "whip_pan" not in allowed or not whip_candidate(a):
            continue
        sign = 1 if math.cos(math.radians(a["camera_direction"])) > 0 else -1
        moving = (b.get("camera_motion") or 0.) >= .8
        if moving:
            angle = b.get("camera_direction")
            if angle is None or abs((angle - a["camera_direction"] + 180) % 360 - 180) >= 35:
                continue
        pans[i - 1] = sign
        if moving and reach_fx[i].get("flash") and not shot_look[i].get("punch_in"):
            reach_fx[i]["flash"] = 0.
            shot_look[i]["whip_in"] = True
    return pans, dark


def cap_specials(shot_look: list[dict], reach_fx: list[dict], starts: list[float], durations: list[float],
                 look: dict, hook_at: float = 0.0, *, snares=(), kicks=(),
                 whip_ok: set[int] | frozenset = frozenset(), dark_cuts=frozenset()) -> dict[str, int]:
    """Keep the special transitions within the director's cap per 20 s and drop kinds the
    director does not allow. Priority (kept first): the flash / cut on the drop, dissolves,
    punch-ins, flashes, light leaks. Camera drift is no transition and is never counted.
    Returns the counts that remain (stored as details["specials"])."""
    allowed = set(look.get("transitions") or ())
    cap = look.get("special_per_20s")
    total = sum(durations) or 1.0
    limit = None if not cap or cap[1] >= 99 else math.floor(float(cap[1]) * total / 20.0 + 1e-6)
    n = len(durations)
    items = []  # (priority, kind, index)
    for i in range(n):
        lk = shot_look[i] if i < len(shot_look) else {}
        fx = reach_fx[i] if i < len(reach_fx) else {}
        on_hook = hook_at > 0 and i < len(starts) and abs(starts[i] - hook_at) < 0.15
        if lk.get("dissolve_in"):
            items.append((1, "dissolve", i))
        if lk.get("punch_in"):
            items.append((2, "punch_in", i))
        if fx.get("flash"):
            items.append((0 if on_hook else 3, "flash", i))
        if lk.get("leak"):
            items.append((4, "light_leak", i))
        if lk.get("whip_in"):
            items.append((2, "whip_pan", i))
    keep = []
    for prio, kind, i in sorted(items):
        name = {"punch_in": "zoom"}.get(kind, kind)
        if name not in allowed or (limit is not None and len(keep) >= limit):
            if kind == "dissolve":
                shot_look[i]["dissolve_in"] = 0.0
            elif kind == "punch_in":
                shot_look[i]["punch_in"] = False
            elif kind == "flash":
                reach_fx[i]["flash"] = 0.0
            elif kind == "light_leak":
                shot_look[i]["leak"] = False
            elif kind == "whip_pan":
                shot_look[i]["whip_in"] = False
            continue
        keep.append((kind, i))
    # Audit 13 Dec (F04): the LOWER bound counts too (Dexter 2–4 per 20 s). Missing specials
    # are added on the musical accents — snare first (the backbeat), then kick — never on the
    # opening or the loop seam: a whip pan where the outgoing clip moves sideways, else a
    # flash, else a punch-in, else a dissolve (only kinds the director allows).
    lo = float(cap[0]) if cap else 0.0
    floor_n = math.ceil(lo * total / 20.0 - 1e-6) if lo > 0 else 0
    if limit is not None:
        floor_n = min(floor_n, limit)
    if len(keep) < floor_n and n > 2:
        used = {i for _k, i in keep}

        def accent(i: int) -> tuple:
            t = starts[i] if i < len(starts) else 0.0
            on_snare = any(abs(t - s) < 0.06 for s in snares)
            on_kick = any(abs(t - k) < 0.06 for k in kicks)
            return (i in dark_cuts, 0 if on_snare else 1 if on_kick else 2, i)
        for i in sorted(range(1, n - 1), key=accent):
            if len(keep) >= floor_n:
                break
            if i in used or i >= len(shot_look) or i >= len(reach_fx):
                continue
            if "whip_pan" in allowed and (i - 1) in whip_ok:
                shot_look[i]["whip_in"], kind = True, "whip_pan"
            elif "flash" in allowed:
                reach_fx[i]["flash"], kind = max(float(reach_fx[i].get("flash") or 0.0), 0.12), "flash"
            elif "zoom" in allowed:
                shot_look[i]["punch_in"], kind = True, "punch_in"
            elif "dissolve" in allowed:
                shot_look[i]["dissolve_in"], kind = round(min(0.4, durations[i] / 3) * 25) / 25, "dissolve"
            else:
                break
            keep.append((kind, i))
            used.add(i)
    counts: dict[str, int] = {}
    for kind, _i in keep:
        counts[kind] = counts.get(kind, 0) + 1
    return counts


SYNCED_BONUS = 0.05   # Sync V4: an ending must be this much better to take a shot whose movement is on the music


def _doubled(board) -> set:
    """Where a clip stands next to itself. "loop": the opening clip is second to last, right before the last slot
    that the loop seal (look.seal_loop) gives back to it."""
    clips = [s.source_index for s in board]
    return {i for i, (a, b) in enumerate(zip(clips, clips[1:])) if a == b} | ({"loop"} if clips[-2] == clips[0] else set())


def choose_ending(board, fit: dict[int, float], source_durations: list[float], locked: set[int], synced=frozenset()):
    """Put the clip that best fits the director's ending into the last slot (before the loop
    seal), swapping it with the shot that held it. Returns (board, chosen source or None).
    The last slot mostly holds the opening clip: a swap that would put it next to itself is left out, then the
    next best ending is tried (run 52585204439: the same clip twice in a row).
    `synced` (Sync V4): shots with a movement on the music; of two nearly equal endings the other one is taken."""
    from .cinematic import Shot
    if not fit or len(board) < 4:
        return board, None
    last = len(board) - 1
    cands = [(fit[s.source_index] - (SYNCED_BONUS if k in synced else 0.0), k) for k, s in enumerate(board[1:last], start=1)
             if s.source_index in fit and k not in locked
             and source_durations[s.source_index] >= board[last].duration]
    current, before = fit.get(board[last].source_index), _doubled(board)
    for best_fit, k in sorted(cands, reverse=True):
        if current is not None and current >= best_fit:
            return board, board[last].source_index
        a, b = board[k], board[last]
        if source_durations[b.source_index] < a.duration:
            continue
        out = list(board)
        out[last] = Shot(a.source_index, min(a.source_offset, max(0.0, source_durations[a.source_index] - b.duration)), b.duration)
        out[k] = Shot(b.source_index, min(b.source_offset, max(0.0, source_durations[b.source_index] - a.duration)), a.duration)
        if not _doubled(out) - before:
            return out, a.source_index
    return board, None


def motion_matches(board, dna: list) -> int | None:
    """Cuts where both shots move and their camera directions differ by < 35° (measured)."""
    if not dna:
        return None
    count = 0
    known = False
    for prev, cur in zip(board, board[1:]):
        a = dna[prev.source_index] if prev.source_index < len(dna) else None
        b = dna[cur.source_index] if cur.source_index < len(dna) else None
        if not a or not b or a.get("camera_direction") is None or b.get("camera_direction") is None:
            continue
        known = True
        if float(a.get("camera_motion") or 0) < 0.17 or float(b.get("camera_motion") or 0) < 0.17:
            continue
        diff = abs((float(a["camera_direction"]) - float(b["camera_direction"]) + 180) % 360 - 180)
        if diff < 35:
            count += 1
    return count if known else None


# ---------------------------------------------------------------- measurement

def _lab_chroma(dna: dict | None) -> float | None:
    lab = (dna or {}).get("lab")
    if not isinstance(lab, (list, tuple)) or len(lab) < 3:
        return None
    return math.hypot(float(lab[1]), float(lab[2]))


def is_mono(dna: dict | None) -> bool | None:
    """Black-and-white source (archive film): mean Lab chroma below 3 (None = unknown)."""
    c = _lab_chroma(dna)
    return None if c is None else c < 3.0


MIN_COVERAGE = 0.7  # share of the runtime that must be measured before a share decides a rule


def _coverage(flags_with_time) -> float:
    total = sum(t for _f, t in flags_with_time)
    return round(sum(t for f, t in flags_with_time if f is not None) / total, 3) if total > 0 else 0.0


def _bound(flags_with_time, unknown_as: bool) -> float:
    """Share over the WHOLE runtime with every unmeasured second counted as `unknown_as`."""
    total = sum(t for _f, t in flags_with_time)
    if total <= 0:
        return 0.0
    return round(sum(t for f, t in flags_with_time if (unknown_as if f is None else f)) / total, 3)


def _share(flags_with_time: list[tuple[bool | None, float]]) -> float | None:
    known = [(f, t) for f, t in flags_with_time if f is not None]
    total = sum(t for _f, t in known)
    if not known or total <= 0:
        return None
    return round(sum(t for f, t in known if f) / total, 3)


def _within(value, rng) -> bool | None:
    if value is None or rng is None:
        return None
    return rng[0] - 0.02 <= value <= rng[1] + 0.02


def compliance(plan: dict, details: dict, selected: list, shot_dna: list, *,
               people: dict[int, bool | None] | None = None,
               emotion: dict[int, bool | None] | None = None) -> dict:
    """What the rendered edit did against the director's rules (None = not measurable)."""
    if not plan or not isinstance(details, dict):
        return {}
    cut = plan.get("cut") or {}
    shots = [s for s in details.get("edit_plan") or [] if isinstance(s, dict)]
    durs = [float(s.get("duration") or 0) for s in shots]
    srcs = [s.get("source_index") for s in shots]
    looks = details.get("shot_look") or []
    out: dict = {"shots": len(durs)}
    if durs:
        inner = durs[1:-1] or durs  # bookends form the loop seam / title card
        avg = sum(durs) / len(durs)
        out["avg_shot_s"] = round(avg, 3)
        out["min_shot_s"] = round(min(inner), 3)
        out["max_shot_s"] = round(max(inner), 3)
        if cut:
            frame = 1 / 24 + 1e-3
            out["avg_ok"] = cut["avg"][0] - 0.15 <= avg <= cut["avg"][1] + 0.15
            out["min_ok"] = min(inner) >= float(cut["min"]) - frame
            out["max_ok"] = max(inner) <= float(cut["max"]) + frame
    total = sum(durs) or 1.0
    if looks and len(looks) == len(durs):
        slow = sum(d for d, lk in zip(durs, looks)
                   if lk.get("slowmo") is True or lk.get("speed_ramp")
                   or (not isinstance(lk.get("slowmo"), bool) and float(lk.get("slowmo") or 1) > 1))
        out["slowmo_share"] = round(slow / total, 3)
        out["slowmo_ok"] = _within(out["slowmo_share"], cut.get("slowmo"))
        bw_flags = []
        for d, lk, src in zip(durs, looks, srcs):
            mono = is_mono(shot_dna[src] if isinstance(src, int) and src < len(shot_dna) else None)
            bw_flags.append((True if lk.get("bw") else mono, d))
        out["bw_share"] = _share(bw_flags)
        target_bw = (plan.get("look") or {}).get("bw_share_range") or (
            [1.0, 1.0] if (plan.get("look") or {}).get("bw_share") == 1.0 else cut.get("bw"))
        out["bw_target"] = target_bw
        out["bw_ok"] = _within(out["bw_share"], target_bw)
    arch = [(is_archive(selected[s])
             if isinstance(s, int) and s < len(selected) else None, d) for s, d in zip(srcs, durs)]
    out["archive_share"] = _share(arch)
    out["archive_ok"] = _within(out["archive_share"], cut.get("archive"))
    # P0 13 Dec: a share measured on part of the Reel is no 100 %. Every share comes with its
    # coverage (measured runtime / runtime) and the bounds an unmeasured rest allows; the rule
    # is decided only when the bounds agree (both meet / both miss) or coverage ≥ MIN_COVERAGE.
    for name, flags_by_src, key in (("people", people, "people_min"), ("emotion", emotion, "emotion_min")):
        if flags_by_src is None:
            continue
        flags = [(flags_by_src.get(s), d) for s, d in zip(srcs, durs)]
        share, cov, low, high = _share(flags), _coverage(flags), _bound(flags, False), _bound(flags, True)
        out[f"{name}_share"], out[f"{name}_coverage"] = share, cov
        out[f"{name}_share_bounds"] = [low, high]
        need = cut.get(key)
        if share is None or need is None:
            out[f"{name}_ok"] = None
        elif low >= float(need) - 0.02:
            out[f"{name}_ok"] = True  # met even if every unmeasured second had nobody / no emotion
        elif high < float(need) - 0.02:
            out[f"{name}_ok"] = False  # missed even if every unmeasured second had them
        else:
            out[f"{name}_ok"] = (share >= float(need) - 0.02) if cov >= MIN_COVERAGE else None
    specials = details.get("specials") or {}
    out["special_transitions"] = specials
    n_special = sum(int(v) for k, v in specials.items() if k in SPECIAL_KINDS)
    cap = (plan.get("look") or {}).get("special_per_20s") or [0, 99]
    allowed_max = math.floor(cap[1] * total / 20.0 + 1e-6) if cap[1] < 99 else None
    out["special_count"] = n_special
    out["special_ok"] = None if allowed_max is None else n_special <= max(allowed_max, 0)
    floor_n = math.ceil(float(cap[0]) * total / 20.0 - 1e-6) if cap[0] else 0
    out["special_min_ok"] = n_special >= floor_n
    # P0 13 Dec: the director's central identity features are binding (hard_failures): a
    # measured miss stops the delivery; an unmeasurable one is reported as unverified.
    checks = dict(plan.get("identity_checks") or {})
    if "bw_ok" in checks and out.get("bw_target") != [1.0, 1.0]:
        # the B/W rule is identity only in a black-and-white world (Woodkid NOIR WATER); in a
        # colour world a few monochrome sources are a soft range (rules_soft), not the identity
        checks.pop("bw_ok")
    # Owner, 14 Dec ("Archiv-, Schwarz-Weiß-, Zeitlupen- und Effektquoten als flexible kreative
    # Zielwerte behandeln. Bei Materialmangel kontrolliert abweichen"): a missed QUOTA is a
    # reported deviation (mail + journal), never a stopped delivery; the rhythm stays binding.
    out["quota_deviations"] = [f"{label} ({key[:-3]})" for key, label in checks.items()
                               if key in QUOTA_KEYS and out.get(key) is False]
    for key in ("slowmo_ok", "bw_ok", "archive_ok", "special_min_ok"):
        if key not in checks and out.get(key) is False and cut_has(plan, key):
            out["quota_deviations"].append(f"{key[:-3]} target missed")
    out["identity_failed"] = [f"{label} ({key[:-3]})" for key, label in checks.items()
                              if key not in QUOTA_KEYS and out.get(key) is False]
    out["identity_unverified"] = [f"{label} ({key[:-3]})" for key, label in checks.items() if out.get(key) is None]
    out["motion_matches"] = details.get("motion_matches")
    return out


QUOTA_KEYS = ("slowmo_ok", "bw_ok", "archive_ok", "special_min_ok")


def cut_has(plan: dict, key: str) -> bool:
    cut = (plan or {}).get("cut") or {}
    return {"slowmo_ok": bool(cut.get("slowmo")), "archive_ok": bool(cut.get("archive")),
            "bw_ok": bool((plan.get("look") or {}).get("bw_share_range")),
            "special_min_ok": bool(((plan.get("look") or {}).get("special_per_20s") or [0])[0])}.get(key, False)


def hard_failures(report: dict) -> list[str]:
    """Director rule breaks that stop a delivery: none (owner, 14 Dec: binding are only licence,
    technical minimum quality, theme and the owner's approval). Every miss is a deviation that
    the approval mail names (deviations)."""
    return []


def deviations(report: dict) -> list[str]:
    """Director rules this Reel missed (reported in the mail and the journal, never a stop)."""
    out = []
    for key, label in (("min_ok", "shorter shot than the director's minimum"),
                       ("max_ok", "longer shot than the director's maximum"),
                       ("special_ok", "more special transitions than the director allows")):
        if report.get(key) is False:
            out.append(label)
    out += [f"director identity missed: {x}" for x in report.get("identity_failed") or ()]
    out += [f"quota: {x}" for x in report.get("quota_deviations") or ()]
    return out


def summary_line(plan: dict, report: dict | None = None) -> str:
    if not plan:
        return ""
    parts = [str(plan.get("identity") or "")]
    if plan.get("bildwelt_label"):
        parts.append(f"Bildwelt {plan['bildwelt_label']}")
    if plan.get("dominant_colour"):
        parts.append(f"Farbe {plan['dominant_colour']} {plan.get('colour_hex')}")
    if report and report.get("avg_shot_s"):
        parts.append(f"Ø Szene {report['avg_shot_s']:.2f} s")
    return " · ".join(p for p in parts if p)
