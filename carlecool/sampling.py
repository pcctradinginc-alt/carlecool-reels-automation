"""Creative Engine V3: visual sampling techniques, planned on the storyboard and rendered by
FFmpeg in render.py (per-shot filters). Which duo may use which technique: v3 editing_grammar.

stutter       a short movement fragment repeats on the music's subdivision (beat, ½, ¼), starting
              on a beat; only where the fragment really moves (motion timeline above the clip's
              median) — no musical AND visual basis, no stutter
reverse       a steady, directional movement runs backwards (formats.steadiness)
freeze        the picture holds to the end of the shot, from a musical pause (a beat whose energy
              falls clearly below the excerpt's median) or, without one, from a strong hit; a duo
              with `freeze_flash` lights the held picture like a flash photo
step_print    a dark, moving shot runs in blurred steps, every third frame held three times
impact_ramp   real time up to a strong hit, half speed after it; only where the pictures for it exist
split_screen  from a beat on, the frame splits into two 9:8 bands: the shot's own clip on top,
              a second clip of the Reel below, both in motion
match_cut     the order of free shots is changed so consecutive shots share shape / position /
              colour, measured on decoded frames (vision.similarity), never on names

One carrying effect for a whole Reel (BLUR CLUB, `carry`), each tied to the drop of its song part:
blur_to_sharp   the shots before the drop come out of the blur, frame by frame, and are sharp exactly on it
motion_echo     after a clear stroke behind the drop the last movements swell up in the picture like a delay
double_exposure a second world shines through one calm shot, fading in and out

Every plan carries its musical reason; render.py has the rendered result verified (verify_part).
recursive_zoom and collage are named in v3.TECHNIQUES but not built yet: plan() reports them
as "not implemented" when a duo asks for them, it never pretends.
"""
from __future__ import annotations

import statistics

import numpy as np

IMPLEMENTED = ("stutter", "reverse", "freeze", "split_screen", "step_print", "impact_ramp", "match_cut")
CARRYING = ("blur_to_sharp", "motion_echo", "double_exposure")
ORDER = ("stutter", "freeze", "reverse", "split_screen", "step_print", "impact_ramp")
MATCH_MIN = 0.62          # a cut counts as a match cut from this similarity on
STUTTER_REPEATS = 3       # at most 1 + 3 plays of the fragment; at least 1 + 1 (what fits in the shot)
MIN_FRAGMENT_FRAMES = 4
FREEZE_MAX_S = 0.8
PAUSE_RATIO = 0.55        # beat energy below 55 % of the median = a musical pause
HIT_RATIO = 1.15          # beat energy above 115 % of the median = a strong hit; with a snare the median is enough
HIT_HOLD_S = (0.2, 0.6)   # a picture frozen on a hit holds this long (to the end of the shot)
FLASH_FRAMES = 4          # a flash photo: bright on the hit, normal again after 4 frames
STEP_HOLD = 3             # step printing: 24 pictures a second become 8, each shown three times
STEP_MIN_S = 0.7
STEP_MAX_LUMA = 0.45      # night pictures; a bright day scene only looks broken in steps
RAMP_FPS_MIN = 47         # half speed at 24 fps without doubled frames
RAMP_BEFORE_S = 0.25      # real time before the hit ...
RAMP_AFTER_S = 0.35       # ... and room to see it slow down
REVERSE_MAX_S = 2.5
STEADY_MIN = 0.9
BLUR_SIGMA = 26.0         # at 1080 pixels width: bodies and lights stay readable as shapes, faces do not
BLUR_CURVE = 1.6          # fast out of the blur at first, the last step to full sharpness is small
BLUR_BARS = 2             # the blur begins this many bars before the drop, at the start of a shot
BLUR_MAX_S = 4.5
BLUR_HIDES = 0.3          # share of the blur above which a movement cannot be seen on its accent
ECHO_LAG = 3              # frames between two echoes: 125 ms at 24 fps
ECHO_WEIGHTS = (9, 4, 3, 2)   # the picture of now carries half of the light, so the movement stays on its accent
ECHO_SHOTS = 2
ECHO_WAIT = 3             # frames after the stroke that stay clean: with the echo over it 1 of 19 strokes could still be
ECHO_SWELL = 8            # found on its accent, with the echo behind it (3 frames, swelling for 8) 15 of 19
ECHO_MIN_S = 0.45         # shortest echo worth showing, from its full strength on
DOUBLE_MIN_S = 1.4
DOUBLE_OPACITY = 0.75
CHECK_SIZE = (216, 384)   # pictures for checking a carrying effect: fine enough to tell sharp from soft
DOUBLE_FADE = 0.3         # share of the shot for fading in, and again for fading out


def _beats_in(beats, a, b):
    return [t for t in beats if a <= t <= b]


