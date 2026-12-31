"""Recover overdue Berlin slots through the regular serialized workflow only."""
import os
from datetime import datetime, timedelta

from . import production_journal as journal, project, rotation
from .review import github_request

WORKFLOW = "actions/workflows/daily-reel.yml"
GRACE = timedelta(minutes=10)


def inspect_slots(now, read):
    overdue, blocked = [], []
    for slot in rotation.due_slots(now):
        if now < slot.starts + GRACE:
            continue
        row, _ = read(slot.key)
        if row is None:
            overdue.append(slot.key)
            continue
        status = row["status"]
        if status == "EMAIL_SENT":
            continue
        if status not in journal.OPEN:
            # SENDING can mean an accepted SMTP message. Never clear or resend it.
            blocked.append(slot.key)
            continue
        if journal.tries(row) >= rotation.MAX_ATTEMPTS:
            blocked.append(slot.key)
            continue
        stamp = None if journal.of_another_project(row) else row.get("reserved_at")
        if stamp and now - datetime.fromisoformat(stamp) < timedelta(minutes=40):
            continue
        overdue.append(slot.key)
    return overdue, blocked


def check(now=None, read=journal.read, request=github_request):
    now = rotation.now_berlin(now)
    overdue, blocked = inspect_slots(now, read)
    count = 0
    if overdue:
        runs = request("GET", WORKFLOW + "/runs?branch=main&per_page=50")["workflow_runs"]
        busy = any(r["status"] != "completed" for r in runs)
        if not busy:
            for _ in overdue:
                # The guard rechecks live Gmail/journal state under carlecool-daily-reel.
                request("POST", WORKFLOW + "/dispatches",
                        json_body={"ref": "main", "inputs": {"slot_run": True}})
                count += 1
        else:
            print("Daily workflow active or queued, recheck on completion")
    summary = (f"Berlin {now:%Y-%m-%d %H:%M} | project: {project.mode()} | overdue: {', '.join(overdue) or '-'} | "
               f"blocked: {', '.join(blocked) or '-'} | guarded runs requested: {count}")
    print(summary)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as report:
            print(summary, file=report)
    if blocked:
        raise RuntimeError("Review uncertain delivery or repeated failures: " + ", ".join(blocked))
    return count


if __name__ == "__main__":
    check()
