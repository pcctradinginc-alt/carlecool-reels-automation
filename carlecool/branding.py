"""Creative Engine V3: branding as its own experimental variable.

Owner decision 16 Dec: a small Carl E Cool / song signature in the first two seconds
(hooktext.make_signature_png) on every Reel. That stays the default. The comparison runs only
when the owner switches it on (CARLECOOL_BRANDING=test) or forces a variant:

  early_signature   end title + early signature (default, owner decision)
  end_title         end title only (control: no additional early branding)

integrated_title, corner_identity and cover_branding are named in v3.BRANDING but have no
renderer yet; drawn in a test they fall back to the control and say so.
"""
from __future__ import annotations

import os

from .v3 import block, share

IMPLEMENTED = ("early_signature", "end_title")


def choose(director: str | None, run_key: str) -> dict:
    env = os.getenv("CARLECOOL_BRANDING", "").strip().lower()
    allowed = [v for v in (block(director).get("branding") or {}).get("variants") or IMPLEMENTED]
    if env in IMPLEMENTED:
        return {"variant": env, "reason": "manual", "signature": env == "early_signature"}
    if env != "test":
        return {"variant": "early_signature", "reason": "owner decision 16 Dec (test off)", "signature": True}
    pick = allowed[int(share(f"{run_key}|branding") * len(allowed)) % len(allowed)] if allowed else "early_signature"
    if pick not in IMPLEMENTED:
        return {"variant": "end_title", "drawn": pick, "reason": f"{pick}: no renderer yet → control",
                "signature": False}
    return {"variant": pick, "reason": "branding test", "signature": pick == "early_signature"}