def subdivision(bpm: float, fps: int) -> float:
    """Fragment length: half a beat, or a whole beat when half a beat is under 4 frames."""
    beat = 60.0 / max(40.0, float(bpm or 120.0))
    half = beat / 2
    return half if half * fps >= MIN_FRAGMENT_FRAMES else beat


def pauses(features) -> list[float]:
    beats = [float(b) for b in (getattr(features, "beats", ()) or ())]
    energy = [float(e) for e in (getattr(features, "beat_energy", ()) or ())]
    if len(energy) < 4 or len(energy) != len(beats):
        return []
    med = statistics.median(energy)
    return [b for b, e in zip(beats, energy) if med > 0 and e < PAUSE_RATIO * med]


def strong_hits(features) -> list[float]:
    """Beats that clearly stand out: louder than the others, or a snare on a beat of normal strength."""
    beats = [float(b) for b in (getattr(features, "beats", ()) or ())]
    energy = [float(e) for e in (getattr(features, "beat_energy", ()) or ())]
    if len(energy) < 4 or len(energy) != len(beats):
        return []
    med = statistics.median(energy)
    snares = [float(t) for t in (getattr(features, "snares", ()) or ())]
    return [b for b, e in zip(beats, energy) if med > 0 and (
        e >= HIT_RATIO * med or (e >= med and any(abs(b - s) <= 0.04 for s in snares)))]


