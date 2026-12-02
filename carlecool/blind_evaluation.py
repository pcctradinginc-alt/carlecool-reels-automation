"""Aggregate explicit blinded pair votes. No synthetic owner preferences.

The input file holds one record per song for one fixed comparison of versions.
Ties are reported separately. Repeated songs are not independent replicates.
"""
from __future__ import annotations

import math


def summarize(votes):
    seen = set()
    wins = losses = ties = 0
    for row in votes:
        song = str(row.get("track_id") or "")
        if not song or song in seen:
            raise ValueError("Missing or repeated track in blinded evaluation")
        seen.add(song)
        if row.get("choice") == "tie":
            ties += 1
            continue
        key = row.get("blind_key") or {}
        if set(key) != {"A", "B"} or set(key.values()) != {"old", "new"}:
            raise ValueError("Invalid A/B key")
        choice = row.get("choice")
        if choice not in key:
            raise ValueError("Missing owner choice")
        if key[choice] == "new":
            wins += 1
        else:
            losses += 1
    n = wins + losses
    p = min(1., 2 * sum(math.comb(n, k) for k in range(min(wins, losses) + 1)) / 2**n) if n else 1.
    return {"new_wins": wins, "old_wins": losses, "ties": ties, "n_non_tied": n,
            "exact_two_sided_p": round(p, 6),
            "status": "new_preferred" if n >= 12 and wins > losses and p < .05
                      else "old_preferred" if n >= 12 and losses > wins and p < .05
                      else "insufficient_or_inconclusive"}
