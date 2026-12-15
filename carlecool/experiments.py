"""One test factor per Reel (audit, 13 Dec: "Mehrere Faktoren werden gleichzeitig verändert").

Until now every Reel drew length, song part, text hook and opening strategy at random at
the same time, so a better Reel could never be traced to one of them. Now each Reel tests
exactly ONE factor; the others stay at a fixed control value. The factor rotates by run.

- reel_facts["experiment"] names the tested factor; performance.py compares a factor only
  on Reels that tested it (older multi-factor Reels no longer count for these factors).
- A manual input (workflow `length`, `excerpt`, CARLECOOL_TEXT_HOOK, CARLECOOL_HOOK) or an
  owner verdict ("Songstelle passt nicht") overrides a value; that is recorded in
  reel_facts["experiment_overrides"] and the Reel then counts for no factor it overrode.
- The hook batch (several hook variants of the same edit) already isolates the hook.
"""
from __future__ import annotations

import hashlib
import os

# Audit 16 Dec: length left the test factors — it is a planned 40/40/20 mix of three windows
# (performance.choose_length); comparisons of the other factors stay within one length
# window (within_song.CONTROLS holds length_bucket).
FACTORS = ("excerpt", "text_hook", "hook_strategy")
CONTROL = {"excerpt": "hook", "text_hook": "none", "hook_strategy": "music"}
# reel_facts key of each factor (what performance.py compares)
FACT_KEY = {"excerpt": "excerpt", "text_hook": "text_hook",
            "hook_strategy": "hook_strategy"}


def choose(run_key: str, *, hook_batch: bool = False) -> str:
    """The factor this Reel tests; CARLECOOL_EXPERIMENT forces one (manual runs)."""
    forced = os.getenv("CARLECOOL_EXPERIMENT", "").strip().lower()
    if forced in FACTORS:
        return forced
    if hook_batch:
        return "hook_strategy"
    share = int.from_bytes(hashlib.sha256(f"{run_key}|experiment".encode()).digest()[:2], "big")
    return FACTORS[share % len(FACTORS)]


def testing(experiment: str, factor: str) -> bool:
    return experiment == factor


def rows_for(rows: list[dict], factor: str) -> list[dict]:
    """Observations that may be used to judge `factor`: Reels that tested exactly it and
    did not override it."""
    return [r for r in rows if (r.get("facts") or {}).get("experiment") == factor
            and factor not in ((r.get("facts") or {}).get("experiment_overrides") or ())]
