"""Owner-only review revisions; new video -> new Gmail -> new approval Issue.

Old approved bytes are never modified. No Instagram API calls are made here.
Whitelisted style feedback is stored for future proposals after successful email.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
from email.utils import make_msgid

from .creative import (
    PROFILE_PATH, apply_commands, interpret_revision, load_profile,
    validate_profile,
)
from .clip_review import parse_replace
from .main import process
from .review import (
    create_review, decode_issue_data, github_request, prepare_delivery, send_review_email,
)


BLOCKED_PATH = Path(__file__).resolve().parent.parent / "data" / "blocked-clips.json"


def block_clips(ids: list[str], old: dict, issue_number: int) -> None:
    """Clips the owner replaced are rejected for good (data/blocked-clips.json)."""
    from datetime import date
    from . import stylegate
    doc = json.loads(BLOCKED_PATH.read_text(encoding="utf-8")) if BLOCKED_PATH.is_file() else {}
    clips = doc.setdefault("clips", {})
    titles = {str(s.get("id")): str(s.get("title") or s.get("motif") or "")[:60]
              for s in old.get("footage_sources") or []}
    for cid in ids:
        clips.setdefault(cid, f"Review #{issue_number}: replaced by the owner via mail "
                              f"({titles.get(cid) or 'clip'}, {date.today().isoformat()})")
    BLOCKED_PATH.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    stylegate._BLOCKED_CLIPS = None  # reload for this run


def prepare_replacement(old: dict, ids: list[str], issue_number: int) -> Path:
    """`/revise replace n,m`: same song, director and theme; the chosen clips are blocked,
    the other clips of the Reel are preferred. Returns the metadata file to deliver
    (variant B stays variant B)."""
    if (old.get("reel_facts") or {}).get("director") == "the_blaze":
        raise ValueError("The Blaze has been removed; no replacement videos can be produced")
    block_clips(ids, old, issue_number)
    try:  # owner, 10 Dec: learn from the replaced clips (look-alikes, motifs)
        from . import replaced
        replaced.record(old, ids, issue_number)
    except Exception as exc:
        print("Replaced clips not recorded:", type(exc).__name__)
    facts = old.get("reel_facts") or {}
    kept = [str(s.get("id")) for s in old.get("footage_sources") or []
            if s.get("used", True) and s.get("id") and str(s.get("id")) not in ids]
    os.environ["CARLECOOL_PREFER_CLIPS"] = ",".join(kept)
    os.environ["CARLECOOL_REPLACED_CLIPS"] = ",".join(ids)
    if facts.get("director"):
        os.environ["CARLECOOL_DIRECTORS"] = str(facts["director"])
    session = (facts.get("sport_references") or {}).get("session")
    if session:
        os.environ["CARLECOOL_SPORT_SESSION"] = session
    if facts.get("theme"):
        os.environ["CARLECOOL_THEME"] = str(facts["theme"])
    print(f"Replace revision: {len(ids)} clips blocked, {len(kept)} kept; "
          f"director {facts.get('director')}, theme {facts.get('theme')}")
    if (facts.get("trend_variant") or old.get("trend_variant")) == "B":
        os.environ["CARLECOOL_TRENDS"] = "true"  # render the trend version again
        return Path("output/variant_b/reel_metadata.json")
    return Path("output/reel_metadata.json")


def keep_to_project(old: dict, issue_number: int) -> None:
    """Refused before anything is changed when the Reel does not belong to the active project. A BLUR CLUB Reel stays
    one in every mode: same director, theme, variant and ending."""
    from . import project
    facts = old.get("reel_facts") or {}
    why = project.locked(old.get("track_id"), facts.get("theme"))
    if why:
        github_request("POST", f"issues/{issue_number}/comments", json_body={"body": "⏸️ Keine Überarbeitung. " + why})
        raise project.ProjectLocked(why)
    if facts.get("theme") == project.EP:
        os.environ.update(CARLECOOL_STYLE=project.DIRECTOR, CARLECOOL_THEME=project.EP,
                          CARLECOOL_VARIANT=str((facts.get("ep") or {}).get("variant") or ""),
                          CARLECOOL_ENDING=str((facts.get("ep") or {}).get("ending") or "plain"))


def require_owner():
    # Workflow enforces the same condition at dispatch, but verify independently.
    if (not os.getenv("GITHUB_ACTIONS") == "true"
            or os.getenv("GITHUB_ACTOR") != os.getenv("GITHUB_REPOSITORY_OWNER")
            or not os.getenv("GITHUB_REPOSITORY_OWNER")):
        raise RuntimeError("Only the repository owner can request a Reel revision")


def revise(issue_number: int, command: str) -> str:
    require_owner()
    if not 0 < issue_number < 1_000_000_000:
        raise ValueError("Invalid review issue number")
    replacing = command.strip().startswith("/revise replace ")
    instructions = [] if replacing else interpret_revision(command)
    issue = github_request("GET", f"issues/{issue_number}")
    if issue.get("state") != "open":
        raise ValueError("Review issue is already closed")
    labels = [item.get("name") for item in issue.get("labels", [])]
    if "carlecool-review" not in labels:
        raise ValueError("This is not a current CarleCool review issue")
    old = decode_issue_data(issue.get("body", ""))
    keep_to_project(old, issue_number)
    rejected_ids = parse_replace(command, old) if replacing else []
    revision = int(old.get("revision_number", 0)) + 1
    if revision > 5:
        raise ValueError("Maximum five revisions per original proposal; use /reject")
    old_profile = old.get("creative_profile") or load_profile()
    profile = apply_commands(old_profile, instructions)
    profile["revision"] = revision
    profile = validate_profile(profile)
    # Temporarily remove approval label to invalidate /approve while rendering.
    inactive_labels = [label for label in labels if label != "carlecool-review"]
    github_request("PATCH", f"issues/{issue_number}",
                   json_body={"labels": inactive_labels})
    new_issue = None
    delivered = False
    try:
        meta_path = Path("output/reel_metadata.json")
        if replacing:
            meta_path = prepare_replacement(old, rejected_ids, issue_number)
        # Reuse the identical track, but pick new clips and render with revised intent.
        process(publish=False, track_id=str(old["track_id"]), creative_profile=profile)
        if replacing and not meta_path.is_file():
            meta_path = Path("output/reel_metadata.json")
        metadata = json.loads(meta_path.read_text(encoding="utf-8"))
        if replacing:
            left = sorted(set(rejected_ids) & set(metadata.get("video_ids") or []))
            if left:
                raise RuntimeError(f"Rejected clips are still in the new Reel: {left}")
        metadata = prepare_delivery(metadata, int(os.environ["GITHUB_RUN_ID"]), meta_path)
        message_id = make_msgid(domain="carlecool.invalid")
        new_issue = create_review(
            metadata, run_id=int(os.environ["GITHUB_RUN_ID"]),
            token=os.environ["GH_TOKEN"], repo=os.environ["GITHUB_REPOSITORY"],
            mail_message_id=message_id,
        )
        if not send_review_email(
            new_issue["html_url"], metadata, Path(metadata["output"]),
            message_id=message_id, run_id=int(os.environ["GITHUB_RUN_ID"]),
        ):
            raise RuntimeError("Revised Gmail preview could not be delivered")
        delivered = True
        github_request("PATCH", f"issues/{issue_number}",
                       json_body={"state": "closed"})
        github_request("POST", f"issues/{issue_number}/comments", json_body={
            "body": ("🎬 Neu gemacht ohne die ausgewählten Bilder: " if replacing else "🎬 Überarbeitung erstellt: ")
                    + new_issue["html_url"]
                    + "\nDie alte Freigabe wurde deaktiviert."
        })
    except Exception:
        if new_issue and not delivered:
            try:
                github_request("PATCH", f"issues/{new_issue['number']}",
                               json_body={"state": "closed"})
            except Exception:
                pass
        if not delivered:
            # Reopen the original approval for another attempt only if no new
            # Gmail original has been sent to the owner.
            try:
                github_request("PATCH", f"issues/{issue_number}",
                               json_body={"labels": labels})
            except Exception:
                pass
        raise

    # Revisions help avoid reused footage but do not count as a new daily song.
    try:
        from .history import record_preview_delivery
        record_preview_delivery(
            metadata, run_id=int(os.environ["GITHUB_RUN_ID"]), kind="revision",
            token=os.environ["GH_TOKEN"], repo=os.environ["GITHUB_REPOSITORY"],
        )
        from .review import _remember_licences
        _remember_licences(metadata, int(os.environ["GITHUB_RUN_ID"]))
    except Exception as exc:
        # The private original was already sent and the new approval is valid.
        # Do not re-email or reactivate the old issue after a history failure.
        print("Warning: revised preview sent, but history was not stored:",
              type(exc).__name__)

    # "Feedback memory": learn explicit, interpreted choices for next Reels.
    # The profile file contains only public style weights, never secrets/media.
    profile["revision"] = 0
    # A style choice (/revise stil rubin) is remembered for THIS SONG (data/song-styles.json);
    # other songs keep following cover and music.
    from .creative import STYLE_COMMANDS
    from . import songstyle
    chosen = [STYLE_COMMANDS[c] for c in instructions if c in STYLE_COMMANDS]
    if chosen:
        songstyle.remember(str(old["track_id"]), chosen[-1])
        print(f"Style for this song remembered: {chosen[-1]}")
    profile["style"] = "auto"
    # Explicit owner revision after successful delivery is the only signal.
    from .project import learned
    from .quality_learning import PATH as LEARN_PATH, load as load_learning, observe
    updated_learning = observe(load_learning(), instructions)
    profile_file, learn_file = learned(PROFILE_PATH, write=True), learned(LEARN_PATH, write=True)
    learn_file.parent.mkdir(parents=True, exist_ok=True)
    learn_file.write_text(json.dumps(updated_learning, indent=2) + "\n", encoding="utf-8")
    profile_file.parent.mkdir(parents=True, exist_ok=True)
    profile_file.write_text(json.dumps(profile, indent=2, ensure_ascii=False) + "\n",
                            encoding="utf-8")
    try:
        subprocess.run(["git", "config", "user.name", "CarleCool Creative Bot"], check=True)
        subprocess.run(["git", "config", "user.email",
                        "41898282+github-actions[bot]@users.noreply.github.com"], check=True)
        to_add = [str(profile_file), str(learn_file)]
        if songstyle.PATH.is_file():
            to_add.append(str(songstyle.PATH))
        if rejected_ids:
            to_add.append(str(BLOCKED_PATH))
            from . import replaced
            if replaced.file_now().is_file():
                to_add.append(str(replaced.file_now()))
        subprocess.run(["git", "add", *to_add], check=True)
        changes = subprocess.run(["git", "diff", "--cached", "--quiet"])
        if changes.returncode:
            subprocess.run(["git", "commit", "-m",
                            "creative: remember owner feedback for future Reels [skip ci]"], check=True)
            # Other commits (preview history) may have landed meanwhile.
            subprocess.run(["git", "pull", "--rebase", "--autostash", "origin", "main"], check=True)
            subprocess.run(["git", "push", "origin", "HEAD:main"], check=True)
    except subprocess.SubprocessError:
        print("Warning: New review email succeeded, but style memory was not persisted")
    print("New reviewed revision email sent; approval:", new_issue["html_url"])
    return new_issue["html_url"]


def main():
    issue = int(os.environ["REVIEW_ISSUE"])
    instruction = os.environ.get("REVISE_COMMAND", "")
    revise(issue, instruction)


if __name__ == "__main__":
    main()
