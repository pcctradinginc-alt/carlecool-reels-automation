"""Creative Engine V3: the global creative twist (Ian Pons Jewell reference) — a function
across all duos, not a seventh director.

Activation: v3 creative_twist.rate of the suitable Reels (20 % to start, configurable per duo,
CARLECOOL_TWIST=off|on|<type> overrides). The twist type must be one the duo allows AND one
the renderer can realise:

  time_reversal              → sampling "reverse" on a steady movement
  repetition_with_variation  → sampling "stutter" on a moving fragment
  surprising_match_cut       → sampling.match_order (measured shape match across a cut)
  circular_narrative         → story format impossible_loop (end flows into the opening)

scale_transformation and unexpected_reveal are allowed in the schema but have no renderer
yet; picked, they are declined with that reason. A twist never touches the sync-locked shots
(sampling.plan's locked set), so it cannot worsen the measured motion sync. Activation,
realisation and the reason for a refusal are returned for the manifest and the mail.
"""
from __future__ import annotations

import os

from .v3 import block, share

REALISABLE = {"time_reversal": "reverse", "repetition_with_variation": "stutter",
              "surprising_match_cut": "match_cut", "circular_narrative": "impossible_loop"}


def choose(director: str | None, run_key: str) -> dict:
    cfg = block(director).get("creative_twist") or {}
    types = [t for t in cfg.get("types") or ()]
    forced = os.getenv("CARLECOOL_TWIST", "").strip().lower()
    if forced in ("off", "0", "false", "no"):
        return {"active": False, "reason": "off (manual)"}
    if not types:
        return {"active": False, "reason": "no twist types for this duo"}
    rate = float(cfg.get("rate", 0.2))
    if forced in types:
        pick = forced
    elif forced in ("on", "1", "true", "yes"):
        pick = types[int(share(f"{run_key}|twist-type") * len(types)) % len(types)]
    elif share(f"{run_key}|twist") < rate:
        pick = types[int(share(f"{run_key}|twist-type") * len(types)) % len(types)]
    else:
        return {"active": False, "reason": f"not drawn ({int(rate * 100)} % plan)", "rate": rate}
    if pick not in REALISABLE:
        return {"active": False, "type": pick, "reason": f"{pick}: no renderer in this version", "rate": rate}
    return {"active": True, "type": pick, "means": REALISABLE[pick], "rate": rate,
            "reason": "manual" if forced else f"drawn ({int(rate * 100)} % plan)"}
