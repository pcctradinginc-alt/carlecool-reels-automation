"""The two hand-overs around the edit: what is ordered (Brief) and what is rendered (EditPlan).

    reel_delivery.py → Brief     material, song and the director's wishes; its fields cannot be exchanged afterwards
    edit.py          → EditPlan  every decision about shots, music, story, effects, look, tempo and framing
    render.py                    renders the plan and decides nothing about it

A plan is checked and then locked (`hand_over`). After that the only way to change it is `replace`, used when a
finished shot does not show its movement: it swaps one shot, keeps its place and length, and is logged with its
reason. The shots the renderer used are therefore always the ones the report names.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any

from .cinematic import FPS, Shot

SIZES = ((1080, 1920), (270, 480))


@dataclass(frozen=True)
class Brief:
    """What one Reel is made of. `Brief.of` checks it, so every later step can rely on it."""
    audio: Path
    videos: list
    features: Any
    output: Path
    frames: int                  # exact length: picture and sound end on the same sample (24 fps, 48 kHz)
    pace: str = "medium"
    analog: int = 65
    cover: Path | None = None
    no_bookend: frozenset = frozenset()
    fit_email: bool = True
    title_card: tuple | None = None
    style_grade: tuple = ()
    signature_slots: dict = field(default_factory=dict)
    look: dict | None = None
    opening_pool: set | None = None
    opening_fit: dict | None = None
    hook_text: str = ""
    ref_world: str | None = None
    soft_sources: frozenset = frozenset()
    hook_strategy: str = "push"
    dna: list | None = None
    hdr_sources: dict = field(default_factory=dict)
    exclude_sources: frozenset = frozenset()
    variant_rank: int = 0
    cut_density: float = 1.0
    grain_extra: int = 0
    emotion: list | None = None
    story: dict = field(default_factory=dict)
    hook_base: list | None = None        # hook comparison: the edit whose middle stays as it is
    hook_base_payoff: dict | None = None
    story_format: str | None = None
    v3_director: str | None = None
    twist: dict = field(default_factory=lambda: {"active": False, "reason": "not planned"})
    width: int = 1080
    height: int = 1920
    v3: dict = field(default_factory=dict)       # the director's Creative Engine V3 block
    techniques: tuple = ()
    beat_zoom: str = "on"        # small zoom on the beat: "after_opening" (not in the first shot) or "off"
    end_card: bool = True        # cover or title at the end; the signature at the start does not depend on it

    @classmethod
    def of(cls, audio, videos, features, output, length: float, **wishes) -> "Brief":
        from . import directors, v3
        if not videos:
            raise ValueError("No licensed videos available")
        for name in ("no_bookend", "soft_sources", "exclude_sources"):
            wishes[name] = frozenset(wishes.get(name) or ())
        for name in ("hdr_sources", "story"):
            wishes[name] = dict(wishes.get(name) or {})
        wishes["style_grade"] = tuple(wishes.get("style_grade") or ())
        excluded = wishes["exclude_sources"]
        # Exclusions apply to both the regular cut and reserved signature shots.
        wishes["signature_slots"] = {role: i for role, i in (wishes.get("signature_slots") or {}).items()
                                     if i not in excluded}
        wishes["v3_director"] = wishes.get("v3_director") or directors.current()
        wishes["twist"] = dict(wishes.get("twist") or {"active": False, "reason": "not planned"})
        brief = cls(Path(audio), list(videos), features, Path(output), max(1, int(round(float(length) * FPS))),
                    width=int(os.getenv("REEL_WIDTH", "1080")), height=int(os.getenv("REEL_HEIGHT", "1920")),
                    v3=v3.block(wishes["v3_director"]), techniques=tuple(v3.techniques(wishes["v3_director"])), **wishes)
        if not brief.free:
            raise ValueError("No eligible regular footage remains after exclusions")
        if any(shot["source_index"] in excluded for shot in brief.hook_base or ()):
            raise ValueError("Hook comparison contains excluded footage")
        if (brief.width, brief.height) not in SIZES:
            raise ValueError("Only 1080x1920 production or 270x480 offline test rendering permitted")
        if brief.pace not in ("slow", "medium", "fast") or type(brief.analog) is not int or not 0 <= brief.analog <= 100:
            raise ValueError("Invalid creative editing controls")
        if brief.beat_zoom not in ("on", "after_opening", "off"):
            raise ValueError("Invalid zoom on the beat")
        return brief

    @property
    def length(self) -> float:
        return self.frames / FPS

    @property
    def work(self) -> Path:
        return self.output.parent / "parts"

    @property
    def reserved(self) -> set:
        """Clips of the signature shots: never in the regular cut."""
        return set(self.signature_slots.values())

    @property
    def free(self) -> list[int]:
        """Clips of the regular cut."""
        return [i for i in range(len(self.videos)) if i not in self.reserved and i not in self.exclude_sources]

    @property
    def single_take(self) -> bool:
        return bool(self.story.get("single_take"))

    @property
    def cinematic(self) -> bool:
        return os.getenv("CARLECOOL_PIPELINE", "").strip().lower() == "cinematic"

    @property
    def has_dna(self) -> bool:
        """Shot DNA for every clip (else nothing can be compared across the whole edit)."""
        return bool(self.dna) and len(self.dna) == len(self.videos)


@dataclass(frozen=True)
class Framing:
    """How one shot fills 9:16: "crop" (window in the source), "whole" (full width over a blurred copy, small
    landscape films) or "centre"."""
    kind: str = "centre"
    crop: Any = None
    source_height: int = 0
    smart: bool = False          # the window was chosen by what is in the picture


def action_mode() -> bool:
    """Sports Reel on a wild song (set by main: CARLECOOL_ACTION)."""
    return os.getenv("CARLECOOL_ACTION", "").strip().lower() in ("1", "true", "yes", "on")


class PlanError(ValueError):
    """This edit must not be rendered. Delivery turns it into a new attempt (QualityTooLow)."""


BRIDGED = FPS // 4       # frames the renderer may bridge by holding the last picture; more is a lost shot


class Locked(AttributeError):
    """The plan was handed over; only `replace` may change it."""


def _fixed(values) -> MappingProxyType:
    """A copy that can be read but not changed."""
    return MappingProxyType(dict(values))


@dataclass
class EditPlan:
    """The whole edit. Lists named per shot have one entry per shot. After the hand-over everything the renderer
    follows is fixed; `facts`, `twist` and `specials` are kept for the report."""
    frames: int
    shots: list = field(default_factory=list)            # Shot(source_index, source_offset, duration)
    # story
    opening: int | None = None
    payoff: dict = field(default_factory=dict)
    functions: list = field(default_factory=list)        # per shot (or empty): its place in the story
    format: dict | None = None
    ending_clip: int | None = None
    loop_sealed: bool = False
    twist: dict = field(default_factory=dict)
    # music
    protected: list = field(default_factory=list)        # cuts on a drop or the end of a break
    points: list = field(default_factory=list)           # output times with a movement on the music
    # picture
    tempo: list = field(default_factory=list)            # per shot: time map, see sync_v4
    nudged: set = field(default_factory=set)             # shots slightly faster or slower to meet two accents
    framing: list = field(default_factory=list)          # per shot
    look: list = field(default_factory=list)             # per shot: dissolve, slow motion, b/w, light, punch-in
    moves: list = field(default_factory=list)            # per shot: zoom, flash
    pans: dict = field(default_factory=dict)             # cut → direction of a matching pan
    effects: dict = field(default_factory=dict)          # shot → sampling effect
    beat: dict = field(default_factory=dict)             # shot → small zooms on the beat (beat_zoom.plan)
    art: dict = field(default_factory=dict)              # shot → picture over its first frames (art_cuts.plan)
    specials: dict | None = None                         # the director's special transitions, counted
    durations: tuple = ()                                # of the clips
    # how it was decided (report only)
    facts: dict = field(default_factory=dict)
    notes: list = field(default_factory=list)            # weaknesses found at the hand-over
    changes: list = field(default_factory=list)          # every change after it

    def __setattr__(self, name, value):
        if self.__dict__.get("_locked"):
            raise Locked(f"The edit plan was handed over; {name} cannot be changed any more")
        super().__setattr__(name, value)

    @property
    def starts(self) -> list[float]:
        return [sum(s.duration for s in self.shots[:i]) for i in range(len(self.shots))]

    @property
    def cut_times(self) -> list[float]:
        return self.starts[1:]

    def tail(self, i: int) -> float:
        """How long shot i runs on under the dissolve of the next one."""
        return self.look[i + 1]["dissolve_in"] if i + 1 < len(self.shots) else 0.0

    def real_time(self, i: int) -> bool:
        """The action of the payoff on its accent, and a sampling effect (its frame plan is exact)."""
        return i in self.effects or (self.payoff.get("motion_accent_s") is not None and i == self.payoff.get("slot"))

    def points_in(self, i: int) -> list[float]:
        start = self.starts[i]
        return [p for p in self.points if start - 1e-3 <= p < start + self.shots[i].duration - 1e-3]

    def hand_over(self, brief: Brief, durations: list[float]) -> "EditPlan":
        """Checks the plan against the material and locks it. Impossible plans stop here, before anything is
        rendered; weaknesses the renderer can bridge are named in `notes`."""
        n = len(self.shots)
        if not n:
            raise PlanError("Edit plan: no shots")
        for name in ("tempo", "framing", "look", "moves"):
            if len(getattr(self, name)) != n:
                raise PlanError(f"Edit plan: {name} has {len(getattr(self, name))} entries for {n} shots")
        for i, shot in enumerate(self.shots):
            k = shot.source_index
            if not 0 <= k < len(brief.videos) or k in brief.exclude_sources:
                raise PlanError(f"Edit plan: shot {i + 1} uses footage that is not permitted in this Reel")
            if shot.duration <= 0 or not 0 <= shot.source_offset < durations[k]:
                raise PlanError(f"Edit plan: shot {i + 1} has no valid time in its clip")
            need = (shot.duration + self.tail(i)) / self.tempo[i][0]
            if self.tempo[i][1] is False and shot.source_offset + need > durations[k] + 1 / FPS:
                self.notes.append(f"shot {i + 1}: clip {shot.source_offset + need - durations[k]:.2f} s too short, it is repeated")
        for i, effect in self.effects.items():
            if not 0 <= i < n or effect.get("partner") in brief.exclude_sources:
                raise PlanError("Edit plan: an effect points to footage that is not in this Reel")
        if any(not 0 < i < n - 1 or not 0 < a["frames"] < round(self.shots[i].duration * FPS) for i, a in self.art.items()):
            raise PlanError("Edit plan: an art cut lies on the loop or covers a whole shot")
        planned = round(sum(s.duration for s in self.shots) * FPS)
        if abs(planned - self.frames) > BRIDGED:
            raise PlanError(f"Edit plan: the shots fill {planned} of {self.frames} frames")
        if planned != self.frames:
            self.notes.append(f"shots add up to {planned} of {self.frames} frames")
        lost = [round(p, 2) for p in self.points if not 0 <= p < self.frames / FPS]
        if lost:
            self.notes.append(f"movements outside the Reel: {lost}")
        for note in self.notes:
            print("Edit plan:", note)
        self.durations = tuple(durations)
        for name in ("shots", "tempo", "framing", "points", "protected", "functions"):
            setattr(self, name, tuple(getattr(self, name)))
        self.look, self.moves = tuple(map(_fixed, self.look)), tuple(map(_fixed, self.moves))
        self.effects = _fixed({i: _fixed(effect) for i, effect in self.effects.items()})
        self.beat = _fixed({i: tuple(map(_fixed, zooms)) for i, zooms in self.beat.items()})
        self.art = _fixed({i: _fixed(a) for i, a in self.art.items()})
        self.pans, self.payoff = _fixed(self.pans), _fixed(self.payoff)
        self.format = _fixed(self.format) if self.format else self.format
        self.__dict__["_locked"] = True
        return self

    def replace(self, i: int, *, shot: Shot, tempo, framing: Framing, slowmo: float, points: list,
                accent: float | None, why: str) -> None:
        """Another moment for shot i after the hand-over: same place, same length, other time in its clip."""
        old = self.shots[i]
        if shot.duration != old.duration or shot.source_index != old.source_index:
            raise Locked("After the hand-over a shot may only show another moment of the same clip")
        self.changes.append({"shot": i + 1, "from_s": round(old.source_offset, 3), "to_s": round(shot.source_offset, 3),
                             "why": why})
        gone = self.points_in(i)
        put = lambda values, value: tuple(value if n == i else v for n, v in enumerate(values))  # noqa: E731
        self.__dict__.update(shots=put(self.shots, shot), tempo=put(self.tempo, tempo), framing=put(self.framing, framing),
                             look=put(self.look, _fixed({**self.look[i], "slowmo": slowmo})),
                             points=tuple(sorted([p for p in self.points if p not in gone] + list(points))))
        if i == self.payoff.get("slot") and self.payoff.get("motion_accent_s") is not None:
            self.__dict__["payoff"] = _fixed({**self.payoff, "motion_accent_s": None if accent is None else round(accent, 3)})
