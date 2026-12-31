"""What this repository produces right now: one switch, the repository variable CARLECOOL_ACTIVE_PROJECT.

regular     the rotation of all Creative Directors
blur_club   only the three songs of the BLUR CLUB EP: three proposals a day, one per song. Everything else rests and
            stays exactly as it is: configuration, history, learned values, running tests
paused      no new Reel, and nothing is published

Every way to a Reel passes `start` (main.process: timed, manual, recovery and revision runs, comparisons) and
`require` (when song and theme are fixed, before every review mail, before every publication). The plan of the day
(rotation.slots) follows the same switch, so guard and watchdog only ask for what the project wants. A Reel that does
not belong to the project is refused; there is no other director, theme or song to fall back to.
A missing or misspelt value is an error and never means "regular": nothing is made until it is set right.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

VARIABLE = "CARLECOOL_ACTIVE_PROJECT"
REGULAR, EP, PAUSED = "regular", "blur_club", "paused"
MODES = (REGULAR, EP, PAUSED)
DIRECTOR = "diamond_visuals"     # the only director who makes the EP
# inputs of a manual run that belong to another theme or to a running test
FOREIGN = {"CARLECOOL_HOOK_BATCH_SIZE": "hook experiment", "CARLECOOL_EDIT_ARM": "one-scene test",
           "CARLECOOL_HOOK": "hook test", "CARLECOOL_FOCUS": "focus person", "CARLECOOL_DVIDS_ONLY": "DVIDS only"}


class ProjectLocked(RuntimeError):
    """The active project does not allow this production or publication."""


def mode() -> str:
    value = os.getenv(VARIABLE, "").strip().lower()
    if not value and os.getenv("GITHUB_ACTIONS") != "true":
        return REGULAR           # on a computer: tests and local renders
    if value not in MODES:
        raise ProjectLocked(f"Repository variable {VARIABLE} is {value or 'not set'!r}; allowed: {', '.join(MODES)}. "
                            "Nothing is produced or published until it is set.")
    return value


def exclusive() -> bool:
    return mode() == EP


def songs() -> dict[str, str]:
    """{track id: chapter code} of the EP."""
    from . import blur_club
    return {str(c["track_id"]): code for code, c in blur_club.settings()["chapters"].items()}


def locked(track_id, theme) -> str:
    """Why the active project does not allow this Reel (for the owner, in German); "" = it does."""
    now = mode()
    if now == PAUSED:
        return "Die Produktion ist angehalten (Projektmodus paused): kein neues Reel und keine Veröffentlichung."
    if now == EP and (theme != EP or str(track_id) not in songs()):
        return ("Der Projektmodus steht auf BLUR CLUB: Nur Reels zu den drei Songs der EP werden produziert und "
                "veröffentlicht. Dieses Reel gehört nicht dazu, es bleibt unverändert liegen.")
    return ""


def require(record: dict) -> None:
    """`record`: metadata of a Reel or the data of its approval."""
    why = locked(record.get("track_id"), (record.get("reel_facts") or {}).get("theme"))
    if why:
        raise ProjectLocked(why)


def start() -> None:
    """The first step of every production. In the EP mode director and theme are fixed here, for all attempts."""
    now = mode()
    if now == PAUSED:
        raise ProjectLocked(locked(None, None))
    if now != EP:
        return
    style = os.getenv("CARLECOOL_STYLE", "").strip().lower()
    theme = os.getenv("CARLECOOL_THEME", "").strip().lower()
    foreign = [f"director {style}"] * (style not in ("", "auto", DIRECTOR)) + [f"theme {theme}"] * (theme not in ("", EP))
    foreign += [f"{what} ({os.environ[key]})" for key, what in FOREIGN.items() if os.getenv(key, "").strip()]
    if foreign:
        raise ProjectLocked(f"{VARIABLE}={EP}: only BLUR CLUB Reels are made, everything else rests; asked for "
                            + ", ".join(foreign))
    os.environ.update(CARLECOOL_STYLE=DIRECTOR, CARLECOOL_THEME=EP, CARLECOOL_PIPELINE="cinematic")
    for key in ("CARLECOOL_DIRECTORS", "CARLECOOL_THEME_EXCLUDE", "CARLECOOL_THEME_PINNED"):
        os.environ.pop(key, None)
    print(f"Active project: {EP}, only the three songs of the EP")


def comparison(ep: bool) -> None:
    """Comparison renders (scripts/sync_v4_pairs.py) are productions too."""
    if mode() == PAUSED or (exclusive() and not ep):
        raise ProjectLocked(locked(None, None))


def learned(path: Path, *, write: bool = False) -> Path:
    """File with learned values of the active project. The EP starts from what is known and keeps what it learns in a
    file of its own, so the values of the resting directors never change."""
    if not exclusive():
        return path
    own = path.with_name(f"{path.stem}.{EP}{path.suffix}")
    return own if write or own.is_file() else path


def of_project(entries) -> list[dict]:
    """History entries that count for a choice of the active project. Reels of the EP mode are no turn of the regular
    rotation: after the change back it goes on with the counts it had. (Clip memory still sees every Reel.)"""
    return list(entries or []) if exclusive() else [e for e in entries or [] if e.get("project") != EP]


def mail_rows(metadata: dict) -> list[tuple[str, str]]:
    """Project mode and plan of the day, in every review mail."""
    from . import rotation
    facts, now = metadata.get("reel_facts") or {}, mode()
    if now == PAUSED:
        return [("PROJEKTMODUS", "Angehalten – keine neuen Reels")]
    slots = rotation.slots(rotation.now_berlin().date())
    times = " · ".join(f"{s.starts:%H:%M}" + (f" [{songs()[s.song]}]" if s.song else "") for s in slots)
    here = f"dieses Reel: Slot {facts['slot']}" if facts.get("slot") else "dieses Reel: manueller Test, zählt nicht zum Plan"
    text, plan = ((("BLUR CLUB exklusiv – alles andere ist pausiert"), f"{len(slots)} Vorschläge am Tag, einer je Song")
                  if now == EP else ("Regulär – alle Regisseure im Wechsel", f"{len(slots)} Reels am Tag"))
    return [("PROJEKTMODUS", text), ("PRODUKTIONSPLAN", f"{plan}: {times} · {here}")]


if __name__ == "__main__":       # first step of the workflow, before anything is installed
    try:
        start()
        print(f"Active project: {mode()}")
    except ProjectLocked as exc:
        print(f"::error::{exc}")
        sys.exit(1)