def plan(storyboard, features, timelines: dict, source_durations, techniques, *, fps: int,
         locked: set[int] = frozenset(), max_share: float = 0.5, force: str | None = None,
         anchors: dict[int, float] | None = None, no_freeze: set[int] = frozenset(),
         turn: int = 0, luma: dict[int, float] | None = None, source_fps=None) -> dict:
    """{"effects": {slot: effect}, "skipped": {technique: reason}}. `force`: a twist that must get
    one effect of that kind if the material allows it (counted inside the budget).
    `anchors` {slot: output time}: shots whose movement impulse was put on the music. A stutter
    there starts AT the impulse (the impulse stays on its accent and repeats on the
    subdivision), a freeze and a split only after it; a reverse never.
    `turn` rotates which technique may choose first: with a budget of one effect the same one would win
    every Reel. `luma` {source: 0–1} and `source_fps(source, from, seconds)` (different pictures per second,
    not the file's rate): what step_print and impact_ramp need.
    `no_freeze`: the climax. Owner, 22 Dec: never a frozen picture in the strongest moment."""
    anchors = dict(anchors or {})
    from .formats import starts as _starts, steadiness
    n = len(storyboard)
    out: dict[int, dict] = {}
    skipped: dict[str, str] = {}
    wanted = [t for t in techniques if t not in ("match_cut",)]
    for t in wanted:
        if t not in IMPLEMENTED:
            skipped[t] = "not implemented in this version"
    budget = max(1 if (wanted or force) else 0, int(max_share * n))
    st = _starts(storyboard)
    beats = [float(b) for b in (getattr(features, "beats", ()) or ())]
    bpm = float(getattr(features, "bpm", 120.0) or 120.0)
    free = [i for i in range(1, n - 1) if i not in locked]
    ready = [t for t in ORDER if t in wanted]
    k0 = turn % len(ready) if ready else 0
    order = list(dict.fromkeys(([force] if force else []) + ready[k0:] + ready[:k0]))
    quiet, hits = pauses(features), strong_hits(features)
    for tech in order:
        placed = False
        why: dict[str, int] = {}

        def no(reason):
            why[reason] = why.get(reason, 0) + 1
        if len(out) >= budget:
            no("effect budget used")
        for i in free:
            if i in out or len(out) >= budget:
                continue
            sh = storyboard[i]
            a, b = st[i], st[i] + sh.duration
            tl = timelines.get(sh.source_index)
            anchor = anchors.get(i)
            if tech == "stutter":
                frag = subdivision(bpm, fps)
                on = [t for t in _beats_in(beats, a + 0.04, b - frag * 2 - 0.04)]
                if anchor is not None:
                    on = [anchor] if a <= anchor <= b - frag * 2 else []
                if not on:
                    no("no beat with room for the repeats")
                    continue
                if tl is None or len(tl) < 4:
                    no("no motion timeline")
                    continue
                k = int(round((on[0] - a) * fps))
                src_t = sh.source_offset + k / fps
                from .look import TIMELINE_FPS
                lo = int(src_t * TIMELINE_FPS)
                hi = max(lo + 1, int((src_t + frag) * TIMELINE_FPS))
                seg = np.asarray(tl[lo:hi], dtype=float)
                if anchor is None and (seg.size == 0 or seg.max() <= float(np.median(tl))):
                    no("no movement in the fragment")  # an anchored impulse is movement by definition
                    continue
                room = b - on[0]
                repeats = max(1, min(STUTTER_REPEATS, int(room / frag + 1e-6) - 1))
                out[i] = {"kind": "stutter", "start_frame": k, "size": int(round(frag * fps)),
                          "repeats": repeats, "beat_s": round(on[0], 3), "fragment_s": round(frag, 3),
                          "reason": f"fragment of {frag * 1000:.0f} ms repeated from the beat at {on[0]:.2f} s"}
            elif tech == "freeze":
                if i in no_freeze:
                    no("climax stays in motion")
                    continue
                p = [t for t in quiet if a + 0.3 <= t <= b - 0.1 and b - t <= FREEZE_MAX_S
                     and (anchor is None or t > anchor + 0.1)]
                if not p and anchor is None:
                    lo, hi = HIT_HOLD_S
                    h = [t for t in hits if t >= a + 0.35 and lo <= b - t <= hi]
                    if h:
                        out[i] = {"kind": "freeze", "hold_from_frame": int(round((h[-1] - a) * fps)),
                                  "hit_s": round(h[-1], 3), "reason": f"strong hit at {h[-1]:.2f} s"}
                        placed = True
                        break
                if not p:
                    no("no musical pause or strong hit in the shot")
                    continue
                k = int(round((p[0] - a) * fps))
                out[i] = {"kind": "freeze", "hold_from_frame": k, "pause_s": round(p[0], 3),
                          "reason": f"musical pause at {p[0]:.2f} s (beat energy below {int(PAUSE_RATIO * 100)} % of median)"}
            elif tech == "reverse":
                if anchor is not None:
                    no("movement is on the music")
                    continue
                if sh.duration > REVERSE_MAX_S or tl is None or steadiness(tl) < STEADY_MIN:
                    no("movement not steady enough" if tl is not None else "no motion timeline")
                    continue
                out[i] = {"kind": "reverse", "reason": f"steady directional movement (steadiness {steadiness(tl):.2f})"}
            elif tech == "step_print":
                light = (luma or {}).get(sh.source_index)
                if anchor is not None:
                    no("movement is on the music")   # held pictures would show it up to two frames early
                    continue
                if sh.duration < STEP_MIN_S or light is None or light > STEP_MAX_LUMA:
                    no("shot too short" if sh.duration < STEP_MIN_S else "no dark picture")
                    continue
                if not _moving(tl, sh.source_offset, sh.duration):
                    no("no movement in the shot")
                    continue
                out[i] = {"kind": "step_print", "hold": STEP_HOLD,
                          "reason": f"dark moving shot (luma {light:.2f}), {fps // STEP_HOLD} pictures a second"}
            elif tech == "impact_ramp":
                # an impulse on the music stays there: the slow part begins one frame after it
                at = ([anchor + 1 / fps] if anchor is not None else hits)
                h = [t for t in at if a + RAMP_BEFORE_S <= t <= b - RAMP_AFTER_S
                     and (anchor is not None or _moving(tl, sh.source_offset + t - a - 0.15, 0.3))]
                if not h:
                    no("no strong hit on a movement")
                    continue
                slow_from = sh.source_offset + h[0] - a
                if source_fps is None or source_fps(sh.source_index, slow_from, (b - h[0]) / 2) < RAMP_FPS_MIN:
                    no("no high-frame-rate footage")
                    continue
                out[i] = {"kind": "impact_ramp", "ramp_at_s": round(h[0] - a, 4), "hit_s": round(h[0], 3),
                          "reason": f"real time up to the hit at {h[0]:.2f} s, half speed after it"}
            elif tech == "split_screen":
                partner = next((storyboard[j] for j in range(n) if abs(j - i) >= 2
                                and storyboard[j].source_index != sh.source_index
                                and source_durations[storyboard[j].source_index] >= sh.duration + 0.2), None)
                on = [t for t in _beats_in(beats, a + 0.2, b - 0.4) if anchor is None or t > anchor + 0.1]
                if partner is None or not on:
                    no("no second clip" if partner is None else "no beat for the split")
                    continue
                out[i] = {"kind": "split_screen", "partner": partner.source_index,
                          "partner_offset": round(min(partner.source_offset,
                                                      source_durations[partner.source_index] - sh.duration - 0.1), 3),
                          "split_at_s": round(on[0] - a, 3), "beat_s": round(on[0], 3),
                          "reason": f"second picture enters on the beat at {on[0]:.2f} s"}
            if i in out:
                placed = True
                break
        if not placed and tech not in skipped:
            skipped[tech] = ("no shot with the musical and visual basis: "
                             + ", ".join(f"{k} ×{v}" for k, v in sorted(why.items(), key=lambda kv: -kv[1]))
                             if why else "no free shot (loop seam / format slots)")
    return {"effects": out, "skipped": skipped}


