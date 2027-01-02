"""The edit of one Reel: every decision between the approved clips and the renderer.

`plan_edit(brief)` runs the steps in their fixed order and returns a checked, locked EditPlan:

    cuts      where the picture changes: song, director's rules, payoff
    opening   which clip comes first
    board     which clip shows where (three edits, critic.choose picks one)
    sync      movements on the accents (edit_sync.py, the only place that puts them there)
    story     format, ending, loop seam, mix of two worlds
    effects   sampling techniques, then look, transitions, slow motion and framing, last the zoom on the beat
    art       short pictures laid over the finished edit (art_cuts.py); nothing below them changes

Nothing is rendered here, and nothing after it decides about the edit again.
"""
from __future__ import annotations

import os
import subprocess
import zlib
from dataclasses import dataclass, field

from . import art_cuts, beat_zoom, look as look_mod, song_structure, sync_plan, sync_v4
from .analysis import AudioFeatures
from .cinematic import FPS, Shot, build_storyboard, plan_cuts, plan_cuts_from_beats, snap_to_frames
from .edit_plan import Brief, EditPlan, action_mode
from .edit_sync import MusicSync, accent_strengths, heard_accents
from .framing import Framer
from .media import probe_dimensions, probe_duration
from .music_structure import align_to_structure


def plan_intervals(features: AudioFeatures, length: float, pace: str, density: float = 1.0) -> list[float]:
    beats = getattr(features, "beats", ())
    if beats and getattr(features, "beat_energy", ()):
        intervals = plan_cuts_from_beats(length, beats, features.downbeats, features.beat_energy,
                                         pace=pace, hook_at=getattr(features, "hook_at", 0.0),
                                         kicks=getattr(features, "kicks", ()),
                                         sections=os.getenv("CARLECOOL_PIPELINE", "").strip().lower() == "cinematic",
                                         density=density, action=action_mode(),
                                         turns=getattr(features, "structure_events", ()) or ())
    else:
        intervals = plan_cuts(float(length), float(features.bpm), pace=pace,
                              beat_phase=getattr(features, "beat_phase", 0.0))
        intervals = align_to_structure(intervals, getattr(features, "structure_events", ()))
    out = snap_to_frames(intervals, float(length))
    cuts, t = [], 0.0
    for d in out[:-1]:
        t += d
        cuts.append(round(t, 2))
    print(f"Cut plan ({pace}): {len(out)} shots, cuts at {cuts}")
    hits = sorted(float(x) for x in (getattr(features, "kicks", ()) or beats or ()))
    if cuts and hits:
        # owner, 12 Dec: sync made visible: share of cuts within 80 ms of a beat / kick
        on = sum(1 for c in cuts if min(abs(c - h) for h in hits) <= 0.08)
        print(f"Music sync: {on}/{len(cuts)} cuts on a beat/kick, longest shot {max(out):.2f} s")
    return out


def closer_to_beats(intervals, hits, strength):
    """Nudge only nearby cuts. Keep the same total length and frame grid."""
    if not hits or not strength:
        return intervals
    frames = [round(x * FPS) for x in intervals]
    start = 0
    for i in range(len(frames) - 1):
        cut = start + frames[i]
        target = round(min(hits, key=lambda x: abs(x * FPS - cut)) * FPS)
        delta = target - cut
        if abs(delta) <= 2 + strength and min(frames[i] + delta, frames[i+1] - delta) >= round(.42 * FPS):
            frames[i] += delta
            frames[i+1] -= delta
        start += frames[i]
    return [x / FPS for x in frames]


def include_person(board, people, durations, locked):
    """Use one eligible named shot if the board missed all of them. Preserve the music grid."""
    if not people or any(sh.source_index in people for sh in board):
        return board, None
    for src in people:
        for i in range(1, len(board) - 1):
            length = board[i].duration
            if i not in locked and .5 <= length <= min(2.5, durations[src]):
                result = list(board)
                result[i] = Shot(src, (durations[src] - length) / 2, length)
                return result, src
    return board, None


def apply_format(name, storyboard, payoff_info, features, videos, source_durations, timelines, locked,
                 sync_points, impulses=None, synced=frozenset()):
    """Audit 16 Dec: realise the Reel's story format on the storyboard (formats.py). Returns
    (storyboard, info, sync_points); info["applied"] False = the material did not allow it.
    `impulses` (Sync V4): measured movement per sync point, see sync_v4.recheck; `synced`: shots that have one."""
    from . import formats
    info = {"format": name, "applied": False}
    if name == "unfinished_action":
        clip = payoff_info.get("clip")
        if clip is None:
            info["why_not"] = "no action payoff in this material"
            print(f"Format {name}: not possible ({info['why_not']})")
            return storyboard, info, sync_points
        slot = payoff_info["slot"]
        shot = storyboard[slot]
        start = sum(sh.duration for sh in storyboard[:slot])
        if payoff_info.get("motion_accent_s") is not None:
            impulse = shot.source_offset + (float(payoff_info["motion_accent_s"]) - start)
            clear = (impulses or {}).get(sync_v4.key(payoff_info["motion_accent_s"]))
        else:
            tl = timelines.get(clip)
            if tl is None:
                tl = look_mod.motion_timeline(videos[clip])
            if tl is None or len(tl) < 4:
                info["why_not"] = "action clip not measurable"
                return storyboard, info, sync_points
            import numpy as np
            lo = int(max(0, shot.source_offset - 0.5) * look_mod.TIMELINE_FPS)
            hi = int((shot.source_offset + shot.duration + 0.5) * look_mod.TIMELINE_FPS)
            window = np.asarray(tl[lo:hi]) if hi > lo else np.asarray(tl)
            impulse = look_mod.impulse_time(lo + int(np.argmax(window)))
            exact = look_mod.refine_impulse(videos[clip], impulse)
            clear = None if exact is None else (clip, exact)
            impulse = exact or impulse
        planned = formats.unfinished_action(storyboard, source_durations, clip, impulse,
                                            accent_strengths(features),
                                            locked=set(locked) - {slot, 0})
        if planned is None:
            info["why_not"] = "no strong late accent / not enough footage around the action"
            print(f"Format {name}: not possible ({info['why_not']})")
            return storyboard, info, sync_points
        storyboard, detail = planned
        info.update(detail, applied=True)
        payoff_info.update(slot=detail["resolution_slot"], motion_accent_s=detail["accent_s"])
        if impulses is not None:
            impulses.pop(sync_v4.key(detail["accent_s"]), None)
            if clear is not None:
                impulses[sync_v4.key(detail["accent_s"])] = clear
        sync_points = [p for p in sync_points if not (
            sum(sh.duration for sh in storyboard[:detail["resolution_slot"]]) <= p
            < sum(sh.duration for sh in storyboard[:detail["resolution_slot"] + 1]))] + [detail["accent_s"]]
        print(f"Format Unfinished Action: opens on the action {formats.TEASE_GAP:.2f} s before it "
              f"resolves; resolution in shot {detail['resolution_slot'] + 1} on the accent at {detail['accent_s']:.2f} s")
    elif name == "impossible_loop":
        for sh in storyboard:
            if sh.source_index not in timelines:
                timelines[sh.source_index] = look_mod.motion_timeline(videos[sh.source_index])
        planned = formats.loop_opener(storyboard, source_durations, timelines,
                                      locked=set(locked) | ({payoff_info["slot"]} if payoff_info.get("slot") is not None
                                                            else set()), synced=synced)
        if planned is None:
            info["why_not"] = "no clip long and steady enough for both loop halves"
            print(f"Format {name}: not possible ({info['why_not']})")
            return storyboard, info, sync_points
        storyboard, clip = planned
        info.update(applied=True, clip=clip)
        print(f"Format Impossible Loop: steady clip {clip} opens and closes the Reel")
    elif name == "perfect_sync":
        info.update(applied=bool(sync_points), sync_points=len(sync_points))
        print(f"Format Perfect Sync: {len(sync_points)} movement impulses placed on the music")
    return storyboard, info, sync_points


