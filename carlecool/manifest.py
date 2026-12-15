"""Creative Engine V3: production_manifest.json — one machine-readable record per Reel, next
to the MP4 in output/ (git-ignored: never committed to the public repository). No secrets, no
signed or private URLs: only ids, providers, licences, numbers and decisions.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import time
from pathlib import Path

ENGINE_VERSION = "3.0.0"
FIELDS = ("run_id", "commit_sha", "engine_version", "configuration_version", "director_id", "director_version",
          "creative_partner", "track_id", "audio_fingerprint", "analysis_version", "excerpt_start", "excerpt_end",
          "requested_duration", "rendered_duration", "creative_brief", "narrative_format", "opening_strategy",
          "selected_footage", "source_offsets", "source_durations", "shot_roles", "visual_events",
          "musical_events", "planned_cuts", "rendered_cuts", "motion_alignment", "playback_speeds",
          "applied_effects", "loop_strategy", "quality_measurements", "measurement_coverage", "fallbacks",
          "warnings", "rejections", "experiment_id", "experiment_factor", "owner_overrides",
          "performance_model_version", "learning_applied", "processing_time", "render_attempts")
OVERRIDES = ("CARLECOOL_STYLE", "CARLECOOL_THEME", "CARLECOOL_SONG", "CARLECOOL_LENGTH", "CARLECOOL_EXCERPT",
             "CARLECOOL_HOOK", "CARLECOOL_FORMAT", "CARLECOOL_TWIST", "CARLECOOL_BRANDING", "CARLECOOL_LEARNING")
_URL = re.compile(r"https?://\S+")
STARTED = time.time()


def _sha(path) -> str | None:
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return None


def _commit() -> str | None:
    if os.getenv("GITHUB_SHA"):
        return os.environ["GITHUB_SHA"]
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10).stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def _clean(value):
    """Drop every URL (signed links, provider pages) from strings in the manifest."""
    if isinstance(value, str):
        return _URL.sub("[url removed]", value)
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items() if "url" not in str(k).lower() and "token" not in str(k).lower()}
    if isinstance(value, list):
        return [_clean(v) for v in value]
    return value


def build(metadata: dict, *, audio: Path | None, director_file: Path | None, features=None,
          started: float | None = None) -> dict:
    facts = metadata.get("reel_facts") or {}
    v3r = metadata.get("v3") or {}
    plan = metadata.get("edit_plan") or []
    val = v3r.get("validation") or {}
    fmt = metadata.get("story_format") or {}
    twist = v3r.get("twist") or {}
    from . import analysis
    excerpt_start = facts.get("excerpt_start")
    rendered = metadata.get("duration")
    m = {
        "run_id": os.getenv("GITHUB_RUN_ID") or "local",
        "commit_sha": _commit(), "engine_version": ENGINE_VERSION,
        "configuration_version": _sha(director_file) if director_file else None,
        "director_id": facts.get("director"), "director_version": (metadata.get("creative_brief") or {}).get("director_version"),
        "creative_partner": (metadata.get("creative_brief") or {}).get("creative_partner"),
        # audit 15 Dec: main writes the id at the TOP level ("track_id"); it was read elsewhere
        "track_id": str(metadata.get("track_id") or (metadata.get("track") or {}).get("id")
                        or facts.get("track_id") or ""),
        "audio_fingerprint": _sha(audio) if audio else None,
        "analysis_version": getattr(analysis, "ANALYSIS_VERSION", None),
        "excerpt_start": excerpt_start,
        "excerpt_end": None if excerpt_start is None or rendered is None else round(float(excerpt_start) + float(rendered), 3),
        "requested_duration": {"category": facts.get("length_requested"), "window": facts.get("length_window")},
        "rendered_duration": {"seconds": rendered, "category": facts.get("length_achieved")},
        "creative_brief": metadata.get("creative_brief"),
        "narrative_format": fmt, "opening_strategy": (v3r.get("opening") or {}).get("strategy"),
        "selected_footage": [{"id": s.get("id"), "provider": s.get("provider"), "licence": s.get("license") or s.get("licence"),
                              "used": s.get("used")} for s in metadata.get("footage_sources") or []],
        "source_offsets": [p.get("source_offset") for p in plan],
        "source_durations": [p.get("duration") for p in plan],
        "shot_roles": metadata.get("slot_functions"),
        "visual_events": {"sync_points_s": metadata.get("sync_points"),
                          "kind": "general movement impulse (no classified ball contact / landing)"},
        "musical_events": None if features is None else {
            "bpm": getattr(features, "bpm", None), "beats": len(getattr(features, "beats", ()) or ()),
            "downbeats": len(getattr(features, "downbeats", ()) or ()), "kicks": len(getattr(features, "kicks", ()) or ()),
            "snares": len(getattr(features, "snares", ()) or ()), "part_scores": dict(getattr(features, "part_scores", ()) or ())},
        "planned_cuts": metadata.get("cut_times"),
        "planned_cut_times_s": metadata.get("cut_times"),
        "sync_points_s": metadata.get("sync_points"),
        "rendered_cuts": {"found_in_picture": val.get("cuts_found_in_picture"), "matched": val.get("cuts_matched"),
                          "checked_against_audio": val.get("cuts_checked_against_audio"),
                          "coverage": val.get("cut_measurement_coverage"),
                          "audio_offset_vs_plan_ms": val.get("audio_offset_vs_plan_ms"),
                          "audio_drift_ms": val.get("audio_drift_ms")},
        "motion_alignment": metadata.get("motion_sync"),
        "playback_speeds": [{"slowmo": bool(a.get("slowmo")), "speed_ramp": bool(a.get("speed_ramp"))}
                            for a in metadata.get("shot_look") or []],
        "applied_effects": (v3r.get("sampling") or {}).get("effects"),
        "loop_strategy": {"sealed": metadata.get("loop_sealed"), "seam_ratio": metadata.get("loop_seam"),
                          **(val.get("loop") or {})},
        "quality_measurements": val, "measurement_coverage": {
            "cuts": val.get("cut_measurement_coverage"),
            "motion_unmeasurable_share": val.get("motion_unmeasurable_share"),
            "unmeasured": (val.get("verdict") or {}).get("unmeasured")},
        "fallbacks": {"format": None if fmt.get("applied") else fmt.get("why_not"),
                      "twist": None if twist.get("realised") else twist.get("reason")},
        "warnings": list((metadata.get("final_quality") or {}).get("warnings") or [])
                    + list((val.get("verdict") or {}).get("violations") or []),
        "rejections": (facts.get("production_funnel") or {}).get("rejected") if isinstance(facts.get("production_funnel"), dict) else None,
        "experiment_factor": facts.get("experiment"),
        "owner_overrides": {k: os.getenv(k) for k in OVERRIDES if os.getenv(k, "").strip() not in ("", "auto")},
        "performance_group": performance_group(metadata),
        "performance_model_version": facts.get("performance_model_version"),
        "learning_applied": facts.get("learning"),
        # from the start of the production (main.process), not from this module's late import
        "processing_time": round(time.time() - (started or STARTED), 1),
        "processing_time_from": "production start" if started else "manifest import (fallback)",
        "render_attempts": val.get("render_attempts") or metadata.get("render_attempts", 1),
        "corrections": v3r.get("corrections") or [],
        "export_sha256": metadata.get("sha256"),
        "experiment_id": "-".join(str(x) for x in (facts.get("experiment") or "control", facts.get("trend_variant") or "A",
                                                   (metadata.get("sha256") or "")[:12]) if x),
    }
    return _clean(m)


def performance_group(metadata: dict) -> dict:
    """The duo's v3 performance_memory.dimensions, filled with this production's values: the
    key under which later performance analysis groups the Reel (V3 learning stays REPORT_ONLY)."""
    from . import v3
    facts = metadata.get("reel_facts") or {}
    v3r = metadata.get("v3") or {}
    director = facts.get("director")
    dims = (v3.block(director).get("performance_memory") or {}).get("dimensions") or []
    values = {
        "platform": "per platform at measurement time",
        "track": str((metadata.get("track") or {}).get("id") or facts.get("track_id") or ""),
        "director_version": (metadata.get("creative_brief") or {}).get("director_version"),
        "format": (metadata.get("story_format") or {}).get("format"),
        "duration": facts.get("length_achieved"),
        "opening": (v3r.get("opening") or {}).get("strategy"),
        "loop": ((v3r.get("validation") or {}).get("loop") or {}).get("verified"),
        "twist": (v3r.get("twist") or {}).get("type") if (v3r.get("twist") or {}).get("active") else "none",
        "motion_sync": (v3r.get("validation") or {}).get("motion_sync_within_80ms"),
        "technique": sorted({e.get("kind") for e in (v3r.get("sampling") or {}).get("effects") or []}) or ["none"],
    }
    return {d: values.get(d) for d in dims}


def write(metadata: dict, path: Path, **kw) -> Path:
    path.write_text(json.dumps(build(metadata, **kw), ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return path
