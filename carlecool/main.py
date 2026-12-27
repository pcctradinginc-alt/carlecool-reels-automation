"""Preview-only CLI. Publication requires separate owner-approved Gmail workflow."""
from __future__ import annotations

import argparse
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import sys

from . import licences
from . import funnel
import atexit
atexit.register(lambda: funnel.save("reel"))

from .analysis import analyze_audio
from .aesthetic import editorial_brief
from .creative import load_profile, choose_shots, validate_profile
from .audio import locate_original
from .video import Video
from .naming import song_label
from .config import Settings
from .keywords import select_keywords
from .render import render_reel
from .soundcloud import fetch_tracks
from .state import load_state
from . import search_terms as _terms
from .history import (last_used, load_preview_history, locked_video_ids, oldest_first,
                      pick_preview_track, recent_video_ids)
from .video import download_video, gather_videos, fetch_owned_stock, record_coverr_download

MEMORY_REELS = 30  # clips shown in the last 30 preview mails are avoided (fresh ones first)
PRELINGER_CLIPS = 2  # public-domain home movies per Reel (4 made the edit a collage)


def caption_for(track, videos, copy: dict | None = None) -> str:
    """Song line (+ Spotify note / search line / question from captions.py when `copy` is
    given), hashtags, then ONE compact credits line at the very end (owner, 29 Nov:
    "Quellen schlichter und kleiner" — below the fold, the text stays readable)."""
    from . import captions
    caption = captions.head(song_label(track.title), copy, getattr(track, "permalink_url", "") or "") if copy else f"🎧 {song_label(track.title)}\n"
    if any(v.source == "ai" for v in videos):
        caption += "✨ Enthält KI-generierte Filmszenen (LTX-2.3)\n"
    tags = captions.tail(copy) if copy else "#carlecool #instrumental #electronic #rap #producer"
    credits = footage_credits(videos)
    return caption.rstrip() + "\n\n" + tags + ("\n\n" + credits if credits else "")


def footage_credits(videos) -> str:
    """All licence credits in one short line, separated by " · "."""
    def names(source):
        return list(dict.fromkeys(v.creator_name for v in videos
                                  if v.source == source and v.creator_name))
    parts = []
    if any(v.source == "coverr" for v in videos):
        who = names("coverr")
        parts.append("Footage by Coverr https://coverr.co"
                     + (" (" + ", ".join(f"Video by {n}" for n in who) + ")" if who else ""))
    if any(v.source == "pixabay" for v in videos):
        who = names("pixabay")
        parts.append("Pixabay https://pixabay.com"
                     + (" (" + ", ".join(f"Video by {n}" for n in who) + ")" if who else ""))
    if any(v.source == "nasa" for v in videos):
        parts.append("NASA (images.nasa.gov)")
    parts += names("wikimedia")
    if any(v.source == "openverse" for v in videos):  # "Author / Flickr via Openverse (CC BY 2.0)"
        who = [n if "via Openverse" in n else f"{n} via Openverse" for n in names("openverse")]
        parts += who or ["Photos via Openverse (CC licences)"]
    archives_used = list(dict.fromkeys((v.creator_name or "Prelinger Archives (public domain)")
                                       .replace(" (public domain)", "")
                                       for v in videos if v.source == "prelinger"))
    if archives_used:
        parts.append(", ".join(archives_used) + " (archive.org, public domain)")
    if any(v.source == "nara" for v in videos):
        parts.append("U.S. National Archives (catalog.archives.gov, public domain)")
    if any(v.source == "jfklibrary" for v in videos):
        parts.append("John F. Kennedy Presidential Library and Museum (jfklibrary.org, public domain)")
    eu = [v for v in videos if v.source == "europeana"]
    if eu:
        parts.append("Europeana: " + "; ".join(dict.fromkeys(
            f"{v.creator_name}, {(v.licence or '').replace(' (Europeana)', '')}" for v in eu)))
    pt = [v for v in videos if v.source == "peertube"]
    if pt:
        parts.append("PeerTube: " + "; ".join(dict.fromkeys(
            f"{v.creator_name}, {'CC0' if 'CC0' in (v.licence or '') else 'CC BY 4.0'}" for v in pt)))
    if any(v.source == "dvids" for v in videos):
        who = names("dvids")
        parts.append("DVIDS (dvidshub.net, public domain" + (": " + "; ".join(who) if who else "") + "). "
                     "The appearance of U.S. Department of War (DoW) visual information does not imply or "
                     "constitute DoW endorsement")
    return ("🎬 " + " · ".join(parts)) if parts else ""


MAX_PER_MOTIF = 2


def themes_enabled() -> bool:
    """One theme per Reel (owner, 26 Nov); CARLECOOL_THEMES=off restores the word mix."""
    return os.getenv("CARLECOOL_THEMES", "on").strip().lower() not in ("off", "false", "0", "no")


ARCHIVE_BONUS = 2  # extra archive films when the portrait stock is thin
NARA_CLIPS = 2  # National Archives segments per Reel (27 Nov)


def motif_of(video) -> str:
    """Search word a stock clip came from (its motif); "" for clips without one."""
    query = (getattr(video, "query", "") or "").strip().lower()
    return "" if video.source in ("owned", "ai") or query.startswith("wikimedia:") else query


LAST_DIRECTOR: str | None = None  # director of the current attempt (last-resort retry)
LAST_THEME: str | None = None  # theme of the current attempt (main.main retries once with another)
ATTEMPT = 1  # production attempt of this run (owner, 14 Dec: stored separately in the journal)
MAX_ATTEMPTS = 5  # same theme shorter, then other themes of the same director


class QualityTooLow(RuntimeError):
    """Not enough distinct footage: no review mail rather than a thin, repetitive Reel."""


MAX_SHOT_SECONDS = 4.0  # cinematic: merge_to_count holds a clip up to ~4.5 s (2 bars on slow songs)


def needed_distinct(planned_shots: int, length: float | None = None) -> int:
    """Distinct clips the quality minimum asks for (check_quality)."""
    import math
    # cinematic (28 Nov): the section-led cut has more short peak shots; a professional edit
    # reuses its best clips in other windows, so 60 % distinct clips are enough there.
    share = 0.75 if classic_pipeline() else 0.6
    needed = max(6, math.ceil(share * planned_shots))
    if not classic_pipeline() and length:
        # 29 Nov (owner: "endlich dauerhaft lösen"): the cinematic renderer merges shots
        # when clips are few (render.merge_to_count: fewer, longer shots, no repeats), so
        # the minimum is what THAT edit needs — one clip per ~4 s — not 60 % of the
        # planned shot count. Night failed four times with 4–6 good clips for 16–18 s.
        needed = min(needed, max(5, math.ceil(float(length) / MAX_SHOT_SECONDS)))
    return needed


def theme_gate_mark(video_id) -> None:
    """Owner, 14 Dec: signature inserts are exempt from every theme check."""
    from .theme_gate import mark_signature
    mark_signature(video_id)


def theme_gate_ids() -> set[str]:
    from .theme_gate import SIGNATURE_IDS
    return SIGNATURE_IDS


def check_quality(paths, planned_shots: int, signature_slots: dict, length: float | None = None,
                  what: str = "") -> None:
    """Minimum before rendering: distinct clips for ~75 % of the shots (each repeated clip
    is visible in a 30 s Reel). Reel #37 had 7 clips for 13 shots after Coverr stopped
    answering. CARLECOOL_MIN_QUALITY=off disables the check."""
    if os.getenv("CARLECOOL_MIN_QUALITY", "on").strip().lower() in ("off", "false", "0", "no"):
        return
    from .video import coverr_blocked
    distinct = len({str(p) for p in paths})
    needed = needed_distinct(planned_shots, length)
    if distinct >= needed:
        return
    reason = (f"Coverr refused requests (HTTP {coverr_blocked()}, hourly limit) — try again in about an hour"
              if coverr_blocked() else f"too few suitable {what or 'clips'} after the style filter")
    raise QualityTooLow(f"Quality minimum not met: {distinct} distinct clips for {planned_shots} shots "
                        f"(need {needed}); signature shots: {len(signature_slots)}. {reason}. "
                        "No review mail sent.")


def fill_up(reserve, accept, full) -> None:
    """Accept landscape fill-in clips one by one; a failing clip is skipped, never fatal.

    (Run 44607728662 crashed because Coverr's download-stats call returned 403 for a
    single fill-in clip; the portrait path already skipped such clips.)
    """
    for video, path in reserve:
        if full():
            break
        try:
            accept(video, path)
        except Exception as exc:
            from .video import describe_error
            print(f"Clip unavailable (skipped): {video.id}: {describe_error(exc)}")
            funnel.note(video, "download_errors")


def v2_director(previews: list[dict] | None = None, run_key: str = "") -> str | None:
    """Creative Director System V2: the director of this Reel when it is a v2 director.
    Regular slot: CARLECOOL_STYLE is the rotation's director (set by the guard). Manual test
    with style "auto": the least used active v2 director (never the music)."""
    from . import direction, directors
    wanted = os.getenv("CARLECOOL_STYLE", "auto").strip().lower()
    if wanted == "the_blaze":
        raise ValueError("The Blaze has been removed; choose an active director")
    if wanted not in ("", "auto"):
        return wanted if direction.is_v2(wanted) else None
    if previews is None:
        return None
    from . import style as style_pkg
    rotated = style_pkg.rotate_style(previews, run_key)
    return rotated if direction.is_v2(rotated) else None


def regular_slot() -> str | None:
    """Journal key of the regular slot this run makes (None = manual test / revision)."""
    return os.getenv("CARLECOOL_SLOT", "").strip() or None if os.getenv("CARLECOOL_REGULAR") == "1" else None


def journal_note(**fields) -> None:
    """Store a decision of a regular slot in its production journal (theme, song, switch ...)."""
    slot = regular_slot()
    if not slot or os.getenv("GITHUB_ACTIONS") != "true":
        return
    from . import production_journal
    try:
        production_journal.note(slot, int(os.environ["GITHUB_RUN_ID"]), attempt=ATTEMPT, **fields)
    except Exception as exc:  # the journal is evidence, never a reason to lose the Reel
        print("Production journal note not stored:", type(exc).__name__, exc)


def classic_pipeline() -> bool:
    return os.getenv("CARLECOOL_PIPELINE", "").strip().lower() == "classic"


def analyse_shots(selected, paths: list, output_dir: Path, ref_world: str | None) -> list[dict | None]:
    """Shot DNA per clip (shot_analysis.py); each path is replaced by its best window."""
    from . import scene_store, shot_analysis, sync_v4
    from .semantic import load_clip, semantic_enabled
    from .stylegate import load_neighbors
    clip = load_clip() if semantic_enabled() else None
    refs = load_neighbors(ref_world) if clip is not None else None
    out: list[dict | None] = []
    for i, path in enumerate(paths):
        try:
            dna = shot_analysis.cached_analyze(Path(path), clip=clip, references=refs)
            try:  # owner, 10 Dec: a weakness that made the owner replace clips counts against this one.
                # 27 Dec: it lowers the measured quality only when proven (score_audit.py); the owner's
                # bar for stock clips keeps it either way (_direct), so that bar is as strict as before
                from .replaced import trait_penalty
                from .score_audit import decides, source_of
                pen = trait_penalty(dna)
                if pen and dna.get("quality") is not None:
                    dna = ({**dna, "quality": round(float(dna["quality"]) - pen, 4)}
                           if decides("clips", "learned_traits", source_of([selected[i].id])) else
                           {**dna, "learned_penalty": pen})
            except Exception as exc:
                from .health import note
                note("learning", "replaced-clip trait penalty not applied", "warn", exc)
            # Retain documentary reunion windows instead of re-trimming them.
            # Sync V4: a private scene stays whole, its best window is only a bonus (clip_windows.py).
            whole = selected[i].source == "dvids" or selected[i].homecoming or (
                sync_v4.enabled() and scene_store.ID.fullmatch(str(selected[i].id)) is not None)
            cut = path if whole else shot_analysis.cut_to_window(Path(path), dna, output_dir / f"window_{i:02d}.mp4")
            if Path(cut) != Path(path):
                print(f"Best window of {selected[i].id}: {dna['best_start']:.1f}s + {dna['best_length']:.1f}s"
                      f" (quality {dna.get('quality')}, {dna.get('shot_size') or '?'})")
                paths[i] = Path(cut)
            out.append(dna)
        except Exception as exc:  # analysis is an improvement, never a reason to fail
            print(f"Shot analysis skipped for {selected[i].id}: {type(exc).__name__}")
            out.append(None)
    return out


def pick_song(tracks, wanted: str) -> str | None:
    """Manual run for one song (workflow input `song`): SoundCloud track id or part of the title."""
    wanted = (wanted or "").strip().lower()
    if not wanted:
        return None
    hit = next((t for t in tracks if t.id == wanted), None) or \
        next((t for t in tracks if wanted in (t.title or "").lower()), None)
    if hit is None:
        raise ValueError(f"Song '{wanted}' not found in the song pool")
    print(f"Song chosen manually: {hit.title}")
    return hit.id


class ReelRun:
    """Working state of one Reel, handed from stage to stage (audit, 13 Dec: process() was
    1,250 lines in one function). Each stage takes what it reads and keeps what later stages
    read; `run.keep(locals(), …)` skips names a stage left unbound, exactly as before."""

    def __init__(self, **values):
        self._values = dict(values)  # apart from the methods: a stage variable is called "keep"

    def __contains__(self, name: str) -> bool:
        return name in self._values

    def peek(self, name: str, default=None):
        """A value without taking it (the learning record is filled in by later stages)."""
        return self._values.get(name, default)

    def take(self, *names: str):
        values = tuple(self._values[n] for n in names)
        return values if len(values) > 1 else values[0]

    def keep(self, scope: dict, *names: str) -> None:
        for n in names:
            if n in scope:
                self._values[n] = scope[n]


PRODUCTION_STARTED: float | None = None  # audit 15 Dec: the manifest's processing time starts HERE


def process(publish: bool, *, track_id: str | None = None, creative_profile: dict | None = None) -> None:
    global PRODUCTION_STARTED
    import time as _time
    PRODUCTION_STARTED = _time.time()
    run = ReelRun(publish=publish, track_id=track_id, creative_profile=creative_profile)
    _choose_song(run)
    _choose_style_and_theme(run)
    _search_stock(run)
    _select_stock_and_library(run)
    _add_archive_footage(run)
    _fill_with_stock(run)
    _prepare_shots(run)
    _direct(run)
    _plan_hooks(run)
    _check_theme_and_coherence(run)
    _plan_story(run)
    _render(run)
    _write_metadata(run)


def _choose_song(run: "ReelRun") -> None:
    """Settings, song, length and song part (one test factor per Reel), audio features."""
    creative_profile, publish, track_id = run.take("creative_profile", "publish", "track_id")
    from . import video as video_provider
    video_provider.COVERR_REQUESTS = 0
    COVERR_BLOCK = video_provider.COVERR_BLOCK
    COVERR_BLOCK["status"] = None  # fresh for every Reel (also for revisions in one process)
    if publish:
        raise RuntimeError("Direct publication is disabled; use the human-approved Gmail workflow")
    config = Settings()
    config.validate()
    state = load_state()
    previews = load_preview_history()
    from . import songpool
    pool = songpool.load()
    tracks = fetch_tracks(config, pool=pool)
    if not tracks:
        raise RuntimeError("No public SoundCloud tracks found")
    profile = validate_profile(creative_profile) if creative_profile is not None else load_profile()
    output_dir = Path("output")
    output_dir.mkdir(exist_ok=True)
    destination = output_dir / "original.mp3"
    if track_id is None:
        track_id = pick_song(tracks, os.getenv("CARLECOOL_SONG", ""))
    # Creative Director System V2 (owner brief, 13 Dec): the director is fixed first (rotation),
    # then the theme, then the song and the song part; the music never changes the director.
    import secrets as _secrets
    edition_key = os.getenv("GITHUB_RUN_ID") or _secrets.token_hex(8)
    director_v2 = v2_director(previews, edition_key)
    theme_v2 = None
    # One-scene test (owner, 22 Dec): arm, theme and song of this slot's pair
    from . import edit_test
    edit = (edit_test.assignment(regular_slot()) if regular_slot()
            else edit_test.manual(os.getenv("CARLECOOL_EDIT_ARM", "").strip().lower()))
    if edit and (director_v2 != edit["director"]
                 or edit["theme"] in os.getenv("CARLECOOL_THEME_EXCLUDE", "").split(",")):
        print("One-scene test: this Reel does not count (other director or too little material)")
        edit = None
    if director_v2:
        from . import direction, programme
        problems = direction.validate(director_v2)
        from . import directors as _dirs_v3, v3 as _v3
        if (_dirs_v3.get(director_v2) or {}).get("v3") is not None:
            problems += _v3.validate(director_v2)  # Creative Engine V3: schema of the duo block
        if problems:
            raise RuntimeError("Director profile invalid: " + "; ".join(problems))
        forced_theme = edit["theme"] if edit else os.getenv("CARLECOOL_THEME", "").strip().lower()
        excluded = [t.strip() for t in os.getenv("CARLECOOL_THEME_EXCLUDE", "").split(",") if t.strip()]
        # a theme with "rotation": "off" (e.g. homecoming_kindness) can still be chosen by hand
        if director_v2 == "diamond_visuals" and forced_theme and forced_theme not in (
                (_dirs_v3.get(director_v2) or {}).get("themes") or {}):
            raise ValueError("Diamond Visuals supports only grace_grit, street_sports and blur_club")
        requested_group = (forced_theme if forced_theme in _dirs_v3.theme_groups(director_v2)
                           and forced_theme not in (_dirs_v3.get(director_v2) or {}).get("themes", {}) else None)
        if forced_theme and (forced_theme in programme.theme_candidates(director_v2) or
                             forced_theme in ((_dirs_v3.get(director_v2) or {}).get("themes") or {})):
            theme_v2 = forced_theme
        else:
            producible = None
            if os.getenv("CARLECOOL_MATERIAL_CHECK", "on").lower() not in ("off", "0", "false"):
                from . import material
                from .history import locked_video_ids
                open_themes = [t for t in programme.theme_candidates(director_v2) if t not in excluded
                               and (not requested_group or t in _dirs_v3.theme_groups(director_v2)[requested_group]["motifs"])]
                if not open_themes:
                    raise RuntimeError(f"{director_v2}: no theme left to choose")
                producible, measured = material.feasible_themes(director_v2, open_themes, locked_video_ids(previews))
                journal_note(material_check={t: v["total"] for t, v in measured.items()})
            theme_v2 = programme.choose_theme(director_v2, previews, edition_key, exclude=excluded,
                                              producible=producible, requested_group=requested_group)
        print(f"Creative Director: {director_v2} (v{direction.version(director_v2)}) · theme {theme_v2}"
              + (f" (switched from {', '.join(excluded)} for lack of material)" if excluded else ""))
        journal_note(director=director_v2, director_version=direction.version(director_v2), theme=theme_v2,
                     theme_group=(_dirs_v3.theme_group(director_v2, theme_v2) or {}).get("id"),
                     **({"events": [{"theme_switch": {"from": excluded, "to": theme_v2,
                                                      "reason": "too little on-theme material"}}]} if excluded else {}))
    if track_id is None and edit:
        track_id = edit_test.partner_song(previews, edit["pair"])
        if track_id:
            print(f"One-scene test: same song as the other Reel of pair {edit['pair']}")
    if track_id is None and director_v2:
        from . import programme
        ranked = programme.rank_songs(tracks[:20], director_v2, theme_v2, previews, edition_key)
        for candidate, why in ranked:
            try:
                destination.unlink(missing_ok=True)
                locate_original(candidate, destination)
                track_id = str(candidate.id)
                print(f"Song for {director_v2}/{theme_v2}: {candidate.title} {why}")
                break
            except FileNotFoundError:
                destination.unlink(missing_ok=True)
                print(f"Skipping SoundCloud ID {candidate.id}: no authorized original audio available")
        if track_id is None:
            raise FileNotFoundError("No artist-authorized original audio among the newest 20 tracks")
    if track_id is not None:
        track = next((t for t in tracks if t.id == str(track_id)), None)
        if track is None and pool.get("mode") != "all":
            # Revision of a Reel made before the song pool was limited: look in the newest uploads.
            track = next((t for t in fetch_tracks(config) if t.id == str(track_id)), None)
        if track is None:
            raise ValueError('Revision track no longer appears in latest 20 SoundCloud uploads')
        audio = locate_original(track, destination)
    else:
        # Keep balanced random rotation, but skip tracks lacking artist-authorized
        # original audio; no SoundCloud stream ripping or unlicensed substitute.
        remaining = list(tracks[:20])
        while remaining:
            track = pick_preview_track(remaining, previews)
            try:
                destination.unlink(missing_ok=True)
                audio = locate_original(track, destination)
                break
            except FileNotFoundError:
                destination.unlink(missing_ok=True)
                print(f"Skipping SoundCloud ID {track.id}: no authorized original audio available")
                remaining = [candidate for candidate in remaining if candidate.id != track.id]
        else:
            raise FileNotFoundError(
                "No artist-authorized original audio among the newest 20 tracks; "
                "check SoundCloud owner RSS publication or send a private Gmail master")
    print(f"Selected track: {track.title} (SoundCloud ID {track.id})")
    fixed_start = 0.0 if profile["music"] == "beginning" else None
    # Unique GitHub run identity changes the art direction on every new email.
    # Local/manual runs also get a fresh seed, while tests can pass a fixed seed.
    edition = edition_key
    # Length test (≈12 s vs ≈30 s, per song in turn) and what the numbers taught so far.
    from . import performance
    perf_model = performance.load_model()
    from . import hook_experiment
    batch_capacity = int(os.getenv("CARLECOOL_HOOK_BATCH_SIZE") or 0)
    winner = (perf_model.get("song_hooks") or {}).get(str(track.id), {}).get("strategy")
    winner = winner if winner in hook_experiment.STRATEGIES else None
    # Audit 15 Dec: a hook winner steers production only in CONTROLLED_APPLICATION with a model
    # that passes the gate (version, platform, age, evidence); OFF / REPORT_ONLY only report it.
    if winner and (performance.learning_mode() != "controlled_application" or performance.model_gate(perf_model)):
        print(f"Hook winner {winner} reported only (learning {performance.learning_mode()}"
              + (f"; {performance.model_gate(perf_model)}" if performance.model_gate(perf_model) else "") + ")")
        winner = None
    hook_batch = batch_capacity > 0 and not classic_pipeline() and not regular_slot()
    test_hooks = []
    if hook_batch and not winner:
        test_hooks = hook_experiment.STRATEGIES[:batch_capacity]
    # Audit, 13 Dec: learned results are REPORTED (mail line) and never drive production
    # automatically (former CARLECOOL_PERFORMANCE_APPLY, always off, removed).
    perf_report = perf_model if performance.learning_mode() != "off" else {}
    # Creative Engine V3: OFF / REPORT_ONLY (default) / CONTROLLED_APPLICATION (decided results only,
    # 70 / 30 exploration); every application is recorded in reel_facts["learning"]
    perf_model, learning = performance.applied_model(perf_model, edition)
    print(f"Learning: {learning['mode']}" + (f", eligible {learning['eligible']}" if learning.get("eligible") else "")
          + (f", blocked: {learning['blocked']}" if learning.get("blocked") else ""))
    # Audit, 13 Dec: ONE test factor per Reel; the others stay at their control value
    from . import experiments
    experiment = experiments.choose(edition, hook_batch=hook_batch)
    experiment_overrides: list[str] = []
    print(f"Experiment of this Reel: {experiment} (other factors at control: "
          + ", ".join(f"{k}={v}" for k, v in experiments.CONTROL.items() if k != experiment) + ")")
    length_choice = performance.choose_length(track.id, previews, config.reel_seconds, edition, perf_model,
                                              director=director_v2)
    edit_take = None
    takes = []
    if edit:
        experiment = "edit"  # every other factor stays at its control value
        print(f"One-scene test: arm {edit['arm']}, pair {edit['pair'] or 'none (manual trial)'}")
        if edit["arm"] == "one_scene":
            takes = edit_test.open_takes(edit_test.config(), previews)
            if not takes:
                raise QualityTooLow("One-scene test: no unused take left")
            lo, hi = edit_test.window(takes)
            length_choice = {"bucket": performance.bucket((lo + hi) / 2), "target": round((lo + hi) / 2, 2),
                             "min": lo, "max": hi, "reason": "one-scene test"}
    print(f"Reel length: {length_choice['bucket']} ({length_choice['min']:.0f}–{length_choice['max']:.0f} s, "
          f"whole bars; {length_choice['reason']})")
    from .verdicts import avoid_excerpt
    avoid_part = avoid_excerpt(track.id)
    if fixed_start is not None:
        excerpt_choice = {"excerpt": "start", "reason": "profile: beginning"}
        experiment_overrides.append("excerpt")
    elif experiment == "excerpt" or os.getenv("CARLECOOL_EXCERPT", "").strip():
        excerpt_choice = performance.choose_excerpt(track.id, previews, edition, avoid_part)
        if excerpt_choice["reason"] == "manual" or avoid_part:
            experiment_overrides.append("excerpt")
    elif avoid_part == experiments.CONTROL["excerpt"]:
        # owner verdict "Songstelle passt nicht" on the control part: another part, not a test
        excerpt_choice = performance.choose_excerpt(track.id, previews, edition, avoid_part)
        experiment_overrides.append("excerpt")
    else:
        excerpt_choice = {"excerpt": experiments.CONTROL["excerpt"],
                          "reason": f"control (this Reel tests {experiment})"}
    print(f"Song part: {excerpt_choice['excerpt']} ({excerpt_choice['reason']})")
    if director_v2:
        journal_note(song={"track_id": str(track.id), "title": track.title}, excerpt=excerpt_choice["excerpt"])
    features = analyze_audio(str(audio), length_choice["target"], track.genre, fixed_start=fixed_start,
                             excerpt=excerpt_choice["excerpt"],
                             window=(length_choice["min"], length_choice["max"]), track_id=str(track.id))
    reel_length = float(features.reel_length or length_choice["target"])
    if takes:
        edit_take = edit_test.choose_take(takes, reel_length)
        if edit_take is None:
            raise QualityTooLow(f"One-scene test: no take fills {reel_length:.2f} s")
        print(f"One-scene test: take {edit_take['id']} for {reel_length:.2f} s")
    print(f"Estimated musical features: BPM={features.bpm}, mood={features.mood}, "
          f"energy={features.energy}, analyzer={features.analyzer}, length={reel_length:.2f}s, "
          f"hook at {features.hook_at:.2f}s")
    if getattr(features, "part_scores", ()):
        print("Song part properties: " + ", ".join(f"{k} {v:.2f}" for k, v in features.part_scores))
    run.keep(locals(),
             "audio", "config", "director_v2", "edition", "excerpt_choice", "experiment", "experiment_overrides", "features", "theme_v2",
             "hook_batch", "length_choice", "output_dir", "perf_model", "perf_report", "previews", "profile",
             "reel_length", "state", "test_hooks", "track", "winner", "learning", "edit", "edit_take")


