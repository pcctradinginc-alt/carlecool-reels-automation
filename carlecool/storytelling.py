"""Emotional visual storytelling (owner, 30 Nov: "CARL COOL – Emotional Visual Storytelling").

"Die Musik gibt der Szene eine emotionale Bedeutung. Die Szene gibt der Musik eine
menschliche Bedeutung." Every Reel is a small story on the song, not a row of clips:

  hook (≈0–13 %)  → anticipation (≈13–40 %) → emotional payoff (≈40–73 %) → afterglow

What the code does with it (the rest of the Creative Director stays as it is):
* every clip gets an EMOTION score: OpenCLIP similarity of its Shot-DNA image embedding to
  the director's payoff prompts (concrete human actions: a hug, a reunion, laughter …);
* the most emotional clip is placed on the PAYOFF slot: the shot on the song's hook / drop
  inside the payoff window (else the loudest shot there);
* that shot is HELD (no cut inside the moment, min `hold_payoff_s`), because a good
  emotional scene must not be destroyed by cuts; the last shot is the afterglow (the
  loop seal and the end card already let it breathe).
Directors define the prompts and the arc in their "storytelling" block (directors/*.json).
"""
from __future__ import annotations

ARC = {"hook": (0.0, 0.13), "anticipation": (0.13, 0.40), "payoff": (0.40, 0.73), "afterglow": (0.73, 1.0)}
HOLD_S = 2.4
MIN_LEAD = 0.015  # the payoff clip must stand out from the median clip (CLIP cosine)


def config(director: dict | None) -> dict:
    st = dict((director or {}).get("storytelling") or {})
    arc = st.get("arc") or {}
    return {"prompts": tuple(st.get("payoff_prompts") or ()),
            "payoff": tuple(arc.get("payoff") or ARC["payoff"]),
            "hold": float(st.get("hold_payoff_s") or HOLD_S),
            "continuous_payoff": bool(st.get("continuous_payoff")),
            # scene Reels (owner, 6 Dec: "das Reel um eine kleine Szene bauen"): few, long
            # shots and one figure / place seen in two or three moments of the same film
            "max_shots": int(st.get("max_shots") or 0),
            "max_shot_s": float(st.get("max_shot_s") or 5.0),
            "anchor": bool(st.get("anchor"))}


def goodvibes_turn(director: dict | None, features) -> bool:
    """Owner, 11 Dec: Good Vibes is no profile and no daily slot any more — a Lana Reel may
    start melancholic and turn warm and light on the musical climax. The song decides: a warm
    or bright sound at mid or fast tempo. CARLECOOL_GOODVIBES=on/off overrides."""
    import os
    if not (director or {}).get("goodvibes_turn"):
        return False
    forced = os.getenv("CARLECOOL_GOODVIBES", "").strip().lower()
    if forced in ("on", "off"):
        return forced == "on"
    from .themes import music_classes
    classes = music_classes(features)
    return classes.get("sound") in ("warm", "bright") and classes.get("tempo") in ("mid", "fast")