def carry(kind: str, board, *, fps: int, turn: float | None, bar: float, points=(), locked=frozenset(), groups=None,
          luma=None, durations=(), spare=(), ropes=()) -> tuple[dict, str]:
    """({slot: effect}, why not) for the one effect that carries a Reel. `turn`: the drop of this song part;
    `ropes`: clips of somebody skipping rope, the first choice for the second picture of a double exposure."""
    from .formats import starts as _starts
    st, n = _starts(board), len(board)
    ends = [a + sh.duration for a, sh in zip(st, board)]
    if kind == "double_exposure":
        return _double_exposure(board, st, points, locked, groups or {}, luma or {}, durations, spare, ropes)
    if turn is None:
        return {}, "no drop in this song part"
    if kind == "blur_to_sharp":
        first = next((i for i in range(1, n) if ends[i] > turn - BLUR_BARS * bar + 1 / fps), None)
        while first is not None and turn - st[first] > BLUR_MAX_S:
            first += 1
        slots = [i for i in range(first, n - 1) if st[i] < turn - 1 / fps] if first is not None else []
        if not slots or turn - st[slots[0]] < 1.0 or set(slots) & set(locked):
            return {}, "no second of picture before the drop"
        begin = st[slots[0]]
        return {i: {"kind": "blur_to_sharp", "sigma": BLUR_SIGMA, "from_s": round(begin - st[i], 4), "sharp_s": round(turn - st[i], 4),
                    "drop_s": round(turn, 3), "reason": f"out of the blur from {begin:.2f} s, sharp on the drop at {turn:.2f} s"}
                for i in slots}, ""
    if kind == "motion_echo":
        after = [i for i in range(1, n - 1) if i not in locked and st[i] >= turn - 1 / fps]
        for pick in (max, min):   # behind the last stroke of the shot; where no room is left, behind the first one
            out = {}
            for i in after:
                strokes = [p - st[i] for p in points if st[i] - 1e-3 <= p < ends[i] - 1e-3]
                begin = pick(strokes) + ECHO_WAIT / fps if strokes else 0.0
                if board[i].duration - begin - ECHO_SWELL / fps >= ECHO_MIN_S and len(out) < ECHO_SHOTS:
                    out[i] = {"kind": "motion_echo", "lag": ECHO_LAG, "weights": list(ECHO_WEIGHTS), "from_s": round(begin, 4),
                              "swell_s": round(ECHO_SWELL / fps, 4), "drop_s": round(turn, 3),
                              "reason": f"echo from {st[i] + begin:.2f} s on, " + ("behind the stroke" if strokes else "after the drop")}
            if out:
                return out, ""
        return {}, "no free shot with room for an echo after the drop"
    raise ValueError(f"unknown carrying effect {kind!r}")


def _double_exposure(board, st, points, locked, groups, luma, durations, spare, ropes=()) -> tuple[dict, str]:
    """A dancing shot with a second world in it, a calm one if there is one: a dark clip with lights shines through best.
    Owner, 2 Jan: rope skipping through a dance is what he wants to see again, so a rope comes before any light."""
    free = [i for i in range(1, len(board) - 1) if i not in locked and board[i].duration >= DOUBLE_MIN_S]
    strokes = {i: sum(st[i] - 1e-3 <= p < st[i] + board[i].duration for p in points) for i in free}
    order = ("light", "club", "ballet", "dance")
    for i in sorted(free, key=lambda i: (groups.get(board[i].source_index) not in ("ballet", "dance"), board[i].source_index in ropes,
                                         strokes[i] > 0, -board[i].duration, i)):
        own, length = board[i].source_index, board[i].duration
        rest = [k for k in spare if k != own and durations[k] >= length + 0.1
                and ((k in ropes) != (own in ropes) or groups.get(k) != groups.get(own))]
        if not rest:
            continue
        shown = {sh.source_index for sh in board}
        other = min(rest, key=lambda k: (k not in ropes, k in ropes and k in shown,
                                         order.index(groups.get(k)) if groups.get(k) in order else 9, k in shown,
                                         luma.get(k, 0.5), k))
        return {i: {"kind": "double_exposure", "partner": other, "partner_offset": round((durations[other] - length) / 2, 3),
                    "opacity": DOUBLE_OPACITY, "length_s": round(length, 4),
                    "reason": f"{'rope skipping' if other in ropes else groups.get(other)} shines through {groups.get(own)} "
                              f"from {st[i]:.2f} s on"}}, ""
    return {}, "no second world with enough footage" if free else "no shot long enough between opening and ending"


def hidden(effect: dict, at: float) -> bool:
    """Is a movement `at` seconds after the start of the shot lost in this effect?"""
    if effect["kind"] == "blur_to_sharp":
        return blur_at(effect, at) > BLUR_HIDES * effect["sigma"]
    if effect["kind"] == "motion_echo":
        return at > effect["from_s"]
    edge = DOUBLE_FADE / 2 * effect["length_s"]
    return edge < at < effect["length_s"] - edge


