"""Daily delivery journal using existing GitHub contents API; no new paid service.

SMTP is not transactional. An ambiguous delivery must be reconciled against Sent,
never blindly retried. Only non-secret identifiers are persisted.

Creative Director System V2 (13 Dec 2026): date-specific regular slots per Berlin day
(carlecool/rotation.py). Before a regular Reel is rendered its slot is RESERVED with the
director of the rotation, the run id and an attempt counter; the theme, song and song part
are added as soon as they are chosen (`note`). A failed attempt is marked FAILED and keeps
its director, so a retry (late schedule or recovery run) makes the same director's Reel.
States: RESERVED / FAILED (open) → SENDING (mail on its way, reconciled against Gmail Sent)
→ EMAIL_SENT (the only state that counts as a delivery). Every write is a compare-and-swap
on the file's blob sha: two parallel runs can never both own a slot.
"""
import base64
import json
import os
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import requests

def _contents_bytes(item, **kw):  # >1 MB files (review.contents_bytes); defined before any __main__ use
    from .review import contents_bytes
    return contents_bytes(item, **kw)


def day():
    return datetime.now(ZoneInfo("Europe/Berlin")).date().isoformat()

OPEN = ("RESERVED", "FAILED")


def slots(date):
    """Journal keys for the daily Berlin delivery slots."""
    from . import rotation
    return [slot.key for slot in rotation.slots(datetime.fromisoformat(date).date())]


def path_for(date):
    base, _, slot = date[:10], None, date[11:]
    if (len(date) not in (10, 12) or datetime.strptime(base, "%Y-%m-%d").date().isoformat() != base
            or (len(date) == 12 and (date[10] != "-" or not slot.isdigit() or not 2 <= int(slot) <= 9))):
        raise ValueError("invalid production date")
    return "data/production/" + date + ".json"


def free_slot(date):
    """First journal key of the day without a confirmed delivery; None = day is full."""
    for key in slots(date):
        if not check(key):
            return key
    return None

def read(date):
    from .review import github_request
    try:
        item = github_request("GET", "contents/" + path_for(date) + "?ref=main")
    except requests.HTTPError as exc:
        if exc.response is not None and exc.response.status_code == 404:
            return None, None
        raise
    return json.loads(_contents_bytes(item)), item["sha"]

def write(date, record, sha, message=None):
    from .review import github_request
    payload = {"message": message or ("production journal " + date),
               "content": base64.b64encode(json.dumps(record, sort_keys=True).encode()).decode(),
               "branch": "main"}
    if sha:
        payload["sha"] = sha
    github_request("PUT", "contents/" + path_for(date), json_body=payload)

def sent_exists(record):
    """Read-only exact Message-ID, run and digest check. Unknown => raise."""
    import imaplib
    from email import policy
    from email.parser import BytesParser
    from email.utils import parseaddr
    from .mailstore import _sent_mailbox
    import re
    message_id = record["message_id"]
    if not re.fullmatch(r"<[A-Za-z0-9_.@-]{6,200}>", message_id):
        raise ValueError("invalid journal message id")
    with imaplib.IMAP4_SSL("imap.gmail.com", 993, timeout=45) as conn:
        conn.login(os.environ["GMAIL_ADDRESS"], os.environ["GMAIL_APP_PASSWORD"].replace(" ", ""))
        if conn.select(_sent_mailbox(conn), readonly=True)[0] != "OK":
            raise RuntimeError("Sent mailbox unavailable")
        typ, ids = conn.search(None, "X-GM-RAW", '"rfc822msgid:' + message_id + '"')
        if typ != "OK":
            raise RuntimeError("Sent search failed")
        matches = ids[0].split() if ids else []
        if not matches:
            return False
        if len(matches) != 1:
            raise RuntimeError("ambiguous Sent match")
        typ, items = conn.fetch(matches[0], "(BODY.PEEK[HEADER])")
        raw = next((x[1] for x in items if isinstance(x, tuple)), None)
        if typ != "OK" or not raw:
            raise RuntimeError("Sent header unavailable")
        msg = BytesParser(policy=policy.default).parsebytes(raw)
        if (msg.get("Message-ID") != message_id or
            parseaddr(msg.get("From", ""))[1].lower() != os.environ["GMAIL_ADDRESS"].lower() or
            msg.get("X-CarleCool-Run-ID") != str(record["run_id"]) or
            re.sub(r"\s+", "", str(msg.get("X-CarleCool-SHA256", ""))) != record["sha256"]):
            raise RuntimeError("Sent identity mismatch")
        return True

def check(date):
    record, sha = read(date)
    if not record:
        return False
    if record["status"] == "EMAIL_SENT":
        return True
    if record["status"] in OPEN:
        return False
    if record["status"] == "SENDING":
        if sent_exists(record):
            record["status"] = "EMAIL_SENT"
            write(date, record, sha)
            return True
        raise RuntimeError("Delivery uncertain; manual reconciliation required; no duplicate send")
    raise RuntimeError("Unknown journal state")

def _now():
    return datetime.now(timezone.utc).isoformat()


def attempts(date) -> int:
    """How often the slot was reserved (0 = never tried); the guard tries fresh slots first."""
    return tries(read(date)[0])


def of_another_project(record) -> bool:
    """An open slot last tried before the project mode was changed: it starts afresh."""
    from . import project
    return bool(record) and record.get("status") in OPEN and record.get("project", project.REGULAR) != project.mode()


