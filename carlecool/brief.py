"""Creative Engine V3: the creative brief — the duo's joint plan, made BEFORE the footage is
searched (brief section 15.1). Visual direction (director) and narrative / attention
direction (partner) meet here; main.py stores it, its roles and prompts steer the CLIP
selection (v3.wanted_prompts), its format steers the storyboard (render._apply_format), its
twist the sampling plan. A fallback concept is part of the brief: when the material does not
carry the format, the Reel says so (story_format.applied = false) instead of pretending.
"""
from __future__ import annotations

from . import v3

ROLE_EVENTS = {"hook": "first downbeat", "anticipation": "build-up", "preparation": "build-up",
               "action": "strongest accent", "impact": "kick", "reveal": "section change",
               "resolution": "last phrase", "reaction": "after the accent", "loop_bridge": "loop point",
               "movement": "kick", "detail": "snare", "character": "phrase start", "establishing": "phrase start"}


def make(director: str, *, track_id: str, excerpt: str, theme: str | None, format_choice: dict | None,
         twist: dict | None, run_key: str) -> dict:
    b = v3.block(director)
    if not b:
        return {}
    concepts = list((b.get("narrative_direction") or {}).get("concepts") or [])
    concept = concepts[int(v3.share(f"{run_key}|concept") * len(concepts)) % len(concepts)] if concepts else ""
    roles = list(b.get("story_structure") or [])
    fmt = (format_choice or {}).get("format")
    music = b.get("music_interpretation") or {}
    question = {"unfinished_action": "Does the action land?",
                "impossible_loop": "Where does the movement end?",
                "perfect_sync": "Is the picture playing the beat?"}.get(fmt or "", "")
    return {
        "director_id": director, "director_version": b.get("version"),
        "creative_director": b.get("creative_director"), "creative_partner": b.get("creative_partner"),
        "identity": b.get("identity"), "track_id": str(track_id), "excerpt_id": excerpt, "theme": theme,
        "creative_concept": f"{concept} – {', '.join(b.get('creative_references')[:1])}" if concept else "",
        "visual_identity": ", ".join(str(v) for v in (b.get("visual_identity") or {}).values()),
        "narrative_format": fmt, "visual_question": question,
        "opening_action": ((b.get("hook_strategy") or {}).get("openings") or ["immediate_action"])[0],
        "development": " → ".join(roles[1:-1]),
        "payoff": (b.get("payoff_strategy") or {}).get("payoff"),
        "resolution": roles[-1] if roles else "",
        "loop_concept": ((b.get("loop_strategy") or {}).get("types") or ["musical"])[0],
        "required_shot_roles": roles,
        "required_visual_events": [r for r in roles if r in ("action", "impact", "movement", "reaction", "reveal")],
        "musical_anchors": [{"role": r, "event": ROLE_EVENTS.get(r, "beat")} for r in roles]
                           + [{"grid": music.get("grid"), "anchor": music.get("anchor")}],
        "continuity_requirements": ["same session or source preferred",
                                    "no invented identity between different people"],
        "creative_twist": (twist or {}).get("type") if (twist or {}).get("active") else None,
        "fallback_concept": (b.get("fallback_strategy") or {}).get("concept"),
    }
