"""What the stages of one Reel share: its working state, the journal of a regular slot and the quality minimum."""
from __future__ import annotations

import os


LAST_DIRECTOR: str | None = None  # director of the current attempt (last-resort retry)
LAST_THEME: str | None = None  # theme of the current attempt (main.main retries once with another)
ATTEMPT = 1  # production attempt of this run (owner, 14 Dec: stored separately in the journal)


class QualityTooLow(RuntimeError):
    """Not enough distinct footage: no review mail rather than a thin, repetitive Reel."""


MAX_SHOT_SECONDS = 4.0  # cinematic: merge_to_count holds a clip up to ~4.5 s (2 bars on slow songs)


def needed_distinct(planned_shots: int, length: float | None = None) -> int:
    """Distinct clips the quality minimum asks for (check_quality)."""
    import math
    # cinematic (28 Nov): the section-led cut has more short peak shots; a professional edit
    # reuses its best clips in other windows, so 60 % distinct clips are enough there.
    share = 0.75 if classic_pipeline() else 0.6
    needed = max(6, math.ceil(share * planned_shots))
    if not classic_pipeline() and length:
        # 29 Nov (owner: "endlich dauerhaft lösen"): the cinematic renderer merges shots
        # when clips are few (cinematic.merge_to_count: fewer, longer shots, no repeats), so
        # the minimum is what THAT edit needs — one clip per ~4 s — not 60 % of the
        # planned shot count. Night failed four times with 4–6 good clips for 16–18 s.
        needed = min(needed, max(5, math.ceil(float(length) / MAX_SHOT_SECONDS)))
    return needed


def check_quality(paths, planned_shots: int, signature_slots: dict, length: float | None = None,
                  what: str = "") -> None:
    """Minimum before rendering: distinct clips for ~75 % of the shots (each repeated clip
    is visible in a 30 s Reel). Reel #37 had 7 clips for 13 shots after Coverr stopped
    answering. CARLECOOL_MIN_QUALITY=off disables the check."""
    if os.getenv("CARLECOOL_MIN_QUALITY", "on").strip().lower() in ("off", "false", "0", "no"):
        return
    from .video import coverr_blocked
    distinct = len({str(p) for p in paths})
    needed = needed_distinct(planned_shots, length)
    if distinct >= needed:
        return
    reason = (f"Coverr refused requests (HTTP {coverr_blocked()}, hourly limit) — try again in about an hour"
              if coverr_blocked() else f"too few suitable {what or 'clips'} after the style filter")
    raise QualityTooLow(f"Quality minimum not met: {distinct} distinct clips for {planned_shots} shots "
                        f"(need {needed}); signature shots: {len(signature_slots)}. {reason}. "
                        "No review mail sent.")


def regular_slot() -> str | None:
    """Journal key of the regular slot this run makes (None = manual test / revision)."""
    return os.getenv("CARLECOOL_SLOT", "").strip() or None if os.getenv("CARLECOOL_REGULAR") == "1" else None


def journal_note(**fields) -> None:
    """Store a decision of a regular slot in its production journal (theme, song, switch ...)."""
    slot = regular_slot()
    if not slot or os.getenv("GITHUB_ACTIONS") != "true":
        return
    from . import production_journal
    try:
        production_journal.note(slot, int(os.environ["GITHUB_RUN_ID"]), attempt=ATTEMPT, **fields)
    except Exception as exc:  # the journal is evidence, never a reason to lose the Reel
        print("Production journal note not stored:", type(exc).__name__, exc)


def prefer_clips() -> set[str]:
    """Clips the owner kept in a "replace" revision (CARLECOOL_PREFER_CLIPS, comma list)."""
    return {c.strip() for c in os.getenv("CARLECOOL_PREFER_CLIPS", "").split(",") if c.strip()}


def classic_pipeline() -> bool:
    return os.getenv("CARLECOOL_PIPELINE", "").strip().lower() == "classic"


class ReelRun:
    """Working state of one Reel, handed from stage to stage (audit, 13 Dec: process() was
    1,250 lines in one function). Each stage takes what it reads and keeps what later stages
    read; `run.keep(locals(), …)` skips names a stage left unbound, exactly as before."""

    def __init__(self, **values):
        self._values = dict(values)  # apart from the methods: a stage variable is called "keep"

    def __contains__(self, name: str) -> bool:
        return name in self._values

    def peek(self, name: str, default=None):
        """A value without taking it (the learning record is filled in by later stages)."""
        return self._values.get(name, default)

    def take(self, *names: str):
        values = tuple(self._values[n] for n in names)
        return values if len(values) > 1 else values[0]

    def keep(self, scope: dict, *names: str) -> None:
        for n in names:
            if n in scope:
                self._values[n] = scope[n]


PRODUCTION_STARTED: float | None = None  # audit 15 Dec: the manifest's processing time starts HERE