def _choose_style_and_theme(run: "ReelRun") -> None:
    """Clip memory, cover palette, director, theme, scene and search phrases."""
    (director_v2, edition, features, output_dir, previews, profile, state, theme_v2, track, excerpt_choice) = run.take(
        "director_v2", "edition", "features", "output_dir", "previews", "profile", "state", "theme_v2", "track",
        "excerpt_choice")
    recent = recent_video_ids(previews)
    # Owner, 6 Dec: clips of the last CLIP_LOCK_DAYS days are locked (every source); thin
    # material falls back to the clip used longest ago, never to yesterday's.
    # Owner, 13 Dec: focus Reels (one sport) failed for lack of clips — 1000 locked clips;
    # a focus Reel only skips the last 3 days' clips.
    locked = locked_video_ids(previews, days=3 if os.getenv("CARLECOOL_FOCUS", "").strip() else None)
    used_at = last_used(previews)
    print(f"Clip lock: {len(locked)} clips from the last days are locked")
    keep = prefer_clips()
    if run.take("edit_take"):  # a montage may have shown two seconds of this take before
        keep = set(keep) | {run.take("edit_take")["id"]}
    if keep:  # "replace" revision: the clips the owner kept may be used again
        locked -= keep
        print(f"Replace revision: {len(keep)} kept clips exempt from the lock")
    recent.update(video_id for record in state.get("published", [])[-6:]
                  for video_id in record.get("video_ids", []))
    recent -= keep
    # The album cover comes FIRST: it picks the style package, what we search for,
    # how candidates are ranked before download and how every clip is graded.
    cover = None
    if os.getenv("CARLECOOL_COVER_MATCH", "true").lower() in ("true", "1", "yes"):
        from .cover_visual import fetch_cover
        candidate_cover = output_dir / "public_cover"
        if fetch_cover(getattr(track, "artwork_url", ""), candidate_cover):
            cover = candidate_cover
    from . import style as style_pkg
    # Owner's remembered choice for this song (/revise stil …) beats cover and music.
    from . import songstyle, themes
    remembered_scene = (themes.for_track(track.id) if themes_enabled() and not classic_pipeline()
                        and not director_v2 else None)
    style_override = director_v2 or profile.get("style", "auto")
    if (style_override in ("", "auto") and songstyle.for_track(track.id) and not director_v2
            and not os.getenv("CARLECOOL_DIRECTORS_RETRY")):  # the last-resort retry switches director
        style_override = songstyle.for_track(track.id)
        print(f"Style remembered for this song: {style_override}")
    if (remembered_scene and style_override in ("", "auto") and style_pkg.mode() == "auto"
            and not os.getenv("CARLECOOL_THEME") and not os.getenv("CARLECOOL_DIRECTORS_RETRY")
            and remembered_scene[1] not in os.getenv("CARLECOOL_THEME_EXCLUDE", "").split(",")):
        style_override = remembered_scene[0]
    rotated = None
    if (style_override in ("", "auto") and style_pkg.mode() == "auto" and style_pkg.rotation_enabled()):
        # Owner, 25 Nov: Lana / Rubin / Night in even rotation instead of cover detection.
        rotated = style_pkg.rotate_style(previews, edition)
        # Owner, 28 Nov ("es muss besser werden"; #92: song fit 0.41): the music may overrule
        # the rotation when the song clearly suits the other director far better.
        if themes_enabled():
            from . import directors as _dirs, themes as _themes
            classes = _themes.music_classes(features)
            fits = {n: max([_themes.music_fit(n, t, classes) or 0.0 for t in _themes.THEMES.get(n, {})] or [0.0])
                    for n in _dirs.active()}
            best = max(fits, key=fits.get) if fits else rotated
            if fits.get(rotated, 0.0) < 0.5 and fits.get(best, 0.0) >= 0.7 and best != rotated:
                print(f"Director by music: {best} (fit {fits[best]:.2f}) instead of {rotated} ({fits[rotated]:.2f})")
                rotated = best
        style_override = rotated
    from . import directors
    requested_director = style_pkg.mode() if style_override in ("", "auto") else style_override
    explicit_theme = os.getenv("CARLECOOL_THEME", "").strip().lower()
    scene_name = explicit_theme or (
        remembered_scene[1] if remembered_scene else "")
    requested_scene = themes.THEMES.get(requested_director, {}).get(scene_name) or {}
    use_assigned_director = (remembered_scene and requested_director == remembered_scene[0]
                             and not os.getenv("CARLECOOL_THEME")
                             and scene_name not in os.getenv("CARLECOOL_THEME_EXCLUDE", "").split(","))
    if director_v2:
        style_decision = directors.decision(director_v2)
        style_decision["basis"] = ("rotation slot " + (regular_slot() or "")) if regular_slot() else "manual test"
    elif (explicit_theme and requested_scene and directors.get(requested_director)) or use_assigned_director:
        style_decision = directors.decision(requested_director)
    else:
        style_decision = style_pkg.analyze(cover, override=style_override, features=features)
    if rotated:
        if (directors.get(rotated) or {}).get("variant") != "night":
            style_decision["variant"] = None  # a dark cover no longer turns Lana into Night
        style_decision["basis"] = f"rotation ({rotated})"
    style_name = style_decision.get("style")
    style_variant = style_decision.get("variant")
    # Creative Director (27 Nov): one file in directors/ steers themes, search, look, effects.
    director = style_decision.get("director") or directors.for_style(style_name, style_variant)
    directors.use(director)
    style_decision["director"] = directors.current()
    global LAST_DIRECTOR
    LAST_DIRECTOR = directors.current()
    ref_world = ((directors.get(director) or {}).get("references")
                 or ("night" if style_variant == "night" else style_name))
    if director_v2 and (REF_DIR_V2 / f"{director_v2}.json").is_file():
        # owner stills of the director's reference films (scripts/build_style_refs.py)
        ref_world = director_v2
    print(f"Style: {style_pkg.label(style_decision)} ({style_decision.get('basis')})"
          f" · Creative Director: {directors.current() or 'legacy'}")
    # Owner, 26 Nov: ONE theme per Reel (search words, roles, archive share, text line).
    theme = (theme_v2 if director_v2 else
             themes.choose(style_name, style_variant, previews, edition, features) if themes_enabled() else None)
    if (remembered_scene and directors.current() == remembered_scene[0] and not directors.theme_groups(director_v2)
            and not os.getenv("CARLECOOL_THEME")
            and remembered_scene[1] not in os.getenv("CARLECOOL_THEME_EXCLUDE", "").split(",")):
        theme = remembered_scene[1]
    # Owner, 11 Dec: one world per Reel — a merged theme (Old Money Hamptons, Wild West ...)
    # hands this Reel ONE of its worlds; search, look, archive years and library clips follow it.
    roof_theme = theme
    world_reel = False
    if theme and not classic_pipeline():
        world = themes.pick_world(style_name, style_variant, theme, previews, edition)
        world_reel = len(themes.worlds(style_name, style_variant, theme)) > 1
        themes.use_world(style_name, style_variant, theme, world)
        theme = world or theme
    else:
        themes.use_world(style_name, style_variant, None, None)
    from . import stylegate as _people_gate  # owner, 9 Dec: sports themes allow men as main subject
    _people_gate.PEOPLE_ALL = (themes.get(style_name, style_variant, theme) or {}).get("people") == "all"
    # Creative Director System V2: binding theme membership and the one direction plan of this Reel
    from . import theme_gate as _topic_gate, direction as _direction
    topic_rule = _topic_gate.use_topic(directors.current(), theme) if director_v2 else _topic_gate.use_topic(None, None)
    from .verdicts import feedback as _director_feedback
    direction_plan = (_direction.reel_plan(director_v2, theme, previews, edition,
                                           feedback=_director_feedback(theme, director_v2))
                      if director_v2 else {})
    from . import v3 as v3_mod
    if direction_plan:
        print("Direction: " + _direction.summary_line(direction_plan))
        _people_gate.WANTED[director_v2] = tuple(dict.fromkeys(
            list((directors.get(director_v2) or {}).get("wanted") or []) + direction_plan["wanted"]
            + v3_mod.wanted_prompts(director_v2)))
        journal_note(bildwelt=direction_plan.get("bildwelt"), dominant_colour=direction_plan.get("dominant_colour"))
    # Creative Engine V3 (story first): format, twist, branding and the creative brief are fixed
    # HERE, before any footage is searched; the brief's camera language / footage prompts are
    # already in the CLIP wanted prompts above
    creative_brief, format_choice, twist_choice, branding_choice = {}, None, None, None
    if director_v2 and v3_mod.block(director_v2) and not classic_pipeline():
        from . import branding as branding_mod, brief as brief_mod, formats as formats_mod, twist as twist_mod
        forced_format = next((v for v in (os.getenv("CARLECOOL_FORMAT", ""), os.getenv("CARLECOOL_HOOK", ""))
                              if v.strip().lower() in formats_mod.FORMATS), "")
        if forced_format:
            os.environ["CARLECOOL_FORMAT"] = forced_format.strip().lower()
        twist_choice = twist_mod.choose(director_v2, edition)
        sport_duo = director_v2 == "sport"
        if twist_choice.get("means") == "impossible_loop" and not forced_format:
            format_choice = {"format": "impossible_loop", "reason": "twist circular_narrative"}
            twist_choice["realised"] = None  # judged after rendering (story_format.applied + loop)
        else:
            format_choice = formats_mod.choose(edition, sport=sport_duo,
                                               weights=v3_mod.format_weights(director_v2, sport=sport_duo))
        branding_choice = branding_mod.choose(director_v2, (run.take("edit") or {}).get("pair") or edition)
        if not os.getenv("CARLECOOL_SIGNATURE"):
            os.environ["CARLECOOL_SIGNATURE"] = "on" if branding_choice["signature"] else "off"
        creative_brief = brief_mod.make(director_v2, track_id=str(track.id), excerpt=excerpt_choice["excerpt"],
                                        theme=theme, format_choice=format_choice, twist=twist_choice,
                                        run_key=edition)
        print(f"Creative brief: {creative_brief.get('creative_concept')} | format {format_choice['format']} "
              f"({format_choice['reason']}) | twist {twist_choice.get('type') if twist_choice.get('active') else 'none'} "
              f"({twist_choice.get('reason')}) | branding {branding_choice['variant']}")
    from . import pixabay as _pixabay_cat
    sport_topic = _people_gate.PEOPLE_ALL
    if director_v2:  # V2: the Pixabay sports category only for themes about a sport
        _groups = json.loads(_direction.VOCABULARY.read_text(encoding="utf-8")).get("groups", {})
        sport_topic = bool(set((topic_rule or {}).get("topics") or ()) & set(_groups.get("sport", ())))
    _pixabay_cat.CATEGORY = "sports" if sport_topic else ""
    if _people_gate.PEOPLE_ALL:
        print("People: men and women allowed" + ("; Pixabay category: sports" if sport_topic else ""))
    # Owner, 11 Dec: sports Reels on a wild song get more action (faster cuts on the hits,
    # the most moving stretch of every clip, a moving opener) — see render.action_mode.
    wild = features.energy >= 0.6 and (features.bpm >= 115 or getattr(features, "percussive", 0.0) >= 0.35)
    sporty = _people_gate.PEOPLE_ALL or theme in ("skate", "surf") or bool(themes.focus())
    if director_v2:  # V2: a sports edit only for themes about a sport (not friendship with men)
        sporty = sport_topic
    required_session = (os.getenv("CARLECOOL_SPORT_SESSION") or None) if sporty else None
    if sporty and wild and not os.getenv("CARLECOOL_ACTION"):
        os.environ["CARLECOOL_ACTION"] = "on"
    if os.getenv("CARLECOOL_ACTION", "").lower() in ("1", "true", "yes", "on"):
        print(f"Action mode: on (sports theme, energy={features.energy}, BPM={features.bpm:.0f})")
    song_motif = themes.song_motif(track.id) if remembered_scene == (directors.current(), theme) else None
    if song_motif:
        print(f"Song motif: {song_motif['reference']} · {song_motif['brief']}")
    scene = (themes.get(style_name, style_variant, theme) or {}) if not classic_pipeline() else {}
    from . import human_moments, storytelling
    director_config = directors.get(directors.current()) or {}
    goodvibes = storytelling.goodvibes_turn(director_config, features) and not classic_pipeline()
    kindness = not classic_pipeline() and (
        (directors.current() == "lana" and (theme == "warm" or (theme == "california" and goodvibes)))
        or (directors.current() == "anthony_mandler" and theme == "kindness")
    )
    scene_prompts = scene.get("archive_prompts") if scene.get("scene_reject") else None
    if director_v2 and topic_rule and not classic_pipeline():
        # V2: the CLIP scene check sees the theme's own motifs and the excluded topics
        # audit 13 Dec (F05): plus scenes that contradict every theme (office, product shot …)
        scene = dict(scene, scene_reject=tuple(f"a film still of {t.replace('_', ' ')}"
                                               for t in topic_rule["forbid"][:12])
                     + ("an office or business meeting", "a product advertisement", "a computer screen",
                        "an abstract animated background"))
        scene_prompts = tuple(f"a film still of {w}" for w in list(scene.get("words") or ())[:8])
    global LAST_THEME
    LAST_THEME = roof_theme  # a retry for lack of material skips the whole roof theme
    # a theme may bring its own reference images (owner, 29 Nov: club-sport references)
    theme_refs = (themes.get(style_name, style_variant, theme) or {}).get("references") if theme else None
    if theme_refs:
        ref_world = theme_refs
        print(f"Theme references: {theme_refs}")
    theme_fit = None
    if theme:
        classes = themes.music_classes(features)
        fit = theme_fit = themes.music_fit(themes.key_for(style_name, style_variant), theme, classes)
        print(f"Theme: {theme} ({themes.get(style_name, style_variant, theme)['label']}) — music {classes}"
              f", fit {fit if fit is None else round(fit, 2)}; timbre {getattr(features, 'timbre_hz', 0):.0f} Hz,"
              f" percussive {getattr(features, 'percussive', 0):.2f}, dynamics {getattr(features, 'dynamics', 0):.2f}")
    # Phase 1 (audit A1): with a theme the search words come from the theme alone; the
    # profile / cover / trend phrases were computed and then thrown away — now skipped.
    style_words = (themes.words(style_name, style_variant, theme, edition, style_pkg.SEARCH_LANES,
                                theme_only=not classic_pipeline())
                   if theme else style_pkg.search_queries(style_decision, run_key=edition))
    cover_choice = {"method": "theme" if theme else "disabled", "queries": [], "lanes": []}
    trend_signals = {"status": "not used (theme-led search)" if theme else "disabled", "topics": []}
    if theme:
        keywords = style_words  # no off-theme cover/profile phrase (Reel #54)
        if not classic_pipeline():
            # Phase 2: the film idea leads — the theme's dominant motifs are searched first
            from .creative_director import search_order
            dominant = list((themes.get(style_name, style_variant, theme) or {}).get("words") or [])[:4]
            if song_motif:
                dominant = list(song_motif.get("gesture_words", ())) + dominant
            keywords = search_order(dominant, keywords, fixed=0)
    else:
        # Without a theme (theme rotation off): profile lanes + cover phrases as before.
        style_profile = validate_profile(dict(profile, weights=style_pkg.blended_weights(
            profile["weights"], style_name, style_variant)))
        keywords = choose_shots(style_profile, track_id=track.id, mood=features.mood,
                                energy=features.energy, limit=3, run_key=edition)
        if cover is not None:
            from .curation import cover_queries, merge_queries
            cover_choice = cover_queries(cover, style_profile["weights"], run_key=edition)
            if cover_choice.get("queries"):
                keywords = merge_queries(cover_choice, keywords)
                print(f"Cover-led search ({cover_choice['method']}): {cover_choice['queries']}")
        if os.getenv("CARLECOOL_TRENDS", "false").lower() in ("true", "1", "on"):
            from .trend_signals import fetch_signals, apply_trend
            trend_signals = fetch_signals()
            keywords = apply_trend(keywords, trend_signals)
        if style_words:
            keywords = style_words + [k for k in keywords if k not in style_words][:1]
    if kindness:
        keywords = list(dict.fromkeys([*human_moments.kindness_queries(edition), *keywords]))[:len(keywords)]
    if direction_plan and topic_rule:
        # the image world's own motifs, only where they belong to the theme (no off-topic search)
        extra = [w for w in direction_plan.get("search_extra") or ()
                 if _topic_gate._topic_hit(w, topic_rule["topics"], topic_rule["terms"])]
        if extra:
            keywords = list(dict.fromkeys(extra + list(keywords)))
    print(f"Video search phrases ({len(keywords)}): {keywords}")
    run.keep(locals(),
             "cover", "cover_choice", "direction_plan", "director_config", "goodvibes", "keep", "keywords", "kindness", "locked", "topic_rule",
             "recent", "ref_world", "required_session", "roof_theme", "scene", "scene_prompts", "song_motif",
             "sporty", "style_decision", "style_name", "style_variant", "style_words", "theme", "theme_fit",
             "trend_signals", "used_at", "wild", "world_reel",
             "creative_brief", "format_choice", "twist_choice", "branding_choice")