@dataclass
class Clips:
    """The material of this Reel and what is known about it."""
    durations: list[float]
    base: list[int]                                      # clips of the regular cut, the opening first
    moments: set = field(default_factory=set)            # clips with the human moment (its slot is fixed)
    no_bookend: set = field(default_factory=set)         # never the first or last picture
    motion: list[float] | None = None                    # movement of every clip, measured when needed
    clean: list[float] | None = None                     # longest stretch without a cut of the clip (story "loop")

    @property
    def usable(self) -> list[float]:
        """How long a shot of each clip may be."""
        return self.clean or self.durations


@dataclass
class Cuts:
    """Where the picture changes, and the rules every later step keeps."""
    intervals: list[float]
    rules: dict | None = None                            # the director's shot lengths
    events: tuple = ()                                   # breaks and drops of the song (Sync V4)
    protected: list = field(default_factory=list)        # cuts on them
    notes: list = field(default_factory=list)
    payoff_slot: int | None = None
    loop_clips: set | None = None                        # clips that can open and close the Reel in one movement


def plan_edit(brief: Brief) -> tuple[EditPlan, "Retakes"]:
    """Every decision about this Reel: the locked plan, and who answers when a finished shot hides its movement."""
    brief.work.mkdir(parents=True, exist_ok=True)
    # what people really hear in this song part
    heard = heard_accents(brief.audio, brief.features.excerpt_start, brief.length, brief.work) \
        if sync_v4.enabled() and not brief.hook_base else None
    cuts = _first_cuts(brief, heard)
    clips = _clips(brief)
    _cuts_for_these_clips(brief, clips, cuts)
    _directors_cuts(brief, clips, cuts)
    _payoff_cut(brief, clips, cuts)
    _cuts_on_heard(brief, clips, cuts, heard)
    if brief.story.get("loop"):
        _cuts_for_loop(brief, clips, cuts, heard)
    plan = EditPlan(brief.frames, twist=dict(brief.twist), protected=cuts.protected)
    board = _Board(brief, clips, cuts, plan)
    board.opening()
    board.choose()
    sync = MusicSync(brief, clips, cuts.events, heard)
    _music(brief, clips, plan, sync)
    if brief.hook_base:
        _hook_comparison(brief, clips, cuts, plan)
        sync.recheck("hook comparison", plan.shots)
    _story(brief, clips, plan, sync)
    _last_movements(brief, plan, sync)
    _effects(brief, clips, plan, sync)
    framer = Framer(brief, clips.durations, plan, sync, _look(brief, clips, plan, sync))
    framer.frame_all()
    plan.points = sync.points
    plan.beat = _beat_zooms(brief, plan, sync)
    if brief.story.get("art"):
        plan.art, plan.facts["art"] = art_cuts.plan(brief.story["art"], plan, sync, accent_strengths(brief.features),
                                                    brief.features.beats, _limits(brief)[0])
    plan.facts.update(song_events=cuts.events, structure_notes=cuts.notes)
    return plan.hand_over(brief, clips.durations), Retakes(plan, sync, framer)


class Retakes:
    """The one question the renderer asks after the hand-over: is this finished shot good as it is?

    Crop, grade, grain and flash can hide a movement that was clear in the clip. Then another moment of the same
    clip goes into the plan (EditPlan.replace) and the shot is rendered again."""

    def __init__(self, plan: EditPlan, sync: MusicSync, framer: Framer):
        self.plan, self.sync, self.framer = plan, sync, framer
        self.takes: dict[int, list] = {}

    def __call__(self, i: int, part) -> bool:
        plan, sync = self.plan, self.sync
        seen = sync.seen(plan, i, part)
        if seen is None:
            return False
        takes = self.takes.setdefault(i, [])
        takes.append(seen)
        take = sync.another_take(plan, i, takes)
        if take is None:
            return False
        old = plan.points_in(i)
        sync.points = sorted([p for p in sync.points if p not in old] + take["points"])
        sync.impulses.update(take["impulses"])
        shot, tempo, framing = self.framer.place(i, [take["shot"] if n == i else s for n, s in enumerate(plan.shots)],
                                                 take["slowmo"])
        plan.replace(i, shot=shot, tempo=tempo, framing=framing, slowmo=take["slowmo"],
                     accent=take["points"][0] if take["points"] else None,
                     points=[p for p in sync.points if p in take["points"]],
                     why="the finished shot did not show its movement clearly on the accent" if take["points"] else
                     "the finished shot showed movements beside the music")
        return True


# ---------------------------------------------------------------- material and cuts
def _clips(brief: Brief) -> Clips:
    durations = [probe_duration(path) for path in brief.videos]
    if any(d < 1.0 for d in durations):
        raise ValueError("Video too short")
    clips = Clips(durations, brief.free, no_bookend=set(brief.no_bookend))
    if brief.story.get("moment"):
        clips.moments = {i for i, score in enumerate(brief.emotion or []) if score is not None}
    if clips.moments:
        background = [i for i in clips.base if i not in clips.moments]
        if len(background) >= 4:
            clips.base = background
        clips.no_bookend |= clips.moments
    if brief.story.get("loop"):
        from . import clip_motion
        from .clip_windows import CUT_CLEAR_S
        clips.clean = []
        for video, duration in zip(brief.videos, durations):
            found = sorted((clip_motion.for_file(video) or {}).get("cuts") or ())
            starts = [0.0, *(c + CUT_CLEAR_S for c in found)]
            clips.clean.append(max(b - a for a, b in zip(starts, [*found, duration])))
    return clips


def _limits(brief: Brief) -> tuple[float, float]:
    """Shortest and longest shot of the director."""
    rules = (brief.look or {}).get("cut_rules") or {}
    return float(rules.get("min") or 0.5), float(rules.get("max") or 4.5)


def _first_cuts(brief: Brief, heard: list | None = None) -> Cuts:
    """Cuts from the song alone, with the owner's feedback on pace and sync."""
    features, feedback = brief.features, brief.story.get("feedback", {})
    intervals = plan_intervals(features, brief.length, brief.pace, brief.cut_density * feedback.get("pace_factor", 1.))
    if feedback.get("sync"):
        hits = list(getattr(features, "kicks", ()) or ()) + list(getattr(features, "beats", ()) or ())
        intervals = closer_to_beats(intervals, hits, feedback["sync"])
    cuts = Cuts(intervals)
    if sync_v4.enabled() and not brief.single_take:
        # Sync V4, phase 2: cuts on the end of a break and on a drop, kept by every later step
        cuts.events = tuple(getattr(features, "song_events", ()) or ())
        if brief.story.get("must"):         # every cut has to be on the music: a drop where it is heard
            cuts.events = song_structure.on_heard(cuts.events, heard)
        shot_min, shot_max = _limits(brief)
        if cuts.events:
            cuts.protected = song_structure.pins(cuts.events, brief.length, max(shot_min, 0.5))
        if cuts.protected:
            cuts.intervals, cuts.protected = song_structure.add_pins(intervals, cuts.protected, shot_min, shot_max)
            print("Song structure: protected cuts at " + ", ".join(f"{p:.2f} s" for p in cuts.protected))
    return cuts


