"""Movements on the music: the one place that decides which movement of which clip lands on which accent.

`MusicSync` lives as long as one edit is planned and rendered. edit.py calls its steps in order (measure, align,
second_pass, ends); every other step that moves shots calls `recheck`, so a point that no longer holds is dropped
and named. The renderer asks it only one question: another moment for a shot that hides its movement.

The rules themselves (what is an accent, where may a clip start) are in sync_plan.py and sync_v4.py; with
CARLECOOL_SYNC_V4 off the earlier method runs (look.align_motion, then the exact frame).
"""
from __future__ import annotations

import subprocess
from pathlib import Path

from . import clip_motion, clip_windows, look as look_mod, song_structure, sync_plan, sync_v4, validation
from .cinematic import FPS, Shot
from .edit_plan import action_mode
from .media import REEL_AAC, loop_audio_graph, run

OPENING_LOSS = 0.03   # the measured opening may lose this much when its movement goes on the music


def accent_strengths(features) -> dict[float, float]:
    """Musical accents with a strength: beat energy, +0.2 on a downbeat, +0.3 on a section change."""
    beats = [float(b) for b in (getattr(features, "beats", ()) or ())]
    energy = [float(e) for e in (getattr(features, "beat_energy", ()) or ())]
    downs = {round(float(d), 3) for d in (getattr(features, "downbeats", ()) or ())}
    events = [float(e) for e in (getattr(features, "structure_events", ()) or ())]
    kicks = [float(k) for k in (getattr(features, "kicks", ()) or ())]
    out: dict[float, float] = {}
    for t in sorted(set(beats) | set(kicks)):
        near = min(range(len(beats)), key=lambda i: abs(beats[i] - t)) if beats else None
        e = energy[near] if near is not None and near < len(energy) else 0.5
        bonus = 0.2 if round(t, 3) in downs else 0.0
        if any(abs(t - ev) <= 0.12 for ev in events):
            bonus += 0.3
        out[round(t, 4)] = round(e + bonus, 4)
    return out


def heard_accents(audio, start: float, length: float, work: Path) -> list[float] | None:
    """Accents audible in this song part (Sync V4), heard in the very sound the Reel will have: same
    crossfade at the loop, loudness and encoder as in the export. In the plain song part an accent near the
    threshold could be planned that nobody hears in the finished file (run 51575053178)."""
    part = work / "reel_sound.m4a"
    try:
        run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-t", "0.1", "-i", "color=s=16x16",
              "-i", str(audio), "-filter_complex", loop_audio_graph(audio, start, length), "-map", "[a]", *REEL_AAC, str(part)])
        return [t for t, _ in validation.band_accents(validation.decode_audio(part))] or None
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        print("Sync V4: audible accents not measured:", type(exc).__name__)
        return None


def refine_sync(shots, before, kicks, videos, durations, *, starts=None, indices=None, impulses=None):
    """Audit 16 Dec: an impulse placed on a kick from the 6 fps grid is moved to its exact frame
    (look.refine_impulse, full frame rate). Returns (shots, output times of the sync points).
    `videos` / `durations` are indexed by source_index unless `indices` maps shots to them.
    `impulses` (Sync V4) collects {accent: (source_index, time in the clip)} of each point."""
    out, points, t = list(shots), [], 0.0
    for i, sh in enumerate(shots):
        start = starts[i] if starts else t
        t = start + sh.duration
        if before[i] is not None and before[i].source_offset == sh.source_offset:
            continue
        inside = [k for k in kicks if start + 0.15 < k < start + sh.duration - 0.1] if starts is None else kicks
        if not inside:
            continue
        kick = inside[0]
        k = indices[i] if indices else sh.source_index
        planned = sh.source_offset + (kick - start)
        exact = look_mod.refine_impulse(videos[k], planned)
        if exact is None or abs(exact - planned) > 0.25:
            # independent audit 15 Dec: without a clear impulse at the kick this shot is NOT a
            # sync point (it used to be counted, and then "measured" on an invented impulse)
            continue
        room = max(0.0, durations[k] - sh.duration)
        offset = min(max(0.0, sh.source_offset + (exact - planned)), room)
        out[i] = Shot(sh.source_index, round(offset, 4), sh.duration)
        points.append(kick)
        if impulses is not None:
            impulses[sync_v4.key(kick)] = (sh.source_index, exact)
    return out, points