def tries(record) -> int:
    return 0 if of_another_project(record) else int((record or {}).get("attempts") or 0)


def reserve(date, director, run_id, slot=None):
    """Reserve a regular slot for this run before anything is rendered. Returns the record.
    The director is fixed by the rotation; a reservation for another director is refused."""
    record, sha = read(date)
    if record and record.get("status") == "EMAIL_SENT":
        raise RuntimeError(f"slot {date} already delivered; nothing to do")
    if record and record.get("status") == "SENDING":
        if check(date):  # reconciles against Gmail Sent; raises when uncertain
            raise RuntimeError(f"slot {date} already delivered; nothing to do")
        record, sha = read(date)
    from . import project
    now = project.mode()
    if of_another_project(record):      # nothing of this slot was mailed; what was tried stays noted
        record = {"events": (list(record.get("events") or []) + [
            {"at": _now(), "run_id": run_id, "project": {"from": record.get("project", project.REGULAR), "to": now},
             "director": record.get("director"), "decisions": record.get("decisions")}])[-20:]}
    if record and record.get("director") and record["director"] != director:
        raise RuntimeError(f"slot {date} belongs to {record['director']}, not {director}")
    if record and record.get("status") not in (None, *OPEN):
        raise RuntimeError("Unknown journal state")
    record = dict(record or {}, status="RESERVED", director=director, slot=slot or record and record.get("slot"),
                  run_id=run_id, reserved_at=_now(),
                  attempts=int((record or {}).get("attempts") or 0) + 1,
                  **({"project": now} if now != project.REGULAR else {}))
    record.setdefault("first_reserved_at", record["reserved_at"])
    write(date, record, sha, f"production journal {date}: reserve {director} (attempt {record['attempts']})")
    return record


def note(date, run_id, **fields):
    """Add decisions of the owning run (theme, theme switch, song, song part ...) to the slot."""
    record, sha = read(date)
    if not record or record.get("run_id") != run_id or record.get("status") not in OPEN:
        raise RuntimeError("production journal ownership mismatch")
    decisions = dict(record.get("decisions") or {})
    # Owner, 14 Dec: every production attempt is stored separately; a new attempt starts with
    # clean top-level decisions (theme, song, Bildwelt of the failed attempt do not leak)
    attempt = fields.pop("attempt", None)
    if attempt is not None:
        attempts = dict(decisions.get("attempts") or {})
        if decisions.get("attempt") != attempt:
            decisions = {"attempts": attempts, "attempt": attempt}
        slot = dict(attempts.get(str(attempt)) or {})
        slot.update({k: v for k, v in fields.items() if k != "events"})
        attempts[str(attempt)] = slot
        decisions["attempts"] = attempts
    for key, value in fields.items():
        if key == "events":
            record["events"] = (list(record.get("events") or []) + list(value))[-20:]
        else:
            decisions[key] = value
    record["decisions"] = decisions
    write(date, record, sha)
    return record


def fail(date, run_id, reason):
    """Mark the owning run's attempt as failed; the slot stays open with its director."""
    record, sha = read(date)
    if not record or record.get("run_id") != run_id or record.get("status") not in OPEN:
        return False
    record["status"] = "FAILED"
    record["events"] = (list(record.get("events") or [])
                        + [{"at": _now(), "run_id": run_id, "failed": str(reason)[:300]}])[-20:]
    write(date, record, sha)
    return True


def begin(date, run_id, message_id, digest):
    if check(date):
        return False
    previous, sha = read(date)
    if previous and previous.get("status") not in OPEN:
        raise RuntimeError("Unknown journal state")
    record = dict(previous or {}, status="SENDING", run_id=run_id, message_id=message_id,
                  sha256=digest, at=_now())
    write(date, record, sha if previous else None)
    return True

def complete(date, run_id):
    record, sha = read(date)
    if not record or record["run_id"] != run_id:
        raise RuntimeError("production journal ownership mismatch")
    record["status"] = "EMAIL_SENT"
    record["sent_at"] = _now()
    write(date, record, sha)



def main(argv):
    """Workflow helpers (regular slots only):
    `reserve <key> <director>`  before the render (fails when the slot is taken or delivered)
    `fail <key> <reason>`       after a failed attempt (the slot keeps its director)."""
    run_id = int(os.environ["GITHUB_RUN_ID"])
    if len(argv) == 4 and argv[1] == "reserve":
        from . import rotation
        slot = rotation.parse_key(argv[2])
        if slot.director != argv[3]:
            raise SystemExit(f"slot {argv[2]} belongs to {slot.director} in the rotation, not {argv[3]}")
        record = reserve(argv[2], argv[3], run_id, slot=slot.number)
        print(f"Slot {argv[2]} reserved for {argv[3]} (attempt {record['attempts']})")
        return 0
    if len(argv) >= 3 and argv[1] == "fail":
        marked = fail(argv[2], run_id, " ".join(argv[3:]) or "run failed")
        print(f"Slot {argv[2]}:", "attempt marked failed; director kept for the retry" if marked
              else "not owned by this run (nothing changed)")
        return 0
    print("usage: python -m carlecool.production_journal reserve <key> <director> | fail <key> <reason>")
    return 2


if __name__ == "__main__":
    import sys
    raise SystemExit(main(sys.argv))
