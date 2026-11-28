"""Tidy review issues (owner, 28 Nov: "22 Issues … was soll das und wie verfahren wir damit").

A review issue used to close only when its Reel was published or discarded. Everything the
owner never decided on — unanswered mails, test runs, older drafts of the same song —
stayed open for ever. This daily job:

* closes open review issues whose Reel is already published (state.json) with a note;
* closes review issues older than MAX_AGE without any decision as "expired": not
  published, NO verdict — the learning (decisions.py) only counts "Reel verworfen" as a
  discard, so an expired draft is neutral;
* never touches younger issues, a pending publication, or anything outside the label.

The mail's signed links last 48 h; MAX_AGE leaves one more day for a /publish comment.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import sys

LABEL = "carlecool-review"
EXPIRED_LABEL = "carlecool-expired"
MAX_AGE = timedelta(hours=72)
EXPIRED_NOTE = ("⌛ Entwurf abgelaufen (älter als 3 Tage, keine Entscheidung) – nicht veröffentlicht, "
                "kein Urteil. Bei Bedarf Issue wieder öffnen und `/publish …` kommentieren.")
PUBLISHED_NOTE = "✅ Dieser Reel ist laut Journal bereits veröffentlicht – Freigabe geschlossen."


def plan(issues: list[dict], state: dict, now: datetime | None = None) -> list[tuple[int, str]]:
    """[(issue, "published" | "expired")] — pure, testable."""
    now = now or datetime.now(timezone.utc)
    published = {int(p["approval_issue"]) for p in state.get("published") or [] if p.get("approval_issue")}
    pending = (state.get("pending") or {}).get("issue_number")
    out = []
    for issue in issues:
        if issue.get("state") != "open" or "pull_request" in issue:
            continue
        if LABEL not in [x.get("name") for x in issue.get("labels") or []]:
            continue
        number = int(issue["number"])
        if pending is not None and int(pending) == number:
            continue
        if number in published:
            out.append((number, "published"))
            continue
        created = datetime.fromisoformat(str(issue["created_at"]).replace("Z", "+00:00"))
        if now - created > MAX_AGE:
            out.append((number, "expired"))
    return out


def main(argv: list[str]) -> int:
    from .review import github_request
    from .state import load_state
    dry = "--dry-run" in argv
    issues, page = [], 1
    while True:
        batch = github_request("GET", f"issues?labels={LABEL}&state=open&per_page=100&page={page}") or []
        issues.extend(batch)
        if len(batch) < 100:
            break
        page += 1
    actions = plan(issues, load_state())
    if not dry and any(kind == "expired" for _, kind in actions):
        try:
            github_request("POST", "labels", json_body={"name": EXPIRED_LABEL, "color": "bfbfbf",
                                                         "description": "Review draft expired without a decision"})
        except Exception:
            pass  # exists already
    for number, kind in actions:
        print(f"#{number}: {kind}" + (" (dry run)" if dry else ""))
        if dry:
            continue
        github_request("POST", f"issues/{number}/comments",
                       json_body={"body": PUBLISHED_NOTE if kind == "published" else EXPIRED_NOTE})
        if kind == "expired":
            github_request("POST", f"issues/{number}/labels", json_body={"labels": [EXPIRED_LABEL]})
        github_request("PATCH", f"issues/{number}",
                       json_body={"state": "closed", "state_reason": "completed" if kind == "published" else "not_planned"})
    print(f"Review issues tidied: {len(actions)} closed, {len(issues) - len(actions)} still open")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