def _search_stock(run: "ReelRun") -> None:
    """Stock search (Coverr, Pixabay) and ranking against the cover / style."""
    from . import stylegate as _people_gate
    from . import directors
    from . import sport_edit
    from . import style as style_pkg
    from . import themes
    (config, cover, edition, features, keep, keywords, locked, output_dir, previews, recent, ref_world,
     sporty, style_name, style_variant, style_words, theme, used_at) = run.take(
        "config", "cover", "edition", "features", "keep", "keywords", "locked", "output_dir", "previews",
        "recent", "ref_world", "sporty", "style_name", "style_variant", "style_words", "theme", "used_at")
    from . import search_rotation
    funnel.META["theme"] = theme
    from . import decisions as _decisions
    _decisions.set_theme(theme)  # scene marks of the reject form count only in their theme
    search_rotation.THEME_KEY = f"{themes.key_for(style_name, style_variant)}/{theme}" if theme else ""
    from . import mixes
    if mixes.of(theme):
        run.keep({"candidates": [], "focus_family": None, "long_memory": set(),
                  "prerank": [], "style_fit": {}}, "candidates", "focus_family", "long_memory", "prerank", "style_fit")
        return  # the private approved archives of the mix are the entire palette
    if config.coverr_key:
        apply_coverr_plan()
    candidates = gather_videos(config.coverr_key, features.mood, recent, wanted=(150 if _people_gate.PEOPLE_ALL else 60), keywords=keywords,
                               max_lanes=len(keywords), exact=style_pkg.search_ladders(style_words))
    # Documentary rescues are unsuitable for the California Good Vibes lane.
    if theme == "warm" and run.take("kindness"):
        from .video import fallback_videos
        candidates.extend(fallback_videos(recent, kindness=True))
    focus_family = themes.focus_plan(edition)[0] if themes.focus() else None
    candidates = [
        v for v in candidates
        if not v.sport_profile or (
            sporty and v.sport_profile == directors.current()
            and (not v.id.startswith("sport-f1-") or focus_family == "motorsport")
            and (not focus_family or themes.sport_of(v.title) == focus_family)
        )
    ]
    if sporty and not classic_pipeline():
        candidates = sport_edit.running_world(candidates, edition, set(recent) | locked, keep)
    search_rotation.save()  # before any filter can fail the run
    # Across Reels: clips from the last MEMORY_REELS previews are only used when there are
    # not enough fresh ones (no extra Coverr requests: same search, re-ordered).
    long_memory = (recent_video_ids(previews, limit=MEMORY_REELS) | locked) - keep
    fresh = [v for v in candidates if v.id not in long_memory]
    # Owner, 14 Dec (run 49255458811): 98 "fresh" candidates were almost all off theme while the
    # on-theme clips sat in the lock and were thrown away. Locked clips now always stay behind
    # the fresh ones as reserve (oldest use first): the theme gate decides, the lock only orders.
    candidates = fresh + oldest_first([v for v in candidates if v.id in long_memory], used_at)
    print(f"Clip memory: {len(fresh)} fresh candidates, "
          f"{len(candidates) - len(fresh)} seen in the last {MEMORY_REELS} Reels or locked days kept as reserve (oldest use first)")
    from .curation import rank_candidates
    style_fit: dict[str, float] = {}
    candidates, prerank = rank_candidates(candidates, cover, output_dir / "thumbs", keep=18,
                                          world=style_name, style_fit=style_fit,
                                          ref_world=ref_world)
    if len(fresh) < 16:  # ranking must not pull stale clips in front of fresh ones
        candidates = ([v for v in candidates if v.id not in long_memory]
                      + oldest_first([v for v in candidates if v.id in long_memory], used_at))
    if (directors.current() == "anthony_mandler" and not classic_pipeline()
            and not os.getenv("CARLECOOL_DVIDS_ONLY") and theme in ("kindness", "family_homecoming")):
        # owner, 22 Dec: Mandler took over the warm themes, with the owner's own clips first
        from .human_moments import owner_stock
        excluded = long_memory | (set(recent) - keep) | set(_people_gate.blocked_clips())
        candidates = owner_stock(theme, edition, excluded) + candidates
    if prerank:
        print(f"Pre-download ranking kept {len(prerank)} of the candidate clips")
    run.keep(locals(), "candidates", "focus_family", "long_memory", "prerank", "style_fit")


def _select_stock_and_library(run: "ReelRun") -> None:
    """Own scenes and proven library clips first; archives and stock follow in the owner's order."""
    from . import stylegate as _people_gate
    from . import theme_gate as _theme_gate
    from . import directors
    from . import style as style_pkg
    (candidates, config, features, keep, locked, long_memory, output_dir, previews, profile, recent,
     reel_length, sporty, style_name, theme, used_at, world_reel) = run.take(
        "candidates", "config", "features", "keep", "locked", "long_memory", "output_dir", "previews",
        "profile", "recent", "reel_length", "sporty", "style_name", "theme", "used_at", "world_reel")
    from .render import is_portrait
    from .video import allow_landscape, landscape_equal
    selected = []
    paths = []
    # Within a Reel: one clip per shot. Count the shots first and fetch enough clips
    # (signature + archival clips cover ~4–6 of them).
    from .render import plan_intervals
    try:
        planned_shots = len(plan_intervals(features, reel_length, style_pkg.pace_for(profile["pace"], style_name)))
    except Exception:
        planned_shots = 14
    stock_limit = max(6, min(14, planned_shots - 5))  # + signature shots, 2 Prelinger, 1 Wikimedia
    if _people_gate.PEOPLE_ALL:  # owner, 10 Dec: sports Reels want more cuts (#268/#271 had 6)
        stock_limit = max(14, stock_limit)  # headroom: the strict sports checks drop off-topic clips
    if _theme_gate.TOPIC:
        # Owner, 14 Dec (run 49363488415: Woodkid fetched 6–8 clips per attempt, 4 survived the
        # binding theme / scene / quality checks): V2 Reels fetch enough on-theme clips for the
        # quality minimum plus the clips those checks will remove
        stock_limit = max(stock_limit, min(18, planned_shots + 4))
    print(f"Planned shots: {planned_shots}; places to fill: {stock_limit}")
    landscape_reserve = []  # downloaded landscape clips, used only to fill up
    from .dedupe import Library
    seen_pictures = Library()

    def unique(video, path, keep: bool = False) -> bool:
        """False (and file removed) when the clip shows the same picture as one we have."""
        twin, sig = seen_pictures.duplicate_of(Path(path))
        if twin is not None:
            print(f"Clip skipped (same picture as {twin}): {video.id}")
            if video.source != "owned" and not keep:
                Path(path).unlink(missing_ok=True)
            return False
        seen_pictures.add(video.id, sig)
        return True

    def accept(video, path):
        if video.source == "coverr":
            record_coverr_download(video.id, config.coverr_key)
        selected.append(video)
        paths.append(path)

    from .video import coverr_blocked
    from collections import Counter
    motif_count: Counter = Counter()  # Reel #46: five boats from one search word
    # Footage Library (package B, 27 Nov): proven clips of this director first — already
    # analysed and cut to their best window, no Coverr request (not a new download).
    from . import quarantine  # 4 Dec: broken files and unclear rights never reach a Reel
    quarantine.reset()
    from . import library
    from .scene_store import source_of
    footage_library = library.load()
    if run.take("edit_take"):
        from .scene_store import hydrate_ids
        try:
            hydrate_ids(footage_library, [run.take("edit_take")["id"]])
        except Exception as exc:  # the retry then makes a normal Reel that does not count
            raise QualityTooLow(f"One-scene test: take not available ({type(exc).__name__})") from exc
    library.SAME_THEME_ONLY = (_people_gate.PEOPLE_ALL or world_reel) and not run.take("director_v2")  # owner, 11 Dec: clips of this world only
    library_ids: set[str] = set()
    library_diag = {}
    from . import mixes
    mix = mixes.of(theme)
    if mix:
        try:
            pool = mix.pool(footage_library, stock_limit,
                (set(recent_video_ids(previews, limit=library.MEMORY_REELS)) | set(recent)) - keep,
                keep, locked, used_at, run.take("direction_plan") or None, director=directors.current())
        except (RuntimeError, ValueError, OSError) as exc:
            raise QualityTooLow(f"{mix.LABEL} private archive: " + str(exc)) from exc
    else:
        pool = ([] if classic_pipeline() else library.candidates_fresh_first(
            footage_library, director=directors.current(), theme=theme, locked=locked, used_at=used_at,
            prefer=keep, plan=run.take("direction_plan") or None,
            # 2 Dec: 67 Night clips with files, 0 used — the library is filled FROM the recent
            # Reels, so "not in the last 30 Reels" excluded nearly all of it. The library only
            # avoids the last few Reels (~3 days); fresh stock still avoids the last 30.
            exclude=(set(recent_video_ids(previews, limit=library.MEMORY_REELS)) | set(recent)) - keep,
            limit=int(stock_limit * library.LIBRARY_SHARE),
            private_limit=int(stock_limit * library.PRIVATE_SHARE), diagnostics=library_diag))
    for video in pool:
        # private scenes share one search word per import: count them by original film
        motif = source_of(footage_library["clips"].get(video.id) or {}) or motif_of(video)
        if motif and motif_count[motif] >= MAX_PER_MOTIF:
            library_diag["post_motif_cap"] = library_diag.get("post_motif_cap", 0) + 1
            continue
        off_theme = _theme_gate.clip_reason(video)
        if off_theme:  # owner, 10 Dec / audit 13 Dec: checked before download, the slot goes to a theme clip
            print(f"Clip skipped ({off_theme}): {video.id} {(video.title or '')[:40]!r}")
            continue
        if not unique(video, Path(video.path), keep=True):
            library_diag["post_visual_duplicate"] = library_diag.get("post_visual_duplicate", 0) + 1
            continue
        if motif:
            motif_count[motif] += 1
        selected.append(video)
        paths.append(Path(video.path))
        library_ids.add(video.id)
        footage_library["clips"][video.id]["last_used"] = library._now()
    # 2 Dec: the library gave no clip although 213 are catalogued — say why every run
    mine = [cid for cid, e in (footage_library.get("clips") or {}).items() if e.get("director") == directors.current()]
    with_file = sum(1 for cid in mine if library.file_for(cid).is_file())
    print(f"Footage library: {len(library_ids)} proven clips used; {len(mine)} catalogued for "
          f"{directors.current()}, {with_file} with a file in the cache "
          f"({len(footage_library.get('clips', {}))} catalogued in all)")
    private_used = sum(1 for cid in library_ids if (footage_library["clips"].get(cid) or {}).get("private_scene"))
    print(f"Private scenes first: {private_used} of {stock_limit} slots; {max(0, stock_limit - len(library_ids))} left for archives and stock")
    print("Library final filters:", dict(library_diag, used=len(library_ids), classic=classic_pipeline()))
    candidates = [v for v in candidates if v.id not in library_ids]
    # audit, 13 Dec: production funnel — what this Reel could reach and what fits the theme
    funnel.production(
        catalogued=int(library_diag.get("total") or len(footage_library.get("clips") or {})),
        reachable=with_file + len(candidates),
        on_theme=(int(library_diag.get("eligible") or 0) + int(library_diag.get("reserve_locked") or 0)
                  + sum(1 for v in candidates if not _theme_gate.clip_reason(v))),
        library={"catalogued_director": len(mine), "with_file": with_file,
                 "eligible": int(library_diag.get("eligible") or 0),
                 "reserve_locked": int(library_diag.get("reserve_locked") or 0), "selected": len(library_ids)},
        stock={"candidates": len(candidates),
               "on_theme": sum(1 for v in candidates if not _theme_gate.clip_reason(v))})
    run.keep(locals(),
             "accept", "candidates", "footage_library", "landscape_reserve", "library_ids", "motif_count", "paths",
             "planned_shots", "selected", "stock_limit", "unique")


def _add_archive_footage(run: "ReelRun") -> None:
    """Free archives in the owner's order (source_order.ORDER) with their licence and theme checks."""
    from .video import MIN_PORTRAIT_CLIPS
    from . import stylegate as _people_gate
    from . import directors
    from . import human_moments
    from . import search_rotation
    from . import style as style_pkg
    from . import themes
    (edition, kindness, locked, output_dir, paths, planned_shots, previews,
     recent, scene, scene_prompts, selected, sporty, style_decision, style_name, style_variant,
     theme, unique) = run.take(
        "edition", "kindness", "locked", "output_dir", "paths", "planned_shots",
        "previews", "recent", "scene", "scene_prompts", "selected", "sporty", "style_decision",
        "style_name", "style_variant", "theme", "unique")
    from . import mixes
    if mixes.of(theme):
        run.keep({"archival": [], "homecoming_fallback": set(), "info_dv": {}, "people_queries": [], "portrait_paths": set(paths)},
                 "archival", "homecoming_fallback", "info_dv", "people_queries", "portrait_paths")
        return
    # Free archival footage: public-domain Prelinger home movies (analog Americana) for
    # both worlds; NASA only when a Rubin cover clearly shows space. Never a bookend.
    archival = []
    # Owner, 12 Dec: soldier homecoming scenes come from DVIDS first; the other archives
    # only step in when DVIDS finds too little (below, after the DVIDS fetch).
    reunion_allow = []
    homecoming_fallback: set[str] = set()
    human_archive_words = list(human_moments.KINDNESS_ARCHIVE_QUERIES) if kindness else []

    # U.S. National Archives Catalog (owner, 27 Nov): unrestricted public-domain films for
    # both directors, within the monthly API budget (nara.py).
    from . import nara
    # Owner goal 28 Nov: thin stock (e.g. Coverr throttled) → freely licensed Commons videos
    # found with the theme's own words (PD / CC0 / CC BY only), at most 3.
    # owner, 11 Dec ("Commons-Fotos und -Videos ausreichend verwenden"): Commons is searched in
    # every Reel — two clips normally, up to three when stock is thin.
    if theme and not classic_pipeline():
        from .wikimedia import fetch_theme
        thin = len(paths) + len(archival) < max(8, int(0.75 * planned_shots))
        info_t = themes.get(style_name, style_variant, theme) or {}
        theme_words = human_archive_words[:1] + list(_terms.source_queries(info_t, "wikimedia", edition,
                                            list(info_t.get("archive_words") or []) + list(info_t.get("words") or [])))
        focus_words = themes.focus_search_words(edition)
        if focus_words:  # owner, 11 Dec: a focus Reel searches Commons only in its own sport
            theme_words = focus_words
            print("Commons theme search limited to the focus sport:", focus_words[:4])
        archival += fetch_theme(theme_words, set(recent_video_ids(previews, limit=30)) | set(recent) | locked,
                                output_dir / "wikimedia_theme", night=style_variant == "night",
                                run_key=edition, max_clips=3 if thin else 2)  # owner, 22 Dec: more Commons
    if style_name:
        from .archives import fetch_archival
        prompt = style_decision.get("prompt") or ""
        archive_key = ("rubin" if style_name == "rubin" and any(w in prompt for w in ("planet", "space", "earth"))
                       else "lana")
        # Owner: the Prelinger home movies are a highlight → up to 4 films per Reel (one
        # segment each); films from the last 12 Reels are skipped so the pool lasts.
        # Reel #46: no portrait stock at all → 10 cropped landscape fillers. Then more
        # public-domain home movies (178 since 24 Nov) instead of random filler clips.
        films = int((style_pkg.look(style_name, style_variant) or {}).get("archive_films") or PRELINGER_CLIPS)
        if theme:  # sunny 1940s–70s home movies only where the theme is that kind of scene
            films = themes.archive_films(style_name, style_variant, theme, films)
            # 6 Dec: Night themes and themes marked "prelinger": false take archive footage
            # from NARA / Europeana only — never the sunny Prelinger home movies.
            if style_variant == "night" or scene.get("prelinger") is False:
                films = 0
        if films and len(paths) < MIN_PORTRAIT_CLIPS:
            films += ARCHIVE_BONUS
            print(f"Few own and library clips ({len(paths)}): up to {films} archive films")
        if films:
            archival += fetch_archival(archive_key, set(recent_video_ids(previews, limit=12)) | recent | locked,
                                      output_dir / "archive", run_key=edition, max_clips=films,
                                      attempts=24, titles=_terms.source_queries(scene, "prelinger_titles", edition,
                                                                                scene.get("prelinger_titles", ())),
                                      positive=scene_prompts or (), negative=scene.get("scene_reject", ()),
                                      years=scene.get("years") or ())
            if not scene_prompts:
                from .wikimedia import fetch_wikimedia
                archival += fetch_wikimedia(style_name, set(recent_video_ids(previews, limit=30)) | recent | locked,
                                            output_dir / "wikimedia", run_key=edition, max_clips=1)
        else:
            print(f"Theme '{theme}': no archive footage")
    # Universal Newsreels (owner, 6 Dec: JFK-era footage by a legal route): person themes only,
    # one checked segment of a leisure story at most
    if (theme and not classic_pipeline() and "persons" in (scene.get("archive_allow") or ())
            and int(scene.get("archive") or 0) > 0):
        archival += fetch_archival("newsreels", set(recent_video_ids(previews, limit=30)) | set(recent) | locked,
                                   output_dir / "newsreels", run_key=edition, max_clips=1, attempts=4,
                                   titles=_terms.source_queries(scene, "newsreels", edition),
                                   years=scene.get("years") or ())
    people_queries = []
    # owner, 11 Dec: 90s sports legends — only freely licensed Commons videos (licence check
    # unchanged); the strict archive scene check still applies.
    if (_people_gate.PEOPLE_ALL or themes.focus()) and theme and not classic_pipeline():
        from .wikimedia import fetch_theme
        legend = themes.footage_legends(selected + archival, edition)
        people_queries = legend
        if legend:
            print("Sports legends searched on Wikimedia Commons:", legend)
            archival += fetch_theme(legend, set(recent_video_ids(previews, limit=30)) | set(recent) | locked,
                                    output_dir / "wikimedia_legends", night=style_variant == "night",
                                    run_key=edition, max_clips=2, people=True)
        if themes.focus():  # owner, 11 Dec: films about the focus people in all Internet Archive collections
            from .archives import fetch_archival
            archival += fetch_archival("people", set(recent_video_ids(previews, limit=30)) | set(recent) | locked,
                                       output_dir / "ia_people", run_key=edition, max_clips=2, attempts=6,
                                       titles=legend)
    if (not _people_gate.PEOPLE_ALL and not themes.focus() and theme and not classic_pipeline()
            and not os.getenv("CARLECOOL_DVIDS_ONLY")):
        icons = themes.icon_words(theme, edition, 4)
        people_queries = icons
        if icons:  # owner, 11 Dec: style icons of the theme, free Commons licences only
            from .wikimedia import fetch_theme
            print("Style icons searched on Wikimedia Commons:", icons)
            archival += fetch_theme(icons, set(recent_video_ids(previews, limit=30)) | set(recent) | locked,
                                    output_dir / "wikimedia_icons", night=style_variant == "night",
                                    run_key=edition, max_clips=2, people=True)
    # Europeana (owner, 1 Dec): PD / CC0 / CC BY archive films, one clip, where the theme wants archive
    info_eu = (themes.get(style_name, style_variant, theme) or {}) if theme else {}
    if theme and not classic_pipeline() and int(info_eu.get("archive") or 0) > 0:
        from .europeana import fetch_europeana
        archival += fetch_europeana(human_archive_words[:2] + list(_terms.source_queries(info_eu, "europeana", edition,
                                                          info_eu.get("archive_words") or info_eu.get("words") or [])),
                                    set(recent_video_ids(previews, limit=30)) | set(recent) | locked,
                                    output_dir / "europeana", run_key=edition, max_clips=2 if sporty else 1,
                                    allow=list(info_eu.get("archive_allow") or ()) + reunion_allow,
                                    positive=info_eu.get("archive_prompts"), years=info_eu.get("years") or ())
    nara_max = NARA_CLIPS + (1 if sporty else 0)  # owner, 12 Dec: archives as strong as stock
    if theme:  # owner, 28 Nov (Reel #87): archive films only where the theme wants them
        nara_max = min(nara_max, themes.archive_films(style_name, style_variant, theme, nara_max))
    if nara.api_key() and style_name and nara_max > 0:
        nara_clips, _calls = nara.fetch_nara(directors.current(),
                                             set(recent_video_ids(previews, limit=30)) | set(recent) | locked,
                                             output_dir / "nara", run_key=edition, max_clips=nara_max,
                                             priority=human_archive_words[:3],
                                             queries=(human_archive_words[:2] + list(_terms.source_queries(themes.get(style_name, style_variant, theme) or {},
                                                                           "nara", "", (themes.get(style_name, style_variant, theme) or {}).get("archive_words")) or [])) or None,
                                             positive=(themes.get(style_name, style_variant, theme) or {}).get("archive_prompts"),
                                             allow=list((themes.get(style_name, style_variant, theme) or {}).get("archive_allow") or ()) + reunion_allow,
                                             years=(themes.get(style_name, style_variant, theme) or {}).get("years") or ())
        archival += nara_clips
    # DVIDS (owner, 30 Nov): real homecoming / reunion footage, only where the theme asks
    info_dv = (themes.get(style_name, style_variant, theme) or {}) if theme else {}
    if info_dv.get("dvids_queries") and not classic_pipeline():
        from . import dvids
        if os.getenv("CARLECOOL_DVIDS_ONLY"):
            dvids.MAX_CALLS = max(dvids.MAX_CALLS, 90)  # a whole Reel from DVIDS needs more searches
        # Owner, 12 Dec: the DVIDS homecoming pool is small; a DVIDS-only Reel skips just the
        # last 3 Reels' clips (not the 10-day lock), otherwise it finds 2 clips and fails.
        from .stylegate import blocked_clips as _owner_blocked
        dv_exclude = (set(recent_video_ids(previews, limit=3)) | set(_owner_blocked())
                      if os.getenv("CARLECOOL_DVIDS_ONLY") else
                      set(recent_video_ids(previews, limit=30)) | set(recent) | locked)
        archival += dvids.fetch_dvids(_terms.source_queries(info_dv, "dvids", edition, info_dv["dvids_queries"]), dv_exclude,
                                      output_dir / "dvids", run_key=edition,
                                      max_clips=16 if os.getenv("CARLECOOL_DVIDS_ONLY") else 2,
                                      allow=info_dv.get("archive_allow") or (),
                                      allow_family=bool(info_dv.get("family_reunions")) or bool(os.getenv("CARLECOOL_DVIDS_ONLY")))
        # Owner, 12 Dec: DVIDS first; when it finds too little that day, NARA, Europeana and
        # Commons fill in with homecoming searches (licence checks unchanged).
        dv_found = sum(1 for v in archival if v.source == "dvids")
        dv_target = 8 if os.getenv("CARLECOOL_DVIDS_ONLY") else 2
        if dv_found < dv_target:
            missing = dv_target - dv_found
            words = ["soldier homecoming", "military family reunion",
                                      "troops return home welcome", "sailors return home pier"]
            allow_h = list(info_dv.get("archive_allow") or ())
            ex_h = dv_exclude
            print(f"Homecoming: DVIDS gave {dv_found} of {dv_target} — searching NARA, Europeana, Commons")
            extra = []
            if nara.api_key():
                extra += nara.fetch_nara(directors.current(), ex_h, output_dir / "nara_home", run_key=edition,
                                         max_clips=min(3, missing), priority=words[:3], queries=words,
                                         allow=allow_h)[0]
            if len(extra) < missing:
                from .europeana import fetch_europeana
                extra += fetch_europeana(words, ex_h, output_dir / "europeana_home", run_key=edition,
                                         max_clips=min(3, missing - len(extra)), allow=allow_h)
            if len(extra) < missing:
                from .wikimedia import fetch_theme
                extra += fetch_theme(words, ex_h, output_dir / "wikimedia_home", run_key=edition,
                                     max_clips=min(3, missing - len(extra)), people=True)
            homecoming_fallback.update(v.id for v in extra)
            archival += extra
            print(f"Homecoming fallback: {len(extra)} clips from other archives")
    # PeerTube (owner, 30 Nov): CC BY / CC0 only, one clip at most, when stock is still thin
    if theme and not classic_pipeline() and len(paths) + len(archival) < max(8, int(0.75 * planned_shots)):
        from .peertube import fetch_peertube
        info_pt = themes.get(style_name, style_variant, theme) or {}
        archival += fetch_peertube(_terms.source_queries(info_pt, "peertube", edition, info_pt.get("words") or []),
                                   set(recent_video_ids(previews, limit=30)) | set(recent) | locked,
                                   output_dir / "peertube", world=style_name, run_key=edition, max_clips=1)
    from .stylegate import archive_unwanted, blocked_clips, minor_icon
    if info_dv.get("family_reunions") and not classic_pipeline() and not os.getenv("CARLECOOL_DVIDS_ONLY"):
        from .video import fallback_videos

        excluded = set(recent_video_ids(previews, limit=30)) | set(recent) | locked | set(blocked_clips())
        local_reunions = [v for v in fallback_videos(excluded, homecoming=True)
                          if v.path and v.id not in excluded]
        if local_reunions:
            archival.extend(local_reunions)
            print(f"Homecoming: {len(local_reunions)} local reunion candidates")
    portrait_paths = set(paths)
    kept_archival = []
    for v in archival:  # owner, 10 Dec (#285): no unrest, police or military technology from archives
        # owner, 12 Dec ("Bilder, die ich in der Email zum Ersetzen auswähle, dauerhaft gesperrt"):
        # archive photos / clips the owner replaced never come back either
        why = "rejected by the owner" if str(v.id) in blocked_clips() else (archive_unwanted(v) or minor_icon(v))
        if why:
            print(f"Archive clip rejected ('{why}'): {v.id} '{(getattr(v, 'title', '') or '')[:50]}'")
            continue
        kept_archival.append(v)
    from . import theme_gate as _archive_gate
    if _archive_gate.TOPIC:  # V2: archive, Commons, NARA, Europeana, PeerTube, DVIDS under the theme rule too
        on_topic = []
        for v in kept_archival:
            why = _archive_gate.clip_reason(v)
            if why:
                print(f"Archive clip off theme ({why}): {v.id} '{(getattr(v, 'title', '') or '')[:50]}'")
                funnel.note(v, "content_excluded")
                continue
            on_topic.append(v)
        kept_archival = on_topic
    archival = [v for v in kept_archival if unique(v, Path(v.path))]
    for video in archival:
        selected.append(video)
        paths.append(Path(video.path))
    run.keep(locals(), "archival", "homecoming_fallback", "info_dv", "people_queries", "portrait_paths")