def blur_at(effect: dict, t: float) -> float:
    """Blur (sigma at 1080 pixels width) `t` seconds after the start of the shot."""
    a, b = float(effect["from_s"]), float(effect["sharp_s"])
    return 0.0 if t >= b else float(effect["sigma"]) * (1 - max(0.0, min(1.0, (t - a) / (b - a)))) ** BLUR_CURVE


def lens(effect: dict, fps: int, frames: int, width: int) -> list[str]:
    """The focus pull, before grade and grain: the lens is out of focus, the film is not. One blur value per frame."""
    if effect["kind"] != "blur_to_sharp":
        return []
    values = [blur_at(effect, k / fps) * width / 1080 for k in range(frames)]
    last = next((k for k, v in enumerate(values) if v < 0.3), frames)      # below that nobody sees a difference
    if not last:
        return []
    steps = ";".join(f"{max(0.0, (k - 0.5) / fps):.4f} gblur sigma {values[k]:.2f}" for k in range(last))
    return [f"sendcmd=c='{steps}'", f"gblur=sigma={values[0]:.2f}:steps=2:enable='lt(t,{(last - 0.5) / fps:.4f})'"]


def _moving(tl, start: float, length: float) -> bool:
    """Does this window move more than the clip's median?"""
    from .look import TIMELINE_FPS
    if tl is None or len(tl) < 4:
        return False
    lo = max(0, int(start * TIMELINE_FPS))
    seg = np.asarray(tl[lo:max(lo + 1, int((start + length) * TIMELINE_FPS))], dtype=float)
    return bool(seg.size) and float(seg.max()) > float(np.median(tl)) and float(seg.max()) > 0


def time_filter(effect: dict) -> str | None:
    """Before fps=<fps>: impact_ramp shows the source at half speed from the hit on."""
    if effect["kind"] != "impact_ramp":
        return None
    t = float(effect["ramp_at_s"])
    return f"setpts='if(lt(PTS*TB,{t:.4f}),PTS,2*PTS-{t:.4f}/TB)'"


def source_time(effect: dict, t: float) -> float:
    """Seconds after the shot's source offset shown `t` seconds after its start (impact_ramp)."""
    at = float(effect["ramp_at_s"])
    return t if t < at else at + (t - at) / 2


def filters(effect: dict, fps: int, frames: int, width: int, height: int) -> list[str]:
    """FFmpeg filters for the shot's chain, appended after fps=<fps> (frame-exact).

    setpts forgets the frame rate and FFmpeg then writes 25 pictures a second unless told otherwise
    (GitHub, 24 Dec), so every chain ends with fps=<fps>."""
    kind = effect["kind"]
    if kind == "stutter":
        return [f"loop=loop={effect['repeats']}:size={effect['size']}:start={effect['start_frame']}",
                f"setpts=N/{fps}/TB", f"fps={fps}"]
    if kind == "reverse":
        return [f"trim=end_frame={frames}", "reverse", f"setpts=N/{fps}/TB", f"fps={fps}"]
    if kind == "freeze":
        k = max(1, min(frames - 1, int(effect["hold_from_frame"])))
        held = [f"trim=end_frame={k}", f"tpad=stop_mode=clone:stop={frames - k}", f"setpts=N/{fps}/TB", f"fps={fps}"]
        if effect.get("flash"):
            held.append(f"eq=brightness='if(gte(n,{k}),{float(effect['flash']):.3f}*max(0,1-(n-{k})/{FLASH_FRAMES}),0)':eval=frame")
        return held
    if kind == "step_print":
        # each step is the blur of its three pictures, as on film printed frame by frame
        h = int(effect["hold"])
        # (shuffleframes lost the last one or two pictures of a shot whose length is no multiple of h)
        return [f"tmix=frames={h}", f"tpad=stop_mode=clone:stop={2 * h}", f"trim=start_frame={h - 1}",
                f"setpts=N/{fps}/TB", f"framestep={h}", f"setpts=N*{h}/{fps}/TB", f"fps={fps}"]
    if kind == "motion_echo":
        begin, swell = float(effect["from_s"]), max(1, round(float(effect["swell_s"]) * fps))
        if begin <= 0:
            return [f"tmix=frames={_echo_size(effect)}:weights='{_echo_row(effect, 1.0, ' ')}'"]
        first = round(begin * fps)
        steps = ";".join(f"{(first + k - 0.5) / fps:.4f} tmix weights {_echo_row(effect, k / swell, '|')}"
                         for k in range(1, swell + 1))
        return [f"sendcmd=c='{steps}'", f"tmix=frames={_echo_size(effect)}:weights='{_echo_row(effect, 0.0, ' ')}'"]
    if kind == "double_exposure":
        return ["format=gbrp"]   # screen in RGB: on YUV planes it tints everything
    return []


