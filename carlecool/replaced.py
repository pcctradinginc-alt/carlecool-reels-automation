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

import numpy as np

from .project import learned

PATH = Path(__file__).resolve().parent.parent / "data" / "replaced-clips.json"
LOOK_ALIKE = 0.88      # CLIP cosine: same motif / framing as a replaced clip
PENALTY = 0.08         # subtracted from the reference similarity (ranking, REF_FLOOR)
_VECS = None


def merge(remote: dict, local: dict) -> dict:
    """Replaced / kept clips of both sides (audit, 13 Dec: concurrent revisions)."""
    clips = {str(c.get("id")): c for c in (remote or {}).get("clips") or []}
    clips.update({str(c.get("id")): c for c in (local or {}).get("clips") or []})
    kept = {(str(k.get("id")), k.get("issue")): k for k in (remote or {}).get("kept") or []}
    kept.update({(str(k.get("id")), k.get("issue")): k for k in (local or {}).get("kept") or []})
    return dict(remote or {}, **{k: v for k, v in (local or {}).items() if k not in ("clips", "kept")},
                clips=list(clips.values()), kept=list(kept.values()))


def file_now() -> Path:
    """Where the active project stores its replaced clips (project.learned)."""
    return learned(PATH, write=True)


def load() -> dict:
    try:
        data = json.loads(learned(PATH).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {"version": 1, "clips": [], "kept": []}
    except (OSError, ValueError):
        return {"version": 1, "clips": [], "kept": []}


def _dna(cid: str) -> dict:
    try:
        from . import library
        return ((library.load().get("clips") or {}).get(cid) or {}).get("dna") or {}
    except Exception:
        return {}


def private_values(ids) -> dict[str, dict]:
    """The measured numbers of the owner's own scenes among `ids`, for score_audit.py: the public library does not
    hold those scenes. Numbers only, no title and no file."""
    from . import scene_store
    from .score_audit import CLIP_KEYS, is_private
    ids = [str(c) for c in ids if is_private(c)]
    if not ids or not scene_store.configured():
        return {}
    try:
        clips = scene_store.runtime()[2]
    except Exception as exc:
        print("Values of the exchanged scenes not kept:", type(exc).__name__)
        return {}
    return {c: {k: round(float(v), 4) for k in CLIP_KEYS if isinstance(v := (clips[c].get("dna") or {}).get(k), (int, float))}
            for c in ids if c in clips}


def _embedding(cid: str) -> str | None:
    return _dna(cid).get("embedding")


# ---------------------------------------------------------------- clip analysis
# owner, 10 Dec: "der Clip soll analysiert werden" – no reason button; the replaced clip
# is compared with the clips the owner KEPT in the same Reel. Spreads: library-wide
# standard deviation of each Shot-DNA value (806 clips, 10 Dec).
# trait → (DNA key, bad direction: +1 = too low is bad, -1 = too high is bad, 0 = off either way, spread, label)
TRAITS = {
    "blurry": ("sharpness", 1, 1100.0, "unscharf"),
    "off_look": ("ref_score", 1, 0.09, "passt nicht zum Look der Referenzbilder"),
    "weak": ("quality", 1, 0.10, "technisch / filmisch schwach"),
    "noisy": ("noise", -1, 3.0, "verrauscht"),
    "blocky": ("blockiness", -1, 0.08, "Kompressionsartefakte"),
    "brightness": ("luma", 0, 0.15, "Helligkeit fällt aus dem Reel"),
    "colour": ("warmth", 0, 10.0, "Farbe fällt aus dem Reel"),
    "pace": ("motion", 0, 13.0, "Bewegung / Tempo fällt aus dem Reel"),
}
LEARNED = ("blurry", "off_look", "weak", "noisy", "blocky")   # absolute traits: learned as floors
TRAIT_PENALTY = 0.03
MAX_TRAIT_PENALTY = 0.08


def _median(xs: list[float]) -> float:
    xs = sorted(xs)
    n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2


def _motif_outlier(dna: dict, kept: list[dict]) -> bool:
    """Picture content far from the rest of the Reel (CLIP fingerprint vs the kept clips)."""
    try:
        import torch
        from .shot_analysis import decode_embedding
        vs = [decode_embedding(d["embedding"]) for d in kept if d.get("embedding")]
        if len(vs) < 2 or not dna.get("embedding"):
            return False
        k = torch.nn.functional.normalize(torch.tensor(np.stack(vs)).float(), dim=-1)
        mean = torch.nn.functional.normalize(k.mean(dim=0), dim=-1)
        v = torch.nn.functional.normalize(torch.tensor(decode_embedding(dna["embedding"])).float(), dim=-1)
        return float(v @ mean) < float((k @ mean).min()) - 0.02
    except Exception:
        return False


def diagnose(dna: dict, kept: list[dict]) -> list[dict]:
    """Why the clip probably did not work: the traits where it stands out (worst first)."""
    out = []
    if not dna:
        return out
    for trait, (key, sign, spread, label) in TRAITS.items():
        x = dna.get(key)
        ks = [float(d[key]) for d in kept if d.get(key) is not None]
        if x is None or len(ks) < 2:
            continue
        z = (float(x) - _median(ks)) / spread
        bad = (z <= -1.0) if sign > 0 else (z >= 1.0) if sign < 0 else abs(z) >= 1.5
        if bad:
            out.append({"trait": trait, "label": label, "z": round(z, 2), "value": round(float(x), 4)})
    if _motif_outlier(dna, kept):
        out.append({"trait": "motif", "label": "Bildinhalt passt nicht zum Rest des Reels", "z": None, "value": None})
    out.sort(key=lambda d: -abs(d["z"]) if d["z"] is not None else -9)
    return out


def record(old: dict, replaced: list[str], issue: int) -> dict:
    """Remember the replaced clips (with fingerprint) and the kept ones of the same Reel."""
    data = load()
    facts = old.get("reel_facts") or {}
    sources = {str(s.get("id")): s for s in old.get("footage_sources") or [] if s.get("id")}
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    known = {c["id"] for c in data["clips"]}
    kept_dna = [_dna(str(s.get("id"))) for s in sources.values()
                if str(s.get("id")) not in replaced and s.get("used", True)]
    kept_dna = [d for d in kept_dna if d]
    values = private_values(sources)
    for cid in replaced:
        if cid in known:
            continue
        s = sources.get(cid) or {}
        data["clips"].append({"id": cid, "issue": int(issue), "motif": str(s.get("motif") or "").lower(),
                              "title": str(s.get("title") or "")[:80], "theme": facts.get("theme"),
                              "director": facts.get("director"), "at": now, "embedding": _embedding(cid),
                              "kept_ids": [str(k) for k in sources if k not in replaced],
                              "diagnosis": diagnose(_dna(cid), kept_dna), **({"values": values} if values else {})})
        d = data["clips"][-1]["diagnosis"]
        print(f"Replaced clip {cid} ({data['clips'][-1]['motif'] or '?'}): "
              + ("; ".join(x["label"] for x in d) if d else "no clear technical cause - motif/content"))
    kept_known = {k["id"] for k in data.get("kept") or []}
    for cid, s in sources.items():
        if cid not in replaced and s.get("used", True) and cid not in kept_known:
            data.setdefault("kept", []).append({"id": cid, "issue": int(issue),
                                                "motif": str(s.get("motif") or "").lower()})
    file_now().write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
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
        if not c.get("diagnosis") and c.get("kept_ids"):
            kept = [d for d in (_dna(k) for k in c["kept_ids"]) if d]
            diag = diagnose(_dna(c["id"]), kept)
            if diag:
                c["diagnosis"] = diag
                n += 1
    if n:
        file_now().write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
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


def learned_floors(clips: list[dict] | None = None) -> dict[str, float]:
    """Traits that explained at least two replacements → floor = median value of those clips."""
    vals: dict[str, list[float]] = {}
    for c in load()["clips"] if clips is None else clips:
        for d in c.get("diagnosis") or []:
            if d.get("trait") in LEARNED and d.get("value") is not None:
                vals.setdefault(d["trait"], []).append(float(d["value"]))
    return {t: _median(v) for t, v in vals.items() if len(v) >= 2}


def trait_penalty(dna: dict, floors: dict[str, float] | None = None) -> float:
    """Ranking penalty for a candidate that shares a learned weakness of replaced clips."""
    floors = learned_floors() if floors is None else floors
    pen = 0.0
    for trait, floor in floors.items():
        key, sign = TRAITS[trait][0], TRAITS[trait][1]
        x = (dna or {}).get(key)
        if x is not None and ((sign > 0 and float(x) <= floor) or (sign < 0 and float(x) >= floor)):
            pen += TRAIT_PENALTY
    return min(pen, MAX_TRAIT_PENALTY)


def summary() -> str:
    counts: dict[str, int] = {}
    for c in load()["clips"]:
        for d in c.get("diagnosis") or [{"label": "kein technischer Grund (Inhalt/Motiv)"}]:
            counts[d["label"]] = counts.get(d["label"], 0) + 1
    return "\n".join(f"{n}× {label}" for label, n in sorted(counts.items(), key=lambda x: -x[1]))


if __name__ == "__main__":
    print(summary() or "Noch keine ersetzten Clips.")
    print("Gelernte Grenzen:", learned_floors())