def _fill_with_stock(run: "ReelRun") -> None:
    """Pixabay and Coverr only for the places own scenes and archives leave free (owner, 26 Dec:
    "nur wenn wirklich guter Content"). More clips are fetched than there are places, so that _direct
    can keep the good ones; a weak one only stays where the Reel would otherwise be too short."""
    from collections import Counter
    from . import directors, quarantine, source_order
    from . import theme_gate as _theme_gate
    from .render import is_portrait
    from .stylegate import blocked_clips
    from .video import MIN_PORTRAIT_CLIPS, allow_landscape, coverr_blocked, landscape_equal
    from . import search_rotation
    (accept, archival, candidates, footage_library, homecoming_fallback, landscape_reserve, long_memory,
     motif_count, output_dir, paths, planned_shots, portrait_paths, selected, sporty, stock_limit, unique) = run.take(
        "accept", "archival", "candidates", "footage_library", "homecoming_fallback", "landscape_reserve", "long_memory",
        "motif_count", "output_dir", "paths", "planned_shots", "portrait_paths", "selected", "sporty", "stock_limit",
        "unique")
    archive_share = ((run.take("direction_plan") or {}).get("cut") or {}).get("archive")
    archive_max = int(archive_share[1] * max(planned_shots, len(selected)) + 0.5) if archive_share else None
    weak = sum(1 for v in selected if source_order.is_stock(v) and not source_order.good_entry(
        (footage_library.get("clips") or {}).get(v.id) or {}, directors.current()))
    places = source_order.free_places(selected, stock_limit, archive_max, weak)
    tries = min(stock_limit, places * source_order.LOOKED_AT)
    print("Sources so far: " + (", ".join(f"{n} {name}" for name, n in Counter(
        source_order.source(v) for v in selected).most_common()) or "none")
        + f"; {places} of {stock_limit} places left for stock, up to {tries} clips looked at")
    # used ones fall back behind every fresh clip (owner, 12 Dec: "wieder genau die gleichen Videos"),
    # the owner's own stock comes before the platforms
    candidates = sorted(candidates, key=lambda video: (
        video.id in long_memory, source_order.rank(video),
        sporty and not classic_pipeline() and not video.sport_session))
    before = len(selected)
    for video in candidates:
        if len(selected) - before >= tries:
            break
        motif = motif_of(video)
        if motif and motif_count[motif] >= MAX_PER_MOTIF:
            print(f"Clip skipped (already {MAX_PER_MOTIF} clips of '{motif}'): {video.id}")
            funnel.note(video, "cap_reached")
            continue
        off_theme = _theme_gate.clip_reason(video)
        if off_theme:  # owner, 10 Dec / audit 13 Dec: checked before download, the slot goes to a theme clip
            print(f"Clip skipped ({off_theme}): {video.id} {(video.title or '')[:40]!r}")
            funnel.note(video, "content_excluded")
            continue
        if coverr_blocked() and video.source == "coverr":
            print(f"Coverr {coverr_blocked()} — Coverr candidate skipped; other sources remain eligible")
            continue
        rights = quarantine.rights_issue(video) if quarantine.enabled() else None
        if rights:
            quarantine.note(video.id, rights, video.source)
            print(f"Clip quarantined (rights unclear: {rights}): {video.id}")
            funnel.note(video, "licence_excluded")
            continue
        try:
            target = output_dir / f"stock_{len(paths) + len(landscape_reserve):02d}.mp4"
            path = fetch_owned_stock(video, target) if video.source == "owned" else download_video(video.url, target)
            broken = quarantine.file_issue(path) if quarantine.enabled() else None
            if broken:
                quarantine.note(video.id, broken, video.source)
                print(f"Clip quarantined (broken file: {broken}): {video.id}")
                if video.source != "owned":
                    Path(path).unlink(missing_ok=True)
                continue
            if video.source != "owned" and text_screen_on():
                from . import burnin
                share = burnin.text_share(path)
                if share is not None and share >= burnin.TEXT_HEAVY:
                    # owner, 15/16 Dec: no readable text in the picture — a clip that carries
                    # text in most keyframes (TV graphics, subtitles across the middle) is skipped
                    quarantine.note(video.id, f"burned-in text in {share:.0%} of keyframes", video.source)
                    print(f"Clip skipped (burned-in text in {share:.0%} of keyframes): {video.id}")
                    funnel.note(video, "content_excluded")
                    Path(path).unlink(missing_ok=True)
                    continue
            if not unique(video, path):
                continue
            if motif:
                motif_count[motif] += 1
            if is_portrait(path) or landscape_equal():
                accept(video, path)  # owner 25 Nov: landscape reframed / panned is fine
            elif allow_landscape():
                landscape_reserve.append((video, path))
            else:
                print(f"Clip skipped (not portrait): {video.id}")
                if video.source != "owned":
                    path.unlink(missing_ok=True)
        except Exception as exc:
            from .video import describe_error
            print(f"Clip unavailable (skipped): {video.id}: {describe_error(exc)}")
    portrait_paths |= set(paths[before:])
    portrait_count = len(portrait_paths)
    # Landscape only fills up a thin portrait supply, and always after the portrait clips.
    if portrait_count < MIN_PORTRAIT_CLIPS:
        # Fill up to the normal clip count so a landscape-only catalogue still gives variety.
        fill_up(landscape_reserve, accept, lambda: len(paths) >= stock_limit)
    for video, path in landscape_reserve:
        if path not in paths and video.source != "owned":
            path.unlink(missing_ok=True)
    # last line of defence (owner, 12 Dec): whatever source a clip came from, one the owner
    # replaced in a review mail is never rendered again
    banned = blocked_clips()
    if len(selected) == len(paths):  # appended in pairs up to here
        pairs = [(v, p) for v, p in zip(selected, paths)]
        if os.getenv("CARLECOOL_DVIDS_ONLY"):
            pairs = [(v, p) for v, p in pairs if getattr(v, "source", "") == "dvids"
                     or getattr(v, "id", "") in homecoming_fallback]
            print(f"DVIDS only: {len(pairs)} homecoming clips")
        for v, _ in pairs:
            if str(getattr(v, "id", "")) in banned:
                print(f"Clip removed (replaced by the owner earlier): {v.id}")
        pairs = [(v, p) for v, p in pairs if str(getattr(v, "id", "")) not in banned]
        selected[:] = [v for v, _ in pairs]
        paths[:] = [p for _, p in pairs]
    # owner analysis, 13 Dec: a term is credited only for clips the final edit really uses
    # (below, after rendering) — the preselection here used to count as success
    search_rotation.save()
    print(f"Footage: {portrait_count} portrait + {len(paths) - portrait_count - len(archival)} landscape fill-in"
          f" + {len(archival)} archival clips")
    run.keep(locals(), "paths", "portrait_paths", "selected")


def _prepare_shots(run: "ReelRun") -> None:
    """Cover matching, signature shots, quality minimum and shot DNA of every clip."""
    from .video import coverr_blocked
    from . import directors
    from . import library
    from . import performance
    from . import style as style_pkg
    from . import themes
    (config, cover, cover_choice, edition, footage_library, library_ids, locked, output_dir, paths,
     perf_model, planned_shots, portrait_paths, prerank, previews, profile, recent, reel_length, ref_world,
     scene, selected, style_decision, style_fit, style_name, style_variant, theme, track, unique) = run.take(
        "config", "cover", "cover_choice", "edition", "footage_library", "library_ids", "locked", "output_dir",
        "paths", "perf_model", "planned_shots", "portrait_paths", "prerank", "previews", "profile", "recent",
        "reel_length", "ref_world", "scene", "selected", "style_decision", "style_fit", "style_name",
        "style_variant", "theme", "track", "unique")
    ai_facts: list = []  # AI footage removed 13 Dec (owner: no AI clips)
    if not paths:
        raise RuntimeError("No usable footage available")
    cover_matching = {"available": cover is not None, "scores": [],
                      "search": cover_choice, "prerank": prerank}
    if cover is not None:
        # Real-frame re-ranking of downloaded clips decides the opening/closing shot.
        from .cover_visual import rank_by_cover
        order, scores = rank_by_cover(cover, paths)
        if scores and len(order) == len(paths):
            paths = [paths[i] for i in order]
            selected = [selected[i] for i in order]
            cover_matching["scores"] = [scores[i] for i in order]
            print("Album-cover palette matching applied to licensed clips")
        if os.getenv("CARLECOOL_SEMANTIC", "off").lower() == "on":
            from .semantic import score_semantic
            semantic = score_semantic(cover, paths, style=profile["preset"])
            if semantic and len(semantic["order"]) == len(paths):
                order = semantic["order"]
                paths = [paths[i] for i in order]
                selected = [selected[i] for i in order]
                cover_matching["semantic"] = {
                    "model": semantic["model"], "scores": semantic["scores"],
                    "themes": semantic["themes"]}
                print("OpenCLIP semantic cover/frame matching applied")
    # Strongest clip first: any regular stock clip may open (not archive films, AI or the
    # signature accents added below).
    opening_pool = {i for i, v in enumerate(selected) if v.source in ("coverr", "pixabay", "owned")
                    or str(v.id).startswith("scene-")}  # owner, 22 Dec: private scenes open too
    from . import mixes
    if mixes.of(theme):
        opening_pool = set(range(len(selected)))  # private human movement is the hook
    if scene.get("prelinger_titles"):
        opening_pool.update(i for i, video in enumerate(selected) if video.source == "prelinger")
    opening_fit = {i: style_fit[v.id] for i, v in enumerate(selected) if v.id in style_fit}
    # Neither the AI shot nor a centre-cropped landscape clip may open or close the Reel.
    no_bookend = {i for i, v in enumerate(selected) if v.source == "ai"}
    no_bookend |= {i for i, path in enumerate(paths) if path not in portrait_paths and selected[i].source != "ai"}
    # Signature shots ADDED on top of the v4 footage (never replacing it).
    signature_slots: dict[str, int] = {}
    signature_info: dict[str, dict] = {}
    from . import signature
    from . import pixabay
    # owner, 13 Dec ("nur mit Motorsport"): a focus Reel shows the focus sport only — no
    # signature turntable / flag / car inserts from the director's world
    # owner, 16 Dec (American Football Reel with a flag and a Land Rover, 0.4 s of football):
    # a SPORT Reel shows its sport only — no flag / car / friends inserts from the director's world
    sport_reel = run.peek("director_v2") == "sport"
    if sport_reel:
        print("Signature shots: off (sport Reel shows its sport only)")
    if signature.enabled() and not themes.focus() and not sport_reel and not mixes.of(theme) and (config.coverr_key or pixabay.configured()):
        memory = recent_video_ids(previews, limit=signature.MEMORY_REELS)
        exclude = set(memory) | set(recent) | locked | {v.id for v in selected}
        # Friends/couples, flag, car and Americana belong to BOTH worlds (owner: also in Rubin); priority order, and the
        # search stops once enough roles are filled (Coverr allows ~50 requests/hour).
        # Learned from platform numbers: roles that clearly help come first (also for the
        # ~40 % placement cap), roles that clearly hurt come last.
        signature.PRIORITY = performance.role_priority(signature.DEFAULT_PRIORITY, perf_model)
        performance.note_applied(run.peek("learning"), "roles",
                                 tuple(signature.DEFAULT_PRIORITY), tuple(signature.PRIORITY))
        theme_roles = themes.roles(style_name, style_variant, theme) if theme else None
        roles = [(role, signature.queries_for(role, style_name, style_variant, theme))
                 for role in signature.PRIORITY if role != "motif"
                 and (theme_roles is None or role in theme_roles)]
        if theme_roles is None:
            roles.append(("motif", style_pkg.motif_queries(style_decision)))
        for role, queries in roles:
            if not queries or len(signature_slots) >= signature.MAX_ROLES:
                continue
            # Fixed order where the first query matters (flag, Porsche), rotated otherwise.
            ordered = (list(queries) if role in ("motif", "flag")
                       else signature.car_order(queries, edition) if role == "car"
                       else signature._rotate(tuple(queries), f"{edition}|{role}"))
            pool = (signature.search_slot(config.coverr_key, ordered, exclude=exclude, role=role)
                    if config.coverr_key and not coverr_blocked() else [])
            if len(pool) < 4 and pixabay.configured():  # owner, 6 Dec: Pixabay as well
                from .stylegate import blocked_words, flag_mismatch
                try:
                    alternatives = pixabay.search_pixabay(os.getenv("PIXABAY_API_KEY", ""), ordered[:3], exclude, wanted=8)
                except Exception as exc:  # a stock search never blocks a Reel
                    print(f"Pixabay role search unavailable: {type(exc).__name__}")
                    alternatives = []
                pool.extend(v for v in alternatives if not blocked_words(v) and not flag_mismatch(v))
            found = signature.rank(role, pool, output_dir / "thumbs",
                                    world="night" if style_variant == "night" else style_name)
            for video in found[:3]:
                target = output_dir / f"sig_{role}.mp4"
                try:
                    path = download_video(video.url, target)
                    if role == "skater":
                        face = signature.largest_face_ratio(path)
                        if face > signature.FACE_MAX_HEIGHT:
                            print(f"Signature skater {video.id} rejected: visible face ({face:.0%} of frame)")
                            path.unlink(missing_ok=True)
                            continue
                    if not unique(video, path):
                        continue
                    if video.source == "coverr":
                        record_coverr_download(video.id, config.coverr_key)
                    exclude.add(video.id)
                    selected.append(video)
                    paths.append(path)
                    signature_slots[role] = len(paths) - 1
                    no_bookend.add(len(paths) - 1)
                    signature_info[role] = {"id": video.id, "query": video.query}
                    theme_gate_mark(video.id)
                    print(f"Signature {role}: {video.id} ('{video.query}')")
                    break
                except Exception as exc:
                    print(f"Signature {role} clip skipped: {video.id}: {type(exc).__name__}")
            else:
                if role == "skater" and role not in signature_slots:
                    # Coverr empty or throttled: free Wikimedia skateboarding footage.
                    from .wikimedia import fetch_wikimedia
                    for video in fetch_wikimedia("skater", exclude, output_dir / "wikimedia",
                                                 run_key=edition, max_clips=1):
                        if signature.largest_face_ratio(Path(video.path)) > signature.FACE_MAX_HEIGHT:
                            print(f"Signature skater {video.id} rejected: visible face")
                            continue
                        if not unique(video, Path(video.path)):
                            continue
                        selected.append(video)
                        paths.append(Path(video.path))
                        signature_slots[role] = len(paths) - 1
                        no_bookend.add(len(paths) - 1)
                        signature_info[role] = {"id": video.id, "query": video.query}
                        theme_gate_mark(video.id)
                        print(f"Signature skater: {video.id} (Wikimedia)")
                if role not in signature_slots:
                    print(f"Signature {role}: no suitable clip this time")
    check_quality(paths, planned_shots, signature_slots, length=reel_length)
    # Shot Intelligence (package B): Shot DNA of every clip, cut to its strongest window.
    # Owner verdicts 27 Nov (blind test: old preferred; #82 worse than #73): the "classic"
    # pipeline renders like the #73 code — no Shot DNA windows, no coherence re-order, one
    # storyboard, no library. CARLECOOL_PIPELINE=classic (repo variable or workflow input).
    shot_dna = ([None] * len(paths) if classic_pipeline()
                else analyse_shots(selected, paths, output_dir, ref_world))
    for i, video in enumerate(selected):
        if video.id not in library_ids and shot_dna[i]:
            library.add(footage_library, video, paths[i], shot_dna[i], director=directors.current(),
                        theme=theme, run_id=os.getenv("GITHUB_RUN_ID"))
    library.save(footage_library)
    from . import masterstore
    from .human_moments import is_family
    fit_email = not masterstore.configured() or any(is_family(video.id) for video in selected)
    from .naming import artist_name
    from .titlecard import enabled as title_card_enabled
    title_card = (artist_name(), track.title) if title_card_enabled() else None
    run.keep(locals(),
             "ai_facts", "cover_matching", "fit_email", "no_bookend", "opening_fit", "opening_pool", "paths",
             "selected", "shot_dna", "signature_info", "signature_slots", "title_card")


