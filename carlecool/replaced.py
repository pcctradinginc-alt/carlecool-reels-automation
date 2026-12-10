"""Learning from the clips the owner replaces (owner, 10 Dec: "Kann das Repo die Videos, die
ich ersetzen lasse, analysieren, um so die Auswahl zu verbessern?").

A replace click is the most precise verdict there is: one scene, in context, not good.
Each replaced clip is remembered with its search motif and its picture fingerprint (the
CLIP image embedding of its Shot DNA from the footage library), so that

  * candidates that LOOK like a replaced clip rank lower (reference_similarity),
  * the motif that found it loses weight in ranking and in the adaptive search (decisions),
  * the clips the owner kept in the same Reel count as a small positive.

data/replaced-clips.json: {"version": 1, "clips": [{"id", "issue", "motif", "theme",
"director", "at", "embedding"}], "kept": [{"id", "issue", "motif"}]}
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

PATH = Path(__file__).resolve().parent.parent / "data" / "replaced-clips.json"
LOOK_ALIKE = 0.88      # CLIP cosine: same motif / framing as a replaced clip
PENALTY = 0.08         # subtracted from the reference similarity (ranking, REF_FLOOR)
_VECS = None


def load() -> dict:
    try:
        data = json.loads(PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {"version": 1, "clips": [], "kept": []}
    except (OSError, ValueError):
        return {"version": 1, "clips": [], "kept": []}


def _embedding(cid: str) -> str | None:
    try:
        from . import library
        return ((library.load().get("clips") or {}).get(cid) or {}).get("dna", {}).get("embedding")
    except Exception:
        return None


def record(old: dict, replaced: list[str], issue: int) -> dict:
    """Remember the replaced clips (with fingerprint) and the kept ones of the same Reel."""
    data = load()
    facts = old.get("reel_facts") or {}
    sources = {str(s.get("id")): s for s in old.get("footage_sources") or [] if s.get("id")}
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    known = {c["id"] for c in data["clips"]}
    for cid in replaced:
        if cid in known:
            continue
        s = sources.get(cid) or {}
        data["clips"].append({"id": cid, "issue": int(issue), "motif": str(s.get("motif") or "").lower(),
                              "title": str(s.get("title") or "")[:80], "theme": facts.get("theme"),
                              "director": facts.get("director"), "at": now, "embedding": _embedding(cid)})
    kept_known = {k["id"] for k in data.get("kept") or []}
    for cid, s in sources.items():
        if cid not in replaced and s.get("used", True) and cid not in kept_known:
            data.setdefault("kept", []).append({"id": cid, "issue": int(issue),
                                                "motif": str(s.get("motif") or "").lower()})
    PATH.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    global _VECS
    _VECS = None
    return data


def backfill() -> int:
    """Fingerprints for replaced clips whose embedding was not known yet (the library
    catalogues a run's clips after the run)."""
    data = load()
    n = 0
    for c in data["clips"]:
        if not c.get("embedding"):
            emb = _embedding(c["id"])
            if emb:
                c["embedding"] = emb
                n += 1
    if n:
        PATH.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return n


def vectors():
    """Normalised fingerprints of all replaced clips (torch tensor) or None."""
    global _VECS
    if _VECS is not None:
        return _VECS if len(_VECS) else None
    try:
        import numpy as np
        import torch
        from .shot_analysis import decode_embedding
        vs = [decode_embedding(c["embedding"]) for c in load()["clips"] if c.get("embedding")]
        _VECS = (torch.nn.functional.normalize(torch.tensor(np.stack(vs)), dim=-1) if vs
                 else torch.zeros((0, 1)))
    except Exception:
        return None
    return _VECS if len(_VECS) else None


def look_alike_penalty(vec) -> float:
    """PENALTY when the picture looks like a clip the owner replaced, else 0."""
    vs = vectors()
    if vs is None or vs.shape[-1] != vec.shape[-1]:
        return 0.0
    return PENALTY if float((vs @ vec).max()) >= LOOK_ALIKE else 0.0


def motif_scores() -> dict[str, int]:
    """motif → −1 per replaced clip, +1 per 3 kept clips (a small positive)."""
    data = load()
    out: dict[str, float] = {}
    for c in data["clips"]:
        if c.get("motif"):
            out[c["motif"]] = out.get(c["motif"], 0) - 1
    for k in data.get("kept") or []:
        if k.get("motif"):
            out[k["motif"]] = out.get(k["motif"], 0) + 1 / 3
    return {m: int(round(v)) for m, v in out.items() if round(v)}
