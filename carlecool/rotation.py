"""Berlin production schedule. Keep the original three slots through 14 Dec 2026.
From 15 Dec sport owns slot four. The four music directors rotate one place
each day across the remaining slots. Retries always resolve to the same director.

Creative Engine V3: from data/rotation.json "v3_from" (unset = not yet active; set it to
the first day after the owner's merge) the FIVE duos of ORDER_V3 share the four free
slots: slot position p on V3 day d gets ORDER_V3[(4·d + p) mod 5]. Four consecutive
positions mod 5 are always four different duos (no repeat on one day); 4·d runs through
every residue mod 5, so over every 5 days each duo has each time slot exactly once and
4 Reels in all (balanced count and time of day).

Project mode (project.py, repository variable CARLECOOL_ACTIVE_PROJECT): "blur_club" gives the day only the slots of
data/rotation.json "blur_club", one Reel per song of the EP; the songs move one slot further each day. "paused" gives it
none. Everything else rests, nothing of it is lost: the rotation counts by date, so back on "regular" it goes on as if
it had never stopped.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
import json
import os
from pathlib import Path
from zoneinfo import ZoneInfo

BERLIN = ZoneInfo("Europe/Berlin")
ORDER = ("dexter_navy", "woodkid", "anthony_mandler", "diamond_visuals")
ORDER_V3 = ("dexter_navy", "woodkid", "anthony_mandler", "diamond_visuals", "visual_sampling")
FIVE_FROM = date(2026, 12, 15)
LEGACY_TIMES = (time(5, 17), time(12, 17), time(17, 17))
SLOT_TIMES = (time(5, 17), time(8, 47), time(12, 17), time(17, 17), time(20, 47))
SPORT_SLOT = 4
DAILY_REELS = len(SLOT_TIMES)
CONFIG = Path(__file__).resolve().parent.parent / "data" / "rotation.json"
DEFAULT_EPOCH = date(2026, 12, 14)  # "day 1" of the rotation (first full day after the switch)


def times_for(day: date) -> tuple[time, ...]:
    return LEGACY_TIMES if day < FIVE_FROM else SLOT_TIMES


def v3_from() -> date | None:
    """First Berlin day of the five-duo rotation (data/rotation.json "v3_from"; None = off)."""
    try:
        raw = json.loads(CONFIG.read_text(encoding="utf-8")).get("v3_from")
        return date.fromisoformat(str(raw)) if raw else None
    except (OSError, ValueError):
        return None


def epoch() -> date:
    """Day 1 of the rotation (data/rotation.json "epoch"); changing it shifts the whole plan."""
    try:
        raw = json.loads(CONFIG.read_text(encoding="utf-8")).get("epoch")
        return date.fromisoformat(str(raw)) if raw else DEFAULT_EPOCH
    except (OSError, ValueError):
        return DEFAULT_EPOCH


def blur_club_day(day: date) -> dict[int, tuple[str, str]]:
    """{slot number: (theme, song)} while the EP is the active project; {} = the normal rotation. A plan that cannot
    be read stops the slot instead of quietly making other Reels."""
    from . import blur_club, project
    if not project.exclusive():
        return {}
    plan = json.loads(CONFIG.read_text(encoding="utf-8"))["blur_club"]
    chapters = list(blur_club.settings()["chapters"].values())
    numbers = [int(n) for n in plan["slots"]]
    if len(numbers) != len(chapters) or not set(numbers) <= set(range(1, len(times_for(day)) + 1)):
        raise ValueError("rotation.json, blur_club: one slot of the day per chapter")
    return {n: (blur_club.THEME, str(chapters[(day.toordinal() + k) % len(chapters)]["track_id"]))
            for k, n in enumerate(sorted(numbers))}


@dataclass(frozen=True)
class Slot:
    day: date          # Berlin calendar day
    number: int        # one-based
    director: str
    theme: str = ""    # only while the EP has the day: the director chooses otherwise
    song: str = ""

    @property
    def key(self) -> str:
        return self.day.isoformat() if self.number == 1 else f"{self.day.isoformat()}-{self.number}"

    @property
    def starts(self) -> datetime:
        return datetime.combine(self.day, times_for(self.day)[self.number - 1], tzinfo=BERLIN)

    @property
    def index(self) -> int:
        return slot_index(self.day, self.number)

    def as_dict(self) -> dict:
        return {"key": self.key, "day": self.day.isoformat(), "slot": self.number,
                "time": times_for(self.day)[self.number - 1].strftime("%H:%M"), "director": self.director,
                "rotation_index": self.index, "epoch": epoch().isoformat(),
                **({"theme": self.theme, "song": self.song} if self.theme else {})}


def slot_index(day: date, number: int) -> int:
    if not 1 <= int(number) <= len(times_for(day)):
        raise ValueError("invalid slot number")
    if day < FIVE_FROM:
        return (day - epoch()).days * len(LEGACY_TIMES) + int(number) - 1
    offset = (FIVE_FROM - epoch()).days * len(LEGACY_TIMES)
    return offset + (day - FIVE_FROM).days * DAILY_REELS + int(number) - 1


def director_for(day: date, number: int) -> str:
    """Director of one slot (negative indexes before the epoch rotate backwards consistently)."""
    index = slot_index(day, number)
    if day < FIVE_FROM:
        return ORDER[index % len(ORDER)]
    if number == SPORT_SLOT:
        return "sport"
    position = number - 1 - int(number > SPORT_SLOT)
    start = v3_from()
    if start is not None and day >= start:
        from . import edit_test
        tested = edit_test.director(day, number)  # one-scene test: both slots of a pair
        if tested:
            return tested
        free = DAILY_REELS - 1
        return ORDER_V3[((day - start).days * free + position) % len(ORDER_V3)]
    return ORDER[((day - FIVE_FROM).days + position) % len(ORDER)]


def _slot(day: date, number: int) -> Slot:
    from . import project
    if project.mode() == project.PAUSED:
        raise project.ProjectLocked(project.locked(None, None))
    ep = blur_club_day(day)
    if not ep:
        return Slot(day, number, director_for(day, number))
    if number not in ep:
        raise ValueError(f"slot {number} rests while BLUR CLUB is the active project")
    return Slot(day, number, "diamond_visuals", *ep[number])


def slots(day: date) -> list[Slot]:
    from . import project
    if project.mode() == project.PAUSED:
        return []
    return [_slot(day, n) for n in blur_club_day(day) or range(1, len(times_for(day)) + 1)]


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
    if not 1 <= number <= len(times_for(day)):
        raise ValueError("invalid slot key")
    return _slot(day, number)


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
        from . import project
        why = ("production is paused" if project.mode() == project.PAUSED else
               f"rotation starts {epoch().isoformat()}" if today < epoch() else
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
                  f" (rotation index {out['rotation_index']})"
                  + (f", {out['theme']}, song {out['song']}" if out.get("theme") else ""))
            lines += [f"date={out['key']}", f"style={out['director']}", f"slot={out['slot']}",
                      f"theme={out.get('theme', '')}", f"song={out.get('song', '')}"]
        target = os.getenv("GITHUB_OUTPUT")
        if target:
            with open(target, "a", encoding="utf-8") as stream:
                stream.write("\n".join(lines) + "\n")
        else:
            print("\n".join(lines))
        return 0
    if len(argv) == 4 and argv[1] == "plan":
        for s in plan(date.fromisoformat(argv[2]), int(argv[3])):
            print(s.key.ljust(13), times_for(s.day)[s.number - 1].strftime("%H:%M"), s.director, s.theme, s.song)
        return 0
    print("usage: python -m carlecool.rotation guard | plan <YYYY-MM-DD> <days>")
    return 2


if __name__ == "__main__":
    import sys
    raise SystemExit(main(sys.argv))
