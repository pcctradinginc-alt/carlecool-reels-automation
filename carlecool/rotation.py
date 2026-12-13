"""Regular production schedule of the Creative Director System V2 (owner brief, 13 Dec 2026).

Exactly three regular Reels per Berlin calendar day, at 05:17, 12:17 and 17:17 Europe/Berlin (owner, 13 Dec 2026)
(summer and winter time through zoneinfo). Each slot has exactly one Creative Director, taken
from a continuous rotation over four directors that never resets at midnight:

    day 1: dexter_navy, woodkid, anthony_mandler      day 3: anthony_mandler, the_blaze, dexter_navy
    day 2: the_blaze, dexter_navy, woodkid            day 4: woodkid, anthony_mandler, the_blaze

The director of a slot is a pure function of (Berlin date, slot number): slot index
n = (date - EPOCH).days * 3 + (slot - 1), director = ORDER[n % 4]. A failed or late slot
therefore keeps its director on every retry, and after four complete days every director
has made exactly three Reels. The music never overrides this assignment.

Journal keys (data/production/<key>.json, see production_journal.py): slot 1 = "<date>",
slot 2 = "<date>-2", slot 3 = "<date>-3".

A slot is *due* once its start time has passed in Berlin. Late GitHub schedules and the
recovery runs take the earliest due slot of the day that has no confirmed delivery; a run
before 05:17 or with every due slot delivered does nothing. At most three regular
deliveries per Berlin day, never one for the next day.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
import json
import os
from pathlib import Path
from zoneinfo import ZoneInfo

BERLIN = ZoneInfo("Europe/Berlin")
ORDER = ("dexter_navy", "woodkid", "anthony_mandler", "the_blaze")
SLOT_TIMES = (time(5, 17), time(12, 17), time(17, 17))
DAILY_REELS = len(SLOT_TIMES)
CONFIG = Path(__file__).resolve().parent.parent / "data" / "rotation.json"
DEFAULT_EPOCH = date(2026, 12, 14)  # "day 1" of the rotation (first full day after the switch)


def epoch() -> date:
    """Day 1 of the rotation (data/rotation.json "epoch"); changing it shifts the whole plan."""
    try:
        raw = json.loads(CONFIG.read_text(encoding="utf-8")).get("epoch")
        return date.fromisoformat(str(raw)) if raw else DEFAULT_EPOCH
    except (OSError, ValueError):
        return DEFAULT_EPOCH


@dataclass(frozen=True)
class Slot:
    day: date          # Berlin calendar day
    number: int        # 1, 2, 3
    director: str

    @property
    def key(self) -> str:
        return self.day.isoformat() if self.number == 1 else f"{self.day.isoformat()}-{self.number}"

    @property
    def starts(self) -> datetime:
        return datetime.combine(self.day, SLOT_TIMES[self.number - 1], tzinfo=BERLIN)

    @property
    def index(self) -> int:
        return slot_index(self.day, self.number)

    def as_dict(self) -> dict:
        return {"key": self.key, "day": self.day.isoformat(), "slot": self.number,
                "time": SLOT_TIMES[self.number - 1].strftime("%H:%M"), "director": self.director,
                "rotation_index": self.index, "epoch": epoch().isoformat()}


def slot_index(day: date, number: int) -> int:
    if not 1 <= int(number) <= DAILY_REELS:
        raise ValueError("invalid slot number")
    return (day - epoch()).days * DAILY_REELS + (int(number) - 1)


def director_for(day: date, number: int) -> str:
    """Director of one slot (negative indexes before the epoch rotate backwards consistently)."""
    return ORDER[slot_index(day, number) % len(ORDER)]


def slots(day: date) -> list[Slot]:
    return [Slot(day, n, director_for(day, n)) for n in range(1, DAILY_REELS + 1)]


def parse_key(key: str) -> Slot:
    """'2026-12-14' / '2026-12-14-2' / '2026-12-14-3' → Slot."""
    key = str(key)
    base, rest = key[:10], key[11:]
    day = date.fromisoformat(base)
    if len(key) == 10:
        number = 1
    elif len(key) == 12 and key[10] == "-" and rest.isdigit():
        number = int(rest)
    else:
        raise ValueError("invalid slot key")
    if not 1 <= number <= DAILY_REELS:
        raise ValueError("invalid slot key")
    return Slot(day, number, director_for(day, number))


def now_berlin(now: datetime | None = None) -> datetime:
    now = now or datetime.now(BERLIN)
    if now.tzinfo is None:
        raise ValueError("timezone-aware time required")
    return now.astimezone(BERLIN)


def due_slots(now: datetime | None = None) -> list[Slot]:
    """Slots of the current Berlin day whose start time has passed (oldest first)."""
    now = now_berlin(now)
    if now.date() < epoch():  # before day 1 nothing is due (no Reel from a back-computed rotation)
        return []
    return [s for s in slots(now.date()) if s.starts <= now]


UNCERTAIN: list[str] = []  # slots of this guard run whose delivery state is unclear
MAX_ATTEMPTS = 3  # failed attempts after which a slot only runs when no other slot is open


def next_open_slot(delivered, now: datetime | None = None, attempts=None) -> Slot | None:
    """The due slot of today to make now; None = nothing to do.
    `delivered(key) -> bool` asks the production journal (raises when uncertain);
    `attempts(key) -> int` (optional) how often the slot was already tried.

    Slots are isolated from each other (P0, 13 Dec):
      * an uncertain slot (mail possibly sent, not found in Gmail Sent) or one whose journal
        cannot be read is skipped and reported — never retried, it could send a second mail —
        and the other slots of the day go on;
      * a slot that already failed does not hold up the others: never-tried due slots come
        first, then failed ones (fewest attempts first), and a slot with MAX_ATTEMPTS failed
        attempts only when no other slot is open."""
    UNCERTAIN.clear()
    fresh, retry = [], []
    for slot in due_slots(now):
        try:
            done = delivered(slot.key)
        except Exception as exc:  # this slot only; the next slot is checked on its own
            UNCERTAIN.append(f"{slot.key}: {type(exc).__name__}: {exc}"[:300])
            continue
        if done:
            continue
        tried = 0
        if attempts is not None:
            try:
                tried = int(attempts(slot.key) or 0)
            except Exception:
                tried = 0
        (retry if tried else fresh).append((tried, slot))
    if fresh:
        return fresh[0][1]
    if retry:
        retry.sort(key=lambda x: (x[0] >= MAX_ATTEMPTS, x[0], x[1].number))
        return retry[0][1]
    return None


def plan(start: date, days: int) -> list[Slot]:
    """The rotation for `days` Berlin days from `start` (reports and tests)."""
    return [s for d in range(days) for s in slots(start + timedelta(days=d))]


def guard_output(now: datetime | None = None, delivered=None) -> dict:
    """What the daily workflow's guard job needs: the slot to make now, or skip."""
    tried = None
    if delivered is None:
        from .production_journal import attempts as tried
        from .production_journal import check as delivered
    slot = next_open_slot(delivered, now, tried)
    if slot is None:
        due = due_slots(now)
        today = now_berlin(now).date()
        why = (f"rotation starts {epoch().isoformat()}" if today < epoch() else
               "before the first slot (05:17 Berlin)" if not due else
               f"all {len(due)} due slots delivered or awaiting reconciliation")
        return {"skip": True, "reason": why, "uncertain": list(UNCERTAIN)}
    return {"skip": False, **slot.as_dict(), "uncertain": list(UNCERTAIN)}


