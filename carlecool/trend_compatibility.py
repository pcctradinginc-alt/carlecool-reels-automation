"""Creative Compatibility Filter + Viral Integration Protocol (owner, 28 Nov).

A trend is never taken because it is popular. Score (0–100), owner's starting weights:
CarleCool DNA 30 · musical fit 20 · coherence with the film idea 20 · viral momentum 15 ·
freshness 10 · originality 5. Hard vetoes: unclear rights, no translation into this
director's world, expired, the song does not fit, it collides with the director's
exclusions. At most ONE trend mechanism per Reel; "no suitable trend" is a valid result;
the artist's music is never replaced. 70 / 20 / 10 across all Reels: signature / trend-
adapted / experiment. Shadow mode (default): the decision is recorded and shown in the
review mail but does not change the Reel; CARLECOOL_TREND_MODE=active applies it.

Pair mode (owner, 28 Nov, default): every run renders TWO Reels from the same footage —
A without any trend, B with the best compatible trend mechanism (`pair_choice`). The owner
picks per platform in the mail; that choice is the feedback (verdicts.record_choice).
"""
from __future__ import annotations

import hashlib
import os

WEIGHTS = {"dna": 0.30, "music": 0.20, "film": 0.20, "momentum": 0.15, "freshness": 0.10, "originality": 0.05}
THRESHOLD = 70.0          # trend-adapted Reels
EXPERIMENT_THRESHOLD = 55.0
SHARES = {"signature": 0.70, "trend": 0.20, "experiment": 0.10}
PROTOCOL = (
    "The artist's identity, music and cinematic coherence always take precedence over virality.",
    "Identify the underlying creative mechanism of a verified trend rather than copying its surface.",
    "Translate it into the selected Lana or Night world.",
    "Integrate at most one dominant trend mechanism per Reel.",
    "Never introduce an unrelated motif merely because it is trending.",
    "Never replace the artist's music with trending audio.",
    "Reject any trend that weakens the film idea, emotional authenticity or visual consistency.",
    "No suitable trend is a valid result.",
    "Record source, freshness, compatibility, adaptation and rejection reasons in the Creative Plan.",
)


def mode() -> str:
    m = os.getenv("CARLECOOL_TREND_MODE", "pair").strip().lower()
    return m if m in ("shadow", "active", "pair", "off") else "pair"


PAIR_THRESHOLD = EXPERIMENT_THRESHOLD
# The registry may only touch these look keys / ffmpeg filters (it is data, not code).
LOOK_KEYS = {"light_leaks": bool, "leak_every": int, "slowmo": float, "slowmo_below": float,
             "dissolve": float, "dissolve_below": float, "bw_share": float, "chroma_shift": int,
             "gate_weave": bool, "home_movie_flicker": bool, "exposure_jitter": float, "film_gate_share": float}
GRADE_FILTERS = ("curves=", "colortemperature=", "eq=", "vignette=", "colorbalance=")


def safe_look(look) -> dict:
    out = {}
    for k, v in (look or {}).items():
        kind = LOOK_KEYS.get(k)
        if kind is None:
            continue
        try:
            out[k] = kind(v)
        except (TypeError, ValueError):
            continue
    if "slowmo" in out:
        out["slowmo"] = min(1.6, max(1.0, out["slowmo"]))
    if "dissolve" in out:
        out["dissolve"] = min(0.8, max(0.0, out["dissolve"]))
    return out


def safe_grade(grade) -> list[str]:
    return [g for g in (grade or []) if isinstance(g, str) and g.startswith(GRADE_FILTERS)
            and all(c not in g for c in ";[],")]


def pick_text(text, previews: list[dict] | None = None, run_key: str = "", recent: int = 10) -> str:
    """One text line from a translation (string or list). Owner, 30 Nov ("immer der gleiche
    Text – mehr Variation"): never one of the last `recent` lines that went out."""
    lines = [text] if isinstance(text, str) else [str(t) for t in (text or []) if t]
    if not lines:
        return ""
    used = [p.get("hook_line") for p in (previews or [])[-recent:] if p.get("hook_line")]
    fresh = [l for l in lines if l not in used] or [l for l in lines if l != (used[-1] if used else None)] or lines
    return fresh[int.from_bytes(hashlib.sha256(f"{run_key}|trendline".encode()).digest()[:2], "big") % len(fresh)]


def pair_choice(decision: dict) -> dict | None:
    """The trend for variant B: the best non-vetoed mechanism above the experiment
    threshold that has a translation (text line) for this world. None = no B this run."""
    for c in decision.get("considered") or []:
        if c.get("veto") or float(c.get("score") or 0) < PAIR_THRESHOLD:
            continue
        if (c.get("adaptation") or {}).get("text"):
            return c
    return None