def _echo_size(effect: dict) -> int:
    return int(effect["lag"]) * (len(effect["weights"]) - 1) + 1


def _echo_row(effect: dict, strength: float, sep: str) -> str:
    """Weights for tmix, the oldest picture first; the picture of now always counts in full."""
    row = [0.0] * _echo_size(effect)
    for k, weight in enumerate(effect["weights"]):
        row[-1 - k * int(effect["lag"])] = weight if k == 0 else weight * strength
    return sep.join(f"{w:g}" for w in (round(w, 2) for w in row))


def second_exposure(effect: dict, partner_source, fps: int, width: int, height: int, grade: list[str]) -> tuple[list[str], str, str]:
    """The second picture of a double exposure as one overlay input: fades in from black and out again."""
    length = float(effect["length_s"])
    fade = DOUBLE_FADE * length
    prep = (f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,crop={width}:{height},"
            f"fps={fps}:start_time=0,setsar=1," + "".join(g + "," for g in grade)
            + f"format=gbrp,fade=t=in:st=0:d={fade:.3f},fade=t=out:st={length - fade:.3f}:d={fade:.3f}")
    return (["-ss", f"{float(effect['partner_offset']):.3f}", "-i", str(partner_source)], prep,
            f"blend=all_mode=screen:all_opacity={float(effect['opacity']):.2f}")


def split_overlays(effect: dict, source, partner_source, shot_offset: float, fps: int, width: int,
                   height: int, grade: list[str]) -> list[tuple[list[str], str, str]]:
    """Two overlay inputs (top: own clip band, bottom: partner band) from the split beat on."""
    band = height // 2
    t = float(effect["split_at_s"])
    prep = (f"scale={width}:{band}:force_original_aspect_ratio=increase:flags=lanczos,crop={width}:{band},"
            f"fps={fps},setsar=1" + ("," + ",".join(grade) if grade else ""))
    return [(["-ss", f"{shot_offset:.3f}", "-i", str(source)], prep,
             f"overlay=0:0:enable='gte(t,{t:.4f})'"),
            (["-ss", f"{float(effect['partner_offset']):.3f}", "-i", str(partner_source)], prep,
             f"overlay=0:{band}:enable='gte(t,{t:.4f})'")]


# ------------------------------------------------------------------ match cuts

def match_order(storyboard, videos, source_durations, *, locked: set[int] = frozenset(), rounds: int = 2,
                grab=None, describe=None, compare=None):
    """Swap free shots so consecutive shots look alike at the cut (decoded frames). Returns
    (storyboard, [(cut index, similarity)], descriptors cache). Durations stay with their slot."""
    from .cinematic import Shot
    from . import vision
    grab = grab or vision.grab
    describe = describe or vision.descriptor
    compare = compare or vision.similarity
    n = len(storyboard)
    cache: dict = {}

    def desc(sh, at_end: bool):
        t = sh.source_offset + (sh.duration - 0.04 if at_end else 0.02)
        key = (sh.source_index, round(t, 2))
        if key not in cache:
            frame = grab(videos[sh.source_index], t)
            cache[key] = None if frame is None else describe(frame)
        return cache[key]

    def score(board, i):
        if board[i].source_index == board[i + 1].source_index:
            return 0.0  # two moments of one clip: a jump cut, not a match cut
        a, b = desc(board[i], True), desc(board[i + 1], False)
        return 0.0 if a is None or b is None else compare(a, b)

    board = list(storyboard)
    free = [i for i in range(1, n - 1) if i not in locked]
    for _ in range(rounds):
        improved = False
        for x in free:
            for y in free:
                if y <= x:
                    continue
                trial = list(board)
                for p, q in ((x, y), (y, x)):
                    src = board[q]
                    room = max(0.0, source_durations[src.source_index] - board[p].duration)
                    trial[p] = Shot(src.source_index, round(min(src.source_offset, room), 4), board[p].duration)
                if any(trial[i].source_index == trial[i + 1].source_index for i in range(n - 1)):
                    continue
                touched = sorted({c for s in (x, y) for c in (s - 1, s) if 0 <= c < n - 1})
                before = sum(score(board, c) for c in touched)
                after = sum(score(trial, c) for c in touched)
                if after > before + 0.05:
                    board, improved = trial, True
        if not improved:
            break
    pairs = [(i, score(board, i)) for i in range(n - 1)]
    return board, [(i, s) for i, s in pairs if s >= MATCH_MIN]


