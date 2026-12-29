"""What of each shot is seen in 9:16, and at which speed: the last step of the edit before the hand-over.

Landscape clips get a window that follows the picture, burned-in text is kept out of it, small archive films are
shown whole over a blurred copy. A shot whose text cannot be avoided moves to another moment of its clip. Slow
motion is settled here too, because both can move a shot in its clip (its movement must stay on the accent).
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

from . import burnin, clip_windows, look as look_mod, reframe, sync_plan, sync_v4
from .cinematic import FPS, Shot
from .edit_plan import Framing
from .media import probe_dimensions

FRAMED_UPSCALE_LIMIT = 3.0  # crop upscale beyond this → framed presentation
RAMP_FPS = 47               # a speed ramp needs real high-frame-rate footage (no duplicated frames)


def text_free(crop, source, text_range, src_w: int, src_h: int, out_h: int, index: int,
               report: list[dict]):
    """Owner, 15 Dec: burned-in subtitles / captions must not be readable — zoom or pan them
    out of the 9:16 window (burnin.py); what cannot be removed is reported."""
    if os.getenv("CARLECOOL_TEXT_AVOID", "on").lower() in ("off", "false", "0", "no"):
        return crop
    try:
        found = burnin.shot_bands(burnin.decode(source, *text_range))
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"Text check shot {index + 1} unavailable: {type(exc).__name__}")
        return crop
    left = min(crop.x_start, crop.x_end) / src_w
    right = (max(crop.x_start, crop.x_end) + crop.width) / src_w
    fix = burnin.plan(found, left, right, crop.width / src_w, src_h, out_h, FRAMED_UPSCALE_LIMIT)
    if fix.action == "none":
        return crop
    report.append({"shot": index + 1, "source": Path(source).name, "action": fix.action,
                   "kept_height": round(fix.height, 3)})
    print(f"Text in picture, shot {index + 1}: {fix.action}"
          + (f" (keeps {fix.height:.0%} of the height)" if fix.action.startswith("zoom") else ""))
    return reframe.avoid_text(crop, fix, src_w, src_h)


def text_free_moment(source, shot, source_duration: float, samples, src_w: int, src_h: int, out_h: int,
                      axial: bool, cache: dict, usable=None):
    """The nearest moment of the same clip whose window can be kept free of text (or None)."""
    try:
        if source not in cache:
            cache[source] = burnin.timeline(source)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    line = cache[source]
    latest = min(source_duration, burnin.TIMELINE_MAX_S) - shot.duration - 0.05
    steps = int(max(0.0, latest) / 0.5)
    for offset in sorted((k * 0.5 for k in range(steps + 1)), key=lambda o: abs(o - shot.source_offset)):
        if abs(offset - shot.source_offset) < shot.duration:
            continue  # the same troubled moment
        if usable is not None and not usable(offset):
            continue  # Sync V4: across a cut of the clip, or a poor stretch
        crop = reframe.plan_crop(samples, offset, shot.duration, axial=axial)
        left = min(crop.x_start, crop.x_end) / src_w
        right = (max(crop.x_start, crop.x_end) + crop.width) / src_w
        fix = burnin.plan(burnin.window(line, offset, shot.duration), left, right, crop.width / src_w,
                          src_h, out_h, FRAMED_UPSCALE_LIMIT)
        if fix.action != "unresolved":
            return Shot(shot.source_index, offset, shot.duration), reframe.avoid_text(crop, fix, src_w, src_h)
    return None


class Framer:
    def __init__(self, brief, durations: list[float], plan, sync, fps: dict[int, float]):
        self.brief, self.durations, self.plan, self.sync, self.fps = brief, durations, plan, sync, fps
        self.sizes: dict[int, tuple[int, int]] = {}
        self.samples: dict[int, object] = {}             # decoded once per clip
        self.lines: dict = {}                            # burned-in text over a whole clip
        self.text: dict[int, dict] = {}                  # shot → what was done about text in the picture
        self.lost: dict[int, list] = {}                  # shot → sync points that went with a moved shot

    def frame_all(self) -> None:
        plan, board = self.plan, list(self.plan.shots)
        plan.tempo, plan.framing = [], []
        for i in range(len(board)):
            board[i], tempo, framing = self.place(i, board, plan.look[i]["slowmo"])
            plan.tempo.append(tempo)
            plan.framing.append(framing)
        plan.shots = board
        plan.nudged = {i for i, shot in enumerate(board) if shot in self.sync.speeds}

    def text_report(self) -> list[dict]:
        return [self.text[i] for i in sorted(self.text)]

    def place(self, i: int, board: list, slowmo: float):
        """(shot, tempo, framing) of shot i on this board."""
        self.text.pop(i, None)
        for entry in self.lost.pop(i, ()):
            self.sync.dropped.remove(entry)
        shot, tempo = self._tempo(i, board, slowmo)
        k = shot.source_index
        if k not in self.sizes:
            try:
                self.sizes[k] = probe_dimensions(self.brief.videos[k])
            except (RuntimeError, ValueError, subprocess.SubprocessError):
                self.sizes[k] = (0, 0)
        w, h = self.sizes[k]
        # Low-resolution landscape (e.g. 640x480 archive film): a 9:16 crop would be
        # upscaled ~4x and look mushy. Show it full-width over a blurred copy instead.
        if w > h > 0 and self.brief.width / max(1.0, h * 9 / 16) > FRAMED_UPSCALE_LIMIT:
            return shot, tempo, Framing("whole")
        if reframe.needs_reframe(w, h):
            if os.getenv("CARLECOOL_SMART_CROP", "true").lower() in ("true", "1", "yes", "on"):
                try:
                    return self._smart(i, [*board[:i], shot, *board[i + 1:]], tempo, w, h)
                except (OSError, ValueError, subprocess.SubprocessError) as exc:
                    print("Smart crop unavailable; centre crop:", type(exc).__name__)
        elif w > 0 and h > 0:
            # portrait / near-9:16 sources get the same text check on their centre window
            cw = min(w - w % 2, int(round(h * reframe.TARGET_ASPECT / 2)) * 2)
            if cw >= 2:
                centre = reframe.Crop(cw, (w - cw) // 2, (w - cw) // 2)
                fixed = self._without_text(i, centre, (shot.source_offset, shot.duration), k, w, h)
                if fixed != centre:
                    return shot, tempo, Framing("crop", fixed, h)
        return shot, tempo, Framing()

    def _fps(self, k: int) -> float:
        if k not in self.fps:
            self.fps[k] = look_mod.probe_fps(self.brief.videos[k])
        return self.fps[k]

    def _tempo(self, i: int, board: list, slowmo: float):
        """Real time, the small change of a Sync V4 shot, slow motion, or a speed ramp on an accent."""
        plan, shot = self.plan, board[i]
        small = sync_plan.tempo_of(shot, self.sync.speeds)
        if small != sync_v4.REAL_TIME or plan.real_time(i):
            return shot, small   # two movements on two accents, the action of the payoff, or an effect's frame plan
        wanted = sync_v4.REAL_TIME
        if slowmo > 1.0:
            wanted = (look_mod.slowmo_factor(slowmo, self._fps(shot.source_index), FPS), False)
        elif self.brief.cinematic and len(plan.functions) == len(board) and plan.functions[i] in ("climax", "accent") \
                and self._fps(shot.source_index) >= RAMP_FPS:
            # Owner, 28 Nov: speed ramp on the accent — the first 0.4 s at half speed, then real time
            wanted = sync_v4.RAMP
        return self.sync.slowed(i, shot, sum(s.duration for s in board[:i]), wanted, plan.tail(i))

    def _without_text(self, i: int, crop, span: tuple[float, float], k: int, w: int, h: int):
        found: list[dict] = []
        crop = text_free(crop, self.brief.videos[k], span, w, h, self.brief.height, i, found)
        if found:
            self.text[i] = found[-1]
        return crop

    def _smart(self, i: int, board: list, tempo, w: int, h: int):
        """A window that follows the picture (reframe.py), free of burned-in text where possible."""
        shot, sync, axial = board[i], self.sync, bool((self.brief.look or {}).get("axial_framing"))
        k, seam = shot.source_index, self.plan.loop_sealed and i in (0, len(board) - 1)
        if k not in self.samples:
            self.samples[k] = reframe.FrameSamples.decode(self.brief.videos[k], w, h)
        if seam:
            # One fixed window for both halves of the loop seam (no jump in framing).
            last, first = board[-1], board[0]
            span = (last.source_offset, last.duration + first.duration)
            found = reframe.plan_crop(self.samples[k], *span, axial=axial)
            x = (found.x_start + found.x_end) // 2
            crop = reframe.Crop(found.width, x, x)
        else:
            span = (shot.source_offset, shot.duration)
            crop = reframe.plan_crop(self.samples[k], *span, axial=axial)
        crop = self._without_text(i, crop, span, k, w, h)
        if self.text.get(i, {}).get("action") != "unresolved" or seam:
            return shot, tempo, Framing("crop", crop, h, smart=True)
        source, records = self.brief.videos[k], sync.records
        moved = text_free_moment(source, shot, self.durations[k], self.samples[k], w, h, self.brief.height, axial, self.lines,
                                 None if not records else lambda o: clip_windows.acceptable(
                                     o, shot.duration, records.get(k), sync.views["samples"](k)))
        if moved is None:
            return shot, tempo, Framing("crop", crop, h, smart=True)
        if sync_plan.tempo_of(shot, sync.speeds) != sync_v4.REAL_TIME:
            tempo = sync_v4.REAL_TIME   # the movement is gone, so is its tempo
        shot, crop = moved
        self.text[i].update(action="moved", offset=round(shot.source_offset, 2))
        print(f"Text in picture, shot {i + 1}: moved to {shot.source_offset:.1f} s of the clip")
        self.lost[i] = sync.recheck_shot(i, [*board[:i], shot, *board[i + 1:]], tempo, "text avoidance")
        return shot, tempo, Framing("crop", crop, h, smart=True)
