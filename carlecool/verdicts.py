"""Owner verdicts from the review mail (27 Nov: "Button: Schlechter als das letzte Video …
diese Info direkt an das Repo zurückgeben, anstelle von: nicht veröffentlichen und löschen").

The mail's former "discard" button now reads "Schlechter als das letzte Video – nicht
veröffentlichen". It still uses the existing signed link and worker (choice "discard" →
`/reject`), so nothing about the approval security changes. The reject workflow closes
the issue as before AND records the comparative verdict here:

    data/owner-verdicts.json: {"verdicts": [{"issue": 82, "verdict": "worse_than_previous",
                                             "previous": 73, "at": "…"}]}

"previous" = the newest earlier review issue. These verdicts calibrate the critic and the
pipeline comparison (docs/validation.md); decisions.py still counts the Reel as discarded.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys

PATH = Path("data/owner-verdicts.json")
VERDICTS = ("worse_than_previous",)
REASONS = {"sync": "picture_and_sound", "footage": "footage_or_theme"}  # owner, 10 Dec


def _contents_bytes(item, **kw):  # >1 MB files (review.contents_bytes); defined before any __main__ use
    from .review import contents_bytes
    return contents_bytes(item, **kw)


def load(path: Path = PATH) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {"verdicts": []}
    except (OSError, ValueError):
        return {"verdicts": []}


def add(data: dict, issue: int, verdict: str, previous: int | None) -> dict:
    if verdict not in VERDICTS:
        raise ValueError("unknown verdict")
    items = [v for v in data.get("verdicts") or [] if v.get("issue") != issue]
    items.append({"issue": int(issue), "verdict": verdict, "previous": previous,
                  "at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    return dict(data, version=1, verdicts=sorted(items, key=lambda v: v["issue"]))


PLATFORMS = {"/publish tiktok": "tiktok", "/publish instagram": "instagram", "/publish both": "both",
             "/publish": "instagram", "/approve": "instagram"}


def add_choice(data: dict, issue: int, payload: dict, platform: str) -> dict | None:
    """Owner, 28 Nov: which variant of a pair was published where = feedback "with or
    without trend". Only for Reels of a trend pair; None otherwise."""
    facts = payload.get("reel_facts") or {}
    variant = facts.get("trend_variant") or payload.get("trend_variant")
    if variant not in ("A", "B"):
        return None
    choices = [c for c in data.get("trend_choices") or []
               if not (c.get("issue") == issue and c.get("platform") == platform)]
    choices.append({"issue": int(issue), "run": payload.get("run_id"), "variant": variant,
                    "with_trend": variant == "B", "trend": facts.get("trend_pair") or facts.get("trend_id"),
                    "platform": platform, "director": facts.get("director"), "theme": facts.get("theme"),
                    "at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    return dict(data, version=1, trend_choices=choices)


def trend_preference(data: dict) -> dict:
    """{"with": n, "without": n} over all published pair choices."""
    out = {"with": 0, "without": 0}
    for c in data.get("trend_choices") or []:
        out["with" if c.get("with_trend") else "without"] += 1
    return out


def _issue_payload(issue: int) -> dict:
    from .review import decode_issue_data, github_request
    try:
        return decode_issue_data(github_request("GET", f"issues/{int(issue)}")["body"]) or {}
    except Exception:
        return {}


def previous_issue(issue: int, request=None) -> int | None:
    """Newest review issue created before this one."""
    if request is None:
        from .review import github_request as request
    items = request("GET", "issues?labels=carlecool-review&state=all&per_page=50&sort=created&direction=desc") or []
    earlier = [int(i["number"]) for i in items if "pull_request" not in i and int(i["number"]) < int(issue)]
    return max(earlier) if earlier else None


def _load_main() -> dict:
    from .review import github_request
    import base64
    try:
        item = github_request("GET", f"contents/{PATH.as_posix()}?ref=main")
        return json.loads(_contents_bytes(item).decode("utf-8"))
    except Exception:
        return load()


def main(argv: list[str]) -> int:
    """`python -m carlecool.verdicts worse <issue>` (approve-reel workflow, reject job) and
    `python -m carlecool.verdicts choice <issue> "<publish command>"` (publish job)."""
    from .performance import commit_json
    if len(argv) == 4 and argv[1] == "choice" and argv[2].isdigit():
        issue = int(argv[2])
        platform = PLATFORMS.get(argv[3].strip())
        if platform is None:
            print("unknown publish command; no choice recorded")
            return 0
        data = add_choice(_load_main(), issue, _issue_payload(issue), platform)
        if data is None:
            print(f"#{issue} is not part of a trend pair; nothing to record")
            return 0
        PATH.parent.mkdir(parents=True, exist_ok=True)
        PATH.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
        last = data["trend_choices"][-1]
        if os.getenv("GITHUB_ACTIONS") == "true":
            commit_json(PATH, f"verdicts: #{issue} variant {last['variant']} on {platform} [skip ci]")
        print(f"Choice recorded: #{issue} variant {last['variant']} "
              f"({'with' if last['with_trend'] else 'without'} trend) on {platform}; "
              f"so far {trend_preference(data)}")
        return 0
    if len(argv) not in (3, 4) or argv[1] != "worse" or not argv[2].isdigit():
        print("usage: python -m carlecool.verdicts worse <issue> [sync|footage] | choice <issue> <command>")
        return 2
    issue = int(argv[2])
    reason = REASONS.get(argv[3].strip().lower()) if len(argv) == 4 else None
    data = add(_load_main(), issue, "worse_than_previous", previous_issue(issue))
    if reason:
        data["verdicts"] = [dict(v, reason=reason) if v["issue"] == issue else v for v in data["verdicts"]]
    variant = ((_issue_payload(issue).get("reel_facts") or {}).get("trend_variant"))
    if variant:
        data["verdicts"] = [dict(v, variant=variant) if v["issue"] == issue else v for v in data["verdicts"]]
    PATH.parent.mkdir(parents=True, exist_ok=True)
    PATH.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    if os.getenv("GITHUB_ACTIONS") == "true":
        commit_json(PATH, f"verdicts: #{issue} worse than the previous Reel [skip ci]")
    print(f"Verdict recorded: #{issue} worse than #{data['verdicts'][-1]['previous']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

