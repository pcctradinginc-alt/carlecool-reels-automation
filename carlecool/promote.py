"""A private test video the owner likes comes for approval as it is: the same file, never a new render.

Owner, 31 Dec: "Das letzte Testvideo war super, kannst du mir das nochmals zur Freigabe schicken?" A test mail has no
approval button, and a trial from another branch must never get one: its code is not on main yet. So:

1. On the branch of the trial only a private copy of the master is kept (its Actions cache cannot be read from main).
2. On main, once the code of the trial is there, the same file goes through the same delivery as every other Reel:
   checklist, approval issue bound to its SHA-256, private mail with buttons. Nothing is published from here.

The file is identified three times: by the history on main (written when the test mail went out), by the private mail in
the owner's own mailbox and by its own SHA-256. One mismatch stops everything.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil

from . import mailstore, masterstore, review

MAIN = "refs/heads/main"


def recorded(run_id: int) -> dict:
    """What main knows about this test video."""
    item = review.github_request("GET", "contents/data/preview-history.json?ref=main")
    found = [r for r in json.loads(review.contents_bytes(item))["previews"] if r.get("run_id") == run_id and r.get("kind") == "test"]
    if len(found) != 1 or not re.fullmatch(r"[0-9a-f]{64}", str(found[0].get("sha256"))):
        raise RuntimeError("No private test video of this run is on record")
    return found[0]


def master(run_id: int, sha256: str) -> Path:
    """The full-quality file of the trial, exactly as it was rendered."""
    path = Path("masters") / str(run_id) / f"{sha256}.mp4"
    if not path.is_file():
        raise RuntimeError("The master of this test video is not stored any more")
    if masterstore._sha256(path) != sha256:
        raise RuntimeError("SHA-256 mismatch: the stored file is not the test video")
    return path


def code_is_on_main(run_id: int) -> None:
    run = review.github_request("GET", f"actions/runs/{run_id}")
    if run.get("conclusion") != "success" or not str(run.get("path", "")).startswith(".github/workflows/daily-reel.yml"):
        raise RuntimeError("Not a successful trial of the Reel workflow")
    state = review.github_request("GET", f"compare/{run['head_sha']}...main").get("status")
    if state not in ("ahead", "identical"):
        raise RuntimeError("The code this test video was made with is not on main yet")


def never_sent(sha256: str) -> None:
    """One file, one approval."""
    for page in range(1, 11):
        issues = review.github_request("GET", f"issues?labels=carlecool-review&state=all&per_page=100&page={page}")
        for issue in issues:
            try:
                known = review.decode_issue_data(issue.get("body") or "")["sha256"]
            except ValueError:
                continue
            if known == sha256:
                raise RuntimeError(f"This video already came for approval: issue {issue['number']}")
        if len(issues) < 100:
            return


def deliver(run_id: int, entry: dict, video: Path) -> None:
    if os.getenv("GITHUB_REF") != MAIN:
        raise RuntimeError("Only main sends videos for approval")
    code_is_on_main(run_id)
    never_sent(entry["sha256"])
    metadata = mailstore.fetch_test_from_sent(run_id, entry["sha256"])
    if str(metadata.get("track_id")) != str(entry["track_id"]):
        raise RuntimeError("The test mail belongs to another song")
    for old in ("master_storage", "preview_sha256"):        # both are made anew for this delivery
        metadata.pop(old, None)
    target = Path(metadata["output"])
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(video, target)
    path = Path("output/reel_metadata.json")
    path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    review.deliver(path)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("run", type=int, help="run id of the private test video")
    parser.add_argument("--check", action="store_true", help="only make sure the stored file is that video")
    args = parser.parse_args(argv)
    entry = recorded(args.run)
    video = master(args.run, entry["sha256"])
    print("The stored file is the test video of run", args.run)
    if not args.check:
        deliver(args.run, entry, video)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