def ignored_overrides() -> list[str]:
    """Repository variables that would contradict the fixed rotation of a scheduled run."""
    out = []
    for name in ("CARLECOOL_DIRECTORS", "CARLECOOL_STYLE", "CARLECOOL_THEME", "CARLECOOL_SONG"):
        if os.getenv("REPO_" + name, "").strip():
            out.append(name)
    return out


def main(argv: list[str]) -> int:
    """`python -m carlecool.rotation guard` → GitHub output lines; `plan <date> <days>` → table."""
    if len(argv) >= 2 and argv[1] == "guard":
        out = guard_output()
        for item in out.get("uncertain") or ():
            # visible in the run summary: the owner reconciles this slot by hand (no resend)
            print(f"::error::Delivery of slot {item} — skipped, manual reconciliation needed", flush=True)
        for name in ignored_overrides():
            print(f"::warning::Repository variable {name} is ignored by the scheduled rotation", flush=True)
        lines = [f"skip={'true' if out['skip'] else 'false'}"]
        if out["skip"]:
            print("No regular Reel now:", out["reason"])
        else:
            print(f"Regular slot {out['key']} ({out['time']} Berlin): director {out['director']}"
                  f" (rotation index {out['rotation_index']})")
            lines += [f"date={out['key']}", f"style={out['director']}", f"slot={out['slot']}"]
        target = os.getenv("GITHUB_OUTPUT")
        if target:
            with open(target, "a", encoding="utf-8") as stream:
                stream.write("\n".join(lines) + "\n")
        else:
            print("\n".join(lines))
        return 0
    if len(argv) == 4 and argv[1] == "plan":
        for s in plan(date.fromisoformat(argv[2]), int(argv[3])):
            print(s.key.ljust(13), SLOT_TIMES[s.number - 1].strftime("%H:%M"), s.director)
        return 0
    print("usage: python -m carlecool.rotation guard | plan <YYYY-MM-DD> <days>")
    return 2


if __name__ == "__main__":
    import sys
    raise SystemExit(main(sys.argv))
