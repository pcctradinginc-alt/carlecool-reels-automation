"""Creative Engine V3: the dual-director block ("v3") of every active director file.

Each duo is a Creative Director (visual direction) and a Creative Partner (narrative and
attention direction). Their joint plan is the creative brief (carlecool/brief.py), made
before the footage is chosen. Every key below is read by production code; CONSUMERS names
the reader, and tests/test_creative_engine_v3.py checks that every key has one.

Priority (documented, tested): owner override (env / workflow input) > director v3 block >
DEFAULTS. Validation runs with direction.validate() at the start of every Reel; an invalid
profile stops the run before anything is downloaded.
"""
from __future__ import annotations

import hashlib
import json

VERSION = "3.0.0"
REQUIRED = ("id", "version", "identity", "creative_director", "creative_partner", "creative_references",
            "visual_identity", "narrative_direction", "music_interpretation", "footage_strategy",
            "camera_language", "color_palette", "hook_strategy", "story_structure", "motion_sync",
            "editing_grammar", "creative_twist", "payoff_strategy", "loop_strategy", "branding",
            "quality_gate", "negative_rules", "fallback_strategy", "performance_memory", "duration")

# where each key takes effect (file: function) — the audit's traceability for "no config without effect"
CONSUMERS = {  # key -> the functions that read it ("module.function"; checked by the tests)
    "id": "v3.validate",
    "version": "brief.make manifest.build",
    "identity": "brief.make review.v3_rows",
    "creative_director": "brief.make review.v3_rows",
    "creative_partner": "brief.make review.v3_rows manifest.build",
    "creative_references": "brief.make",
    "visual_identity": "brief.make",
    "narrative_direction": "v3.format_weights brief.make",
    "music_interpretation": "brief.make",
    "footage_strategy": "v3.wanted_prompts",
    "camera_language": "v3.wanted_prompts",
    "color_palette": "v3.validate",
    "hook_strategy": "brief.make opening.measure",
    "story_structure": "brief.make",
    "motion_sync": "validation.verdict",
    "editing_grammar": "v3.techniques sampling.plan",
    "creative_twist": "twist.choose",
    "payoff_strategy": "brief.make",
    "loop_strategy": "brief.make",
    "branding": "branding.choose",
    "quality_gate": "validation.verdict",
    "negative_rules": "v3.negative_prompts",
    "fallback_strategy": "brief.make",
    "performance_memory": "v3.validate manifest.performance_group",
    "duration": "v3.duration performance.choose_length",
}
MEMORY_DIMENSIONS = ("platform", "track", "director_version", "format", "duration", "opening", "loop", "twist",
                     "motion_sync", "technique")

TECHNIQUES = ("stutter", "reverse", "freeze", "match_cut", "split_screen", "step_print", "impact_ramp",
              "recursive_zoom", "collage")
TWISTS = ("time_reversal", "repetition_with_variation", "surprising_match_cut", "circular_narrative",
          "scale_transformation", "unexpected_reveal")
OPENINGS = ("immediate_action", "unfinished_action", "emotional_close_up", "unexpected_object",
            "unusual_perspective", "musical_impact", "visual_contradiction", "match_cut_opening",
            "mid_action_entry", "immediate_transformation")
LOOPS = ("musical", "motion", "match_cut", "narrative", "reverse", "seamless_source")
BRANDING = ("end_title", "early_signature", "integrated_title", "corner_identity", "cover_branding", "none")
FORMATS = ("unfinished_action", "impossible_loop", "perfect_sync")

DEFAULTS = {
    "editing_grammar": {"techniques": [], "max_effect_share": 0.0},
    "creative_twist": {"rate": 0.2, "types": []},
    "hook_strategy": {"openings": ["immediate_action", "musical_impact"]},
    "loop_strategy": {"types": ["musical", "motion"]},
    "branding": {"variants": ["end_title", "early_signature", "none"]},
    "quality_gate": {"cut_within_80ms": 0.9, "motion_within_80ms": 0.8, "median_abs_ms": 45,
                     "av_offset_frames": 1, "loop_audio_frames": 1},
    "motion_sync": {"grid": "kick", "required": True},
    "narrative_direction": {"formats": {"impossible_loop": 0.5, "perfect_sync": 0.5}},
}


def block(name: str | None) -> dict:
    """The director's v3 block with defaults filled in ({} for a director without one)."""
    from . import directors
    raw = (directors.get(name) or {}).get("v3") or {}
    if not raw:
        return {}
    out = json.loads(json.dumps(raw))
    for key, default in DEFAULTS.items():
        merged = dict(default)
        merged.update(out.get(key) or {})
        out[key] = merged
    return out