REF_DIR_V2 = Path(__file__).resolve().parent.parent / "data" / "style-refs"
STEER_BONUS = 0.2  # audit 13 Dec (F04): pull towards the profile's minimum shares
REF_WEIGHT = 0.1  # audit 13 Dec (F15): reference-film fit, ±0.1 on the director score


def _direct(run: "ReelRun") -> None:
    """Creative Director System V2: the director's clip choice on measured features.

    Per clip: the eight scoring dimensions (director_scoring), people (frontal face found by
    OpenCV in a few frames) and visible emotion (Shot DNA moment). Then, in this order and
    never below five clips: quality floor (Woodkid), archive share above the director's
    range, people minimum (The Blaze), surplus clips with the lowest director score. The
    opening / payoff / ending fits of the director's dramaturgy go to the renderer."""
    director_v2 = run.take("director_v2")
    out = {"director_left_out": set(), "director_scores": {}, "director_opening_fit": None,
           "director_payoff_fit": None, "director_ending_fit": None, "people_flags": None,
           "emotion_flags": None, "director_features": None, "director_spare": [], "director_weak_stock": set()}
    if not director_v2 or classic_pipeline():
        run.keep(out, "director_left_out", "director_scores", "director_opening_fit", "director_payoff_fit", "director_ending_fit", "people_flags", "emotion_flags", "director_features", "director_spare",
             "director_weak_stock")
        return
    from . import direction, director_scoring, source_order, theme_gate
    from .signature import largest_face_ratio
    (direction_plan, paths, planned_shots, previews, reel_length, selected, shot_dna, signature_slots) = run.take(
        "direction_plan", "paths", "planned_shots", "previews", "reel_length", "selected", "shot_dna",
        "signature_slots")
    uses: dict[str, int] = {}
    for entry in previews:
        for vid in entry.get("video_ids") or []:
            uses[str(vid)] = uses.get(str(vid), 0) + 1
    weights = direction_plan.get("scoring") or {}
    import importlib.util
    face_check = importlib.util.find_spec("cv2") is not None
    # Audit 13 Dec (F07/F15/F16): director emotions and reference films measured with CLIP
    # on the Shot DNA embedding (an estimate; without the model both stay "not measured")
    from .semantic import load_clip, semantic_enabled
    probe_clip = load_clip() if semantic_enabled() else None
    emo_probe = director_scoring.probe_scores(shot_dna, probe_clip,
                                              director_scoring.EMOTION_PROBES.get(director_v2, ()))
    ref_probe = director_scoring.probe_scores(
        shot_dna, probe_clip, director_scoring.reference_prompts(director_v2, direction_plan.get("bildwelt")))
    auth_probe = director_scoring.probe_scores(shot_dna, probe_clip, director_scoring.AUTHENTIC_PROMPTS,
                                               director_scoring.STAGED_PROMPTS)
    scores, feats_all = {}, {}
    people, emotion = {}, {}
    from .emotion_calibration import threshold as emotion_threshold
    moment_cut, probe_cut = emotion_threshold("moment"), emotion_threshold("probe", director_v2)
    for i, video in enumerate(selected):
        dna = shot_dna[i] if i < len(shot_dna) else None
        feats_all[i], scores[i] = director_scoring.rated(
            weights, video, dna, direction_plan,
            topic_strength=theme_gate.topic_strength(video.title or "", video.query or ""),
            uses=uses.get(str(video.id), 0),
            emotion_score=emo_probe[i] if i < len(emo_probe) else None,
            authenticity_score=auth_probe[i] if i < len(auth_probe) else None)
        try:
            # largest_face_ratio returns 0.0 without OpenCV: then "not measured", never "no people"
            people[i] = largest_face_ratio(Path(paths[i])) > 0.0 if face_check else None
        except Exception:
            people[i] = None
        # visible emotion: the clip's own moment score, or (13 Dec) the director's emotion
        # probe where the library DNA has no moment (793 of 1048 library clips)
        # threshold calibrated on real library clips (emotion_calibration, P0 13 Dec)
        raw_moment = (dna or {}).get("moment")
        e = emo_probe[i] if i < len(emo_probe) else None
        emotion[i] = (float(raw_moment) >= moment_cut if isinstance(raw_moment, (int, float)) else
                      None if e is None else e >= probe_cut)
    cut = direction_plan.get("cut") or {}
    keep_min = 5
    left: set[int] = set()
    reserved = set((signature_slots or {}).values())
    usable = [i for i in range(len(selected)) if i not in reserved]

    # Owner, 14 Dec (run 49255458811: quota drops left 4 clips, the quality minimum asked for 6):
    # a creative-quota drop never goes below what the quality minimum needs (+1 reserve for the
    # later theme / coherence checks); only the image-quality floor may go down to keep_min.
    quota_floor = max(keep_min, needed_distinct(planned_shots, reel_length) + 1)
    mix_groups: dict = {}
    from . import mixes
    mix = mixes.of(run.take("theme"))
    if mix:
        entries = run.take("footage_library").get("clips", {})
        mix_groups = {i: mix.group(entries.get(v.id, {})) for i, v in enumerate(selected)}
    # BLUR CLUB: a blurred crowd shows no measurable person, but it is the opening of this theme
    mix_keep = mix.openers(mix_groups, shot_dna) if mix and hasattr(mix, "openers") else set()

    def drop(candidates, why, limit=None, floor=None):
        n = 0
        for i in candidates:
            if len(usable) - len(left) <= (quota_floor if floor is None else floor) or (limit is not None and n >= limit):
                break
            if i in left or i in mix_keep:
                continue
            if mix_groups and floor is None and not mix.keeps_mix(
                    i, mix_groups, [j for j in usable if j not in left], max(planned_shots + 2, quota_floor)):
                continue  # a quota never empties one of the worlds
            left.add(i)
            n += 1
            print(f"Director {director_v2}: left out {selected[i].id} ({why}; score {scores[i]['score']})")
    floor = direction_plan.get("quality_floor") or {}
    if floor:
        below = [i for i in usable if any(feats_all[i].get(k) is not None and feats_all[i][k] < float(v)
                                          for k, v in floor.items())]
        drop(sorted(below, key=lambda i: scores[i]["score"] or 0), "below the director's image quality floor",
             floor=keep_min)
    arch = [i for i in usable if direction.is_archive(selected[i])]
    if cut.get("archive") and usable:
        allowed = int(cut["archive"][1] * max(planned_shots, len(usable)) + 0.5)
        if len(arch) > allowed:
            drop(sorted(arch, key=lambda i: (-source_order.rank(selected[i]), scores[i]["score"] or 0)),
                 "archive share above the director's range", limit=len(arch) - allowed)
    # Owner, 26 Dec: Pixabay and Coverr "nur wenn wirklich guter Content". The weak ones go first of all,
    # down to the clips this Reel needs at least; what then remains is a reserve and is said in the mail.
    def quality(i):
        dna = (shot_dna[i] or {}) if i < len(shot_dna) else {}
        q = dna.get("quality")
        return q - (dna.get("learned_penalty") or 0.0) if isinstance(q, (int, float)) else None
    weak = [i for i in usable if i not in left and source_order.is_stock(selected[i])
            and not source_order.good(quality(i), scores[i]["bar"])]
    weak.sort(key=lambda i: (scores[i]["score"] or 0) + (quality(i) or 0))
    drop(weak, "stock below the owner's quality bar")
    weak_spare = [i for i in reversed(weak) if i in left]
    reserve = [i for i in weak if i not in left]
    if reserve:
        from .health import note
        note("Stockmaterial", f"{len(reserve)} Clips von Pixabay/Coverr unter deiner Qualitätsgrenze sind im Topf "
             "geblieben, sonst hätte das Reel zu wenige Clips")
    # The director's inserts (flag, car, friends …) are wanted whatever the theme: the picture itself must be good
    weak_inserts = {i for i in reserved if source_order.is_stock(selected[i])
                    and (quality(i) or 0) < source_order.GOOD_QUALITY}
    for i in sorted(weak_inserts):
        print(f"Signature insert left out {selected[i].id} (stock below the owner's quality bar; quality {quality(i)})")
    # 14 Dec: the archive MINIMUM is a flexible target (owner) — archive clips are steered in
    # (STEER_BONUS below, protected from the look-alike cut), other clips are not thrown out for it
    # Sources that are already black and white count towards the director's B/W share: with
    # a colour director (Dexter 5–15 %, The Blaze 0–10 %) only as many as that share allows.
    bw_range = (direction_plan.get("look") or {}).get("bw_share_range")
    mono = {i: direction.is_mono(shot_dna[i] if i < len(shot_dna) else None) for i in usable}
    if bw_range and float(bw_range[1]) < 1.0:
        mono_ids = [i for i in usable if mono.get(i)]
        # shots the director's average length gives this Reel (the beat plan has more, shorter ones)
        director_shots = float(reel_length) / (sum(cut["avg"]) / 2) if cut.get("avg") else planned_shots
        allowed_mono = int(float(bw_range[1]) * director_shots)
        if len(mono_ids) > allowed_mono:
            drop(sorted(mono_ids, key=lambda i: scores[i]["score"] or 0),
                 "black-and-white source above the director's B/W share", limit=len(mono_ids) - allowed_mono)
    need = max(planned_shots + 2, keep_min)
    if cut.get("people_min"):
        no_people = [i for i in usable if people.get(i) is False]
        surplus = max(0, len(usable) - len(left) - need)
        drop(sorted(no_people, key=lambda i: scores[i]["score"] or 0), "no person in the picture", limit=surplus)
    # Audit 13 Dec (F04): the LOWER bounds of the profile are steered, not only reported.
    # Archive (Mandler 30 %, Dexter 10 %), people (The Blaze 80 %) and emotion shares below the
    # director's minimum: those clips are kept first and get a bonus for the storyboard choice.
    steer: dict[int, float] = {}
    kept = [i for i in usable if i not in left]
    shots_now = max(1, min(len(kept), planned_shots))
    lo_arch = float((cut.get("archive") or [0])[0] or 0)
    arch_kept = [i for i in kept if i in arch]
    want_archive = lo_arch > 0 and arch_kept and len(arch_kept) < lo_arch * shots_now + 0.5
    want_people = bool(cut.get("people_min")) and any(people.get(i) for i in kept)
    want_emotion = bool(cut.get("emotion_min")) and any(emotion.get(i) for i in kept)
    # 14 Dec (real-pool run: Woodkid 25 % slow motion against 35–55 %): real slow motion needs a
    # source with extra frames (≥ 29 fps, look.slowmo_factor). Below the minimum such clips are
    # kept first and pulled into the storyboard.
    lo_slow = float((cut.get("slowmo") or [0])[0] or 0)
    slow_ok: dict[int, bool] = {}
    if lo_slow > 0:
        from . import look as _look_fps
        factor = float((direction_plan.get("look") or {}).get("slowmo") or 1.6)
        slow_ok = {i: _look_fps.slowmo_factor(factor, _look_fps.probe_fps(Path(paths[i])), 24) > 1.0
                   for i in kept if i < len(paths)}
    want_slow = bool(slow_ok) and any(slow_ok.values()) and sum(slow_ok.values()) < lo_slow * shots_now + 1.5
    if lo_slow > 0:
        print(f"Director {director_v2}: {sum(slow_ok.values())} of {len(slow_ok)} kept clips can be slowed "
              f"(>= 29 fps); slow-motion minimum {lo_slow:.0%}" + ("" if any(slow_ok.values()) else
              " — not reachable with this material"))
    for i in kept:
        bonus = ((STEER_BONUS if want_archive and i in arch else 0.0)
                 + (STEER_BONUS if want_people and people.get(i) else 0.0)
                 + (STEER_BONUS / 2 if want_emotion and emotion.get(i) else 0.0)
                 + (STEER_BONUS if want_slow and slow_ok.get(i) else 0.0))
        if bonus:
            steer[i] = round(bonus, 3)
    if steer:
        print(f"Director {director_v2}: steering towards the profile minimums "
              f"(archive {len(arch_kept)}/{len(kept)}, people {sum(1 for i in kept if people.get(i))}, "
              f"emotion {sum(1 for i in kept if emotion.get(i))}, "
              f"slow-motion capable {sum(slow_ok.values())}): bonus for {len(steer)} clips")
    surplus = max(0, len(usable) - len(left) - need)
    spare: list[int] = []  # good clips, given up only because there are enough: best first
    if surplus:
        # Sync V4 (24 Dec): clips with a clear movement are given up last, or nothing is left to put on
        # the music. Every check before this one is unchanged; off: the order as before.
        from . import sync_plan, sync_v4
        rest = [i for i in usable if i not in left]
        moving = sync_plan.with_movement({i: paths[i] for i in rest if i < len(paths)}) if sync_v4.enabled() else set()
        if sync_v4.enabled():
            print(f"Sync V4: {len(moving)} of {len(rest)} clips have a clear movement, {surplus} to give up")
        # Owner, 26 Dec: the last source of his list is given up first, his own scenes last. Clips that keep
        # a director's minimum (archive, people …) stay, but no stock clip does because of that.
        order = sorted(rest, key=lambda i: (i in steer and not source_order.is_stock(selected[i]),
                                            -source_order.rank(selected[i]), i in moving, scores[i]["score"] is None,
                                            scores[i]["score"] or 0))
        drop(order, "last in the order of sources", limit=surplus)
        spare = [i for i in reversed(order) if i in left]
    spare += weak_spare  # last in line: weak stock only where the checks below would otherwise cost the Reel
    final = [source_order.source(selected[i]) for i in usable if i not in left]
    print("Sources in the edit: " + ", ".join(f"{final.count(n)} {n}" for n in sorted(set(final), key=lambda n: (
        source_order.ORDER.index(n) if n in source_order.ORDER else 99, n))))
    dram = direction_plan.get("dramaturgy") or {}
    out_for_good = left - set(spare)  # a spare clip may still move up (_check_theme_and_coherence)
    open_fit = {i: director_scoring.opening_fit(dram.get("opening"), feats_all[i], people.get(i))
                for i in usable if i not in out_for_good}
    if bw_range and float(bw_range[1]) < 1.0:
        # the opening clip also closes the loop (two shots): no black-and-white opener for a colour director
        open_fit = {i: (0.0 if mono.get(i) else v) for i, v in open_fit.items()}
    pay_fit = [None if i in out_for_good or i in reserved else
               director_scoring.payoff_fit(dram.get("payoff"), feats_all[i], people.get(i), shot_dna[i] if i < len(shot_dna) else None)
               for i in range(len(selected))]
    end_fit = {i: director_scoring.ending_fit(dram.get("ending"), feats_all[i]) for i in usable if i not in out_for_good}
    weak_end = int((direction_plan.get("feedback") or {}).get("weak_ending") or 0)
    if weak_end:
        # P1 13 Dec: "schwaches Ende" — the ending also has to carry emotion (+0.1 per signal)
        end_fit = {i: (None if v is None else round(min(1.0, v + 0.1 * weak_end * (feats_all[i].get("emotion") or 0.0)), 4))
                   for i, v in end_fit.items()}
    if weak_inserts:
        run.keep({"signature_slots": {r: i for r, i in signature_slots.items() if i not in weak_inserts}}, "signature_slots")
    out.update(director_left_out=left | weak_inserts,
               director_scores={selected[i].id: dict(scores[i], people=people.get(i), emotion=emotion.get(i),
                                                     steer=steer.get(i, 0.0),
                                                     emotion_probe=emo_probe[i] if i < len(emo_probe) else None,
                                                     reference_fit=ref_probe[i] if i < len(ref_probe) else None)
                                for i in range(len(selected))},
               director_opening_fit={i: v for i, v in open_fit.items() if v is not None} or None,
               director_payoff_fit=pay_fit if any(v is not None for v in pay_fit) else None,
               director_ending_fit={i: v for i, v in end_fit.items() if v is not None} or None,
               people_flags=people, emotion_flags=emotion,
               director_features={i: f for i, f in feats_all.items() if i not in out_for_good | weak_inserts},
               director_spare=spare, director_weak_stock=set(weak_spare))
    if any(v is not None for v in ref_probe):
        fits = [v for v in ref_probe if v is not None]
        print(f"Director {director_v2}: reference-film fit (CLIP, {direction_plan.get('bildwelt')}) "
              f"mean {sum(fits) / len(fits):.2f} over {len(fits)} clips; emotion probe on "
              f"{sum(1 for v in emo_probe if v is not None)} clips")
    known = [s["coverage"] for s in scores.values()]
    print(f"Director {director_v2}: {len(selected)} clips scored (mean coverage "
          f"{sum(known) / max(1, len(known)):.0%}), {len(left)} left out, people in "
          f"{sum(1 for v in people.values() if v)}/{sum(1 for v in people.values() if v is not None)} measured clips")
    run.keep(out, "director_left_out", "director_scores", "director_opening_fit", "director_payoff_fit", "director_ending_fit", "people_flags", "emotion_flags", "director_features", "director_spare",
             "director_weak_stock")


def _plan_hooks(run: "ReelRun") -> None:
    """Output path, text hook, hook strategy, trend decision and the Creative Plan."""
    from . import directors
    from . import experiments
    from . import performance
    from . import themes
    (edition, experiment, experiment_overrides, features, focus_family, hook_batch, keywords, length_choice,
     output_dir, perf_model, previews, reel_length, signature_slots, sporty, style_decision, style_name,
     style_variant, test_hooks, theme, theme_fit, track, winner) = run.take(
        "edition", "experiment", "experiment_overrides", "features", "focus_family", "hook_batch", "keywords",
        "length_choice", "output_dir", "perf_model", "previews", "reel_length", "signature_slots", "sporty",
        "style_decision", "style_name", "style_variant", "test_hooks", "theme", "theme_fit", "track", "winner")
    out = output_dir / f"carlecool_{track.id}.mp4"
    from . import hooktext
    hook_lines = themes.lines(style_name, style_variant, theme) if theme else None
    if sporty and not classic_pipeline():
        hook_lines = hooktext.SPORT_LINES.get(focus_family, hook_lines)
    hook_line = hooktext.choose(style_name, style_variant, edition,
                                prefer=performance.preferred(perf_model, "text"),
                                lines=hook_lines)
    if performance.preferred(perf_model, "text"):
        performance.note_applied(run.peek("learning"), "text",
                                 hooktext.choose(style_name, style_variant, edition, prefer=None, lines=hook_lines),
                                 hook_line)
    text_mode = os.getenv("CARLECOOL_TEXT_HOOK", "test").strip().lower()
    if text_mode != "test":
        experiment_overrides.append("text_hook")
    elif experiment != "text_hook":
        hook_line = ""  # control: no text hook while another factor is tested
    print(f"Text hook: {hook_line!r}" if hook_line else
          ("Text hook: none (A/B test)" if experiment == "text_hook" else "Text hook: none (control)"))
    from . import reach
    # Hook Intelligence (owner, 1 Dec): balanced test of four openings, one factor each
    forced_hook = os.getenv("CARLECOOL_HOOK", "").strip().lower()
    hook_strategy = ("push" if classic_pipeline()
                     else forced_hook if forced_hook in reach.HOOK_TESTS
                     else reach.hook_test(previews, edition) if experiment == "hook_strategy"
                     else experiments.CONTROL["hook_strategy"])
    if forced_hook in reach.HOOK_TESTS or classic_pipeline():
        experiment_overrides.append("hook_strategy")
    if hook_batch:
        hook_strategy = winner or test_hooks[0]
    print(f"Hook strategy: {hook_strategy}")
    # Viral Intelligence (owner, 28 Nov): trend scout, not a director. Shadow mode by default:
    # the decision is recorded and shown in the mail; only CARLECOOL_TREND_MODE=active applies
    # it (at most one mechanism — here its text line). The classic (#73) pipeline is untouched.
    trend_decision = {"mode": "off", "bucket": "signature", "chosen": None, "considered": []}
    if not classic_pipeline():
        from .trend_compatibility import decide
        google_topics = []
        if os.getenv("CARLECOOL_TRENDS", "false").lower() in ("true", "1", "on"):
            from .trend_signals import fetch_signals
            google_topics = list(fetch_signals().get("topics") or [])
        trend_decision = decide(director=directors.current(), theme=theme,
                                music_classes=themes.music_classes(features), previews=previews,
                                run_key=edition, google_topics=google_topics)
        if hook_batch:
            trend_decision = dict(trend_decision, mode="shadow", bucket="signature", chosen=None)
        chosen = trend_decision.get("chosen")
        if not hook_batch and trend_decision["mode"] == "active" and chosen and hook_line and (chosen.get("adaptation") or {}).get("text"):
            from .trend_compatibility import pick_text
            hook_line = pick_text(chosen["adaptation"]["text"], previews, edition)
        best = next((c for c in trend_decision["considered"] if not c["veto"]), None)
        print(f"Trend scout ({trend_decision['mode']}, bucket {trend_decision['bucket']}): "
              + (f"{chosen['name']} ({chosen['score']})" if chosen else
                 f"no trend — best idea: {best['name']} ({best['score']})" if best else "no suitable trend"))
    # Phase 1: one Creative Plan records every creative decision and its reason (reproducible).
    from .creative_director import build_plan
    creative_plan = build_plan(director=directors.current(), style_decision=style_decision, theme=theme,
                               features=features, length=reel_length, keywords=list(keywords),
                               roles=list(signature_slots), hook_line=hook_line, hook_strategy=hook_strategy,
                               pipeline="classic" if classic_pipeline() else "cinematic",
                               music_fit=theme_fit, length_reason=str(length_choice.get("reason")))
    creative_plan.trend = trend_decision
    print(creative_plan.summary())
    run.keep(locals(), "creative_plan", "hook_line", "hook_strategy", "out", "trend_decision")