def anchor_moment(board, source_durations, locked, payoff_slot=None, payoff_clip=None, emotion=None):
    """Scene Reel: the opening clip (the anchor — same figure, clothes, light) returns once
    inside the Reel at a clearly later moment of its footage, before the payoff. Only when
    the source is long enough for a different moment and no neighbour repeats it."""
    from .cinematic import Shot
    n = len(board)
    if n < 5:
        return list(board), None
    anchor = board[0].source_index
    # run 47690019415: the anchor was "sunlight through trees" — the anchor is a FIGURE, so
    # the opener must score at least the median on the director's people prompts
    known = sorted(e for e in (emotion or []) if e is not None)
    if (emotion is not None and (anchor >= len(emotion) or emotion[anchor] is None
                                 or not known or emotion[anchor] < known[len(known) // 2])):
        return list(board), None
    uses = [i for i, s in enumerate(board) if s.source_index == anchor]
    if len(uses) >= 3:
        return list(board), None
    target = payoff_slot - 1 if payoff_slot is not None and payoff_slot - 1 >= 2 else round(n * 0.5)
    if (target in locked or target in uses or any(abs(target - u) <= 1 for u in uses)
            or board[target].source_index == payoff_clip):
        return list(board), None
    length = board[target].duration
    total = source_durations[anchor]
    first_end = board[0].source_offset + board[0].duration
    offset = max(first_end + 1.0, total * 0.45)
    if offset + length > total:
        return list(board), None
    out = list(board)
    out[target] = Shot(anchor, round(offset, 3), length)
    idx = [s.source_index for s in out]
    if any(a == b for a, b in zip(idx, idx[1:])):
        return list(board), None
    return out, target


def emotion_scores(dna: list[dict | None], clip, prompts) -> list[float | None]:
    """Max cosine of each clip's image embedding to the payoff prompts (None = unknown)."""
    if clip is None or not prompts or not any(d and d.get("embedding") for d in dna):
        return [None] * len(dna)
    try:
        import numpy as np
        import torch
        from .shot_analysis import decode_embedding
        model, _pre, tokenizer = clip
        with torch.no_grad():
            text = torch.nn.functional.normalize(model.encode_text(tokenizer(list(prompts))), dim=-1).numpy()
        out = []
        for d in dna:
            if not d or not d.get("embedding"):
                out.append(None)
                continue
            v = decode_embedding(d["embedding"])
            v = v / (float(np.linalg.norm(v)) or 1.0)
            out.append(round(float((text @ v).max()), 4))
        return out
    except Exception as exc:  # never blocks a Reel
        print("Emotion scores unavailable:", type(exc).__name__)
        return [None] * len(dna)


# Sports reference edits: orient the viewer, show the decisive movement, then
# let the athlete or crowd finish the sequence.
SPORT_SHOT_PROMPTS = {
    "establishing": (
        "a wide shot of an athletic track, tennis court, skatepark or sports field",
        "a wide shot showing the entire illuminated sports arena before play",
    ),
    "climax": (
        "an athlete striking the ball with a racket or a bat during a match",
        "a basketball player finishing a layup or dunk at the rim",
        "a runner exploding out of the starting blocks or crossing the finish line",
        "a skateboarder landing a trick or a surfer making a sharp turn on a wave",
        "a boxer throwing a punch or a football player catching a pass in play",
        "an athlete executing a decisive movement during competition, full action visible",
    ),
    "resolution": (
        "an athlete celebrating a successful play with teammates",
        "a close-up of an athlete catching their breath or reacting after a play",
        "a basketball player greeting a teammate courtside with a handshake and a shared smile",
        "fans reacting to a play, cheering from the stands of a sports arena",
    ),
}


SPORT_FOCUS_PROMPTS = {
    "gym": {
        "establishing": ("an athlete getting ready at an outdoor pull-up bar or in a gym",),
        "climax": ("a full-body view of an athlete skipping rope with both feet off the ground",
                   "a low angle of an athlete pulling up to a horizontal bar"),
        "resolution": ("an athlete resting between sets, hands on knees and breathing heavily",),
    },
    "running": {
        "establishing": ("a pack of runners with race bibs crossing a city street in an urban road race",
                         "a crouching runner on a wet track with floodlights reflected in puddles",
                         "a lone runner small in frame on an empty track or an open path",
                         "sprinters crouched in starting blocks on a marked track"),
        "climax": ("a runner in full stride captured from the side in a city race",
                   "a pack of runners accelerates together through a city street",
                   "a sprinter drives out of the starting blocks with a powerful first stride",
                   "a runner in silhouette striding along a mountain ridge against the evening sky",
                   "side-on tracking shot of a lone runner in full stride",
                   "low camera view of a runner's feet striking the track in full stride"),
        "resolution": ("a runner wearing a race bib smiling or catching her breath after a road race",
                       "a close-up of a runner slowing and catching their breath after a sprint",
                       "a runner with hands on hips lifting their head to recover after a race",
                       "a runner seen from behind continuing away along an empty path"),
    },
    "motorsport": {
        "establishing": ("a wide archival broadcast view of open-wheel racing cars entering a bend",),
        "climax": ("two vintage open-wheel racing cars side by side through a corner",
                   "a vintage Formula 1 car exits a bend on wet asphalt"),
        "resolution": ("a close-up of a racing driver's eyes behind a helmet visor",
                       "a motor racing pit crew reacts to a car passing the pit wall"),
    },
}


def sport_shot_scores(dna, clip, excluded, *, family=None):
    prompts_by_role = SPORT_FOCUS_PROMPTS.get(family, SPORT_SHOT_PROMPTS)
    return {
        role: [None if i in excluded else score
               for i, score in enumerate(emotion_scores(dna, clip, prompts))]
        for role, prompts in prompts_by_role.items()
    }


def scene_outliers(dna, clip, positive, negative, strict=frozenset(), lenient=frozenset(),
                   frames: bool = False) -> set[int]:
    """Reject clear contradictions, keeping shots with uncertain semantic scores.
    `strict` shots (owner, 10 Dec: archive clips in sports themes, #271 brought a 1941
    carnival parade) must fit the scene better than the off-scene prompts, and an
    unscorable strict shot is left out too."""
    match = emotion_scores(dna, clip, positive)
    mismatch = emotion_scores(dna, clip, negative)
    out = set()
    for i, (fit, off_scene) in enumerate(zip(match, mismatch)):
        if i in strict:
            if fit is None or off_scene is None or off_scene >= fit:
                out.add(i)
        elif fit is not None and off_scene is not None and \
                off_scene - fit >= (3 * MIN_LEAD if i in lenient else MIN_LEAD):
            # lenient (owner, 10 Dec): a stock clip whose own title names a sport is only
            # dropped when it clearly shows something else (#48586890273 lost a boxing close-up)
            out.add(i)
    if frames:
        # P1 13 Dec: the mean picture can fit while the first or last frame of the used window
        # shows something else (a cut-away, a logo card, an office): each edge frame is
        # checked on its own; a frame that clearly contradicts the scene takes the clip out.
        for key in ("edge_in", "edge_out"):
            edge = [{"embedding": ((d or {}).get(key) or {}).get("embedding")} for d in dna]
            fit_e = emotion_scores(edge, clip, positive)
            off_e = emotion_scores(edge, clip, negative)
            for i, (fit, off_scene) in enumerate(zip(fit_e, off_e)):
                if fit is not None and off_scene is not None and \
                        off_scene - fit >= (3 * MIN_LEAD if i in lenient else MIN_LEAD):
                    out.add(i)
    return out


# Same-clip temporal cues; deliberately not an event-recognition claim.
ANTICIPATION = ("a person waiting for someone", "a person approaching another person",
                "a glance of recognition", "someone reaching toward another person")
NEGATIVE = ("a posed commercial advertisement", "people posing for a camera",
            "a staged glamour photo", "a crowd without a personal interaction")

def arc_scores(dna, clip, prompts):
    """Reward an observed change within one clip, not unrelated shots or faces.
    Missing edge embeddings stay unknown. CLIP cannot verify identity or authenticity.
    """
    starts = [(d or {}).get("edge_in") for d in dna]
    ends = [(d or {}).get("edge_out") for d in dna]
    setup = emotion_scores(starts, clip, ANTICIPATION)
    start_payoff = emotion_scores(starts, clip, prompts)
    end_payoff = emotion_scores(ends, clip, prompts)
    staged = emotion_scores(ends, clip, NEGATIVE)
    return temporal_scores(setup, start_payoff, end_payoff, staged)

def temporal_scores(setup, start, end, staged):
    result = []
    for a, b, c, d in zip(setup, start, end, staged):
        if any(x is None for x in (a, b, c, d)) or c <= d or c - b < .01:
            result.append(None)
        else:
            result.append(round(.55 * c + .25 * a + .20 * (c - b), 4))
    return result

def payoff_index(intervals: list[float], hook_at: float = 0.0, energies: list[float] | None = None,
                 window=ARC["payoff"]) -> int | None:
    """Slot of the emotional payoff: the shot that holds the hook / drop inside the payoff
    window, else the loudest shot there, else the middle of the window."""
    n = len(intervals)
    if n < 4:
        return None
    total = sum(intervals) or 1.0
    starts = [sum(intervals[:i]) for i in range(n)]
    lo, hi = window[0] * total, window[1] * total
    inside = [i for i in range(1, n - 1) if lo <= starts[i] + intervals[i] / 2 <= hi]
    if not inside:
        return None
    if hook_at and lo <= hook_at <= hi:
        for i in inside:
            if starts[i] - 0.05 <= hook_at < starts[i] + intervals[i]:
                return i
    if energies and len(energies) == n:
        return max(inside, key=lambda i: energies[i])
    return inside[len(inside) // 2]


def continuous_payoff(intervals: list[float], index: int | None, hold: float,
                      minimum: float, hook_at: float) -> list[float]:
    """Grow one shot across the accent without merging or changing the bookends.

    Borrow only from adjacent shots. Aim for 40% approach and 60% reaction
    around a known hook, or extend symmetrically for an energy-selected slot.
    """
    out = list(intervals)
    if index is None or not 0 < index < len(out) - 1 or out[index] >= hold:
        return out
    i = index
    left = max(0., out[i - 1] - minimum) if i > 1 else 0.
    right = max(0., out[i + 1] - minimum) if i < len(out) - 2 else 0.
    extra = min(hold - out[i], left + right)
    offset = hook_at - sum(out[:i])
    desired = extra / 2
    if hook_at > 0 and -.05 <= offset < out[i]:
        desired = .4 * (out[i] + extra) - offset
    before = min(left, extra, max(0., extra - right, desired))
    if before > 0:
        out[i - 1] = max(minimum, out[i - 1] - before)
    out[i] += extra
    if extra > before:
        out[i + 1] = max(minimum, out[i + 1] - (extra - before))
    return out


def hold_payoff(intervals: list[float], index: int | None, hold: float = HOLD_S,
                cap: float | None = None, protected=()) -> tuple[list[float], int | None]:
    """Merge the cuts right after the payoff until it lasts `hold` s (never into the last shot).

    `cap` (the director's maximum shot length): a merge that would exceed it does not happen
    (real-pool run 13 Dec: Woodkid 3.5 s + 3.5 s became a 7 s shot against a 5 s maximum).
    `protected` (Sync V4): the hold ends before a cut that has to stay."""
    from .song_structure import pinned
    if index is None:
        return list(intervals), None
    out = list(intervals)
    while out[index] < hold - 1e-6 and index + 1 < len(out) - 1:
        if cap is not None and out[index] + out[index + 1] > cap + 1e-6:
            break
        if pinned(sum(out[:index + 1]), protected):
            break
        out[index:index + 2] = [round(out[index] + out[index + 1], 4)]
    return out, index


def place_payoff(shots, index: int | None, scores: list[float | None], durations: list[float],
                 locked: set[int] | None = None):
    """Swap the most emotional clip into the payoff slot (durations stay)."""
    from .cinematic import Shot
    if index is None or not shots or index >= len(shots) or index in (locked or set()):
        return list(shots), None
    known = [s for s in scores if s is not None]
    if len(known) < 3:
        return list(shots), None
    median = sorted(known)[len(known) // 2]
    used = {s.source_index for s in shots}
    cands = sorted((i for i in used if i < len(scores) and scores[i] is not None and scores[i] >= median + MIN_LEAD),
                   key=lambda i: -scores[i])
    if not cands:
        return list(shots), None
    out = list(shots)
    best, j = None, None
    for cand in cands:  # the best clip may only sit in a locked slot (e.g. the emotion opener)
        if out[index].source_index == cand:
            return out, cand
        j = next((k for k, s in enumerate(out) if s.source_index == cand and k not in (locked or set())
                  and k not in (0, len(out) - 1)), None)
        if j is not None:
            best = cand
            break
    if j is None:
        return out, None
    a, b = out[index], out[j]
    new_a = Shot(best, min(b.source_offset, max(0.0, durations[best] - a.duration)), a.duration)
    new_b = Shot(a.source_index, min(a.source_offset, max(0.0, durations[a.source_index] - b.duration)), b.duration)
    if new_a.duration > durations[best] or new_b.duration > durations[a.source_index]:
        return out, None
    out[index], out[j] = new_a, new_b
    idx = [s.source_index for s in out]
    if any(x == y for x, y in zip(idx, idx[1:])):
        return list(shots), None  # never the same clip twice in a row
    return out, best


def documentary_scores(videos, excluded: set[int]) -> list[float | None]:
    """Use only family segments checked at DVIDS intake or curated locally."""
    from .human_moments import is_family

    return [1.0 if i not in excluded and (getattr(video, "homecoming", False) or (video.source == "dvids" and is_family(video.id)))
            else None
            for i, video in enumerate(videos)]


def place_human_moment(shots, index, scores, durations, locked):
    """Use one verified candidate at most once, preserving the original cut on failure."""
    from .cinematic import Shot

    if index is None or index in locked or not 1 <= index < len(shots) - 1:
        return list(shots), None
    target = shots[index]
    for candidate in sorted((i for i, score in enumerate(scores) if score is not None),
                            key=lambda i: -scores[i]):
        if durations[candidate] < target.duration:
            continue
        positions = [i for i, shot in enumerate(shots) if shot.source_index == candidate]
        if len(positions) > 1 or any(i in locked for i in positions):
            continue
        edited = list(shots)
        offset = 0.0
        if positions:
            previous = positions[0]
            offset = shots[previous].source_offset
            if previous != index:
                old_length = shots[previous].duration
                if old_length > durations[target.source_index]:
                    continue
                edited[previous] = Shot(target.source_index, min(
                    target.source_offset, durations[target.source_index] - old_length), old_length)
        edited[index] = Shot(candidate, min(offset, durations[candidate] - target.duration), target.duration)
        indexes = [shot.source_index for shot in edited]
        if all(a != b for a, b in zip(indexes, indexes[1:])):
            return edited, candidate
    return list(shots), None