def validate(name: str) -> list[str]:
    """Schema errors of one v3 block (empty = valid)."""
    from . import directors
    raw = (directors.get(name) or {}).get("v3")
    if raw is None:
        return [f"{name}: no v3 block"]
    errors = [f"{name}: v3 missing {k}" for k in REQUIRED if k not in raw]
    if raw.get("id") != name:
        errors.append(f"{name}: v3.id {raw.get('id')!r} != file name")
    if str(raw.get("version", "")).split(".")[0] != "3":
        errors.append(f"{name}: v3.version {raw.get('version')!r}")
    lo, hi = (raw.get("duration") or [0, 0])[:2]
    if not 6 <= float(lo) < float(hi) <= 20:
        errors.append(f"{name}: v3.duration {raw.get('duration')} outside 6–20 s")
    tech = (raw.get("editing_grammar") or {}).get("techniques") or []
    if set(tech) - set(TECHNIQUES):
        errors.append(f"{name}: unknown techniques {sorted(set(tech) - set(TECHNIQUES))}")
    tw = raw.get("creative_twist") or {}
    if set(tw.get("types") or ()) - set(TWISTS):
        errors.append(f"{name}: unknown twists {sorted(set(tw.get('types') or ()) - set(TWISTS))}")
    if not 0 <= float(tw.get("rate", 0.2)) <= 1:
        errors.append(f"{name}: twist rate {tw.get('rate')}")
    if set((raw.get("hook_strategy") or {}).get("openings") or ()) - set(OPENINGS):
        errors.append(f"{name}: unknown openings")
    if set((raw.get("loop_strategy") or {}).get("types") or ()) - set(LOOPS):
        errors.append(f"{name}: unknown loop types")
    if set((raw.get("branding") or {}).get("variants") or ()) - set(BRANDING):
        errors.append(f"{name}: unknown branding variants")
    weights = (raw.get("narrative_direction") or {}).get("formats") or {}
    if set(weights) - set(FORMATS) or (weights and abs(sum(weights.values()) - 1.0) > 1e-6):
        errors.append(f"{name}: narrative_direction.formats {weights} (known {FORMATS}, sum 1)")
    if not isinstance(raw.get("negative_rules"), list) or not raw.get("negative_rules"):
        errors.append(f"{name}: negative_rules must be a non-empty list")
    palette = raw.get("color_palette") or {}
    worlds = ((((directors.get(name) or {}).get("v2")) or {}).get("bildwelten")) or {}
    if palette.get("source") != "v2.bildwelten" or not worlds:
        errors.append(f"{name}: color_palette.source must be 'v2.bildwelten' with grade tables in v2")
    dims = (raw.get("performance_memory") or {}).get("dimensions") or []
    if not dims or set(dims) - set(MEMORY_DIMENSIONS):
        errors.append(f"{name}: performance_memory.dimensions {dims} (known {MEMORY_DIMENSIONS})")
    if not isinstance((raw.get("motion_sync") or {}).get("required"), bool):
        errors.append(f"{name}: motion_sync.required must be true or false")
    for key in ("camera_language", "story_structure", "creative_references"):
        if not isinstance(raw.get(key), list) or not raw.get(key):
            errors.append(f"{name}: {key} must be a non-empty list")
    return errors


def duration(name: str | None) -> tuple[float, float] | None:
    b = block(name)
    if not b.get("duration"):
        return None
    lo, hi = b["duration"][:2]
    return float(lo), float(hi)


def format_weights(name: str | None, *, sport: bool) -> dict[str, float] | None:
    """Story-format plan of the duo; unfinished_action only where the material is sport."""
    w = dict((block(name).get("narrative_direction") or {}).get("formats") or {})
    if not w:
        return None
    if not sport:
        w.pop("unfinished_action", None)
    total = sum(w.values())
    return {k: v / total for k, v in w.items()} if total > 0 else None


def techniques(name: str | None) -> list[str]:
    return list((block(name).get("editing_grammar") or {}).get("techniques") or [])


def wanted_prompts(name: str | None) -> list[str]:
    """CLIP prompts from the duo's camera language and footage strategy (stylegate)."""
    b = block(name)
    return list(b.get("camera_language") or []) + list((b.get("footage_strategy") or {}).get("prompts") or [])


def negative_prompts(name: str | None) -> list[str]:
    return [str(r) for r in block(name).get("negative_rules") or []]


def share(key: str) -> float:
    return int.from_bytes(hashlib.sha256(key.encode()).digest()[:2], "big") / 65535.0
