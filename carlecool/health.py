"""Run health (audit, 13 Dec): problems that used to be printed and forgotten.

Every step of a run (render, bookkeeping, mail) appends to one local file, run-health.jsonl
(never committed). The last workflow step, `python -m carlecool.health --check`, writes the
list to the GitHub step summary, raises an annotation per problem, and fails the run when
data could not be stored ("error"). The Reel and its mail are delivered before that step,
so a bookkeeping failure turns the run red without losing the Reel.

Levels: "error" = data lost (storing failed); "warn" = the run worked with less
(a provider limit, a skipped learning signal).
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

PATH = Path(os.getenv("CARLECOOL_HEALTH_FILE", "run-health.jsonl"))


def note(stage: str, problem: str, level: str = "warn", exc: BaseException | None = None) -> None:
    """Record one problem; never raises (health must not break the run)."""
    if exc is not None:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        problem = f"{problem}: {type(exc).__name__}" + (f" {status}" if status else "")
    try:
        with PATH.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"stage": stage, "level": "error" if level == "error" else "warn",
                                "problem": str(problem)[:300]}) + "\n")
    except OSError:
        pass
    print(f"{'ERROR' if level == 'error' else 'WARNING'} [{stage}] {problem}")


def entries(path: Path | None = None) -> list[dict]:
    try:
        lines = (path or PATH).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict) and item not in out:
            out.append(item)
    return out


def mail_line(path: Path | None = None) -> str:
    """Short German line for the review mail ("" when the run was clean)."""
    items = entries(path)
    if not items:
        return ""
    return "Lauf-Hinweise: " + "; ".join(f"{i['stage']}: {i['problem']}" for i in items[:4]) + \
        (f" (+{len(items) - 4} weitere)" if len(items) > 4 else "")


def check(path: Path | None = None) -> int:
    items = entries(path)
    errors = [i for i in items if i["level"] == "error"]
    for i in items:
        kind = "error" if i["level"] == "error" else "warning"
        print(f"::{kind} title=CarleCool {i['stage']}::{i['problem']}")
    summary = os.getenv("GITHUB_STEP_SUMMARY")
    if summary:
        rows = "\n".join(f"| {i['level']} | {i['stage']} | {i['problem']} |" for i in items)
        text = ("## Run health\n\n" + ("No problems recorded.\n" if not items else
                "| Level | Stage | Problem |\n|---|---|---|\n" + rows + "\n"))
        try:
            with open(summary, "a", encoding="utf-8") as f:
                f.write(text)
        except OSError:
            pass
    print(f"Run health: {len(errors)} errors, {len(items) - len(errors)} warnings")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(check() if "--check" in sys.argv else 0)
