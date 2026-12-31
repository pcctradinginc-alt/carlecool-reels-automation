"""Regular production vs. manual test (P0, 13 Dec 2026).

Every preview, decision and verdict belongs to one of four run classes:

  regular   a scheduled production (GitHub event "schedule", or a V2 slot key)
  manual    a manual start of the daily workflow (workflow_dispatch) — a test
  revision  a revision requested in the review issue (issue_comment)
  test      one-off preview / end-to-end test workflows started by a push

New previews record their trigger (history.record_preview_delivery, GITHUB_EVENT_NAME).
Historical previews did not; their trigger was read once from the GitHub API and is stored
in data/run-triggers.json (never guessed). A run with no known trigger is "unknown".

Use:
  * the regular rotation (theme, Bildwelt, dominant colour, song order) only counts regular
    productions, so a manual test never shifts what the next scheduled Reel does;
  * training data (critic audit, storyboard calibration) leaves out one-off test workflows;
  * the director report counts regular / manual / revision / test separately.
Clip repetition avoidance still sees EVERY mailed preview (a clip the owner has seen in a
test is not new to him).
"""
from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path

PATH = Path("data/run-triggers.json")
EVENT_CLASS = {"schedule": "regular", "workflow_dispatch": "manual", "issue_comment": "revision",
               "push": "test", "pull_request": "test", "repository_dispatch": "manual"}


@lru_cache(maxsize=1)
def _historical() -> dict[str, str]:
    try:
        runs = json.loads(PATH.read_text(encoding="utf-8")).get("runs") or {}
    except (OSError, ValueError):
        return {}
    return {str(k): str((v or {}).get("event") or "") for k, v in runs.items()}


def classify(entry: dict | None) -> str:
    """regular / manual / revision / test / unknown for a preview, decision or verdict."""
    entry = entry or {}
    if entry.get("slot"):
        return "regular"
    if entry.get("kind") == "revision":
        return "revision"
    if entry.get("kind") == "test":
        return "test"
    event = entry.get("trigger") or _historical().get(str(entry.get("run_id") or ""))
    return EVENT_CLASS.get(event or "", "unknown")


def regular(entries) -> list[dict]:
    return [e for e in entries or [] if classify(e) == "regular"]


def current() -> str:
    """Class of THIS run (from the workflow's environment)."""
    if os.getenv("CARLECOOL_REGULAR") == "1":
        return "regular"
    return EVENT_CLASS.get(os.getenv("GITHUB_EVENT_NAME", ""), "manual")


def selection_history(previews) -> list[dict]:
    """The history a rotation choice of THIS run looks at: a regular production only counts
    regular productions; a manual test sees everything (it still varies). Reels of a project mode are no turn of the rotation."""
    from .project import of_project
    return regular(of_project(previews)) if current() == "regular" else of_project(previews)


def training(entries) -> list[dict]:
    """Decisions usable as training labels: everything but one-off test workflows."""
    return [e for e in entries or [] if classify(e) != "test"]