def bucket(previews: list[dict], run_key: str) -> str:
    """70 / 20 / 10 over all Reels: the bucket furthest below its share comes next."""
    from .project import of_project
    used = [p.get("trend_bucket") for p in of_project(previews) if p.get("trend_bucket") in SHARES]
    n = len(used) + 1
    deficit = {b: SHARES[b] * n - used.count(b) for b in SHARES}
    best = max(deficit.values())
    tied = [b for b in SHARES if abs(deficit[b] - best) < 1e-9]
    return tied[int.from_bytes(hashlib.sha256(f"{run_key}|trendbucket".encode()).digest()[:2], "big") % len(tied)]


def score(trend: dict, *, director: str | None, theme: str | None, music_classes: dict,
          exclusions: list[str], recent_ids: list[str], google_topics: list[str] | None = None) -> dict:
    """{"score", "parts", "veto": reason | None, "adaptation"}."""
    from . import trend_intelligence as ti
    from .themes import ORDER
    tr = (trend.get("translations") or {}).get(director or "")
    if not trend.get("rights_ok", False):
        return {"score": 0.0, "veto": "unclear usage rights", "parts": {}}
    if tr is None:
        return {"score": 0.0, "veto": f"no translation into the {director} world", "parts": {}}
    from . import directors as _d
    allowed = ((_d.get(director) or {}).get("trend_rules") or {}).get("allowed_categories")
    if allowed and trend.get("category") not in allowed:
        return {"score": 0.0, "veto": f"category '{trend.get('category')}' not allowed for {director}", "parts": {}}
    if ti.freshness(trend) <= 0:
        return {"score": 0.0, "veto": "expired", "parts": {}}
    mech = (trend.get("mechanism") or "").lower()
    if any(e and e.lower() in mech for e in exclusions):
        return {"score": 0.0, "veto": "collides with the director's exclusions", "parts": {}}
    # music: same class 1, neighbouring 0.5, else 0 (as themes.music_fit)
    num = den = 0.0
    for dim, want in (trend.get("music") or {}).items():
        have = music_classes.get(dim)
        if have is None or dim not in ORDER:
            continue
        steps = abs(ORDER[dim].index(have) - ORDER[dim].index(want))
        num += 1.0 if steps == 0 else (0.5 if steps == 1 and len(ORDER[dim]) > 2 else 0.0)
        den += 1.0
    music = num / den if den else 0.5
    if music < 0.3:
        return {"score": 0.0, "veto": "the song does not fit the mechanism", "parts": {"music": music}}
    themes_ok = tr.get("themes") or []
    film = 1.0 if theme in themes_ok else 0.4
    dna = 1.0 if theme in themes_ok else 0.7
    parts = {"dna": dna, "music": round(music, 3), "film": film,
             "momentum": ti.momentum(trend, google_topics), "freshness": ti.freshness(trend),
             "originality": 0.3 if trend.get("id") in recent_ids else 1.0}
    total = round(100 * sum(WEIGHTS[k] * parts[k] for k in WEIGHTS), 1)
    return {"score": total, "veto": None, "parts": parts,
            "adaptation": {"text": tr.get("text"), "mechanism": trend.get("mechanism"), "themes": themes_ok,
                           "edit": dict(trend.get("edit") or {})}}


def decide(*, director: str | None, theme: str | None, music_classes: dict, previews: list[dict],
           run_key: str, google_topics: list[str] | None = None, trends: list[dict] | None = None) -> dict:
    """The trend decision of this Reel (recorded in the Creative Plan, shown in the mail)."""
    from . import directors, trend_intelligence as ti
    if mode() == "off":
        return {"mode": "off", "bucket": "signature", "chosen": None, "considered": []}
    b = bucket(previews, run_key)
    exclusions = list((directors.get(director) or {}).get("exclusions") or [])
    recent = [p.get("trend_id") for p in previews[-6:] if p.get("trend_id")]
    considered = []
    for t in ti.active(trends if trends is not None else ti.load()):
        r = score(t, director=director, theme=theme, music_classes=music_classes, exclusions=exclusions,
                  recent_ids=recent, google_topics=google_topics)
        considered.append({"id": t.get("id"), "name": t.get("name"), "category": t.get("category"),
                           "evidence": ti.evidence_quality(t), "score": r["score"], "veto": r["veto"],
                           "parts": r.get("parts"), "adaptation": r.get("adaptation")})
    considered.sort(key=lambda c: -c["score"])
    threshold = THRESHOLD if b == "trend" else EXPERIMENT_THRESHOLD if b == "experiment" else None
    chosen = None
    if threshold is not None:
        chosen = next((c for c in considered if not c["veto"] and c["score"] >= threshold), None)
    return {"mode": mode(), "bucket": b, "chosen": chosen, "considered": considered[:4],
            "note": None if chosen or b == "signature" else "no suitable trend (a valid result)"}