class MusicSync:
    def __init__(self, brief, clips, song_events=(), heard=None):
        self.brief, self.clips, self.heard, self.song_events = brief, clips, heard, song_events
        self.v4 = sync_v4.enabled()
        self.points: list[float] = []                    # output times with a movement on the music
        self.impulses: dict | None = {} if self.v4 else None     # accent → (clip, time in the clip)
        self.dropped: list[dict] = []
        self.speeds: dict = {}                           # shot → playback speed 0.92–1.08
        self.records: dict[int, dict] = {}               # movement and cuts of every clip in the edit
        self.windows: dict = {}
        self.timelines: dict = {}
        self.report: dict | None = None                  # of the V4 plan
        self.shifted: int | None = None                  # shots moved within their clip
        self.retimed: dict[int, bool] = {}               # slowed shots: placed again (True) or kept in real time
        self.marks = [e["time_s"] for e in song_structure.sure(song_events, "break_end", "drop")]
        videos, durations, dna = brief.videos, clips.durations, brief.dna
        self.views = {
            "samples": lambda k: clip_windows._samples(str(videos[k]), durations[k]),
            "best": lambda k: clip_windows.best_of(dna[k], durations[k]) if dna and k < len(dna) else None,
            "shown": lambda k, offset, span: clip_motion.shown(videos[k], offset, span),
            "preview": lambda k, offset, span, speed: clip_motion.preview(str(videos[k]), offset, span, speed)}
        self.care = brief.story.get("movement") if heard else None      # every visible movement belongs to the music
        self.shown: dict[int, tuple[int, int]] = {}      # finished shot → its clear movements on and beside the accents
        self.whole = {**self.views, "care": self.care, "heard": tuple(heard or ()),
                      "happens": lambda k: clip_motion.happenings(videos[k]) if self.care else ()}

    # ---- shared by the steps
    def recheck(self, stage: str, board) -> None:
        if self.v4:
            self.points = sync_v4.recheck(self.points, self.impulses, board, stage, self.dropped, self._tempos(board))

    def release(self, points, why: str) -> None:
        """Points that a later step hides on purpose."""
        self.points = [p for p in self.points if p not in points]
        for p in points:
            self.dropped.append({"at_s": round(float(p), 3), "stage": "effects", "why": why})
            print(f"Sync point {p:.2f} s removed: {why}")

    def recheck_shot(self, i: int, board, tempo, stage: str) -> list[dict]:
        """The points of one shot that moved to another moment; returns what was dropped."""
        if not self.v4:
            return []
        start, before = sum(s.duration for s in board[:i]), len(self.dropped)
        here = [p for p in self.points if start - 1e-3 <= p < start + board[i].duration - 1e-3]
        kept = sync_v4.recheck(here, self.impulses, board, stage, self.dropped, {i: tempo})
        self.points = [p for p in self.points if p not in here or p in kept]
        return self.dropped[before:]

    def _tempos(self, board) -> dict:
        return {i: sync_plan.tempo_of(sh, self.speeds) for i, sh in enumerate(board)}

    def slots(self, board) -> set[int]:
        """Shots with a movement on the music."""
        return {w[0] for p in self.points if (w := sync_v4.slot_at(board, p)) is not None}

    def accents(self, board) -> dict:
        features = self.brief.features
        return sync_plan.accents(features, board, accent_strengths(features), self.marks,
                                 float(getattr(features, "hook_at", 0.0) or 0.0) or None, self.heard)

    def _plan(self, board, **how) -> dict:
        brief, dna = self.brief, self.brief.dna
        from . import coherence
        return sync_plan.plan(
            board, self.accents(board), self.records, self.clips.durations, **how, **self.whole,
            calm=song_structure.calm_spans(self.song_events, brief.length),
            spare=[k for k in self.clips.base if k not in self.clips.moments],
            groups=brief.story.get("mix_groups"),
            coherence=lambda b: coherence.reel_coherence(b, dna) if brief.has_dna else None)

    def timeline(self, k: int):
        if k not in self.timelines:
            self.timelines[k] = look_mod.motion_timeline(self.brief.videos[k])
        return self.timelines[k]

    # ---- the steps
    def measure(self, board, reserved_slots: set) -> list:
        """Movement and cuts of every clip; no shot starts across a cut of its clip."""
        if not self.v4 or self.brief.hook_base:
            return board
        videos, clips = self.brief.videos, self.clips
        self.records = {k: r for k in sorted({s.source_index for s in board} | set(clips.base))
                        if (r := clip_motion.for_file(videos[k])) is not None}
        return clip_windows.settle(board, videos, clips.durations, self.records, self.brief.dna, reserved_slots,
                                   self.windows, "plan")

    def align(self, board, payoff: dict, reserved_slots: set, matches: list) -> list:
        """Movements of the clips on the accents of the song."""
        brief, clips, story = self.brief, self.clips, self.brief.story
        v2_sync = bool((brief.look or {}).get("cut_rules"))
        if not brief.dna or not (brief.cinematic or v2_sync):
            return board
        # Owner, 28 Nov: movement impulses in the picture land on the kicks.
        # P1 13 Dec: for every V2 director too, on the director's own grid (Dexter kick +
        # snare, Woodkid phrase, Mandler / The Blaze downbeat)
        self.timelines = {i: look_mod.motion_timeline(p) for i, p in enumerate(brief.videos)}
        if self.records:
            self.timelines = {i: clip_windows.without_cuts(tl, self.records.get(i)) for i, tl in self.timelines.items()}
        grid = self._grid(board, v2_sync)
        locked = {0, len(board) - 1} | reserved_slots
        if payoff.get("clip") is not None:
            locked.add(payoff["slot"])
        if action_mode():
            # Owner, 11 Dec: in action mode every free shot shows the most moving stretch of its clip
            board = look_mod.most_active(board, self.timelines, clips.durations, locked)
        roles = {s for s in (payoff.get("anchor_slot"), payoff.get("slot")) if s is not None}
        if story.get("sport_scores"):
            roles |= {1, len(board) - 2}
        for drop in song_structure.sure(self.song_events, "drop"):
            slot = next((i for i in range(1, len(board)) if song_structure.pinned(
                sum(sh.duration for sh in board[:i]), [round(drop["time_s"] * FPS) / FPS])), None)
            if slot is not None:  # the strongest movement on the drop
                board = song_structure.strongest_at(board, slot, self.timelines, clips.durations, locked | roles,
                                                    swap=not story.get("mix_groups"))
        if self.v4 and not brief.hook_base:
            board = self._align_v4(board, payoff, reserved_slots, roles, matches)
        else:
            board = self._align_v3(board, payoff, grid, locked, v2_sync)
        self.recheck("alignment", board)
        return board

    def _count(self, before, board) -> None:
        self.shifted = sum(1 for a, b in zip(before, board) if a.source_offset != b.source_offset)
        print(f"Motion peaks on the beat grid: {self.shifted} of {len(board)} shots moved")

    def _grid(self, board, v2_sync: bool) -> list[float]:
        features = self.brief.features
        hits = lambda name: list(getattr(features, name, ()) or ())  # noqa: E731
        if not v2_sync:
            return [float(k) for k in hits("kicks")]
        if self.v4:  # the cut grid stays the director's; movements land inside the shot
            return sync_v4.motion_grid(features, board)
        sync = (self.brief.look.get("cut_rules") or {}).get("sync")
        return sorted(float(k) for k in (
            (hits("kicks") + hits("snares")) if sync == "kick" else
            (hits("downbeats") + (hits("structure_events") if sync == "phrase" else [])) or hits("beats")))

    def _align_v4(self, board, payoff: dict, reserved_slots: set, roles: set, matches: list) -> list:
        # Sync V4, phase 4: every clear impulse against every accent, for all directors' payoff too
        payoff_slot = payoff.get("slot") if payoff.get("clip") is not None else None
        tied = reserved_slots - {payoff_slot}
        matched = {k for i, _ in matches for k in (i, i + 1)}
        plan = self._plan(board, fixed=({0, len(board) - 1} | tied) - {payoff_slot},
                          keep_clip=matched | roles, payoff=payoff_slot)
        before, board = board, plan["board"]
        self.points, self.speeds, self.report = plan["points"], plan["speeds"], plan["report"]
        self.impulses.update(plan["impulses"])
        if payoff_slot is not None:
            at = [p for p in self.points if (w := sync_v4.slot_at(board, p)) and w[0] == payoff_slot]
            if at:
                payoff["motion_accent_s"] = round(at[0], 3)
        r = self.report
        print(f"Sync plan: {len(r['synced'])} shots with a movement on the music, "
              f"{len(self.points)} points, {len(self.speeds)} with a small tempo change, "
              f"{len(r['no_clear_impulse'])} without a clear movement (cut sync only)")
        print(f"Sync plan detail: {len(self.heard or ())} accents heard in {self.brief.length:.1f} s, not placeable "
              f"{r['not_placeable']} (ways, previews: {r['tried']}), "
              f"no clear movement {r['no_clear_impulse']}, exchanged {r['exchanged']}")
        for slot, reasons in r["why"].items():
            print(f"Sync plan, shot {slot}: {reasons}")
        self._count(before, board)
        return board

    def _align_v3(self, board, payoff: dict, grid: list, locked: set, v2_sync: bool) -> list:
        from . import formats
        brief, durations = self.brief, self.clips.durations
        # keep 0.6 s of source after the shot for the next shot's dissolve tail / slow motion
        before = list(board)
        board = look_mod.align_motion(board, grid, self.timelines,
                                      [max(0.0, d - 0.6) for d in durations] if v2_sync else durations, locked,
                                      gain=formats.SYNC_GAIN if brief.story_format == "perfect_sync" else 1.5)
        self._count(before, board)
        board, self.points = refine_sync(board, before, grid, brief.videos, durations, impulses=self.impulses)
        if brief.story.get("sport_scores") and payoff.get("clip") is not None:
            board = self._action_on_accent(board, payoff, grid)
        return board

    def _action_on_accent(self, board, payoff: dict, grid: list) -> list:
        """Sport: the action of the payoff on the hook or the nearest accent."""
        from .sport_edit import align_action
        features, durations, videos = self.brief.features, self.clips.durations, self.brief.videos
        slot = payoff["slot"]
        shot = board[slot]
        start = sum(sh.duration for sh in board[:slot])
        aligned = align_action(shot, start, float(getattr(features, "hook_at", 0.0) or 0.0),
                               grid + list(getattr(features, "downbeats", ()) or ()),
                               self.timelines.get(shot.source_index), durations[shot.source_index])
        if not aligned:
            return board
        shot, accent = aligned
        k = shot.source_index
        refined, points = refine_sync([shot], [None], [accent], [videos[k]], [durations[k]], starts=[start],
                                      indices=[0], impulses=self.impulses)
        board = list(board)
        board[slot] = Shot(k, refined[0].source_offset, refined[0].duration)
        self.points = [p for p in self.points if abs(p - accent) > 1e-3] + points
        payoff["motion_accent_s"] = round(accent, 3)
        return board

    def second_pass(self, board, stay: set) -> list:
        """The story format, the ending and the loop seam put other clips into some shots: those shots are
        planned once more, with their clip as it is now. Everything already on the music stays."""
        again = self._plan(board, fixed=self.slots(board) | {0, len(board) - 1} | stay, keep_clip=set(range(len(board))))
        self.points = sorted(self.points + again["points"])
        self.impulses.update(again["impulses"])
        self.speeds.update(again["speeds"])
        self.report["second_pass"] = again["report"]["synced"]
        self.recheck("second pass", again["board"])
        return again["board"]

    def ends(self, board, free: list[int], sealed: bool) -> list:
        """First and last shot last of all: their clips are final now. The first picture must not get weaker
        than it was."""
        from . import opening
        if sealed and len(free) < 2:
            free = []
        videos = self.brief.videos
        seen = lambda sh: (opening.candidate_score(  # noqa: E731
            videos[sh.source_index], sh.source_offset, self.timelines.get(sh.source_index)) or {}).get("score", 0.0)
        before = seen(board[0]) if free else 0.0
        outer = sync_plan.ends(board, self.accents(board), self.records, self.clips.durations, free, sealed=sealed,
                               allow=lambda sh: seen(sh) >= before - OPENING_LOSS, **self.whole)
        self.points = sorted(self.points + outer["points"])
        self.impulses.update(outer["impulses"])
        self.report["ends"] = outer["synced"]
        print(f"Sync plan, first and last shot: {len(outer['synced'])} of {len(free)} free ones on the music "
              f"{outer['synced']}")
        self.recheck("first and last shot", outer["board"])
        return outer["board"]

    def repair_windows(self, board, kept: set, sealed: bool) -> list:
        """No shot across a cut inside its clip."""
        if not self.records:
            return board
        board = clip_windows.repair(board, self.brief.videos, self.clips.durations, self.records,
                                    kept | self.slots(board), sealed, self.windows)
        self.recheck("clip windows", board)
        if self.windows.get("moved") or self.windows["across_a_cut"]:
            print(f"Clip windows: {len(self.windows.get('moved') or [])} moved, "
                  f"{len(self.windows['across_a_cut'])} still across a cut of the clip")
        return board

    def slowed(self, i: int, shot, start: float, wanted, tail: float):
        """(shot, tempo) of a shot in slow motion: its movement stays on the accent, or it plays in real time."""
        self.retimed.pop(i, None)
        if not self.v4 or wanted == sync_v4.REAL_TIME:
            return shot, wanted
        new, tempo = sync_v4.retime(shot, start, self.points, self.impulses, wanted,
                                    self.clips.durations[shot.source_index], tail)
        if self.report and tempo == wanted and not sync_plan.clear_in_slow_motion(
                new, start, self.points, tempo, self.views["preview"]):
            new, tempo = shot, sync_v4.REAL_TIME
        if tempo != wanted:
            self.retimed[i] = False
            print(f"Sync, shot {i + 1}: kept in real time, the movement cannot be placed in slow motion")
        elif new != shot:
            self.retimed[i] = True
            print(f"Sync, shot {i + 1}: offset {shot.source_offset:.2f} → "
                  f"{new.source_offset:.2f} s, the slowed movement stays on the accent")
        return new, tempo

    # ---- asked by the renderer
    def seen(self, plan, i: int, part: Path) -> dict | None:
        """What the finished shot shows of its movements (None: it has none on the music)."""
        here = plan.points_in(i) if self.report else []
        if not here and not (self.report and self.care):
            return None
        shot, tempo = plan.shots[i], plan.tempo[i]
        seen, late = sync_plan.seen_in_shot(part, [p - plan.starts[i] for p in here], shot.duration)
        stray = None
        if self.care:       # crop, grade and speed bring out movements that were weak in the clip
            on, beside = sync_plan.movements(part, plan.starts[i], shot.duration, self.heard)
            stray = beside
            self.shown[i] = (on, beside)
        return {"shot": shot, "points": here, "slowmo": plan.look[i]["slowmo"], "seen": seen, "stray": stray,
                "late": late if tempo == sync_v4.REAL_TIME else None, "beside": late, "still": validation.stands_still(part, FPS),
                "impulses": {sync_v4.key(p): self.impulses[sync_v4.key(p)] for p in here if sync_v4.key(p) in self.impulses}}

    def another_take(self, plan, i: int, takes: list) -> dict | None:
        """Another moment of the same clip when crop, grade or grain hide a movement that was clear in the clip."""
        n, payoff = len(plan.shots), plan.payoff.get("slot")
        bound = (i in (0, n - 1) or i in plan.effects or sync_plan.tempo_of(plan.shots[i], self.speeds) != sync_v4.REAL_TIME
                 or plan.shots[i].source_index in self.brief.reserved or i == (plan.format or {}).get("resolution_slot")
                 or (i == payoff and (plan.format or {}).get("applied")))
        take = None if bound else sync_plan.next_take(takes, lambda rendered: sync_plan.another(
            plan.shots, i, self.accents(plan.shots), self.records, self.clips.durations, rendered, tail=plan.tail(i),
            payoff=payoff, **self.whole))
        last = takes[-1]
        if last.get("stray"):
            print(f"Sync check, shot {i + 1}: {last['stray']} clear movements beside the music in the finished shot"
                  + (f"; again from {take['shot'].source_offset:.2f} s of the clip" if take else ""))
        if last["seen"] < len(last["points"]) or last["still"]:
            print(f"Sync check, shot {i + 1}: {last['seen']} of {len(last['points'])} movements clear in the finished shot"
                  + (f", {last['beside'] * 1000:+.0f} ms beside" if last["beside"] is not None else "")
                  + (", picture stands still" if last["still"] else "")
                  + (f"; again from {take['shot'].source_offset:.2f} s of the clip" if take else ""))
        return take