def _merged(brief: Brief, cuts: Cuts, count: int, max_len: float) -> list[float]:
    """Fewer, longer shots: the musically weakest cuts go first, the hook cut stays."""
    from .cinematic import cut_strengths, merge_to_count
    features = brief.features
    bars = sorted(float(d) for d in (getattr(features, "downbeats", ()) or ()))
    strengths = cut_strengths(cuts.intervals, bars, getattr(features, "kicks", ()),
                              float(getattr(features, "hook_at", 0.0) or 0.0))
    return merge_to_count(cuts.intervals, count, max_len=max_len, strengths=strengths, protected=cuts.protected)


def _available(brief: Brief, clips: Clips) -> int | None:
    """How many shots these clips carry (None: any number, the classic pipeline repeats clips)."""
    if not brief.cinematic:
        return None
    available = len(clips.base) + len(brief.reserved) + 1    # the loop seam may reuse the opener
    if brief.cut_density < 1.0:
        available = int(available * 1.5)  # trend B: glimpses may revisit a clip (other moment)
    if action_mode():
        # Owner, 11 Dec: a wild sports Reel keeps its fast cuts with few clips; a clip
        # returns with another (its most moving, not yet shown) stretch — look.most_active
        available = int(available * 2.5)
    return available


def _cuts_for_these_clips(brief: Brief, clips: Clips, cuts: Cuts) -> None:
    available = _available(brief, clips)
    if available is not None and len(cuts.intervals) > available:
        bars = sorted(float(d) for d in (getattr(brief.features, "downbeats", ()) or ()))
        bar_len = (sorted(b - a for a, b in zip(bars, bars[1:]))[(len(bars) - 2) // 2]
                   if len(bars) > 2 else 2.0)
        # slow songs (owner, "donkey" 76 BPM): a two-bar shot is the natural phrase
        merged = _merged(brief, cuts, available, max(4.5, min(6.6, 2 * bar_len + 0.05)))
        print(f"Shots: {len(cuts.intervals)} planned, {len(merged)} after merging (only {available - 1} clips)")
        cuts.intervals = merged
    # Scene Reels (owner, 6 Dec): 4–6 shots over ~15 s instead of a stock collage
    max_shots = int(brief.story.get("max_shots") or 0)
    if max_shots and len(cuts.intervals) > max_shots:
        merged = _merged(brief, cuts, max_shots, float(brief.story.get("max_shot_s") or 5.0))
        print(f"Scene Reel: {len(cuts.intervals)} cuts → {len(merged)} shots")
        cuts.intervals = merged


def _directors_cuts(brief: Brief, clips: Clips, cuts: Cuts) -> None:
    """The director's shot lengths, then the rules for breaks and builds in the song."""
    look, features = brief.look, brief.features
    longest_clip = lambda default: max((clips.durations[i] for i in clips.base), default=default)  # noqa: E731
    cuts.rules = (look or {}).get("cut_rules")
    if cuts.rules:
        # Creative Director System V2: the director's shot lengths (min / max hard, average as
        # far as the clips allow) on the musical hits of the director's sync grid
        from .direction import burst_to_hold, paced, shape_cuts
        sync = cuts.rules.get("sync")
        # audit 13 Dec: Dexter's kick sync also cuts on the snare (backbeat)
        grid = (sorted(set(getattr(features, "kicks", ()) or ()) | set(getattr(features, "snares", ()) or ()))
                if sync == "kick" else
                getattr(features, "downbeats", ()) if sync in ("downbeat", "phrase") else ()) or getattr(features, "beats", ())
        if sync == "phrase":
            grid = list(grid) + list(getattr(features, "structure_events", ()) or ())
        before = len(cuts.intervals)
        # owner's pace feedback inside the range
        cuts.rules = paced(cuts.rules, brief.story.get("feedback", {}).get("pace_factor"))
        cuts.intervals = shape_cuts(cuts.intervals, cuts.rules, grid, protected=cuts.protected)
        if look.get("burst_to_hold") and not action_mode():
            cuts.intervals = song_structure.guard(cuts.intervals, burst_to_hold(
                cuts.intervals, cuts.rules, getattr(features, "beats", ()) or (),
                getattr(features, "downbeats", ()) or (), float(getattr(features, "hook_at", 0.) or 0.),
                longest_clip(0.)), cuts.protected)
        n = len(cuts.intervals)
        print(f"Director cut rules ({cuts.rules.get('avg')} s avg, {cuts.rules.get('min')}–{cuts.rules.get('max')} s): "
              f"{before} → {n} shots, avg {sum(cuts.intervals) / max(1, n):.2f} s")
    if cuts.events:
        limit, max_shots = _available(brief, clips), brief.story.get("max_shots")
        if max_shots:
            limit = min(limit or 99, int(max_shots))
        shot_min, shot_max = _limits(brief)
        cuts.intervals, cuts.notes = song_structure.apply_rules(
            cuts.intervals, cuts.events, getattr(features, "beats", ()) or (), shot_min,
            min(shot_max, longest_clip(shot_max)), cuts.protected, limit)
        for note in cuts.notes:
            print(f"Song structure, {note['rule']} {note['from_s']:.2f}–{note['to_s']:.2f} s: "
                  + ("applied" if note["applied"] else f"left out ({note['why']})"))
    if brief.single_take:
        cuts.intervals = [brief.length]  # one-scene test (edit_test.py): exactly one shot, no cut


def _payoff_cut(brief: Brief, clips: Clips, cuts: Cuts) -> None:
    """The first cut of a music hook, and the payoff of the story: on the hook / drop, held."""
    features, emotion, story, rules = brief.features, brief.emotion, brief.story, cuts.rules
    # Hook Intelligence (owner, 1 Dec): "music" moves only the first cut onto the first
    # musical accent (kick / bar) between 0.8 and 2.2 s — the pictures stay as they are.
    if brief.hook_strategy in ("music", "peak") and len(cuts.intervals) > 2:  # opening test: same first cut in both arms
        from .reach import music_entry_cut
        cuts.intervals = song_structure.guard(cuts.intervals, music_entry_cut(
            cuts.intervals, getattr(features, "kicks", ()) or (), getattr(features, "downbeats", ()) or (),
            max_len=float(rules["max"]) if rules else None), cuts.protected)
    # Emotional storytelling (owner, 30 Nov)
    if not (emotion and story and any(e is not None for e in emotion)):
        return
    from . import storytelling
    starts = [sum(cuts.intervals[:i]) for i in range(len(cuts.intervals))]
    energies = [look_mod.shot_energy(features, a, d) for a, d in zip(starts, cuts.intervals)]
    hook_at = float(getattr(features, "hook_at", 0.0) or 0.0)
    cuts.payoff_slot = storytelling.payoff_index(cuts.intervals, hook_at, energies,
                                                 tuple(story.get("payoff") or storytelling.ARC["payoff"]))
    hold = float(story.get("hold") or storytelling.HOLD_S)
    if rules:
        hold = min(hold, float(rules["max"]))
    if action_mode():
        hold = min(hold, 1.2)  # owner, 11 Dec: the payoff on the peak must not swallow the fast cuts
    if story.get("continuous_payoff") and rules and not action_mode():
        available = max((clips.durations[i] for i in clips.base
                         if i < len(emotion) and emotion[i] is not None), default=0.)
        cuts.intervals = song_structure.guard(cuts.intervals, storytelling.continuous_payoff(
            cuts.intervals, cuts.payoff_slot, min(hold, available), float(rules["min"]), hook_at), cuts.protected)
    else:
        cuts.intervals, cuts.payoff_slot = storytelling.hold_payoff(
            cuts.intervals, cuts.payoff_slot, hold, cap=float(rules["max"]) if rules else None,
            protected=cuts.protected)


def _cuts_on_heard(brief: Brief, clips: Clips, cuts: Cuts, heard: list | None) -> None:
    if not heard or brief.single_take:
        return
    shot_min, shot_max = _limits(brief)
    planned = cuts.intervals
    cuts.intervals = sync_plan.cuts_on_heard(
        planned, heard, cuts.protected, shot_min,
        min(shot_max, max((clips.durations[i] for i in clips.base), default=shot_max)), sync_plan.beat_of(brief.features),
        fewer=bool(brief.story.get("must")))
    old, new = ([sum(x[:i]) for i in range(1, len(x))] for x in (planned, cuts.intervals))
    if cuts.payoff_slot is not None and len(new) < len(old):       # the payoff stays the shot it was
        middle = sum(planned[:cuts.payoff_slot]) + planned[cuts.payoff_slot] / 2
        cuts.payoff_slot = sum(t <= middle for t in new)
    moved = sum(all(abs(t - o) > 0.5 / FPS for o in old) for t in new)
    print(f"Sync V4, cuts: {moved} of {len(new)} moved onto an audible accent"
          + (f", {len(old) - len(new)} without one left out" if len(new) < len(old) else ""))


LOOP_CHOICE = 3           # so many opening clips should be able to close the loop
LOOP_ROOM_S = 0.1         # footage the two halves of the loop need beyond their own length


def _cuts_for_loop(brief: Brief, clips: Clips, cuts: Cuts, heard: list | None) -> None:
    """The loop is planned before the clips (story "loop"): the last shot runs into the first one, so ONE clip has to
    carry both without a cut of its own. Where fewer than LOOP_CHOICE opening clips are long enough, the first and the
    last cut move to other accents until they are; the cuts between them stay."""
    pool = [i for i in clips.base if i not in clips.moments and (not brief.opening_pool or i in brief.opening_pool)]
    rooms = {i: clips.usable[i] - LOOP_ROOM_S for i in pool}
    if not rooms:
        return
    limit = sorted(rooms.values(), reverse=True)[min(LOOP_CHOICE, len(rooms)) - 1]
    before = cuts.intervals
    if len(before) < 3 or before[0] + before[-1] > limit:
        shot_min, shot_max = _limits(brief)
        for places in ({*(heard or ())}, {*(heard or ()), *(getattr(brief.features, "beats", ()) or ())}):
            cuts.intervals = loop_cuts(before, limit, sorted(places), shot_min,
                                       min(shot_max, max(clips.usable[i] for i in clips.base)), cuts.protected)
            if len(cuts.intervals) > 2 and cuts.intervals[0] + cuts.intervals[-1] <= limit + 1e-3:
                break           # on accents people hear; a beat nobody hears is only the way out
        print(f"Loop: first and last shot {before[0] + before[-1]:.2f} → {cuts.intervals[0] + cuts.intervals[-1]:.2f} s "
              f"({len(before)} → {len(cuts.intervals)} shots), the opening clips carry {limit:.2f} s")
        if cuts.payoff_slot is not None:
            cuts.payoff_slot = min(cuts.payoff_slot, len(cuts.intervals) - 1)
    need = cuts.intervals[0] + cuts.intervals[-1]
    cuts.loop_clips = {i for i, seconds in rooms.items() if seconds >= need} if len(cuts.intervals) > 2 else set()
    print(f"Loop: {len(cuts.loop_clips)} of {len(rooms)} opening clips can also close the Reel ({need:.2f} s in one piece)")


def loop_cuts(intervals, limit: float, places, shot_min: float, shot_max: float, protected=()) -> list[float]:
    """The same edit with a first and a last shot that together last at most `limit` seconds: their cuts move to the
    nearest `places` (accents) that allow it. At least three shots; no way found: unchanged."""
    total = sum(intervals)
    inner = [sum(intervals[:i]) for i in range(1, len(intervals))]
    first, last = (inner[0], inner[-1]) if len(inner) > 1 else (min(total, limit) * 0.45, total - min(total, limit) * 0.45)
    spots = sorted({round(p * FPS) / FPS for p in places if 0 < p < total} | set(inner))
    best = None
    for a in spots:
        for b in spots:
            if b - a < shot_min or a < min(shot_min, first) - 1e-6 or total - b < min(shot_min, total - last) - 1e-6 \
                    or a + total - b > limit + 1e-6:
                continue
            # a protected cut that was the first or the last one may become one in the middle: then a take more fits in
            kept = [c for c in inner if a + shot_min - 1e-6 <= c <= b - shot_min + 1e-6
                    and (c not in (first, last) or any(abs(c - p) < 1e-3 for p in protected))]
            edges = [0.0, a, *kept, b, total]
            if any(not any(abs(p - e) < 1e-3 for e in edges) for p in protected):
                continue
            over = sum(max(0.0, y - x - max(shot_max, *intervals)) for x, y in zip(edges, edges[1:]))
            cost = (over > 1e-6, over, abs(a - first) + abs(b - last) + 0.5 * (len(inner) - len(kept) - 2))
            if best is None or cost < best[0]:
                best = (cost, edges)
    if best is None or best[0][0]:
        return list(intervals)
    out = [round(y - x, 4) for x, y in zip(best[1], best[1][1:])]
    out[-1] = round(total - sum(out[:-1]), 4)
    return out


# ---------------------------------------------------------------- which clip shows where
class _Board:
    """The storyboard: the opening, three different edits and the choice between them."""

    def __init__(self, brief: Brief, clips: Clips, cuts: Cuts, plan: EditPlan):
        self.brief, self.clips, self.cuts, self.plan = brief, clips, cuts, plan
        from .critic import reference_fit
        self.fit = reference_fit(brief.dna or [], clips.base)
        self.timelines: dict = {}                        # of the clips that open one of the three edits

    def opening(self) -> None:
        """Strongest clip first: the first second decides whether people keep watching."""
        brief, clips, cuts = self.brief, self.clips, self.cuts
        if brief.opening_pool:
            from .critic import reference_fit
            from .reach import special_opening
            clips.motion = [look_mod.motion_score(p) for p in brief.videos]
            pool = [i for i in clips.base if i in brief.opening_pool and i not in clips.moments]
            pool = [i for i in pool if i in (cuts.loop_clips or ())] or pool
            fit = reference_fit(brief.dna or [], pool)
            if not fit and brief.opening_fit:
                from statistics import median
                fit = brief.opening_fit
                known = [fit[i] for i in pool if i in fit]
                if known and max(known) > min(known):
                    neutral = median(known)
                    fit = {i: fit.get(i, neutral) for i in pool}
            first = special_opening(brief.hook_strategy, pool, clips.durations, emotion=brief.emotion, dna=brief.dna)
            if first is None:
                first = look_mod.strongest_opening(
                    pool, clips.motion, dimensions(brief.videos), clips.durations,
                    style_fit=fit, prefer_motion=brief.hook_strategy == "motion" or action_mode())
            if first is not None:
                clips.base = [first] + [i for i in clips.base if i != first]
                clips.no_bookend -= {first}
                self.plan.opening = first
        if cuts.rules and (brief.look or {}).get("group_interlude") and not action_mode():
            from .direction import group_interlude
            cuts.intervals = song_structure.guard(cuts.intervals, group_interlude(
                cuts.intervals, cuts.rules, getattr(brief.features, "beats", ()) or (),
                cuts.payoff_slot, min((clips.durations[i] for i in clips.base), default=0.)), cuts.protected)

    def _kept(self, board) -> set[int]:
        """First and last shot and the signature shots."""
        return {0, len(board) - 1} | {i for i, sh in enumerate(board) if sh.source_index in self.brief.reserved}

    def make(self, seed: str, emphasis: dict | None = None):
        """One edit: (shots, payoff facts, functions, moved by motion)."""
        brief, clips, story = self.brief, self.clips, self.brief.story
        payoff: dict = {}
        board = build_storyboard(self.cuts.intervals, [clips.usable[i] for i in clips.base], seed=seed,
                                 no_bookend={clips.base.index(i) for i in clips.no_bookend if i in clips.base})
        board = [Shot(clips.base[s.source_index], s.source_offset, s.duration) for s in board]
        if brief.signature_slots and len(clips.base) < len(brief.videos):
            from .signature import place_signature_shots
            board = place_signature_shots(board, clips.durations, dict(brief.signature_slots))
        board, functions, moved = self._with_the_music(board, emphasis)
        board = self._payoff(board, payoff)
        if story.get("anchor"):
            from . import storytelling
            board, slot = storytelling.anchor_moment(board, clips.durations, self._kept(board), self.cuts.payoff_slot,
                                                     payoff.get("clip"), emotion=brief.emotion)
            if slot is not None:
                payoff["anchor_slot"] = slot
        scores = story.get("sport_scores")
        if scores and len(board) >= 5:
            board = self._sport_arc(board, payoff, scores)
        people = [i for i in story.get("people", []) if i in clips.base and i not in clips.moments]
        if people:
            keep = {i for i, sh in enumerate(board) if sh.source_index in brief.reserved}
            keep.update((self.cuts.payoff_slot, payoff.get("anchor_slot")))
            if scores:
                keep.update((1, len(board) - 2))
            board, person = include_person(board, people, clips.durations, keep)
            if person is not None:
                payoff["person_insert"] = person
        return board, payoff, functions, moved

    def _with_the_music(self, board, emphasis):
        """Picture follows the music: calm clips on quiet passages, moving clips on the loud ones."""
        brief, clips, features = self.brief, self.clips, self.brief.features
        if os.getenv("CARLECOOL_MOTION_MATCH", "true").lower() not in ("true", "1", "yes", "on") or len(board) <= 3:
            return board, [], False
        if clips.motion is None:
            clips.motion = [look_mod.motion_score(p) for p in brief.videos]
        starts = [sum(sh.duration for sh in board[:i]) for i in range(len(board))]
        energies = [look_mod.shot_energy(features, a, sh.duration) for a, sh in zip(starts, board)]
        matched, functions = None, []
        if brief.has_dna and any(brief.dna):
            # Package C (27 Nov): the whole order optimised for visual coherence + music.
            from . import coherence
            kicks = [float(k) for k in (getattr(features, "kicks", ()) or ())]
            hook_at = float(getattr(features, "hook_at", 0.0) or 0.0)
            accents = {i for i, a in enumerate(starts)
                       if any(abs(a - k) < 0.06 for k in kicks) or (hook_at and abs(a - hook_at) < 0.15)}
            functions = list(coherence.slot_functions(energies, starts, accents))
            matched, _score = coherence.sequence(board, energies, brief.dna, clips.durations, self._kept(board),
                                                 emphasis=emphasis, accents=accents, functions=functions)
        if matched is None:
            matched = look_mod.match_motion(board, energies, clips.motion, clips.durations, self._kept(board))
        return matched, functions, matched != board

    def _payoff(self, board, payoff: dict):
        slot, emotion, moment = self.cuts.payoff_slot, self.brief.emotion, self.brief.story.get("moment")
        if slot is None:
            return board
        from . import storytelling
        durations = self.clips.durations
        place = storytelling.place_human_moment if moment else storytelling.place_payoff
        board, clip = place(board, slot, list(emotion or []), durations, self._kept(board))
        if moment and clip is not None:
            room = durations[clip] - board[slot].duration
            board[slot] = Shot(clip, max(0.0, room * (0.75 if moment == "gesture" else 0.5)), board[slot].duration)
        payoff.update(slot=slot, clip=clip, score=(emotion[clip] if clip is not None else None))
        if moment and clip is not None:
            payoff["moment"] = moment
        return board

    def _sport_arc(self, board, payoff: dict, scores: dict):
        """Sport: an establishing shot second, a resolution before the last picture."""
        from .storytelling import place_payoff
        slot, locked = self.cuts.payoff_slot, self._kept(board)
        if slot is not None:
            locked.add(slot)
        board, establishing = place_payoff(board, 1, scores["establishing"], self.clips.durations, locked)
        if establishing is not None:
            payoff["establishing"] = establishing
            locked.add(1)
        last = len(board) - 2
        if slot is None or last > slot:
            board, resolution = place_payoff(board, last, scores["resolution"], self.clips.durations, locked)
            if resolution is not None:
                payoff["resolution"] = resolution
        return board

    def choose(self) -> None:
        """Three edits, measured before rendering; critic.choose picks one (variant_rank 1 = the next one, for a
        second version)."""
        brief, plan, seed = self.brief, self.plan, str(self.brief.features.excerpt_start)
        boards = []
        if brief.has_dna and any(brief.dna):
            from . import coherence, critic
            for k, suffix in enumerate(("", "|b", "|c")):
                # other clip rotation + another emphasis of the coherence engine
                board, payoff, functions, moved = self.make(seed + suffix, coherence.VARIANTS[k])
                scored = critic.plan_score(board, brief.dna, fit=self.fit, functions=functions,
                                           clip_scores=brief.story.get("clip_scores"), steer=brief.story.get("steer"))
                self._first_frame(k, board, scored)
                boards.append((k, board, payoff, functions, moved, scored))
            order, picked = critic.choose([b[-1] for b in boards], boost=brief.story.get("feedback", {}).get("boost"),
                                          source=brief.story.get("material") or "stock")
            boards = [boards[i] for i in order]
            pick = boards[min(brief.variant_rank, len(boards) - 1)]
            print("Storyboards: " + ", ".join(f"#{b[0]} {b[-1]['total']:.3f}" for b in boards)
                  + f" → rendering #{pick[0]} ({picked})")
            plan.facts["storyboards"] = [dict(b[-1], variant=b[0], picked=picked) for b in boards]  # best first
        else:
            pick = (0, *self.make(seed), {})
        _, board, plan.payoff, plan.functions, plan.facts["motion_matched"], _ = pick
        plan.shots = look_mod.frame_exact(board, plan.frames, FPS)

    def _first_frame(self, k: int, board, scored: dict) -> None:
        """Creative Engine V3: the opening of each candidate, measured on its first frame."""
        if not self.brief.v3:
            return
        from . import opening
        first = board[0].source_index
        if first not in self.timelines:
            self.timelines[first] = look_mod.motion_timeline(self.brief.videos[first])
        found = opening.candidate_score(self.brief.videos[first], board[0].source_offset, self.timelines[first])
        if found is not None:
            self.plan.facts.setdefault("opening_candidates", []).append({"variant": k, **found})
            scored["first_frame"] = found["score"]


def dimensions(videos) -> list[tuple[int, int]]:
    out = []
    for path in videos:
        try:
            out.append(probe_dimensions(path))
        except (RuntimeError, ValueError, subprocess.SubprocessError):
            out.append((0, 0))
    return out


def _reserved(brief: Brief, board) -> set[int]:
    return {i for i, sh in enumerate(board) if sh.source_index in brief.reserved}


def _bookends(board) -> set[int]:
    return {0, len(board) - 1}


# ---------------------------------------------------------------- music, story, effects
def _music(brief: Brief, clips: Clips, plan: EditPlan, sync: MusicSync) -> None:
    """The mix of two worlds and match cuts order the shots; then movements go on the accents."""
    story, payoff, board = brief.story, plan.payoff, plan.shots
    groups = story.get("mix_groups")
    if groups and not brief.hook_base:
        from . import mixes
        mix = mixes.of(story.get("mix_theme"))
        locked = _bookends(board)
        if payoff.get("slot") is not None:
            locked.add(payoff["slot"])
        if hasattr(mix, "stage"):
            board, clip = mix.stage(board, clips.usable, groups, clips.base, payoff.get("slot"), brief.emotion or [])
            if clip is not None:
                payoff.update(clip=clip, score=brief.emotion[clip])
        board = mix.balance(board, clips.usable, groups, clips.base, locked)
    matches: list = []
    if brief.v3 and ("match_cut" in brief.techniques or plan.twist.get("means") == "match_cut") and len(board) > 3:
        # Creative Engine V3: free shots reordered for shape / position / colour matches,
        # measured on decoded frames (vision.py); measured again in the finished Reel
        from . import sampling
        locked = _bookends(board) | _reserved(brief, board)
        if payoff.get("slot") is not None:
            locked.add(payoff["slot"])
        board, matches = sampling.match_order(board, brief.videos, clips.durations, locked=locked)
        print(f"Match cuts planned: {len(matches)} " + ", ".join(f"cut {i + 1} ({s:.2f})" for i, s in matches))
        if plan.twist.get("means") == "match_cut":
            plan.twist["realised"] = bool(matches)
            if not matches:
                plan.twist["reason"] += "; no measured match in this material"
    plan.facts["matches"] = matches
    board = sync.measure(board, _reserved(brief, board))
    plan.shots = sync.align(board, payoff, _reserved(brief, board), matches)


def _hook_comparison(brief: Brief, clips: Clips, cuts: Cuts, plan: EditPlan) -> None:
    """Keep the middle of the comparison edit fixed. Only the opening, its leading cut, and the closing shot
    needed for the loop can change."""
    features, durations = brief.features, clips.durations
    base = [Shot(**item) for item in brief.hook_base]
    first, second = base[:2]
    opener = plan.shots[0]
    if brief.hook_strategy == "music" and (brief.hook_base_payoff or {}).get("slot") != 1:
        from .reach import music_entry_cut
        lengths = music_entry_cut(
            [shot.duration for shot in base], getattr(features, "kicks", ()) or (),
            getattr(features, "downbeats", ()) or (), max_len=float(cuts.rules["max"]) if cuts.rules else None)
    else:
        lengths = [first.duration, second.duration]
    one = round(lengths[0] * FPS) / FPS
    two = first.duration + second.duration - one
    fitting = lambda shot, length: Shot(shot.source_index, min(shot.source_offset, max(  # noqa: E731
        0.0, durations[shot.source_index] - length)), length)
    board = [fitting(opener, one), fitting(second, two), *base[2:]]
    plan.payoff = dict(brief.hook_base_payoff or {})
    if plan.payoff.get("clip") is not None and plan.payoff["slot"] < len(board):
        plan.payoff["clip"] = board[plan.payoff["slot"]].source_index
    # The new hook may already be the penultimate shot. Reuse the old opening
    # there instead of letting seal_loop swap a shot in the fixed comparison middle.
    if (len(board) >= 5 and board[-2].source_index == opener.source_index
            and first.source_index not in (opener.source_index, board[-3].source_index)
            and board[-2].duration <= durations[first.source_index]
            and plan.payoff.get("slot") != len(board) - 2):
        board[-2] = Shot(first.source_index, 0., board[-2].duration)
    plan.shots, plan.opening = board, opener.source_index


def _story(brief: Brief, clips: Clips, plan: EditPlan, sync: MusicSync) -> None:
    """Story format, ending, loop seam and the balance of a mix: they may exchange clips after the sync."""
    story, durations = brief.story, clips.durations
    if brief.has_dna:
        from . import coherence
        plan.facts["coherence"] = coherence.reel_coherence(plan.shots, brief.dna)
        plan.facts["material_coherence"] = coherence.pool_coherence(brief.dna, {s.source_index for s in plan.shots})
    if brief.story_format:
        plan.format = {"format": brief.story_format, "applied": False}
        if not brief.hook_base:
            plan.shots, plan.format, sync.points = apply_format(
                brief.story_format, plan.shots, plan.payoff, brief.features, brief.videos, durations, sync.timelines,
                _reserved(brief, plan.shots), sync.points, impulses=sync.impulses,
                synced=sync.slots(plan.shots) if sync.v4 else frozenset())
            sync.recheck("story format", plan.shots)
    if story.get("ending_fit"):
        from .direction import choose_ending
        locked = {0} | _reserved(brief, plan.shots)
        if plan.payoff.get("slot") is not None:
            locked.add(plan.payoff["slot"])
        plan.shots, plan.ending_clip = choose_ending(plan.shots, story["ending_fit"], durations, locked,
                                                     sync.slots(plan.shots) if sync.v4 else frozenset())
        sync.recheck("ending", plan.shots)
    if brief.hook_strategy == "peak" and len(plan.shots) > 2:
        _open_on_peak(brief, clips, plan, sync)
    open_end = list(plan.shots)
    plan.shots, plan.loop_sealed = look_mod.seal_loop(plan.shots, durations)
    if (plan.format or {}).get("format") == "unfinished_action" and plan.format.get("applied"):
        from . import formats
        if not formats.tease_intact(plan.shots, plan.format):
            # the loop seam would have moved the opening past the action: the open question
            # matters more than the seamless seam
            plan.shots, plan.loop_sealed = open_end, False
            print("Format: loop seam left open so the opening keeps the action unresolved")
    sync.recheck("loop seam", plan.shots)
    if story.get("mix_groups") and not brief.hook_base:
        _balance_again(brief, clips, plan, sync)


def _open_on_peak(brief: Brief, clips: Clips, plan: EditPlan, sync: MusicSync) -> None:
    """Opening test (opening_test.py): the strongest measured moment of the opening clip starts the Reel. The loop
    seam needs the last shot's length of footage before it, without a cut of the clip (as clip_windows.repair asks)."""
    from . import clip_windows, opening
    first, lead = plan.shots[0], plan.shots[-1].duration
    k, video, room = first.source_index, brief.videos[first.source_index], clips.durations[first.source_index]
    look_at = clip_windows._samples(str(video), room)
    clean = lambda at: clip_windows.acceptable(at - lead, lead + first.duration, sync.records.get(k), look_at)  # noqa: E731
    found = next((m for how in ({"lead_s": lead, "allow": clean}, {"lead_s": lead}, {}) if (m := opening.strongest_moment(
        video, room, first.duration, timeline=sync.timeline(k), **how))), None)
    if found is None:
        return
    plan.shots = [Shot(k, found["offset"], first.duration), *plan.shots[1:]]
    plan.facts["opening_peak"] = dict(found, clip=k, chosen=k == plan.opening)
    print(f"Opening test: clip {k} opens at {found['offset']:.2f} s (score {found['score']}, best of "
          f"{found['measured']} measured moments)")
    sync.recheck("opening", plan.shots)


def _balance_again(brief: Brief, clips: Clips, plan: EditPlan, sync: MusicSync) -> None:
    """Format, ending and loop seam may have moved the payoff, put a clip next to itself or changed the shares
    (run 51162360283: 44 % ballet). Same cut times; opening, ending and payoff stay."""
    from . import mixes
    groups, payoff, resolution = brief.story["mix_groups"], plan.payoff, (plan.format or {}).get("resolution_slot")
    mix, before = mixes.of(brief.story.get("mix_theme")), list(plan.shots)
    staged = plan.shots
    if hasattr(mix, "stage"):
        staged, clip = mix.stage(plan.shots, clips.usable, groups, clips.base, payoff.get("slot"),
                                 brief.emotion or [], {resolution})
        if clip is not None:
            payoff.update(clip=clip, score=brief.emotion[clip])
    if staged == plan.shots and mix.ratio(plan.shots, groups)["ok"]:
        return
    locked = _bookends(before) | {s for s in (payoff.get("slot"), resolution) if s is not None}
    plan.shots = mix.balance(staged, clips.usable, groups, clips.base, locked, reuse=True)
    t = 0.0
    for old, new in zip(before, plan.shots):
        if old != new:  # the movement placed on the music went with the old take
            sync.points = [p for p in sync.points if not t <= p < t + old.duration]
        t += old.duration
    print(f"{mix.LABEL} rebalanced after format and loop:", mix.ratio(plan.shots, groups))
    sync.recheck("mix balance", plan.shots)


def _last_movements(brief: Brief, plan: EditPlan, sync: MusicSync) -> None:
    """The story steps are done: shots with a new clip are planned once more, first and last shot last of all."""
    story_format, payoff = plan.format or {}, plan.payoff.get("slot")
    if sync.report and not brief.hook_base:
        done = sync.slots(plan.shots)
        fixed = _reserved(brief, plan.shots) | {s for s in (payoff, story_format.get("resolution_slot")) if s is not None}
        plan.shots = sync.second_pass(plan.shots, fixed)
        # An opening that a format, a hook moment or the opening test has fixed stays as it is
        if not plan.facts.get("opening_peak") and not (
                story_format.get("applied") and story_format.get("format") == "unfinished_action"):
            tail = len(plan.shots) - 1
            free = [i for i in (0, tail) if plan.shots[i].source_index not in brief.reserved and i not in done
                    and i != payoff]
            plan.shots = sync.ends(plan.shots, free, plan.loop_sealed)
    kept = _reserved(brief, plan.shots)
    if story_format.get("applied"):   # the format chose these moments
        kept |= {0, len(plan.shots) - 1, payoff}
    plan.shots = sync.repair_windows(plan.shots, kept, plan.loop_sealed)


def _effects(brief: Brief, clips: Clips, plan: EditPlan, sync: MusicSync) -> None:
    """Creative Engine V3: sampling techniques of the duo (and a twist that needs one). Never on a shot whose
    movement was put on the music, never on the loop seam or the format's tease / resolution: the measured
    sync cannot get worse."""
    if "carry" in brief.story:
        _carrying_effect(brief, clips, plan, sync)
        return
    twist, board, durations = plan.twist, plan.shots, clips.durations
    force = twist.get("means") if twist.get("means") in ("reverse", "stutter") else None
    if not brief.v3 or not (set(brief.techniques) - {"match_cut"} or force):
        plan.facts["effects_skipped"] = {}
        return
    from . import sampling
    starts, payoff = plan.starts, plan.payoff.get("slot")
    locked = _bookends(board) | _reserved(brief, board)
    anchors = {i: p for i in range(len(board)) for p in sync.points
               if starts[i] - 1e-3 <= p < starts[i] + board[i].duration}
    if plan.payoff.get("motion_accent_s") is not None and payoff is not None:
        locked.add(payoff)
    if (plan.format or {}).get("resolution_slot") is not None:
        locked.add(plan.format["resolution_slot"])
    locked |= {i for i, sh in enumerate(board) if sh in sync.speeds}   # a frame plan needs real time
    if sync.v4:   # run 51536777845: a stutter jumps back every 244 ms and hides the movement on the accent
        locked |= set(anchors)
    for sh in board:
        sync.timeline(sh.source_index)
    chosen = sampling.plan(board, brief.features, sync.timelines, durations,
                           [t for t in brief.techniques if t != "match_cut"], fps=FPS, locked=locked,
                           max_share=float((brief.v3.get("editing_grammar") or {}).get("max_effect_share") or 0.0),
                           force=force, anchors=anchors, no_freeze={payoff} if payoff is not None else set(),
                           # the same Reel always gets the same turn, the next one another
                           turn=zlib.crc32(repr([(sh.source_index, round(sh.source_offset, 2)) for sh in board]).encode()),
                           luma={i: float(d["luma"]) for i, d in enumerate(brief.dna or [])
                                 if d and d.get("luma") is not None},
                           source_fps=lambda k, at, span: look_mod.distinct_fps(brief.videos[k], at, span))
    plan.effects, plan.facts["effects_skipped"] = chosen["effects"], chosen["skipped"]
    for i, eff in sorted(plan.effects.items()):
        print(f"Sampling, shot {i + 1}: {eff['kind']} – {eff['reason']}")
    for t, why in chosen["skipped"].items():
        print(f"Sampling {t}: not used ({why})")
    if force:
        twist["realised"] = any(e["kind"] == force for e in plan.effects.values())
        if not twist["realised"]:
            twist["reason"] += f"; no shot for {force}"


def _carrying_effect(brief: Brief, clips: Clips, plan: EditPlan, sync: MusicSync) -> None:
    """BLUR CLUB: at most one effect, on the drop of the song part, and no other technique next to it."""
    from . import sampling
    kind, features = brief.story["carry"], brief.features
    plan.facts["effects_skipped"] = {}
    if not kind:
        return
    drops = [float(e["time_s"]) for e in song_structure.sure(sync.song_events, "drop") if 1.0 < e["time_s"] < brief.length - 1.0]
    hook = float(getattr(features, "hook_at", 0.0) or 0.0)
    drop = min(drops, key=lambda t: abs(t - brief.length / 2)) if drops else hook if 1.0 < hook < brief.length - 1.0 else None
    bars = sorted(float(d) for d in (getattr(features, "downbeats", ()) or ()))
    plan.effects, why = sampling.carry(
        kind, plan.shots, fps=FPS, turn=drop, bar=(bars[-1] - bars[0]) / (len(bars) - 1) if len(bars) > 1 else 2.0,
        points=sync.points, locked=_reserved(brief, plan.shots), groups=brief.story.get("mix_groups"),
        durations=clips.durations, spare=clips.base,
        luma={i: float(d["luma"]) for i, d in enumerate(brief.dna or []) if d and d.get("luma") is not None})
    for i, eff in sorted(plan.effects.items()):
        print(f"Carrying effect, shot {i + 1}: {eff['kind']} – {eff['reason']}")
    lost = [p for p in sync.points for i, eff in plan.effects.items()
            if plan.starts[i] - 1e-3 <= p < plan.starts[i] + plan.shots[i].duration and sampling.hidden(eff, p - plan.starts[i])]
    if lost:   # named, not counted: under the effect nobody sees such a movement on its accent
        sync.release(lost, f"under the {kind.replace('_', ' ')}")
    if not plan.effects:
        plan.facts["effects_skipped"] = {kind: why}
        print(f"Carrying effect {kind}: not used ({why})")


def _look(brief: Brief, clips: Clips, plan: EditPlan, sync: MusicSync) -> dict[int, float]:
    """The director's look on this edit: dissolves, slow motion, light, zooms and special transitions. Returns
    the measured frame rates of the clips it had to look at."""
    from . import reach
    from .direction import is_mono
    look, dna, board, starts = brief.look, brief.dna, plan.shots, plan.starts
    lengths = [s.duration for s in board]
    fps: dict[int, float] = {}
    slowable = None
    if (look or {}).get("slowmo_share"):
        for s in board:
            if s.source_index not in fps:
                fps[s.source_index] = look_mod.probe_fps(brief.videos[s.source_index])
        slowable = [look_mod.slowmo_factor(float(look.get("slowmo") or 1.0), fps[s.source_index], FPS) > 1.0 for s in board]
        if "carry" in brief.story:
            # BLUR CLUB: slow motion stretches the way to the movement: a shot synced to the music stays in real time
            slowable = [ok and not any(a <= p < a + d for p in sync.points) for ok, a, d in zip(slowable, starts, lengths)]
    mono = [is_mono(dna[s.source_index]) if dna and s.source_index < len(dna) else None for s in board]
    plan.look = look_mod.plan_look(look, brief.features, starts, lengths,
                                   seed=f"{brief.features.excerpt_start}|{os.getenv('GITHUB_RUN_ID', '')}", mono=mono,
                                   slowable=slowable)
    for item in plan.look:  # frame-exact transitions keep the cuts on the beat grid
        item["dissolve_in"] = round(item["dissolve_in"] * FPS) / FPS
    if clips.motion is None:
        clips.motion = [look_mod.motion_score(p) for p in brief.videos]
    plan.moves = reach.plan(brief.ref_world, brief.features, starts, lengths, plan.look,
                            motion=[clips.motion[s.source_index] for s in board],
                            strategy=reach.picture_strategy(brief.hook_strategy), flashes=(look or {}).get("flash", True))
    if plan.loop_sealed and len(board) > 1:
        plan.moves[-1].update(zoom=None, flash=0.0)  # loop seam: last frame = first frame
    if sync.report:
        # Sync V4: a push that starts fast adds its own speed to the shot and pulls the movement up to 0.1 s
        # forward; the same zoom at an even pace leaves it on its accent
        for i in sync.slots(board):
            if plan.moves[i]["zoom"] and plan.moves[i]["zoom"][0] == "push":
                plan.moves[i]["zoom"] = ("in", plan.moves[i]["zoom"][1])
    if look and look.get("transitions"):
        _transitions(brief, plan)
    _hard_cuts(clips, plan, sync)
    return fps


def _transitions(brief: Brief, plan: EditPlan) -> None:
    """The director's special transitions, never more than the profile allows."""
    from . import reach
    from .direction import cap_specials, match_transitions, whip_candidate
    look, dna, board, features = brief.look, brief.dna, plan.shots, brief.features
    whip_ok = {i for i, s in enumerate(board) if dna and s.source_index < len(dna) and whip_candidate(dna[s.source_index])}
    dark_cuts = set()
    if look.get("match_transitions") and dna:
        plan.pans, dark_cuts = match_transitions(board, dna, plan.look, plan.moves, look["transitions"])
        whip_ok = set(plan.pans)
    specials = cap_specials(plan.look, plan.moves, plan.starts, [s.duration for s in board], look,
                            float(getattr(features, "hook_at", 0.0) or 0.0),
                            snares=[float(t) for t in (getattr(features, "snares", ()) or ())],
                            kicks=[float(t) for t in (getattr(features, "kicks", ()) or ())],
                            whip_ok=whip_ok, dark_cuts=dark_cuts)
    if (brief.v3.get("editing_grammar") or {}).get("freeze_flash") and "flash" in look["transitions"]:
        # a frozen picture lit like a flash photo; it counts as one of the director's special moments
        top = (look.get("special_per_20s") or [0, 99])[1]
        room = float(top) * brief.length / 20.0 + 1e-6 - sum((specials or {}).values())
        for eff in plan.effects.values():
            if eff["kind"] == "freeze" and eff.get("hit_s") is not None and room >= 1:
                eff["flash"] = float((reach.FX.get(brief.v3_director) or reach.DEFAULT).get("flash") or 0.12)
                specials["flash"] = specials.get("flash", 0) + 1
                room -= 1
    print(f"Director transitions: {specials or 'hard cuts only'} (cap {look.get('special_per_20s')} per 20 s)")
    plan.specials = specials


def _hard_cuts(clips: Clips, plan: EditPlan, sync: MusicSync) -> None:
    """Sync V4: no dissolve on the end of a break and on the drop, nor where the clip before has no footage left."""
    for i in range(1, len(plan.shots)):
        before, wanted = plan.shots[i - 1], plan.look[i]["dissolve_in"]
        left = clips.durations[before.source_index] - before.source_offset - before.duration * sync.speeds.get(before, 1.0)
        if wanted and (song_structure.pinned(plan.starts[i], plan.protected)
                       or (sync.report and wanted > max(0.0, left) + 1e-3)):
            plan.look[i]["dissolve_in"] = 0.0
            if plan.specials and plan.specials.get("dissolve"):
                plan.specials["dissolve"] -= 1


def _beat_zooms(brief: Brief, plan: EditPlan, sync: MusicSync) -> dict[int, list]:
    """Sync V4: where the clip brings no movement onto the music, the picture itself moves a little on the beat."""
    if not sync.report or brief.beat_zoom == "off":
        return {}
    busy = sync.slots(plan.shots) | set(plan.effects) | ({0} if brief.beat_zoom == "after_opening" else set())
    grid, calm = sync.accents(plan.shots), song_structure.calm_spans(sync.song_events, brief.length)
    zooms = {i: beat_zoom.plan(start, shot.duration, grid, calm, beat_zoom.amount_for(brief.v3_director))
             for i, (start, shot) in enumerate(zip(plan.starts, plan.shots)) if i not in busy}
    return {i: found for i, found in zooms.items() if found}