def _check_theme_and_coherence(run: "ReelRun") -> None:
    """Theme gate, scene check, sports session and coherence: which clips stay out."""
    from . import stylegate as _people_gate
    from . import theme_gate as _theme_gate
    from . import directors
    from . import sport_edit
    from . import themes
    (archival, paths, people_queries, planned_shots, reel_length, required_session, scene, scene_prompts,
     selected, shot_dna, signature_slots, sporty) = run.take(
        "archival", "paths", "people_queries", "planned_shots", "reel_length", "required_session", "scene",
        "scene_prompts", "selected", "shot_dna", "signature_slots", "sporty")
    sport_session = None
    left_out: set[int] = set(run.take("director_left_out"))
    spare = list(run.peek("director_spare") or [])
    if not classic_pipeline() and any(shot_dna):
        from . import coherence
        if scene_prompts:
            from . import storytelling
            from .semantic import load_clip, semantic_enabled
            scene_clip = load_clip() if semantic_enabled() else None
            # Owner, 10 Dec: in sports themes EVERY shot (stock, library, archive, signature)
            # must look like sport and name a sport in its title or search query.
            # Run 48568749956: strict CLIP on every shot also dropped a real boxing close-up,
            # so stock / library shots need a sports title + the normal check; archive
            # shots (no reliable title) keep the strict check.
            archive_ids = {v.id for v in archival}
            strict_scene = ({i for i, v in enumerate(selected) if v.id in archive_ids}
                            if _people_gate.PEOPLE_ALL else set())
            # audit 13 Dec (F05): a v2 clip admitted only by its search query must SHOW the theme
            # (strict: better than the off-scene prompts; unscorable, e.g. no CLIP = out)
            strict_scene |= {i for i, v in enumerate(selected)
                             if _theme_gate.query_only(v.title or "", v.query or "")}
            lenient_scene = ({i for i, v in enumerate(selected) if i not in strict_scene
                              and themes.is_sport_title(v.title or "")} if _people_gate.PEOPLE_ALL else set())
            # 14 Dec (run 49255458811: "subway, metro" rejected in New York): a clip whose OWN
            # title names the binding theme gets the lenient scene check
            if _theme_gate.TOPIC:
                lenient_scene |= {i for i, v in enumerate(selected) if i not in strict_scene
                                  and _theme_gate.topic_strength(v.title or "", "", _theme_gate.TOPIC) == 1.0}
            scene_out = storytelling.scene_outliers(shot_dna, scene_clip, _theme_gate.scene_prompts(scene_prompts),
                                                    scene["scene_reject"], strict=strict_scene, lenient=lenient_scene,
                                                    frames=bool(_theme_gate.TOPIC))  # V2: each edge frame too
            # Owner, 14 Dec ("Einschübe wie US-Flagge und Range Rover sind doch gewünscht"): the
            # director's signature inserts are deliberate — never removed for the theme's scene
            scene_out -= set((signature_slots or {}).values())
            new_out, left_out = scene_out - left_out, left_out | scene_out
            spare = [i for i in spare if i not in scene_out]
            for i in sorted(new_out):
                print(f"Lana scene: rejected {selected[i].id} ({selected[i].title[:50]})")
                funnel.note(selected[i], "scene_failed")
            if new_out and len(paths) - len(left_out) + len(spare) < 5:  # only when the scene check removed clips
                raise QualityTooLow("Too few clips fit the selected scene")
        # Audit 13 Dec (run 49080509183: horses opened a motorsport Reel): theme membership is a
        # hard precondition for EVERY clip — stock, library, archive, signature — not only for
        # tagged sports-session clips, and it is checked before coherence can weigh looks.
        scene_left_out = set(left_out) - set(run.take("director_left_out"))
        signature_idx = set((signature_slots or {}).values())
        for i, v in enumerate(selected):
            off_theme = None if i in signature_idx else _theme_gate.clip_reason(v)  # owner, 14 Dec
            if off_theme and i not in left_out:
                print(f"Theme gate: left out {v.id} '{(v.title or '')[:50]}' ({off_theme})")
                funnel.note(v, "content_excluded")
                left_out.add(i)
        # Clips whose own title proves the theme. In a focus Reel the title is the stronger
        # evidence: the look-alike cut below may no longer drop them (13 Dec: Schumacher, gym
        # and boxing clips were cut for "not fitting" and the focus Reels failed for lack of clips).
        on_theme = ({i for i, v in enumerate(selected) if not _theme_gate.clip_reason(v)}
                    if _theme_gate.active() else set())
        why_out: dict[int, str] = {i: "scene check" for i in scene_left_out}
        if _people_gate.PEOPLE_ALL:
            # Cached named portraits share a shelf with other sports. Keep the current discipline.
            wanted = {themes.legend_sport(name) for name in people_queries}
            for i, video in enumerate(selected):
                group = themes.legend_sport(video.query or "")
                if group and (group not in wanted or (themes.focus() and video.query not in people_queries)):
                    why_out.setdefault(i, "other legend")
                    left_out.add(i)
                    spare = [j for j in spare if j != i]
        if sporty:
            sport_session, session_pool = sport_edit.choose_session(
                selected, shot_dna, left_out, required=required_session)
            if sport_session:
                for i in set(range(len(selected))) - session_pool - left_out:
                    why_out[i] = "other sports session"
                left_out.update(set(range(len(selected))) - session_pool)
                spare = []  # one real session: nothing from elsewhere moves up
                print(f"Sports session: {sport_session} ({len(session_pool)} usable clips)")
            elif not required_session:
                print("Sports session: insufficient matched source material; montage of "
                      + (f"{_theme_gate.focus_label()} clips only" if themes.focus() else "sports clips"))
        # Owner, 28 Nov ("passen nur teilweise zusammen"): signature shots (flag, car, woman,
        # skater …) must fit the film too — only the analog-instrument close-up is protected.
        protected = {i for role, i in signature_slots.items() if role == "gear"}
        conditional = [m.lower() for m in (directors.get(directors.current()) or {}).get("conditional_motifs") or []]
        strict = {i for i, v in enumerate(selected) if (v.query or "").lower() in conditional}
        available_dna = [None if i in left_out else dna for i, dna in enumerate(shot_dna)]
        # Owner, 10 Dec: archive films get a head start against the coherence cut (not in
        # sports themes, where archive clips must pass the strict sports check instead)
        archive_ids = {v.id for v in archival}
        bonus = ({} if _people_gate.PEOPLE_ALL else
                 {i: coherence.ARCHIVE_BONUS for i, v in enumerate(selected) if v.id in archive_ids})
        from . import mixes
        cut_protected = protected | ((on_theme - left_out) if themes.focus() or mixes.of(run.take("theme")) else set())
        # P0 13 Dec: a V2 director's archive minimum is identity (Mandler 30 %) — archive clips
        # look different from colour stock BY DESIGN, so the look-alike cut never takes them
        from . import direction as _dir_arch
        v2_cut = ((directors.get(directors.current()) or {}).get("v2") or {}).get("cut") or {}
        if float((v2_cut.get("archive") or [0])[0] or 0) > 0:
            cut_protected = cut_protected | {i for i, v in enumerate(selected)
                                             if i not in left_out and _dir_arch.is_archive(v)}
        cut = coherence.outliers(available_dna, cut_protected, keep_min=max(4, planned_shots // 3), strict=strict,
                                 bonus=bonus) - left_out
        for i in sorted(cut):  # only this cut (the old log repeated every earlier exclusion)
            print(f"Coherence: left out {selected[i].id} '{selected[i].title[:50]}' (does not fit the other clips)")
            why_out[i] = "look-alike cut"
        left_out |= cut
        twins = coherence.near_duplicates([None if i in left_out else d for i, d in enumerate(shot_dna)],
                                          protected, keep_min=4)
        for i in sorted(twins):
            print(f"Coherence: left out {selected[i].id} '{selected[i].title[:50]}' (looks like another clip)")
        left_out |= twins
        # 26 Dec (run 52016392571: 13 own running scenes, 6 given up as surplus, then 3 look-alikes cut: 4 of 5
        # clips left, no Reel): a spare clip moves up when it passes the same checks. No check is relaxed.
        missing = needed_distinct(planned_shots, reel_length) - len(
            {str(p) for i, p in enumerate(paths) if i not in left_out})
        if missing > 0:
            for i in coherence.next_in_line(shot_dna, left_out, [i for i in spare if not _theme_gate.clip_reason(selected[i])],
                                            missing, strict=strict, bonus=bonus):
                print(f"Coherence: moved up {selected[i].id} '{selected[i].title[:50]}' (spare clip, passes the same checks)")
                left_out.discard(i)
            back = sum(1 for i in run.peek("director_weak_stock") or () if i not in left_out)
            if back:
                from .health import note
                note("Stockmaterial", f"{back} Clips von Pixabay/Coverr unter deiner Qualitätsgrenze sind nachgerückt, "
                     "sonst hätte das Reel zu wenige Clips")
        # Self-check (audit, 13 Dec: "Genau diese Art von Fehlentscheidung muss das Repository
        # künftig selbst erkennen"): every on-theme clip a later check threw away is recorded.
        on_theme_left_out = {selected[i].id: why_out[i] for i in sorted(on_theme & set(why_out))}
        if on_theme_left_out:
            print(f"Self-check: {len(on_theme_left_out)} on-theme clips left out by other checks: "
                  + ", ".join(f"{cid} ({why})" for cid, why in on_theme_left_out.items()))
        funnel.production(on_theme_left_out=on_theme_left_out)
        dropped_roles = [role for role, i in signature_slots.items() if i in left_out]
        signature_slots = {role: i for role, i in signature_slots.items() if i not in left_out}
        if dropped_roles:
            print(f"Coherence: signature roles left out: {', '.join(dropped_roles)}")

    funnel.production(downloaded=len(selected), accepted=len(selected) - len(left_out))
    if required_session and sport_session is None:
        raise QualityTooLow("Too few usable clips remain in the original sports session")
    if themes.focus():
        # owner, 13 Dec: "Ein Motorsportvideo darf bei Materialmangel auch ausfallen" —
        # the minimum counts focus clips only; never filled up with another sport
        try:
            check_quality([path for i, path in enumerate(paths) if i not in left_out],
                          planned_shots, signature_slots, length=reel_length,
                          what=f"{_theme_gate.focus_label()} clips")
        except QualityTooLow as exc:
            lost = locals().get("on_theme_left_out") or {}
            if not lost:
                raise
            raise QualityTooLow(f"{exc} Self-check: {len(lost)} {_theme_gate.focus_label()} clips were left out "
                                "by other checks: " + ", ".join(f"{c} ({w})" for c, w in lost.items())) from exc
    elif left_out:
        check_quality([path for i, path in enumerate(paths) if i not in left_out],
                      planned_shots, signature_slots, length=reel_length)
    run.keep(locals(), "left_out", "signature_slots", "sport_session")


def _plan_story(run: "ReelRun") -> None:
    """Storytelling: emotion scores, human moments, payoff and sports edit."""
    from . import human_moments
    from . import storytelling
    (director_config, focus_family, goodvibes, info_dv, kindness, left_out, people_queries, reel_length,
     scene, selected, shot_dna, song_motif, sporty, theme, wild) = run.take(
        "director_config", "focus_family", "goodvibes", "info_dv", "kindness", "left_out", "people_queries",
        "reel_length", "scene", "selected", "shot_dna", "song_motif", "sporty", "theme", "wild")

    # Emotional storytelling (owner, 30 Nov): emotion score per clip from the director's prompts
    story_cfg = storytelling.config({
        "storytelling": dict(director_config.get("storytelling", {}), **scene.get("storytelling", {}))
    })
    if not classic_pipeline():
        from .verdicts import feedback
        from .wikimedia import _name_in
        story_cfg["feedback"] = feedback(theme, run.take("director_v2"))  # V2: this director's verdicts only
        story_cfg["people"] = [i for name in people_queries for i, v in enumerate(selected)
                               if i not in left_out and v.query == name and _name_in(v.title or "", name)]
    if goodvibes:
        # owner, 11 Dec: melancholic start, warm and light on the climax (former LANA GOODVIBES)
        turn = tuple(director_config["goodvibes_turn"].get("payoff_prompts") or ())
        story_cfg["prompts"] = tuple(dict.fromkeys(turn + tuple(story_cfg["prompts"])))
        print(f"Good Vibes turn: on — the climax turns warm ({len(turn)} payoff prompts)")
    emotion = None
    if story_cfg["prompts"] and not classic_pipeline() and any(shot_dna):
        from .semantic import load_clip, semantic_enabled
        semantic_model = load_clip() if semantic_enabled() else None
        emotion = storytelling.emotion_scores(shot_dna, semantic_model, story_cfg["prompts"])
        emotion = [None if i in left_out else score for i, score in enumerate(emotion)]
        if any(e is not None for e in emotion):
            top = max((i for i, e in enumerate(emotion) if e is not None), key=lambda i: emotion[i])
            print(f"Emotional payoff candidate: {selected[top].id} '{selected[top].title[:50]}' ({emotion[top]})")

    moment_kind = None
    if not classic_pipeline() and info_dv.get("family_reunions"):
        reunion_scores = storytelling.documentary_scores(selected, left_out)
        if any(score is not None for score in reunion_scores):
            emotion = reunion_scores
            moment_kind = "homecoming"
    elif song_motif and song_motif.get("gesture_prompts") and not classic_pipeline():
        from .semantic import load_clip, semantic_enabled
        gesture_scores = storytelling.arc_scores(
            shot_dna, load_clip() if semantic_enabled() else None, song_motif["gesture_prompts"])
        emotion = [None if i in left_out else score for i, score in enumerate(gesture_scores)]
        moment_kind = "gesture"
    kindness_candidates = []
    if kindness and moment_kind is None:
        from .semantic import load_clip, semantic_enabled
        kindness_candidates = human_moments.kindness_scores(
            shot_dna, load_clip() if semantic_enabled() else None, left_out)
        if any(score is not None for score in kindness_candidates):
            emotion = kindness_candidates
            print(f"Human kindness: {sum(score is not None for score in emotion)} visible gesture candidates")
    if moment_kind:
        story_cfg.update(moment=moment_kind, hold=2.7)
        print(f"Human moment: {moment_kind}, {sum(score is not None for score in emotion)} candidates")


    if sporty and not classic_pipeline():
        from .semantic import load_clip, semantic_enabled
        sports_model = load_clip() if semantic_enabled() and any(shot_dna) else None
        sport_scores = storytelling.sport_shot_scores(shot_dna, sports_model, left_out, family=focus_family)
        story_cfg["sport_scores"] = sport_scores
        if focus_family in ("running", "gym") and not wild:
            # Leave room for complete strides and repeated rope turns between accents.
            target_shots = max(5, round(reel_length / 2.5))
            story_cfg["max_shots"] = min(story_cfg["max_shots"] or target_shots, target_shots)
        action_scores = sport_scores["climax"]
        if any(score is not None for score in action_scores):
            emotion = action_scores
            story_cfg.update(hold=1.15 if wild else 1.65)
            print("Sports edit: decisive action at the musical payoff")
    run.keep(locals(), "emotion", "kindness_candidates", "moment_kind", "story_cfg")


def _render(run: "ReelRun") -> None:
    """Renders A, hook variants / trend variant B, final quality and the theme gate on the edit."""
    from . import theme_gate as _theme_gate
    from . import search_rotation
    from . import style as style_pkg
    from . import themes
    (audio, cover, edition, emotion, features, fit_email, hook_batch, hook_line, hook_strategy, left_out,
     library_ids, no_bookend, opening_fit, opening_pool, out, output_dir, paths, previews, profile,
     reel_length, ref_world, scene, selected, shot_dna, signature_slots, sporty, story_cfg, style_name,
     style_variant, test_hooks, title_card, track, trend_decision) = run.take(
        "audio", "cover", "edition", "emotion", "features", "fit_email", "hook_batch", "hook_line",
        "hook_strategy", "left_out", "library_ids", "no_bookend", "opening_fit", "opening_pool", "out",
        "output_dir", "paths", "previews", "profile", "reel_length", "ref_world", "scene", "selected",
        "shot_dna", "signature_slots", "sporty", "story_cfg", "style_name", "style_variant", "test_hooks",
        "title_card", "track", "trend_decision")
    director_v2 = run.take("director_v2")
    direction_plan = run.take("direction_plan") or {}
    if direction_plan:
        # Creative Director System V2: the director's look, cut rules, colour and dramaturgy
        story_cfg = dict(story_cfg)
        if run.take("director_ending_fit"):
            story_cfg["ending_fit"] = run.take("director_ending_fit")
        if run.take("director_opening_fit"):
            opening_fit = run.take("director_opening_fit")
        payoff_fit = run.take("director_payoff_fit")
        if payoff_fit and any(v is not None for v in payoff_fit):
            emotion = [None if i in left_out else v for i, v in enumerate(payoff_fit)]
        # P1 13 Dec: "keine Geschichte" (verdicts.feedback story) holds the payoff longer
        story_n = int((direction_plan.get("feedback") or {}).get("story") or 0)
        story_cfg["hold"] = min(float(story_cfg.get("hold") or 2.0) * (1 + 0.15 * story_n),
                                float(direction_plan["cut"]["max"]))
        scores = run.take("director_scores") or {}
        # director score + steering towards the profile minimums + closeness to the reference
        # films (CLIP, ±REF_WEIGHT around neutral 0.5); ranking only
        story_cfg["clip_scores"] = {
            i: (None if (scores.get(v.id) or {}).get("score") is None else
                max(0.0, min(1.0, float(scores[v.id]["score"]) + float(scores[v.id].get("steer") or 0.0)
                             + REF_WEIGHT * ((scores[v.id].get("reference_fit") or 0.5) - 0.5) * 2)))
            for i, v in enumerate(selected)}
        story_cfg["max_shot_s"] = float(direction_plan["cut"]["max"])
        # what may choose between the three edits (critic.choose): the profile's minimum shares, and
        # values proven for this kind of material
        story_cfg["steer"] = {i: (scores.get(v.id) or {}).get("steer") or 0.0 for i, v in enumerate(selected)}
    if story_cfg:
        from .score_audit import source_of
        story_cfg = dict(story_cfg, material=source_of(v.id for i, v in enumerate(selected) if i not in left_out))
    from . import mixes
    mix = mixes.of(run.take("theme"))
    if mix:
        story_cfg = dict(story_cfg)
        entries = run.take("footage_library").get("clips", {})
        groups = {i: mix.group(entries.get(v.id, {})) for i, v in enumerate(selected)}
        left_out = set(left_out) | {i for i, kind in groups.items() if not kind}
        if any(sum(kind == g and i not in left_out for i, kind in groups.items()) < 2 for g in mix.GROUPS):
            raise QualityTooLow(f"{mix.LABEL}: too few usable clips in one of the {len(mix.GROUPS)} worlds")
        story_cfg.update(mix_groups=groups, mix_theme=mix.THEME)
        if hasattr(mix, "openers"):  # BLUR CLUB: out of the blur into one sharp ballet scene
            opening_pool = mix.openers(groups, shot_dna, left_out)
            sharp = mix.payoffs(groups, shot_dna, left_out)
            emotion = [sharp.get(i) for i in range(len(selected))]
    direction_look = (dict(direction_plan.get("look") or {}, cut_rules=direction_plan.get("cut"))
                      if direction_plan else {})
    direction_grade = list(direction_plan.get("grade") or []) if direction_plan else []

    # Audit 16 Dec / Creative Engine V3: the story format and twist were fixed with the brief
    # (before the footage); a director without a v3 block keeps the global format plan
    format_choice, twist_choice = run.take("format_choice", "twist_choice") \
        if "format_choice" in run else (None, None)
    if format_choice is None and not classic_pipeline():
        from . import formats as formats_mod
        format_choice = formats_mod.choose(edition, sport=bool((story_cfg or {}).get("sport_scores")))
    if format_choice:
        print(f"Story format: {format_choice['format']} ({format_choice['reason']})")

    one_scene = None
    if run.take("edit_take"):
        # One-scene test: the same checks as every Reel, then a single uncut take is rendered
        from . import edit_test, scene_store
        take = run.take("edit_take")
        one_scene = next((i for i, v in enumerate(selected) if v.id == take["id"]), None)
        if one_scene is None or _theme_gate.clip_reason(selected[one_scene]):
            raise QualityTooLow("One-scene test: the take did not pass the clip checks")
        paths = list(paths)
        paths[one_scene] = edit_test.cut_take(scene_store.local(take["id"]), take, reel_length,
                                              output_dir / "one_scene.mp4")
        left_out = set(range(len(selected))) - {one_scene}
        emotion, story_cfg, signature_slots, format_choice = None, {"single_take": True}, {}, None
        opening_pool, opening_fit, no_bookend = {one_scene}, None, set()
        twist_choice = {"active": False, "reason": "one-scene test"}

    def render_variant(rank: int, target: Path | None = None, **over) -> dict:
        return render_reel(audio, paths, features, target or out, reel_length,
                           pace=over.pop("pace", None) or style_pkg.pace_for(profile["pace"], style_name),
                           analog=profile["analog"], cover=cover,
                           no_bookend=no_bookend, fit_email=fit_email,
                           title_card=title_card,
                           style_grade=(style_pkg.grade_filters(style_name, style_variant)
                                        + list(scene.get("grade") or ())
                                        + direction_grade
                                        + list(over.pop("grade_extra", None) or [])),
                           signature_slots=signature_slots,
                           look=dict(style_pkg.look(style_name, style_variant)
                                     | scene.get("look", {})
                                     | ({"dissolve": 0.0, "light_leaks": False}
                                        if sporty and not classic_pipeline() else {})
                                     | direction_look
                                     | (edit_test.PLAIN_LOOK if one_scene is not None else {})
                                     | (over.pop("look_extra", None) or {})),
                           opening_pool=opening_pool, opening_fit=opening_fit,
                           hook_text=over.pop("hook_text", hook_line),
                           ref_world=ref_world, hook_strategy=over.pop("hook_strategy", None) or hook_strategy,
                           dna=shot_dna, variant_rank=rank, emotion=emotion, story=story_cfg,
                           story_format=over.pop("story_format", (format_choice or {}).get("format")),
                           v3_director=director_v2, twist=dict(twist_choice) if twist_choice else None, **over,
                           hdr_sources={i: d["hdr"] for i, d in enumerate(shot_dna) if d and d.get("hdr")},
                           exclude_sources=left_out,
                           soft_sources={i for i, v in enumerate(selected) if v.source in ("coverr", "pixabay")})
    from . import critic
    pair = None
    hook_variants = []
    try:
        details = render_variant(0)
        verdict = _theme_gate.judge(critic.review(out, details),
                                    _theme_gate.edit_issues(selected, details, left_out))
        print(f"Visual critic: {verdict['score']} {verdict['issues'] or 'no issues'}")
        verdict["re_edited"] = 0  # re-edits removed 13 Dec (experimental, always off)
        details["critic"] = verdict
        if hook_batch:
            from .quality_gate import inspect_reel

            for strategy in test_hooks[1:]:
                target = output_dir / f"hook_{strategy}" / out.name
                target.parent.mkdir(exist_ok=True)
                variant_details = render_variant(0, target, hook_strategy=strategy,
                                                 hook_base=details["edit_plan"],
                                                 hook_base_payoff=details.get("payoff"))
                variant_details["critic"] = _theme_gate.judge(critic.review(target, variant_details),
                                                              _theme_gate.edit_issues(selected, variant_details,
                                                                                      left_out))
                variant_quality = inspect_reel(target, variant_details, reel_length)
                if variant_quality["errors"]:
                    raise QualityTooLow("Hook variant: " + "; ".join(variant_quality["errors"]))
                hook_variants.append((target, strategy, variant_details, variant_quality))
        elif themes.focus():  # owner, 13 Dec: no studio / nostalgia trend look on a focus Reel
            print("Trend variant B: skipped for the focus Reel")
        elif director_v2 or regular_slot() or os.getenv("CARLECOOL_TREND_VARIANT", "").strip().lower() == "off":
            # Creative Director System V2: one video per production, no A/B or trend variant
            print("Trend variant B: off (one video per production)")
        else:
            pair = render_trend_variant(trend_decision, render_variant, out, output_dir, track.id, reel_length,
                                        previews=previews, run_key=edition)
    finally:
        if cover is not None:
            cover.unlink(missing_ok=True)
    from .quality_gate import inspect_reel
    quality = inspect_reel(out, details, reel_length)
    if quality["errors"]:
        raise QualityTooLow("Final master: " + "; ".join(quality["errors"]))
    direction_report = {}
    if direction_plan and isinstance(details, dict):
        from . import direction as _direction
        direction_report = _direction.compliance(direction_plan, details, selected, shot_dna,
                                                 people=run.take("people_flags"), emotion=run.take("emotion_flags"))
        if one_scene is not None:  # one take on purpose: the director's cut and share rules do not apply
            direction_report = {k: v for k, v in direction_report.items()
                                if not k.endswith("_ok") and k not in ("identity_failed", "quota_deviations")}
        print("Director rules: " + ", ".join(f"{k}={v}" for k, v in direction_report.items()
                                             if k != "special_transitions"))
        # Owner, 14 Dec: director rules never stop a delivery; misses are named in the mail
        direction_report["rule_deviations"] = _direction.deviations(direction_report)
        if direction_report["rule_deviations"]:
            print("Director rule deviations (reported, not blocking): " + "; ".join(direction_report["rule_deviations"]))
            journal_note(rule_deviations=direction_report["rule_deviations"])
    used_clips = [selected[i] for i in (details.get("used_sources")
                                        or [j for j in range(len(selected)) if j not in left_out])
                  if i < len(selected)] if isinstance(details, dict) else selected
    off_theme_used = _theme_gate.violations(used_clips)
    other_edits = [pair["details"]] if pair and isinstance(pair.get("details"), dict) else []
    other_edits += [d for _t, _s, d, _q in hook_variants if isinstance(d, dict)]
    for edit in other_edits:  # variant B and hook variants are checked the same way
        off_theme_used += _theme_gate.violations(
            [selected[i] for i in edit.get("used_sources") or () if i < len(selected)])
    if mix:
        for edit in [details] + other_edits:
            shares = mix.ratio(edit.get("edit_plan") or [], groups)
            edit[f"{mix.THEME}_mix"] = shares
            print(f"{mix.LABEL} screen-time mix:", shares)
            if not shares["ok"]:
                raise QualityTooLow(f"{mix.LABEL}: final mix does not meet the target tolerance")
        if hasattr(mix, "signature"):
            details["blur_to_sharp"] = mix.signature(details, groups, shot_dna)
            print(f"{mix.LABEL} blur → sharp:", details["blur_to_sharp"])
    if off_theme_used:  # last line of defence: no off-theme clip ever reaches a review mail
        raise QualityTooLow("Theme gate: the edit used clips outside the theme: " + ", ".join(off_theme_used)
                            + ". No review mail sent.")
    funnel.production(rendered=len(used_clips), screen_time=screen_time(details, selected),
                      library_rendered=sum(1 for v in used_clips if v.id in library_ids))
    search_rotation.note_selected(used_clips)  # adaptive search: terms whose clips are in the Reel
    search_rotation.save()
    run.keep(locals(), "details", "direction_report", "hook_variants", "pair", "quality", "used_clips")


def _write_metadata(run: "ReelRun") -> None:
    """Caption, reel facts, metadata of A and its variants, preview files."""
    from . import captions
    from . import directors
    from . import hook_experiment
    from . import performance
    from . import quarantine
    from . import sport_edit
    from . import style as style_pkg
    from . import themes
    (ai_facts, cover_matching, creative_plan, details, edition, excerpt_choice, experiment,
     experiment_overrides, features, goodvibes, hook_batch, hook_strategy, hook_variants, keywords,
     kindness_candidates, library_ids, moment_kind, out, output_dir, pair, perf_model, perf_report, profile,
     quality, reel_length, roof_theme, scene, selected, shot_dna, signature_info, song_motif, sport_session,
     sporty, style_decision, style_name, style_variant, test_hooks, theme, track, trend_decision,
     trend_signals, used_clips, winner) = run.take(
        "ai_facts", "cover_matching", "creative_plan", "details", "edition", "excerpt_choice", "experiment",
        "experiment_overrides", "features", "goodvibes", "hook_batch", "hook_strategy", "hook_variants",
        "keywords", "kindness_candidates", "library_ids", "moment_kind", "out", "output_dir", "pair",
        "perf_model", "perf_report", "profile", "quality", "reel_length", "roof_theme", "scene", "selected",
        "shot_dna", "signature_info", "song_motif", "sport_session", "sporty", "style_decision", "style_name",
        "style_variant", "test_hooks", "theme", "track", "trend_decision", "trend_signals", "used_clips",
        "winner")
    v3_state = {k: run.take(k) for k in ("length_choice", "learning", "creative_brief", "twist_choice",
                                          "branding_choice", "director_v2", "audio") if k in run}
    caption_topics = [theme or "", themes.focus(), style_variant or "",
                      "dvids" if os.getenv("CARLECOOL_DVIDS_ONLY") else ""]
    caption_topics += [f"{v.title} {v.query or ''} {v.source}" for v in used_clips]
    caption_copy = captions.variant(style_name, style_variant, edition, topics=caption_topics,
                                    scene_keywords=[k for v in used_clips for k in getattr(v, "scene_keywords", ())],
                                    arm=captions.hashtag_arm((run.take("edit") or {}).get("pair") or edition))
    from . import theme_gate as _tag_gate
    conflicts = _tag_gate.hashtag_conflicts(caption_copy["hashtags"])
    if conflicts:  # V2: no #equestrian on a motorsport Reel (theme coherence of the caption)
        print("Hashtags off theme, removed:", " ".join(conflicts))
        caption_copy = dict(caption_copy, hashtags=[t for t in caption_copy["hashtags"] if t not in conflicts])
    print(f"Hashtags ({caption_copy['arm']}):", " ".join(caption_copy["hashtags"]))
    if performance.ask_question(perf_model, bool(caption_copy["question"])) != bool(caption_copy["question"]):
        caption_copy["question"] = (captions.QUESTIONS[0] if not caption_copy["question"] else "")
        performance.note_applied(v3_state.get("learning"), "question", False, True)
    reel_facts = {
        "style": style_name, "variant": style_variant, "style_basis": style_decision.get("basis"),
        "director": directors.current(), "hook_strategy": hook_strategy,
        "excerpt": excerpt_choice["excerpt"], "excerpt_start": round(float(features.excerpt_start), 2),
        # audit 16 Dec: the five musical properties of the part, kept per Reel for learning
        "song_part": dict(getattr(features, "part_scores", ()) or ()),
        "format": (details.get("story_format") or {}).get("format"),
        "format_applied": bool((details.get("story_format") or {}).get("applied")),
        # Creative Engine V3: requested and achieved length category kept apart
        "length_requested": (v3_state.get("length_choice") or {}).get("bucket"),
        "length_window": [(v3_state.get("length_choice") or {}).get("min"), (v3_state.get("length_choice") or {}).get("max")],
        "length_achieved": performance.bucket(float(details.get("duration") or 0.0)) if details.get("duration") else None,
        "learning": v3_state.get("learning"),
        "twist": (details.get("v3") or {}).get("twist") or v3_state.get("twist_choice"),
        "branding": v3_state.get("branding_choice"),
        "opening_strategy": ((details.get("v3") or {}).get("opening") or {}).get("strategy"),
        "v3_verdict": (((details.get("v3") or {}).get("validation") or {}).get("verdict") or {}).get("status"),
        "director_version": (v3_state.get("creative_brief") or {}).get("director_version"),
        "trend_mode": trend_decision.get("mode"), "trend_bucket": trend_decision.get("bucket"),
        "trend_id": (trend_decision.get("chosen") or {}).get("id") if trend_decision.get("mode") == "active" else None,
        "trend_idea": (next((c for c in trend_decision.get("considered") or [] if not c["veto"]), None) or {}).get("id"),
        "pipeline": "classic" if classic_pipeline() else "cinematic",
        **edit_facts(details, selected, library_ids),
        "length_s": round(reel_length, 2), "length_bucket": performance.bucket(reel_length),
        "bpm": features.bpm,
        "archival": sum(1 for v in selected if v.source in ("prelinger", "nasa", "wikimedia", "openverse", "nara", "dvids", "peertube", "europeana", "jfklibrary")),
        "question": bool(caption_copy["question"]), "hashtags": caption_copy["hashtags"],
        # owner, 20 Dec: hashtag test (captions.HASHTAG_ARMS), compared in performance.py
        "hashtag_arm": caption_copy["arm"], "hashtag_content": caption_copy["content_tags"],
        "theme": theme,
        "theme_group": (directors.theme_group(directors.current(), roof_theme) or {}).get("id"),
        "theme_group_label": (directors.theme_group(directors.current(), roof_theme) or {}).get("label"),
        # audit, 13 Dec: the one factor this Reel tests (performance compares only these Reels)
        "experiment": experiment, "experiment_overrides": sorted(set(experiment_overrides)),
        "theme_roof": roof_theme,  # owner, 11 Dec: theme = the world of this Reel, roof = rotation theme
        # owner, 22 Dec: one-scene test; only a Reel with a pair counts (edit_test.py)
        **({"edit_arm": run.take("edit")["arm"], "edit_pair": run.take("edit")["pair"],
            "edit_take": (run.take("edit_take") or {}).get("id")}
           if (run.take("edit") or {}).get("pair") else {}),
        "goodvibes_turn": goodvibes,  # owner, 11 Dec: warm turn on the climax
        "hook_at": round(float(getattr(features, "hook_at", 0.0) or 0.0), 2),
    }
    if scene.get("editorial_reference"):
        reel_facts["editorial_reference"] = scene["editorial_reference"]
    if sporty and not classic_pipeline():
        reel_facts["sport_references"] = sport_edit.reference_report(details, sport_session)
        print("Sports reference comparison:", reel_facts["sport_references"]["observed"])
    if moment_kind:
        reel_facts["human_moment"] = (details.get("payoff") or {}).get("moment")
    elif kindness_candidates:
        payoff_clip = (details.get("payoff") or {}).get("clip")
        reel_facts["kindness_payoff"] = (
            payoff_clip is not None and kindness_candidates[payoff_clip] is not None)

    if song_motif:
        reel_facts["song_motif"] = song_motif["reference"]
    director_v2, direction_plan, direction_report = run.take("director_v2", "direction_plan", "direction_report")
    reel_facts["music"] = dict(themes.music_classes(features), bpm=round(float(features.bpm or 0), 1) or None,
                               excerpt=excerpt_choice["excerpt"])
    if regular_slot():
        reel_facts["slot"] = regular_slot()
        reel_facts["production"] = "regular"
    else:
        reel_facts["production"] = "manual_test"
    if director_v2:
        # Creative Director System V2: what this Reel was meant to be and what it measurably is
        scores = run.take("director_scores") or {}
        used_ids = {v.id for v in used_clips}
        used_scores = [sc["score"] for vid, sc in scores.items() if vid in used_ids and sc.get("score") is not None]
        reel_facts["direction"] = {
            "director": director_v2, "version": direction_plan.get("version"),
            "identity": direction_plan.get("identity"), "bildwelt": direction_plan.get("bildwelt"),
            "dominant_colour": direction_plan.get("dominant_colour"), "colour_hex": direction_plan.get("colour_hex"),
            "dramaturgy": direction_plan.get("dramaturgy"), "cut_rules": direction_plan.get("cut"),
            "compliance": direction_report,
            "clip_score_mean": round(sum(used_scores) / len(used_scores), 4) if used_scores else None,
            "clip_scores_measured": len(used_scores),
            "theme_rule": {k: (_tag_gate.TOPIC or {}).get(k) for k in ("topics", "require", "exclusive")},
            "hashtags_removed": conflicts,
        }
        reel_facts["director_version"] = direction_plan.get("version")
        _record_library_usage(run, details, reel_facts)
    for _i, _v in enumerate(selected):
        if _i in set(details.get("used_sources") or range(len(selected))):
            funnel.note(_v, "used")
    metadata = {
        "track_id": track.id, "title": track.title, "permalink": track.permalink_url,
        "song_label": song_label(track.title),
        "features": vars(features), "video_ids": [v.id for v in selected],
        # licence proof per clip (+ search motif, so decisions.py can learn per motif)
        "footage_sources": [dict(licences.proof(v), motif=v.query or "",
                                 signature=str(v.id) in theme_gate_ids(),
                                 used=(i in set(details.get("used_sources") or range(len(selected)))),
                                 library=v.id in library_ids,
                                 shot_size=(shot_dna[i] or {}).get("shot_size") if i < len(shot_dna) else None,
                                 quality=(shot_dna[i] or {}).get("quality") if i < len(shot_dna) else None)
                            for i, v in enumerate(selected)],
        "caption": caption_for(track, selected, caption_copy), "caption_variant": caption_copy,
        "reel_facts": dict(reel_facts, production_funnel=funnel.production_record()),
        "length_bucket": reel_facts["length_bucket"],
        "creative_plan": dict(creative_plan.as_dict(), storyboard=details.get("slot_functions") or [],
                              **({"song_motif": song_motif} if song_motif else {}),),
        "performance_summary": performance.summary(perf_report),
        "search_keywords": keywords,
        "visual_direction": editorial_brief(features.mood, features.energy, features.bpm),
        "creative_profile": profile,
        "cover_matching": cover_matching,
        "style": {"name": style_name, "label": style_pkg.label(style_decision),
                  **{k: v for k, v in style_decision.items() if k != "style"}},
        "signature": signature_info,
        "music_analysis": {"analyzer": features.analyzer, "reel_length": reel_length,
                           "hook_at": features.hook_at, "beats": len(features.beats),
                           "downbeats": len(features.downbeats)},
        "trend_signals": trend_signals, "final_quality": quality, "ai_generation": ai_facts,
        "quarantine": quarantine.report(),
        "output": str(out), "sha256": hashlib.sha256(out.read_bytes()).hexdigest(), **details,
        "creative_brief": v3_state.get("creative_brief") or None,
    }
    # Fail at render time, not at publication: a Reel whose sources or credits the
    # approval step would refuse must never reach the review mail (29 Nov, #129).
    from .approve import validate_footage_rights
    validate_footage_rights(metadata)
    if hook_batch:
        import copy

        facts = metadata["reel_facts"]
        facts["hook_mode"] = "winner" if winner else "test"
        if len(test_hooks) == len(hook_experiment.STRATEGIES):
            facts["hook_batch"] = edition
        metadata["hook_variants"] = []
        first = details["edit_plan"][0]
        openings = {(first["source_index"], first["duration"])}
        for path, strategy, variant_details, variant_quality in hook_variants:
            first = variant_details["edit_plan"][0]
            signature_key = first["source_index"], first["duration"]
            if signature_key in openings:
                print(f"Hook {strategy}: identical opening; excluded from test")
                continue
            openings.add(signature_key)
            variant = copy.deepcopy(metadata)
            variant.pop("hook_variants")
            variant.update(variant_details, output=str(path), final_quality=variant_quality,
                           sha256=hashlib.sha256(path.read_bytes()).hexdigest())
            variant["creative_plan"]["hook"]["strategy"] = strategy
            variant["creative_plan"]["storyboard"] = variant_details.get("slot_functions") or []
            if "sport_references" in facts:
                variant["reel_facts"]["sport_references"] = sport_edit.reference_report(variant_details, sport_session)
            variant["reel_facts"].update(edit_facts(variant_details, selected, library_ids),
                                         hook_strategy=strategy)
            if variant["reel_facts"].get("production_funnel"):
                variant["reel_facts"]["production_funnel"] = variant_funnel(
                    variant["reel_facts"]["production_funnel"], variant_details, selected)
            if "human_moment" in facts:
                variant["reel_facts"]["human_moment"] = (variant_details.get("payoff") or {}).get("moment")
            used = set(variant_details.get("used_sources") or range(len(selected)))
            for index, source in enumerate(variant["footage_sources"]):
                source["used"] = index in used
            validate_footage_rights(variant)
            path = path.parent / "reel_metadata.json"
            path.write_text(json.dumps(variant, ensure_ascii=False, indent=2), encoding="utf-8")
            metadata["hook_variants"].append(str(path))
    if pair is not None:
        metadata["reel_facts"]["trend_variant"] = "A"
        metadata["reel_facts"]["trend_pair"] = pair["trend"]["id"]
        write_trend_variant(metadata, pair, selected, library_ids,
                            sport_report=(lambda d: sport_edit.reference_report(d, sport_session))
                            if "sport_references" in metadata["reel_facts"] else None)
    (output_dir / "reel_metadata.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    if metadata.get("creative_brief") or details.get("v3"):
        # Creative Engine V3: machine-readable production manifest (output/, never committed)
        from . import directors as _dirs_m, manifest
        dfile = _dirs_m.DIR / f"{v3_state.get('director_v2')}.json" if v3_state.get("director_v2") else None
        manifest.write(metadata, output_dir / "production_manifest.json", audio=v3_state.get("audio"),
                       director_file=dfile, features=features, started=PRODUCTION_STARTED)
        print("Production manifest: output/production_manifest.json")
    if details.get("opening_clip") is not None:
        print(f"Opening clip (strongest): {selected[details['opening_clip']].id}"
              f" '{selected[details['opening_clip']].title[:50]}'")
    print(f"Rendered preview: {out} ({details['scenes']} beat-aligned scenes)")
    print("Preview mode: no Instagram API call, no state change")


def variant_b_path(output_dir: Path, track_id: str) -> Path:
    """Must stay inside mailstore.SAFE_OUTPUT, or the e-mail approval refuses it."""
    return output_dir / "variant_b" / f"carlecool_{track_id}_b.mp4"


def render_trend_variant(trend_decision: dict, render_variant, out: Path, output_dir: Path,
                         track_id: str, reel_length: float, previews: list[dict] | None = None,
                         run_key: str = "") -> dict | None:
    """Owner, 28 Nov: "jeweils 2 Videos machen, 1. ohne Trend/Viral 2. mit Trend/Viral".
    Variant B uses the SAME footage and song part (no extra API calls) and applies the best
    compatible trend mechanism: its text line, its own look (grade, leaks, slow motion,
    dissolves — visible at every tempo, owner 28 Nov "B deutlicher machen"), cut density
    (slow songs), grain and opening strategy.
    Never fails the run — without a fitting trend, or on any error, only A is delivered."""
    from .trend_compatibility import pair_choice
    if trend_decision.get("mode") != "pair":
        return None
    chosen = pair_choice(trend_decision)
    if chosen is None:
        print("Trend variant B: no compatible trend this run — only variant A")
        return None
    edit = (chosen.get("adaptation") or {}).get("edit") or {}
    target = variant_b_path(output_dir, track_id)
    try:
        from . import critic
        from .quality_gate import inspect_reel
        from .trend_compatibility import safe_grade, safe_look
        from .trend_compatibility import pick_text
        details = render_variant(0, target, hook_text=pick_text(chosen["adaptation"]["text"], previews, run_key),
                                 # B keeps A's opening: the hook test changes ONE factor only
                                 hook_strategy=None,
                                 cut_density=0.5 if edit.get("pace") == "fast" else 1.0,
                                 grain_extra=int(edit.get("grain_boost") or 0),
                                 look_extra=safe_look(edit.get("look")), grade_extra=safe_grade(edit.get("grade")))
        verdict = critic.review(target, details)
        details["critic"] = verdict
        quality = inspect_reel(target, details, reel_length)
        if quality["errors"]:
            print("Trend variant B dropped (quality):", "; ".join(quality["errors"]))
            return None
        print(f"Trend variant B: {chosen['name']} ({chosen['score']}) — critic {verdict['score']} "
              f"{verdict['issues'] or 'no issues'}")
        return {"trend": chosen, "details": details, "output": target, "quality": quality}
    except Exception as exc:  # B is a bonus: A is always delivered
        print(f"Trend variant B failed, only variant A: {type(exc).__name__}: {exc}")
        return None


def prefer_clips() -> set[str]:
    """Clips the owner kept in a "replace" revision (CARLECOOL_PREFER_CLIPS, comma list)."""
    return {c.strip() for c in os.getenv("CARLECOOL_PREFER_CLIPS", "").split(",") if c.strip()}


def edit_facts(details: dict, selected: list, library_ids=frozenset()) -> dict:
    """Facts that depend on ONE rendered edit (audit, 13 Dec: variant B and the hook
    variants copied A's opening clip, roles and storyboard; performance was then booked on
    the wrong edit). Every variant computes these from its own `details`."""
    from . import validation
    opening = details.get("opening_clip")
    first = selected[opening] if opening is not None and 0 <= opening < len(selected) else None
    used = [i for i in (details.get("used_sources") or ()) if 0 <= i < len(selected)]
    return {
        "coherence": details.get("coherence"),
        "critic": {k: (details.get("critic") or {}).get(k) for k in ("score", "technical", "aesthetic", "re_edited")},
        "storyboard": details.get("variant_rank"), "loop_sealed": bool(details.get("loop_sealed")),
        "plan": _rendered_plan(details), "payoff": details.get("payoff"), "scenes": details.get("scenes"),
        "roles": sorted(r for r, n in (details.get("signature_shots") or {}).items() if n),
        "opening_clip": getattr(first, "id", None),
        "opening_source": getattr(first, "source", None),
        "opening_motif": getattr(first, "query", None),
        "text_hook": bool(details.get("hook_text")), "hook_line": details.get("hook_text") or "",
        "first_shot_s": details.get("first_shot_s"), "reach_fx": bool(details.get("moving_shots")),
        # audit, 13 Dec: library clips IN the rendered edit (no longer the pre-edit selection)
        "library_clips": sum(1 for i in used if getattr(selected[i], "id", None) in library_ids),
        "library_clips_selected": len(library_ids),
        "sync": validation.sync_facts(details),  # measured in this edit's finished MP4
    }


def screen_time(details: dict, selected: list) -> dict[str, float]:
    """Seconds on screen per clip id in one rendered edit (audit, 13 Dec)."""
    out: dict[str, float] = {}
    for shot in (details.get("edit_plan") or []) if isinstance(details, dict) else []:
        i = shot.get("source_index")
        if isinstance(i, int) and 0 <= i < len(selected):
            cid = getattr(selected[i], "id", str(i))
            out[cid] = round(out.get(cid, 0.0) + float(shot.get("duration") or 0), 2)
    return out


def variant_funnel(base: dict | None, details: dict, selected: list) -> dict | None:
    """The production funnel of a variant: same material as A, its own final edit."""
    if not base:
        return None
    used = [i for i in (details.get("used_sources") or ()) if 0 <= i < len(selected)]
    return dict(base, rendered=len(used), screen_time=screen_time(details, selected))


def write_trend_variant(metadata_a: dict, pair: dict, selected: list, library_ids=frozenset(),
                        sport_report=None) -> Path:
    """reel_metadata.json of variant B next to its MP4 (review.py delivers it as its own
    review issue + mail)."""
    import copy
    details = pair["details"]
    trend = pair["trend"]
    out = Path(pair["output"])
    meta = copy.deepcopy(metadata_a)
    for key in ("edit_plan", "storyboards", "scenes", "used_sources", "hook_text", "opening_clip",
                "coherence", "slot_functions", "variant_rank", "loop_sealed", "first_shot_s"):
        meta.pop(key, None)
    meta.update(details)
    used = set(details.get("used_sources") or range(len(selected)))
    for i, src in enumerate(meta.get("footage_sources") or []):
        src["used"] = i in used
    facts = meta["reel_facts"]
    had_moment = "human_moment" in facts
    for key in ("sport_references", "human_moment", "kindness_payoff"):
        facts.pop(key, None)  # A's analysis of A's edit; recomputed below where possible
    facts.update(edit_facts(details, selected, library_ids))
    if facts.get("production_funnel"):
        facts["production_funnel"] = variant_funnel(facts["production_funnel"], details, selected)
    facts.update({
        "trend_mode": "pair", "trend_variant": "B", "trend_id": trend["id"], "trend_pair": trend["id"],
        "trend_bucket": "trend", "trend_score": trend["score"],
    })
    if had_moment:
        facts["human_moment"] = (details.get("payoff") or {}).get("moment")
    if sport_report is not None:
        facts["sport_references"] = sport_report(details)
    meta["final_quality"] = pair["quality"]
    meta["creative_plan"] = dict(meta.get("creative_plan") or {}, trend_variant={
        "id": trend["id"], "name": trend["name"], "score": trend["score"],
        "adaptation": trend.get("adaptation")})
    meta["output"] = str(out)
    meta["sha256"] = hashlib.sha256(out.read_bytes()).hexdigest()
    meta["pair_of"] = metadata_a["sha256"]
    path = out.parent / "reel_metadata.json"
    path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Rendered trend variant B: {out}")
    return path


RETRY_RESERVE = 10    # Coverr requests the first attempt leaves for a theme / director retry
MIN_FIRST = 15        # ... but only when the first attempt still gets at least this many
RETRY_MIN_COVERR = 8  # a theme / director retry still searches Coverr with at least this many requests


def _record_library_usage(run: "ReelRun", details: dict, reel_facts: dict) -> None:
    """V2: per catalogued clip — director, theme, screen time, position, opening / payoff —
    plus its director fit for clips catalogued by this run. Owner verdicts are joined later
    by run id (verdicts.py). Stored with the catalogue (library.merge keeps both sides)."""
    from . import library
    footage_library, selected, direction_plan, theme = run.take("footage_library", "selected", "direction_plan", "theme")
    if not footage_library or not isinstance(details, dict):
        return
    seconds: dict[int, float] = {}
    positions: dict[int, list[int]] = {}
    for k, shot in enumerate(details.get("edit_plan") or []):
        if isinstance(shot, dict) and isinstance(shot.get("source_index"), int):
            seconds[shot["source_index"]] = seconds.get(shot["source_index"], 0.0) + float(shot.get("duration") or 0)
            positions.setdefault(shot["source_index"], []).append(k)
    run_id = os.getenv("GITHUB_RUN_ID") or "local"
    payoff = (details.get("payoff") or {}).get("clip")
    changed = 0
    for i, video in enumerate(selected):
        entry = (footage_library.get("clips") or {}).get(str(video.id))
        if entry is None or i not in seconds:
            continue
        if direction_plan and reel_facts.get("director") and not (entry.get("director_fit") or {}).get(reel_facts["director"]):
            from . import theme_gate
            entry.setdefault("director_fit", {})[reel_facts["director"]] = library.v2_fit(
                dict(entry, id=str(video.id)), reel_facts["director"], theme, direction_plan, theme_gate.TOPIC)
        library.record_usage(footage_library, str(video.id), {
            "run": run_id, "at": library._now(), "director": reel_facts.get("director"),
            "version": reel_facts.get("director_version"), "theme": theme, "slot": reel_facts.get("slot"),
            "seconds": round(seconds[i], 2), "positions": positions[i],
            "opening": 0 in positions[i], "payoff": payoff == i})
        changed += 1
    if changed:
        library.save(footage_library)
        print(f"Library usage recorded for {changed} catalogued clips")


def _rendered_plan(details: dict) -> dict | None:
    """What was measured of the edit that was rendered (owner, 10 Dec; judged by score_audit.py)."""
    boards = details.get("storyboards") or []  # in the order of the choice
    if not boards:
        return None
    pick = boards[min(int(details.get("variant_rank") or 0), len(boards) - 1)]
    return {k: (round(float(v), 4) if isinstance(v, (int, float)) else v) for k, v in pick.items()}


def apply_coverr_plan(sleep=None) -> dict:
    """Respect Coverr's hourly limit ACROSS runs (data/provider-usage.json, 26 Nov)."""
    import time
    from . import providers, video as video_mod
    if os.getenv("CARLECOOL_PROVIDER_MEMORY", "on").strip().lower() in ("off", "false", "0", "no"):
        return {"action": "go"}
    plan = providers.coverr_plan()
    cap = int(os.getenv("CARLECOOL_COVERR_MAX_WAIT_S", "0") or 0)
    if cap and (plan["action"] == "skip" or (plan["action"] == "wait" and plan.get("wait_s", 0) > cap)):
        # the retry with another theme (main.main) must finish inside the job limit. 1 Dec
        # (run 46587102693): both retries skipped Coverr although 18 requests were left
        # and failed with 1 clip — a retry now uses what is left of the hour (≥ 8).
        left = int(plan.get("remaining") or 0) - 2
        if left >= RETRY_MIN_COVERR:
            plan = dict(plan, action="go", budget=left,
                        reason=f"{plan['reason']}; retry uses the {left} requests left this hour")
            video_mod.COVERR_BLOCK["status"] = None
        else:
            plan = dict(plan, action="skip", reason=f"{plan['reason']}; wait {plan.get('wait_s', 0) // 60} min > retry cap")
    print(f"Coverr plan: {plan['action']} — {plan['reason']}")
    if plan["action"] == "wait":
        print(f"Waiting {plan['wait_s'] // 60} min for Coverr's hourly window instead of failing")
        (sleep or time.sleep)(plan["wait_s"])
    if plan["action"] == "skip":
        video_mod.COVERR_BLOCK["status"] = 429  # alternatives only; the quality gate decides
    else:
        budget = plan["budget"]
        if not cap and plan["action"] == "go" and budget > RETRY_RESERVE + MIN_FIRST:
            # 2 Dec (run 46934533504): the first attempt used 22 of 29 requests, both retries
            # were left with 7 (< 8) and the run failed. The first attempt keeps a reserve.
            budget -= RETRY_RESERVE
        video_mod.COVERR_MAX_REQUESTS = max(1, min(video_mod.COVERR_MAX_REQUESTS, budget))
    return plan


def record_provider_usage() -> None:
    from . import nara, providers, video as video_mod
    if nara.api_key():
        try:
            nara.record(nara.RUN_CALLS, os.getenv("GITHUB_RUN_ID"))
        except OSError as exc:
            print("NARA usage not written:", type(exc).__name__)
    if not os.getenv("COVERR_API_KEY"):
        return
    try:
        # a real 403/429 from Coverr — not our own per-run budget running out
        real_block = (video_mod.coverr_blocked() if video_mod.COVERR_REQUESTS
                      and video_mod.COVERR_REQUESTS < video_mod.COVERR_MAX_REQUESTS else None)
        providers.record(video_mod.COVERR_REQUESTS, real_block, os.getenv("GITHUB_RUN_ID"))
    except OSError as exc:
        print("Provider usage not written:", type(exc).__name__)


def main():
    parser = argparse.ArgumentParser(description="CarleCool video pipeline")
    parser.add_argument("--mode", choices=["preview", "publish"], default="preview")
    args = parser.parse_args()
    # owner, 11 Dec ("ein Formel 1 Ayrton Senna Video"): theme input "sportsday:Ayrton Senna"
    # = theme + focus person (a legend / style icon); the workflow has no free input left
    raw_theme = os.getenv("CARLECOOL_THEME", "")
    if raw_theme.lower().endswith(":dvids"):
        # owner, 12 Dec ("Lauf nur mit Soldier-Homecoming-Szenen von DVIDS"): theme "warm:dvids"
        os.environ["CARLECOOL_THEME"] = raw_theme.split(":", 1)[0].strip()
        os.environ["CARLECOOL_DVIDS_ONLY"] = "1"
        print("Footage: DVIDS homecoming scenes only")
    elif ":" in raw_theme:
        t, focus = raw_theme.split(":", 1)
        os.environ["CARLECOOL_THEME"] = t.strip()
        os.environ["CARLECOOL_FOCUS"] = focus.strip()
        print(f"Focus of this Reel: {focus.strip()} (theme {t.strip()})")
    global ATTEMPT
    try:
        while True:
            try:
                process(publish=args.mode == "publish")
                return
            except QualityTooLow as exc:
                # Owner, 14 Dec (run 49255458811 failed with three themes): material shortage
                # first shortens the SAME theme (fewer scenes, longer shots, other windows of
                # the clips), then tries the other themes of the same director.
                journal_note(outcome=f"failed: {str(exc)[:200]}")
                if ATTEMPT >= MAX_ATTEMPTS or not (retry_same_theme_shorter(exc) or retry_theme_after(exc)
                                                   or retry_director_after(exc)):
                    raise
                # the attempt's Coverr / NARA requests count against the hour / month:
                # write them down now (the retry's plan reads them), then count afresh
                from . import nara
                record_provider_usage()
                nara.RUN_CALLS = 0
                reset_attempt()
    finally:
        record_provider_usage()  # also after a failed run: the next run must know


def reset_attempt() -> None:
    """Owner, 14 Dec: every attempt starts clean — the failed attempt's downloaded clips,
    windows, thumbnails and render parts are removed (the song is fetched again)."""
    import shutil
    global ATTEMPT
    ATTEMPT += 1
    out = Path("output")
    removed = 0
    if out.is_dir():
        for item in out.iterdir():
            if item.is_dir():
                shutil.rmtree(item, ignore_errors=True)
                item.mkdir(exist_ok=True)  # later steps expect their working folders
                removed += 1
            elif item.suffix.lower() in (".mp4", ".mov", ".webm", ".jpg", ".png", ".json", ".mp3", ".wav", ".mkv"):
                item.unlink(missing_ok=True)
                removed += 1
    print(f"Attempt {ATTEMPT}: started clean ({removed} files of the failed attempt removed)")


def text_screen_on() -> bool:
    return os.getenv("CARLECOOL_TEXT_AVOID", "on").strip().lower() not in ("off", "false", "0", "no")


def performance_length_forced() -> bool:
    from .performance import length_name
    return length_name(os.getenv("CARLECOOL_LENGTH", "")) is not None


def retry_same_theme_shorter(exc: Exception) -> bool:
    """Same theme again with the short length (fewer scenes, longer shots) — once per theme."""
    from . import direction
    if not LAST_THEME or not direction.is_v2(LAST_DIRECTOR):
        return False
    if os.getenv("CARLECOOL_THEME", "").strip() and not os.getenv("CARLECOOL_THEME_PINNED"):
        return False  # a theme forced by the owner keeps its own rules
    if performance_length_forced():
        return False  # already short, or a length forced by the owner
    print(f"Theme '{LAST_THEME}' had too little material ({exc}); same theme again, short: "
          "fewer scenes, longer shots, other windows of the clips")
    os.environ["CARLECOOL_LENGTH"] = "short"
    os.environ["CARLECOOL_THEME"] = LAST_THEME
    os.environ["CARLECOOL_THEME_PINNED"] = "1"
    os.environ.setdefault("CARLECOOL_COVERR_MAX_WAIT_S", str(20 * 60))
    return True


V2_THEME_SWITCHES = 2  # Creative Director System V2: other themes of the SAME director before giving up


def retry_theme_after(exc: Exception) -> bool:
    """Prepare one retry with another theme; False = give up (fail closed as before).

    V2 directors: up to V2_THEME_SWITCHES switches to another theme of the same director
    (never an off-theme fallback, never another director); each switch is written to the
    production journal by _choose_song."""
    from . import direction
    excluded = [t for t in os.getenv("CARLECOOL_THEME_EXCLUDE", "").split(",") if t]
    v2 = direction.is_v2(LAST_DIRECTOR)
    if os.getenv("CARLECOOL_THEME_PINNED"):  # our own shorter retry of the theme, not the owner's
        os.environ.pop("CARLECOOL_THEME", None)
        os.environ.pop("CARLECOOL_THEME_PINNED", None)
    if os.getenv("CARLECOOL_THEME", "").strip() or not LAST_THEME:
        return False
    if excluded and not v2:
        return False
    if v2 and (len(excluded) >= V2_THEME_SWITCHES or LAST_THEME in excluded):
        return False
    print(f"Theme '{LAST_THEME}' had too little material ({exc}); one more attempt with another theme")
    os.environ["CARLECOOL_THEME_EXCLUDE"] = ",".join(excluded + [LAST_THEME])
    # 29 Nov (runs 46204409547, 46240423202, 46244513010): the retry kept the long
    # length (17 shots → 11 distinct clips) and failed again. A short Reel needs far
    # fewer clips and performs better on TikTok, so the retry is short unless forced.
    if not performance_length_forced():
        os.environ["CARLECOOL_LENGTH"] = "short"
        print("Retry uses the short length (fewer shots, fewer distinct clips needed)")
    # run 46241194804 hit the job limit: the retry may wait for Coverr at most 20 min
    os.environ.setdefault("CARLECOOL_COVERR_MAX_WAIT_S", str(20 * 60))
    return True


def retry_director_after(exc: Exception) -> bool:
    """Prepare the last attempt with another active director; False = fail closed."""
    from . import directors, direction
    if direction.is_v2(LAST_DIRECTOR) or regular_slot():
        return False  # V2: the slot's director is fixed; a retry never changes it
    if (os.getenv("CARLECOOL_DIRECTORS_RETRY") or os.getenv("CARLECOOL_THEME", "").strip()
            or os.getenv("CARLECOOL_STYLE", "auto").strip().lower() not in ("", "auto") or not LAST_DIRECTOR):
        return False
    others = [d for d in directors.active() if d != LAST_DIRECTOR]
    if not others:
        return False
    print(f"Director '{LAST_DIRECTOR}' had too little material twice ({exc}); last attempt with {others[0]}")
    os.environ["CARLECOOL_DIRECTORS"] = ",".join(others)
    os.environ["CARLECOOL_DIRECTORS_RETRY"] = "1"
    os.environ.pop("CARLECOOL_THEME_EXCLUDE", None)
    return True


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback
        traceback.print_exc()
        print(f"PIPELINE FAILED (fail closed): {type(exc).__name__}: {exc}", file=sys.stderr)
        from .health import note
        note("render", f"no Reel: {type(exc).__name__}: {str(exc)[:200]}", "error")
        sys.exit(1)