def measure_matches(path, cut_times: list[float], fps: int) -> list[dict]:
    """Similarity across each cut of the FINISHED Reel (last frame before, first frame after)."""
    from . import vision
    out = []
    for t in cut_times:
        a = vision.grab(path, max(0.0, t - 1.0 / fps))
        b = vision.grab(path, t + 0.25 / fps)
        if a is None or b is None:
            out.append({"cut_s": round(t, 3), "similarity": None})
            continue
        out.append({"cut_s": round(t, 3), "similarity": vision.similarity(vision.descriptor(a), vision.descriptor(b))})
    return out


# ------------------------------------------------------------------ verification on the rendered shot

def verify(effect: dict, part_frames: list[np.ndarray], fps: int) -> dict:
    """Did the effect really render? Checked on the shot's decoded frames."""
    f = [x.astype(np.float32) for x in part_frames]
    kind = effect["kind"]
    if len(f) < 3:
        return {"verified": None, "why": "shot not decodable"}

    def diff(i, j):
        return float(np.abs(f[i] - f[j]).mean())
    if kind == "stutter":
        k, s = int(effect["start_frame"]), int(effect["size"])
        pairs = [(k + d, k + s + d) for d in range(s) if k + s + d < len(f)]
        if not pairs:
            return {"verified": None, "why": "fragment outside the shot"}
        rep = statistics.median(diff(i, j) for i, j in pairs)
        ref = statistics.median(diff(i, i + 1) for i in range(len(f) - 1)) + 1e-3
        return {"verified": rep < 0.5 * ref or rep < 1.0, "repeat_diff": round(rep, 2), "frame_diff": round(ref, 2)}
    if kind == "freeze":
        k = int(effect["hold_from_frame"]) + (FLASH_FRAMES if effect.get("flash") else 0)
        held = [diff(i, i + 1) for i in range(k, len(f) - 1)]
        return {"verified": bool(held) and max(held) < 1.0, "held_frames": len(held) + 1}
    if kind == "reverse":
        return {"verified": None, "why": "checked against the source in verify_part"}
    if kind == "step_print":
        h = int(effect["hold"])
        inside = statistics.median(diff(i, i + 1) for i in range(len(f) - 1) if (i + 1) % h)
        steps = statistics.median([diff(i, i + 1) for i in range(len(f) - 1) if not (i + 1) % h] or [0.0])
        return {"verified": inside < 1.0 and steps > 2 * inside, "held_diff": round(inside, 2), "step_diff": round(steps, 2)}
    if kind == "impact_ramp":
        return {"verified": None, "why": "checked against the source in render (verify_ramp)"}
    if kind == "split_screen":
        t = int(np.ceil(float(effect["split_at_s"]) * fps - 1e-3))   # the first frame at or after the split
        if t >= len(f):
            return {"verified": None, "why": "split after the shot end"}
        h = f[t].shape[0] // 2
        seam = float(np.abs(f[t][h - 1] - f[t][h]).mean())
        inner = float(np.abs(f[t][h // 2] - f[t][h // 2 + 1]).mean()) + 1e-3
        return {"verified": seam > 2 * inner, "seam_jump": round(seam, 2)}
    return {"verified": None}


def verify_ramp(effect: dict, part_frames, source_frames, fps: int) -> dict:
    """Does the slow part show the source where half speed puts it? `source_frames`: the source in real time
    at 2 * fps. Pictures are compared by their detail, so grade and light do not count."""
    import cv2

    def detail(x):
        g = cv2.cvtColor(x, cv2.COLOR_RGB2GRAY).astype(np.float32)
        g = g - cv2.GaussianBlur(g, (0, 0), 6)
        return (g - g.mean()) / (float(g.std()) + 1e-3)
    slow = real = 0
    for n in range(int(float(effect["ramp_at_s"]) * fps) + 4, len(part_frames)):
        a, b = int(round(source_time(effect, n / fps) * 2 * fps)), 2 * n
        if b >= len(source_frames):
            break
        p, x, y = detail(part_frames[n]), detail(source_frames[a]), detail(source_frames[b])
        if float(np.abs(x - y).mean()) < 0.05:
            continue   # nothing moved between the two
        slow, real = slow + int((p * x).mean() > (p * y).mean()), real + int((p * x).mean() <= (p * y).mean())
    if slow + real < 3:
        return {"verified": None, "why": "too little movement after the hit"}
    return {"verified": slow >= 0.8 * (slow + real), "frames_at_half_speed": slow, "frames_checked": slow + real}


def _detail(frame) -> np.ndarray:
    """The picture without grade, light and grain: its shapes of middle size, normalised."""
    import cv2
    g = cv2.cvtColor(np.asarray(frame), cv2.COLOR_RGB2GRAY).astype(np.float32)
    g = cv2.GaussianBlur(g, (0, 0), 0.8) - cv2.GaussianBlur(g, (0, 0), 6)
    return (g - g.mean()) / (float(g.std()) + 1e-3)


def _crisp(frame) -> float:
    """Energy of fine shapes against the coarse ones: falls in the blur, does not depend on contrast."""
    import cv2
    g = cv2.cvtColor(np.asarray(frame), cv2.COLOR_RGB2GRAY).astype(np.float32)
    fine = cv2.GaussianBlur(g, (0, 0), 0.8) - cv2.GaussianBlur(g, (0, 0), 2.5)
    return float(fine.std()) / (float(cv2.GaussianBlur(g, (0, 0), 2.5).std()) + 1e-3)


def verify_carry(effect: dict, shown, source, partner=(), fps: int = 24) -> dict:
    """The carrying effects against their own footage (same moments, no effect)."""
    n = min(len(shown), len(source))
    if n < 6:
        return {"verified": None, "why": "shot not decodable"}
    if effect["kind"] == "blur_to_sharp":
        share = [_crisp(shown[k]) / (_crisp(source[k]) + 1e-4) for k in range(n)]
        level = [blur_at(effect, k / fps) / effect["sigma"] for k in range(n)]
        soft, clear = [s for s, v in zip(share, level) if v > 0.5], [s for s, v in zip(share, level) if v < 0.03]
        out = {"sharpness_in_blur": round(statistics.median(soft), 2) if soft else None,
               "sharpness_at_end": round(statistics.median(clear), 2) if clear else None}
        if not soft and not clear:
            return {"verified": None, "why": "only a middle part of the way out of the blur", **out}
        return {"verified": (not soft or out["sharpness_in_blur"] < 0.6) and (not clear or out["sharpness_at_end"] > 0.6), **out}
    if effect["kind"] == "motion_echo":
        lag, count, shares = int(effect["lag"]), len(effect["weights"]), []
        full = round((float(effect["from_s"]) + (float(effect["swell_s"]) if effect["from_s"] else 0.0)) * fps)
        for k in range(max(full, lag * (count - 1)), n):
            past = [_detail(source[k - j * lag]) for j in range(count)]
            if float(np.abs(past[0] - past[1]).mean()) < 0.1:
                continue   # nothing moved: an echo cannot be seen or measured
            fit, *_ = np.linalg.lstsq(np.stack([p.ravel() for p in past], 1), _detail(shown[k]).ravel(), rcond=None)
            if fit.sum() > 0.2:
                shares.append(float(fit[1:].sum() / fit.sum()))
        if len(shares) < 3:
            return {"verified": None, "why": "too little movement in the shot"}
        return {"verified": 0.15 < statistics.median(shares) < 0.8, "echo_share": round(statistics.median(shares), 2)}
    middle = [k for k in range(n // 3, 2 * n // 3) if k < len(partner)]
    if not middle:
        return {"verified": None, "why": "second picture not decodable"}
    a = statistics.median(float((_detail(shown[k]) * _detail(source[k])).mean()) for k in middle)
    b = statistics.median(float((_detail(shown[k]) * _detail(partner[k])).mean()) for k in middle)
    return {"verified": bool(a > 0.1 and b > 0.1), "first_picture": round(a, 2), "second_picture": round(b, 2)}


def verify_part(effect: dict, part, source, offset: float, frames_: int, fps: int, partner=None) -> dict:
    """Did the effect really render? Measured on the finished, lossless shot and its clip from `offset`."""
    from . import vision
    if effect["kind"] in CARRYING:
        look = lambda path, at: vision.frames(path, at, frames_, fps, *CHECK_SIZE)  # noqa: E731
        return verify_carry(effect, look(part, 0.0), look(source, offset),
                            look(partner, float(effect["partner_offset"])) if partner else (), fps)
    shown = vision.frames(part, 0.0, frames_, fps)
    if effect["kind"] == "reverse":
        a, b = global_shift(vision.frames(source, offset, frames_, fps)), global_shift(shown)
        if abs(a) < 0.05:
            return {"verified": None, "why": "no measurable global movement"}
        return {"verified": bool(a * b < 0), "source_shift": round(a, 3), "rendered_shift": round(b, 3)}
    if effect["kind"] == "impact_ramp":
        return verify_ramp(effect, shown, vision.frames(source, offset, 2 * frames_, 2 * fps), fps)
    return verify(effect, shown, fps)


def global_shift(frames_: list[np.ndarray]) -> float:
    """Mean horizontal+vertical phase-correlation shift between neighbouring frames (signed sum)."""
    import cv2
    g = [cv2.cvtColor(x, cv2.COLOR_RGB2GRAY).astype(np.float32) for x in frames_]
    shifts = []
    for a, b in zip(g, g[1:]):
        (dx, dy), _ = cv2.phaseCorrelate(a, b)
        shifts.append(dx + dy)
    return float(np.mean(shifts)) if shifts else 0.0
