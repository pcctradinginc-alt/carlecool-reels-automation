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
from .history import load_preview_history, pick_preview_track, recent_video_ids
from .video import download_video, gather_videos, fetch_owned_stock, record_coverr_download

MEMORY_REELS = 30  # clips shown in the last 30 preview mails are avoided (fresh ones first)
PRELINGER_CLIPS = 2  # public-domain home movies per Reel (4 made the edit a collage)


def caption_for(track, videos, copy: dict | None = None) -> str:
    """Song line (+ Spotify note / search line / question from captions.py when `copy` is
    given), hashtags, then ONE compact credits line at the very end (owner, 29 Nov:
    "Quellen schlichter und kleiner" — below the fold, the text stays readable)."""
    from . import captions
    caption = captions.head(song_label(track.title), copy) if copy else f"🎧 {song_label(track.title)}\n"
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
    if any(v.source == "pexels" for v in videos):
        who = names("pexels")
        parts.append("Pexels https://www.pexels.com"
                     + (" (" + ", ".join(f"Video by {n} on Pexels" for n in who) + ")" if who else ""))
    if any(v.source == "nasa" for v in videos):
        parts.append("NASA (images.nasa.gov)")
    parts += names("wikimedia")
    archives_used = list(dict.fromkeys((v.creator_name or "Prelinger Archives (public domain)")
                                       .replace(" (public domain)", "")
                                       for v in videos if v.source == "prelinger"))
    if archives_used:
        parts.append(", ".join(archives_used) + " (archive.org, public domain)")
    if any(v.source == "nara" for v in videos):
        parts.append("U.S. National Archives (catalog.archives.gov, public domain)")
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


class QualityTooLow(RuntimeError):
    """Not enough distinct footage: no review mail rather than a thin, repetitive Reel."""


MAX_SHOT_SECONDS = 4.0  # cinematic: merge_to_count holds a clip up to ~4.5 s (2 bars on slow songs)


def check_quality(paths, planned_shots: int, signature_slots: dict, length: float | None = None) -> None:
    """Minimum before rendering: distinct clips for ~75 % of the shots (each repeated clip
    is visible in a 30 s Reel). Reel #37 had 7 clips for 13 shots after Coverr stopped
    answering. CARLECOOL_MIN_QUALITY=off disables the check."""
    if os.getenv("CARLECOOL_MIN_QUALITY", "on").strip().lower() in ("off", "false", "0", "no"):
        return
    import math
    from .video import coverr_blocked
    distinct = len({str(p) for p in paths})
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
    if distinct >= needed:
        return
    reason = (f"Coverr refused requests (HTTP {coverr_blocked()}, hourly limit) — try again in about an hour"
              if coverr_blocked() else "too few suitable clips after the style filter")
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


def classic_pipeline() -> bool:
    return os.getenv("CARLECOOL_PIPELINE", "").strip().lower() == "classic"


def analyse_shots(selected, paths: list, output_dir: Path, ref_world: str | None) -> list[dict | None]:
    """Shot DNA per clip (shot_analysis.py); each path is replaced by its best window."""
    from . import shot_analysis
    from .semantic import load_clip, semantic_enabled
    from .stylegate import load_neighbors
    clip = load_clip() if semantic_enabled() else None
    refs = load_neighbors(ref_world) if clip is not None else None
    out: list[dict | None] = []
    for i, path in enumerate(paths):
        try:
            dna = shot_analysis.cached_analyze(Path(path), clip=clip, references=refs)
            # Retain documentary reunion windows instead of re-trimming them.
            cut = path if selected[i].source == "dvids" else shot_analysis.cut_to_window(Path(path), dna, output_dir / f"window_{i:02d}.mp4")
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


def process(publish: bool, *, track_id: str | None = None, creative_profile: dict | None = None) -> None:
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
    import secrets
    edition = os.getenv("GITHUB_RUN_ID") or secrets.token_hex(8)
    # Length test (≈12 s vs ≈30 s, per song in turn) and what the numbers taught so far.
    from . import performance
    perf_model = performance.load_model()
    from . import hook_experiment
    batch_capacity = int(os.getenv("CARLECOOL_HOOK_BATCH_SIZE") or 0)
    winner = (perf_model.get("song_hooks") or {}).get(str(track.id), {}).get("strategy")
    winner = winner if winner in hook_experiment.STRATEGIES else None
    hook_batch = batch_capacity > 0 and not classic_pipeline()
    test_hooks = []
    if hook_batch and not winner:
        test_hooks = hook_experiment.STRATEGIES[:batch_capacity]
    if (int(perf_model.get("observations", 0)) < 60 or
            os.getenv("CARLECOOL_PERFORMANCE_APPLY", "off").lower() not in ("on", "true", "1")):
        perf_model = {}  # observational results must not automatically drive production
    length_choice = performance.choose_length(track.id, previews, config.reel_seconds, edition, perf_model)
    print(f"Reel length: {length_choice['bucket']} (target {length_choice['target']:.0f}s; {length_choice['reason']})")
    excerpt_choice = performance.choose_excerpt(track.id, previews, edition) if fixed_start is None \
        else {"excerpt": "start", "reason": "profile: beginning"}
    print(f"Song part: {excerpt_choice['excerpt']} ({excerpt_choice['reason']})")
    features = analyze_audio(str(audio), length_choice["target"], track.genre, fixed_start=fixed_start,
                             excerpt=excerpt_choice["excerpt"])
    reel_length = float(features.reel_length or length_choice["target"])
    print(f"Estimated musical features: BPM={features.bpm}, mood={features.mood}, "
          f"energy={features.energy}, analyzer={features.analyzer}, length={reel_length:.2f}s, "
          f"hook at {features.hook_at:.2f}s")
    recent = recent_video_ids(previews)
    recent.update(video_id for record in state.get("published", [])[-6:]
                  for video_id in record.get("video_ids", []))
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
    remembered_scene = themes.for_track(track.id) if themes_enabled() and not classic_pipeline() else None
    style_override = profile.get("style", "auto")
    if (style_override in ("", "auto") and songstyle.for_track(track.id)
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
    if (explicit_theme and requested_scene and directors.get(requested_director)) or use_assigned_director:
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
    print(f"Style: {style_pkg.label(style_decision)} ({style_decision.get('basis')})"
          f" · Creative Director: {directors.current() or 'legacy'}")
    # Owner, 26 Nov: ONE theme per Reel (search words, roles, archive share, text line).
    theme = themes.choose(style_name, style_variant, previews, edition, features) if themes_enabled() else None
    if (remembered_scene and directors.current() == remembered_scene[0] and not os.getenv("CARLECOOL_THEME")
            and remembered_scene[1] not in os.getenv("CARLECOOL_THEME_EXCLUDE", "").split(",")):
        theme = remembered_scene[1]
    song_motif = themes.song_motif(track.id) if remembered_scene == (directors.current(), theme) else None
    if song_motif:
        print(f"Song motif: {song_motif['reference']} · {song_motif['brief']}")
    # Song treatment (owner goal, 4 Dec; opt-in CARLECOOL_TREATMENT=on): leitmotif, opening and
    # emotional climax are decided from the music BEFORE the footage search.
    from . import treatment as treatment_mod
    treatment_plan = None
    if treatment_mod.enabled() and not classic_pipeline():
        motif_entry = song_motif or themes.song_motif(track.id)
        if motif_entry and (motif_entry.get("director"), motif_entry.get("theme")) != (directors.current(), theme):
            motif_entry = None  # a brief written for another world does not lead this one
        treatment_plan = treatment_mod.build_treatment(
            features, reel_length, song_motif=motif_entry,
            theme_info=themes.get(style_name, style_variant, theme) if theme else None,
            director=directors.get(directors.current()))
        print(treatment_mod.summary(treatment_plan))
    scene = (themes.get(style_name, style_variant, theme) or {}) if not classic_pipeline() else {}
    scene_prompts = scene.get("archive_prompts") if scene.get("scene_reject") else None
    global LAST_THEME
    LAST_THEME = theme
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
            if treatment_plan:  # the song's leitmotif is searched first
                dominant = [w for w in treatment_plan["leitmotif"]["words"] if w not in dominant] + dominant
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
    print(f"Video search phrases: {keywords}")
    if config.coverr_key:
        apply_coverr_plan()
    candidates = gather_videos(config.coverr_key, features.mood, recent, wanted=32, keywords=keywords,
                               max_lanes=len(keywords), exact=style_pkg.search_ladders(style_words))
    # Across Reels: clips from the last MEMORY_REELS previews are only used when there are
    # not enough fresh ones (no extra Coverr requests: same search, re-ordered).
    long_memory = recent_video_ids(previews, limit=MEMORY_REELS)
    fresh = [v for v in candidates if v.id not in long_memory]
    if len(fresh) >= 16:
        candidates = fresh
    else:
        candidates = fresh + [v for v in candidates if v.id in long_memory]
    print(f"Clip memory: {len(fresh)} fresh candidates, "
          f"{len(candidates) - len(fresh)} seen in the last {MEMORY_REELS} Reels kept as reserve")
    from .curation import rank_candidates
    style_fit: dict[str, float] = {}
    candidates, prerank = rank_candidates(candidates, cover, output_dir / "thumbs", keep=18,
                                          world=style_name, style_fit=style_fit,
                                          ref_world=ref_world)
    if len(fresh) < 16:  # ranking must not pull stale clips in front of fresh ones
        candidates = ([v for v in candidates if v.id not in long_memory]
                      + [v for v in candidates if v.id in long_memory])
    if prerank:
        print(f"Pre-download ranking kept {len(prerank)} of the candidate clips")
    from .render import is_portrait
    from .video import MIN_PORTRAIT_CLIPS, allow_landscape, landscape_equal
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
    print(f"Planned shots: {planned_shots}; fetching up to {stock_limit} stock clips")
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
    from . import library
    footage_library = library.load()
    library_ids: set[str] = set()
    library_diag = {}
    for video in ([] if classic_pipeline() else library.candidates(
            footage_library, director=directors.current(), theme=theme,
            # 2 Dec: 67 Night clips with files, 0 used — the library is filled FROM the recent
            # Reels, so "not in the last 30 Reels" excluded nearly all of it. The library only
            # avoids the last few Reels (~3 days); fresh stock still avoids the last 30.
            exclude=set(recent_video_ids(previews, limit=library.MEMORY_REELS)) | set(recent),
            limit=int(stock_limit * library.LIBRARY_SHARE), diagnostics=library_diag)):
        motif = motif_of(video)
        if motif and motif_count[motif] >= MAX_PER_MOTIF:
            library_diag["post_motif_cap"] = library_diag.get("post_motif_cap", 0) + 1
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
    print("Library final filters:", dict(library_diag, used=len(library_ids), classic=classic_pipeline()))
    candidates = [v for v in candidates if v.id not in library_ids]
    for video in candidates:
        if len(paths) >= stock_limit:
            break
        motif = motif_of(video)
        if motif and motif_count[motif] >= MAX_PER_MOTIF:
            print(f"Clip skipped (already {MAX_PER_MOTIF} clips of '{motif}'): {video.id}")
            continue
        if coverr_blocked() and video.source == "coverr":
            print(f"Coverr {coverr_blocked()} — Coverr candidate skipped; other sources remain eligible")
            continue
        try:
            target = output_dir / f"stock_{len(paths) + len(landscape_reserve):02d}.mp4"
            path = fetch_owned_stock(video, target) if video.source == "owned" else download_video(video.url, target)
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
    # Free archival footage: public-domain Prelinger home movies (analog Americana) for
    # both worlds; NASA only when a Rubin cover clearly shows space. Never a bookend.
    archival = []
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
        if films and len(paths) < MIN_PORTRAIT_CLIPS:
            films += ARCHIVE_BONUS
            print(f"Few portrait stock clips ({len(paths)}): up to {films} archive films")
        if films:
            archival = fetch_archival(archive_key, set(recent_video_ids(previews, limit=12)) | recent,
                                      output_dir / "archive", run_key=edition, max_clips=films,
                                      attempts=24, titles=scene.get("prelinger_titles", ()),
                                      positive=scene_prompts or (), negative=scene.get("scene_reject", ()))
            if not scene_prompts:
                from .wikimedia import fetch_wikimedia
                archival += fetch_wikimedia(style_name, set(recent_video_ids(previews, limit=30)) | recent,
                                            output_dir / "wikimedia", run_key=edition, max_clips=1)
        else:
            print(f"Theme '{theme}': no archive footage")
    # U.S. National Archives Catalog (owner, 27 Nov): unrestricted public-domain films for
    # both directors, within the monthly API budget (nara.py).
    from . import nara
    # Owner goal 28 Nov: thin stock (e.g. Coverr throttled) → freely licensed Commons videos
    # found with the theme's own words (PD / CC0 / CC BY only), at most 3.
    if theme and not classic_pipeline() and len(paths) + len(archival) < max(8, int(0.75 * planned_shots)):
        from .wikimedia import fetch_theme
        info_t = themes.get(style_name, style_variant, theme) or {}
        theme_words = list(info_t.get("archive_words") or []) + [w for w in info_t.get("words") or []]
        archival += fetch_theme(theme_words, set(recent_video_ids(previews, limit=30)) | set(recent),
                                output_dir / "wikimedia_theme", night=style_variant == "night",
                                run_key=edition, max_clips=3)
    # PeerTube (owner, 30 Nov): CC BY / CC0 only, one clip at most, when stock is still thin
    if theme and not classic_pipeline() and len(paths) + len(archival) < max(8, int(0.75 * planned_shots)):
        from .peertube import fetch_peertube
        archival += fetch_peertube((themes.get(style_name, style_variant, theme) or {}).get("words") or [],
                                   set(recent_video_ids(previews, limit=30)) | set(recent),
                                   output_dir / "peertube", world=style_name, run_key=edition, max_clips=1)
    # Europeana (owner, 1 Dec): PD / CC0 / CC BY archive films, one clip, where the theme wants archive
    info_eu = (themes.get(style_name, style_variant, theme) or {}) if theme else {}
    if theme and not classic_pipeline() and int(info_eu.get("archive") or 0) > 0:
        from .europeana import fetch_europeana
        archival += fetch_europeana(list(info_eu.get("archive_words") or info_eu.get("words") or []),
                                    set(recent_video_ids(previews, limit=30)) | set(recent),
                                    output_dir / "europeana", run_key=edition, max_clips=1,
                                    allow=info_eu.get("archive_allow") or (),
                                    positive=info_eu.get("archive_prompts"))
    nara_max = NARA_CLIPS
    if theme:  # owner, 28 Nov (Reel #87): archive films only where the theme wants them
        nara_max = min(NARA_CLIPS, themes.archive_films(style_name, style_variant, theme, NARA_CLIPS))
    if nara.api_key() and style_name and nara_max > 0:
        nara_clips, _calls = nara.fetch_nara(directors.current(),
                                             set(recent_video_ids(previews, limit=30)) | set(recent),
                                             output_dir / "nara", run_key=edition, max_clips=nara_max,
                                             queries=(themes.get(style_name, style_variant, theme) or {}).get("archive_words"),
                                             positive=(themes.get(style_name, style_variant, theme) or {}).get("archive_prompts"),
                                             allow=(themes.get(style_name, style_variant, theme) or {}).get("archive_allow"))
        archival += nara_clips
    # DVIDS (owner, 30 Nov): real homecoming / reunion footage, only where the theme asks
    info_dv = (themes.get(style_name, style_variant, theme) or {}) if theme else {}
    if info_dv.get("dvids_queries") and not classic_pipeline():
        from . import dvids
        archival += dvids.fetch_dvids(info_dv["dvids_queries"], set(recent_video_ids(previews, limit=30)) | set(recent),
                                      output_dir / "dvids", run_key=edition, max_clips=2,
                                      allow=info_dv.get("archive_allow") or (), allow_family=bool(info_dv.get("family_reunions")))
    portrait_count = len(paths)
    portrait_paths = set(paths)
    # Landscape only fills up a thin portrait supply, and always after the portrait clips.
    if portrait_count < MIN_PORTRAIT_CLIPS:
        # Fill up to the normal clip count so a landscape-only catalogue still gives variety.
        fill_up(landscape_reserve, accept, lambda: len(paths) >= stock_limit)
    for video, path in landscape_reserve:
        if path not in paths and video.source != "owned":
            path.unlink(missing_ok=True)
    archival = [v for v in archival if unique(v, Path(v.path))]
    for video in archival:
        selected.append(video)
        paths.append(Path(video.path))
    print(f"Footage: {portrait_count} portrait + {len(paths) - portrait_count - len(archival)} landscape fill-in"
          f" + {len(archival)} archival clips")
    # Optional AI shot: appended LAST and excluded from the opening/closing shot,
    # because it is short (2 s) and low resolution (512×768).
    ai_mode = os.getenv("CARLECOOL_AI_VIDEO", "off")
    ai_facts = []
    if profile["ai_video"] and ai_mode in ("one", "multi") and os.getenv("AI_VIDEO_PUBLISH_LICENSE_CONFIRMED") != "true":
        print("AI footage skipped: production distribution permission is not confirmed")
        ai_facts.append({"status": "skipped", "reason": "distribution_permission_unconfirmed"})
        ai_mode = "off"
    if profile["ai_video"] and ai_mode in ("one", "multi"):
        from .ai_video import generate_one, AIUnavailable
        from .quality_gate import clip_metrics, ai_usable
        from .creative_director import ai_directions
        directions = ai_directions(style_name, style_variant, keywords, style_decision, edition)
        limit = 1 if ai_mode == "one" else (2 if reel_length < 21 else 3)
        for i, direction in enumerate(directions[:limit]):
            try:
                ai_path = generate_one(direction, output_dir / f"ai_experiment_{i}.mp4", timeout_seconds=190)
                metrics = clip_metrics(ai_path)
                if not ai_usable(metrics):
                    ai_facts.append({"index": i, "status": "rejected", "metrics": metrics})
                    continue
                if not unique(Video(f"ai-{edition}-{i}", "ai"), ai_path):
                    continue
                selected.append(Video(id=f"ai-{edition}-{i}", source="ai",
                                      title="LTX 2.3 original AI footage", path=str(ai_path)))
                paths.append(ai_path)
                ai_facts.append({"index": i, "status": "accepted", "metrics": metrics, "direction": direction})
            except Exception as exc:
                ai_facts.append({"index": i, "status": "unavailable", "reason": str(exc) if isinstance(exc, AIUnavailable) else type(exc).__name__})
                print("Free AI provider unavailable; no retries or paid fallback")
                break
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
    opening_pool = {i for i, v in enumerate(selected) if v.source in ("coverr", "pexels", "owned")}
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
    from . import pexels
    if signature.enabled() and (config.coverr_key or pexels.configured()):
        memory = recent_video_ids(previews, limit=signature.MEMORY_REELS)
        exclude = set(memory) | set(recent) | {v.id for v in selected}
        # Friends/couples, flag, car and Americana belong to BOTH worlds (owner: also in Rubin); priority order, and the
        # search stops once enough roles are filled (Coverr allows ~50 requests/hour).
        # Learned from platform numbers: roles that clearly help come first (also for the
        # ~40 % placement cap), roles that clearly hurt come last.
        signature.PRIORITY = performance.role_priority(signature.DEFAULT_PRIORITY, perf_model)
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
            if len(pool) < 4 and pexels.configured():
                from .stylegate import blocked_words, flag_mismatch
                alternatives = pexels.search_pexels(os.getenv("PEXELS_API_KEY", ""), ordered, exclude, wanted=8)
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
    out = output_dir / f"carlecool_{track.id}.mp4"
    from . import hooktext
    hook_line = hooktext.choose(style_name, style_variant, edition,
                                prefer=performance.preferred(perf_model, "text"),
                                lines=themes.lines(style_name, style_variant, theme) if theme else None)
    print(f"Text hook: {hook_line!r}" if hook_line else "Text hook: none (A/B test)")
    from . import reach
    # Hook Intelligence (owner, 1 Dec): balanced test of four openings, one factor each
    hook_strategy = ("push" if classic_pipeline()
                     else os.getenv("CARLECOOL_HOOK", "").strip().lower() if os.getenv("CARLECOOL_HOOK", "").strip().lower() in reach.HOOK_TESTS
                     else reach.hook_test(previews, edition))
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
    left_out: set[int] = set()
    if not classic_pipeline() and any(shot_dna):
        from . import coherence
        if scene_prompts:
            from . import storytelling
            from .semantic import load_clip, semantic_enabled
            scene_clip = load_clip() if semantic_enabled() else None
            left_out = storytelling.scene_outliers(shot_dna, scene_clip, scene_prompts, scene["scene_reject"])
            if len(paths) - len(left_out) < 5:
                raise QualityTooLow("Too few clips fit the selected Lana scene")
            for i in sorted(left_out):
                print(f"Lana scene: rejected {selected[i].id} ({selected[i].title[:50]})")
        # Owner, 28 Nov ("passen nur teilweise zusammen"): signature shots (flag, car, woman,
        # skater …) must fit the film too — only the analog-instrument close-up is protected.
        protected = {i for role, i in signature_slots.items() if role == "gear"}
        conditional = [m.lower() for m in (directors.get(directors.current()) or {}).get("conditional_motifs") or []]
        strict = {i for i, v in enumerate(selected) if (v.query or "").lower() in conditional}
        available_dna = [None if i in left_out else dna for i, dna in enumerate(shot_dna)]
        left_out |= coherence.outliers(available_dna, protected, keep_min=max(4, planned_shots // 3), strict=strict)
        for i in sorted(left_out):
            print(f"Coherence: left out {selected[i].id} '{selected[i].title[:50]}' (does not fit the other clips)")
        twins = coherence.near_duplicates([None if i in left_out else d for i, d in enumerate(shot_dna)],
                                          protected, keep_min=4)
        for i in sorted(twins):
            print(f"Coherence: left out {selected[i].id} '{selected[i].title[:50]}' (looks like another clip)")
        left_out |= twins
        dropped_roles = [role for role, i in signature_slots.items() if i in left_out]
        signature_slots = {role: i for role, i in signature_slots.items() if i not in left_out}
        if dropped_roles:
            print(f"Coherence: signature roles left out: {', '.join(dropped_roles)}")

    # Emotional storytelling (owner, 30 Nov): emotion score per clip from the director's prompts
    from . import storytelling
    director_config = directors.get(directors.current()) or {}
    story_cfg = storytelling.config({
        "storytelling": dict(director_config.get("storytelling", {}), **scene.get("storytelling", {}))
    })
    emotion = None
    if story_cfg["prompts"] and not classic_pipeline() and any(shot_dna):
        from .semantic import load_clip, semantic_enabled
        semantic_model = load_clip() if semantic_enabled() else None
        if os.getenv("CARLECOOL_HUMAN_ARC", "off").lower() in ("on", "true", "1"):
            emotion = storytelling.arc_scores(shot_dna, semantic_model, story_cfg["prompts"])
            print("Human arc experimental: temporal candidates", sum(e is not None for e in emotion))
        else:
            emotion = storytelling.emotion_scores(shot_dna, semantic_model, story_cfg["prompts"])
        emotion = [None if i in left_out else score for i, score in enumerate(emotion)]
        if any(e is not None for e in emotion):
            top = max((i for i, e in enumerate(emotion) if e is not None), key=lambda i: emotion[i])
            print(f"Emotional payoff candidate: {selected[top].id} '{selected[top].title[:50]}' ({emotion[top]})")

    moment_kind = None
    if not classic_pipeline() and info_dv.get("family_reunions"):
        reunion_scores = storytelling.documentary_scores(selected, left_out)
        emotion = reunion_scores
        moment_kind = "homecoming"
    elif song_motif and song_motif.get("gesture_prompts") and not classic_pipeline():
        from .semantic import load_clip, semantic_enabled
        gesture_scores = storytelling.arc_scores(
            shot_dna, load_clip() if semantic_enabled() else None, song_motif["gesture_prompts"])
        emotion = [None if i in left_out else score for i, score in enumerate(gesture_scores)]
        moment_kind = "gesture"
    if moment_kind:
        story_cfg.update(moment=moment_kind, hold=2.7)
        print(f"Human moment: {moment_kind}, {sum(score is not None for score in emotion)} candidates")

    def render_variant(rank: int, target: Path | None = None, **over) -> dict:
        return render_reel(audio, paths, features, target or out, reel_length,
                           pace=over.pop("pace", None) or style_pkg.pace_for(profile["pace"], style_name),
                           analog=profile["analog"], cover=cover,
                           no_bookend=no_bookend, fit_email=fit_email,
                           title_card=title_card,
                           style_grade=(style_pkg.grade_filters(style_name, style_variant)
                                        + list(over.pop("grade_extra", None) or [])),
                           signature_slots=signature_slots,
                           look=dict(style_pkg.look(style_name, style_variant)
                                     | scene.get("look", {}) | (over.pop("look_extra", None) or {})),
                           opening_pool=opening_pool, opening_fit=opening_fit,
                           hook_text=over.pop("hook_text", hook_line),
                           ref_world=ref_world, hook_strategy=over.pop("hook_strategy", None) or hook_strategy,
                           dna=shot_dna, variant_rank=rank, emotion=emotion, story=story_cfg, **over,
                           hdr_sources={i: d["hdr"] for i, d in enumerate(shot_dna) if d and d.get("hdr")},
                           exclude_sources=left_out, treatment=treatment_plan,
                           soft_sources={i for i, v in enumerate(selected) if v.source in ("coverr", "pexels")})
    from . import critic
    pair = None
    hook_variants = []
    try:
        details = render_variant(0)
        verdict = critic.review(out, details)
        print(f"Visual critic: {verdict['score']} {verdict['issues'] or 'no issues'}")
        # Phase 4: at most TWO re-edits (next storyboards); the best verdict wins.
        rounds = 0
        reedit_cap = 2 if os.getenv("CARLECOOL_EXPERIMENTAL_REEDIT", "off").lower() in ("on", "true", "1") else 0
        while not hook_batch and verdict["retry"] and rounds < min(reedit_cap, len(details.get("storyboards") or []) - 1):
            rounds += 1
            best = out.with_name("best_edit.mp4")
            os.replace(out, best)
            again = render_variant(rounds)
            again_verdict = critic.review(out, again)
            print(f"Visual critic (re-edit {rounds}): {again_verdict['score']} {again_verdict['issues'] or 'no issues'}")
            if again_verdict["score"] > verdict["score"]:
                details, verdict = again, again_verdict
                best.unlink(missing_ok=True)
            else:
                os.replace(best, out)
                verdict["retry"] = verdict["retry"] and again_verdict["retry"]
            verdict["re_edited"] = rounds
        details["critic"] = verdict
        if hook_batch:
            from .quality_gate import inspect_reel

            for strategy in test_hooks[1:]:
                target = output_dir / f"hook_{strategy}" / out.name
                target.parent.mkdir(exist_ok=True)
                variant_details = render_variant(0, target, hook_strategy=strategy,
                                                 hook_base=details["edit_plan"],
                                                 hook_base_payoff=details.get("payoff"))
                variant_details["critic"] = critic.review(target, variant_details)
                variant_quality = inspect_reel(target, variant_details, reel_length)
                if variant_quality["errors"]:
                    raise QualityTooLow("Hook variant: " + "; ".join(variant_quality["errors"]))
                hook_variants.append((target, strategy, variant_details, variant_quality))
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
    from . import captions
    caption_copy = captions.variant(style_name, style_variant, edition)
    if performance.ask_question(perf_model, bool(caption_copy["question"])) != bool(caption_copy["question"]):
        caption_copy["question"] = (captions.QUESTIONS[0] if not caption_copy["question"] else "")
    reel_facts = {
        "style": style_name, "variant": style_variant, "style_basis": style_decision.get("basis"),
        "director": directors.current(), "hook_strategy": hook_strategy,
        "excerpt": excerpt_choice["excerpt"], "excerpt_start": round(float(features.excerpt_start), 2),
        "trend_mode": trend_decision.get("mode"), "trend_bucket": trend_decision.get("bucket"),
        "trend_id": (trend_decision.get("chosen") or {}).get("id") if trend_decision.get("mode") == "active" else None,
        "trend_idea": (next((c for c in trend_decision.get("considered") or [] if not c["veto"]), None) or {}).get("id"),
        "pipeline": "classic" if classic_pipeline() else "cinematic", "library_clips": len(library_ids),
        "coherence": details.get("coherence"),
        "critic": {k: details.get("critic", {}).get(k) for k in ("score", "technical", "aesthetic", "re_edited")},
        "storyboard": details.get("variant_rank"), "loop_sealed": bool(details.get("loop_sealed")),
        "payoff": details.get("payoff"),
        "length_s": round(reel_length, 2), "length_bucket": performance.bucket(reel_length),
        "scenes": details.get("scenes"), "bpm": features.bpm,
        "roles": sorted(r for r, n in (details.get("signature_shots") or {}).items() if n),
        "opening_clip": (selected[details["opening_clip"]].id if details.get("opening_clip") is not None else None),
        "archival": sum(1 for v in selected if v.source in ("prelinger", "nasa", "wikimedia", "nara", "dvids", "peertube", "europeana")),
        "question": bool(caption_copy["question"]), "hashtags": caption_copy["hashtags"],
        # hook facts for the learning system (25 Nov)
        "text_hook": bool(details.get("hook_text")), "hook_line": details.get("hook_text") or "",
        "theme": theme,
        "hook_at": round(float(getattr(features, "hook_at", 0.0) or 0.0), 2),
        "first_shot_s": details.get("first_shot_s"),
        # 27 Nov: reach effects (moving camera, opening push, flash cuts) — compare views before/after
        "reach_fx": bool(details.get("moving_shots")),
        "opening_source": (selected[details["opening_clip"]].source if details.get("opening_clip") is not None else None),
        "opening_motif": (selected[details["opening_clip"]].query if details.get("opening_clip") is not None else None),
    }
    if moment_kind:
        reel_facts["human_moment"] = (details.get("payoff") or {}).get("moment")
    if song_motif:
        reel_facts["song_motif"] = song_motif["reference"]
    if treatment_plan:
        reel_facts["treatment"] = {"leitmotif": treatment_plan["leitmotif"]["source"],
                                   "climax_at": treatment_mod.climax_at(treatment_plan),
                                   "phrase_alignment": (details.get("treatment") or {}).get("phrase_alignment")}
    metadata = {
        "track_id": track.id, "title": track.title, "permalink": track.permalink_url,
        "song_label": song_label(track.title),
        "features": vars(features), "video_ids": [v.id for v in selected],
        # licence proof per clip (+ search motif, so decisions.py can learn per motif)
        "footage_sources": [dict(licences.proof(v), motif=v.query or "",
                                 used=(i in set(details.get("used_sources") or range(len(selected)))),
                                 library=v.id in library_ids,
                                 shot_size=(shot_dna[i] or {}).get("shot_size") if i < len(shot_dna) else None,
                                 quality=(shot_dna[i] or {}).get("quality") if i < len(shot_dna) else None)
                            for i, v in enumerate(selected)],
        "caption": caption_for(track, selected, caption_copy), "caption_variant": caption_copy,
        "reel_facts": reel_facts, "length_bucket": reel_facts["length_bucket"],
        "creative_plan": dict(creative_plan.as_dict(), storyboard=details.get("slot_functions") or [],
                              **({"song_motif": song_motif} if song_motif else {}),
                              **({"treatment": treatment_plan} if treatment_plan else {})),
        "performance_summary": performance.summary(perf_model),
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
        "output": str(out), "sha256": hashlib.sha256(out.read_bytes()).hexdigest(), **details,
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
            opening = variant_details.get("opening_clip")
            opening_id = selected[opening].id if opening is not None else None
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
            variant["reel_facts"].update(
                hook_strategy=strategy, opening_clip=opening_id,
                opening_source=selected[opening].source if opening is not None else None,
                opening_motif=selected[opening].query if opening is not None else None,
                first_shot_s=variant_details.get("first_shot_s"),
                loop_sealed=bool(variant_details.get("loop_sealed")),
                coherence=variant_details.get("coherence"), scenes=variant_details.get("scenes"),
                payoff=variant_details.get("payoff"),
                human_moment=(variant_details.get("payoff") or {}).get("moment"),
                critic={key: variant_details["critic"].get(key)
                        for key in ("score", "technical", "aesthetic", "re_edited")})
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
        write_trend_variant(metadata, pair, selected)
    (output_dir / "reel_metadata.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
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


def write_trend_variant(metadata_a: dict, pair: dict, selected: list) -> Path:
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
    facts.update({
        "trend_mode": "pair", "trend_variant": "B", "trend_id": trend["id"], "trend_pair": trend["id"],
        "trend_bucket": "trend", "trend_score": trend["score"],
        "text_hook": bool(details.get("hook_text")), "hook_line": details.get("hook_text") or "",
        "scenes": details.get("scenes"), "coherence": details.get("coherence"),
        "critic": {k: (details.get("critic") or {}).get(k) for k in ("score", "technical", "aesthetic", "re_edited")},
        "storyboard": details.get("variant_rank"), "first_shot_s": details.get("first_shot_s"),
    })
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
    try:
        try:
            process(publish=args.mode == "publish")
        except QualityTooLow as exc:
            # Run 46240423202 (29 Nov): Night "Analog Studio" found only 4 usable clips and
            # the day got no Reel. Too little material for ONE theme → one more attempt with
            # another theme of the same director (never for a forced test theme).
            if not retry_theme_after(exc):
                raise
            # the first attempt's Coverr / NARA requests count against the hour / month:
            # write them down now (the retry's plan reads them), then count afresh
            from . import nara
            record_provider_usage()
            nara.RUN_CALLS = 0
            try:
                process(publish=args.mode == "publish")
            except QualityTooLow as again:
                # 29 Nov (runs 46204409547, 46244513010, 46284427334): Night failed with BOTH
                # themes — the day got no Reel. Last resort: the other director (Lana has
                # by far the most material). Owner goal: two proposals every day.
                if not retry_director_after(again):
                    raise
                record_provider_usage()
                nara.RUN_CALLS = 0
                process(publish=args.mode == "publish")
    finally:
        record_provider_usage()  # also after a failed run: the next run must know


def retry_theme_after(exc: Exception) -> bool:
    """Prepare one retry with another theme; False = give up (fail closed as before)."""
    if os.getenv("CARLECOOL_THEME", "").strip() or os.getenv("CARLECOOL_THEME_EXCLUDE") or not LAST_THEME:
        return False
    print(f"Theme '{LAST_THEME}' had too little material ({exc}); one more attempt with another theme")
    os.environ["CARLECOOL_THEME_EXCLUDE"] = LAST_THEME
    # 29 Nov (runs 46204409547, 46240423202, 46244513010): the retry kept the long
    # length (17 shots → 11 distinct clips) and failed again. A short Reel needs far
    # fewer clips and performs better on TikTok, so the retry is short unless forced.
    if os.getenv("CARLECOOL_LENGTH", "").strip().lower() not in ("short", "long"):
        os.environ["CARLECOOL_LENGTH"] = "short"
        print("Retry uses the short length (fewer shots, fewer distinct clips needed)")
    # run 46241194804 hit the job limit: the retry may wait for Coverr at most 20 min
    os.environ.setdefault("CARLECOOL_COVERR_MAX_WAIT_S", str(20 * 60))
    return True


def retry_director_after(exc: Exception) -> bool:
    """Prepare the last attempt with another active director; False = fail closed."""
    from . import directors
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
        print(f"PIPELINE FAILED (fail closed): {type(exc).__name__}: {exc}", file=sys.stderr)
        sys.exit(1)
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
from .history import load_preview_history, pick_preview_track, recent_video_ids
from .video import download_video, gather_videos, fetch_owned_stock, record_coverr_download

MEMORY_REELS = 30  # clips shown in the last 30 preview mails are avoided (fresh ones first)
PRELINGER_CLIPS = 2  # public-domain home movies per Reel (4 made the edit a collage)


def caption_for(track, videos, copy: dict | None = None) -> str:
    """Song line (+ Spotify note / search line / question from captions.py when `copy` is
    given), hashtags, then ONE compact credits line at the very end (owner, 29 Nov:
    "Quellen schlichter und kleiner" — below the fold, the text stays readable)."""
    from . import captions
    caption = captions.head(song_label(track.title), copy) if copy else f"🎧 {song_label(track.title)}\n"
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
    if any(v.source == "pexels" for v in videos):
        who = names("pexels")
        parts.append("Pexels https://www.pexels.com"
                     + (" (" + ", ".join(f"Video by {n} on Pexels" for n in who) + ")" if who else ""))
    if any(v.source == "nasa" for v in videos):
        parts.append("NASA (images.nasa.gov)")
    parts += names("wikimedia")
    archives_used = list(dict.fromkeys((v.creator_name or "Prelinger Archives (public domain)")
                                       .replace(" (public domain)", "")
                                       for v in videos if v.source == "prelinger"))
    if archives_used:
        parts.append(", ".join(archives_used) + " (archive.org, public domain)")
    if any(v.source == "nara" for v in videos):
        parts.append("U.S. National Archives (catalog.archives.gov, public domain)")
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


class QualityTooLow(RuntimeError):
    """Not enough distinct footage: no review mail rather than a thin, repetitive Reel."""


MAX_SHOT_SECONDS = 4.0  # cinematic: merge_to_count holds a clip up to ~4.5 s (2 bars on slow songs)


def check_quality(paths, planned_shots: int, signature_slots: dict, length: float | None = None) -> None:
    """Minimum before rendering: distinct clips for ~75 % of the shots (each repeated clip
    is visible in a 30 s Reel). Reel #37 had 7 clips for 13 shots after Coverr stopped
    answering. CARLECOOL_MIN_QUALITY=off disables the check."""
    if os.getenv("CARLECOOL_MIN_QUALITY", "on").strip().lower() in ("off", "false", "0", "no"):
        return
    import math
    from .video import coverr_blocked
    distinct = len({str(p) for p in paths})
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
    if distinct >= needed:
        return
    reason = (f"Coverr refused requests (HTTP {coverr_blocked()}, hourly limit) — try again in about an hour"
              if coverr_blocked() else "too few suitable clips after the style filter")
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


def classic_pipeline() -> bool:
    return os.getenv("CARLECOOL_PIPELINE", "").strip().lower() == "classic"


def analyse_shots(selected, paths: list, output_dir: Path, ref_world: str | None) -> list[dict | None]:
    """Shot DNA per clip (shot_analysis.py); each path is replaced by its best window."""
    from . import shot_analysis
    from .semantic import load_clip, semantic_enabled
    from .stylegate import load_neighbors
    clip = load_clip() if semantic_enabled() else None
    refs = load_neighbors(ref_world) if clip is not None else None
    out: list[dict | None] = []
    for i, path in enumerate(paths):
        try:
            dna = shot_analysis.cached_analyze(Path(path), clip=clip, references=refs)
            # Retain documentary reunion windows instead of re-trimming them.
            cut = path if selected[i].source == "dvids" else shot_analysis.cut_to_window(Path(path), dna, output_dir / f"window_{i:02d}.mp4")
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


def process(publish: bool, *, track_id: str | None = None, creative_profile: dict | None = None) -> None:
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
    import secrets
    edition = os.getenv("GITHUB_RUN_ID") or secrets.token_hex(8)
    # Length test (≈12 s vs ≈30 s, per song in turn) and what the numbers taught so far.
    from . import performance
    perf_model = performance.load_model()
    from . import hook_experiment
    batch_capacity = int(os.getenv("CARLECOOL_HOOK_BATCH_SIZE") or 0)
    winner = (perf_model.get("song_hooks") or {}).get(str(track.id), {}).get("strategy")
    winner = winner if winner in hook_experiment.STRATEGIES else None
    hook_batch = batch_capacity > 0 and not classic_pipeline()
    test_hooks = []
    if hook_batch and not winner:
        test_hooks = hook_experiment.STRATEGIES[:batch_capacity]
    if (int(perf_model.get("observations", 0)) < 60 or
            os.getenv("CARLECOOL_PERFORMANCE_APPLY", "off").lower() not in ("on", "true", "1")):
        perf_model = {}  # observational results must not automatically drive production
    length_choice = performance.choose_length(track.id, previews, config.reel_seconds, edition, perf_model)
    print(f"Reel length: {length_choice['bucket']} (target {length_choice['target']:.0f}s; {length_choice['reason']})")
    excerpt_choice = performance.choose_excerpt(track.id, previews, edition) if fixed_start is None \
        else {"excerpt": "start", "reason": "profile: beginning"}
    print(f"Song part: {excerpt_choice['excerpt']} ({excerpt_choice['reason']})")
    features = analyze_audio(str(audio), length_choice["target"], track.genre, fixed_start=fixed_start,
                             excerpt=excerpt_choice["excerpt"])
    reel_length = float(features.reel_length or length_choice["target"])
    print(f"Estimated musical features: BPM={features.bpm}, mood={features.mood}, "
          f"energy={features.energy}, analyzer={features.analyzer}, length={reel_length:.2f}s, "
          f"hook at {features.hook_at:.2f}s")
    recent = recent_video_ids(previews)
    recent.update(video_id for record in state.get("published", [])[-6:]
                  for video_id in record.get("video_ids", []))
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
    remembered_scene = themes.for_track(track.id) if themes_enabled() and not classic_pipeline() else None
    style_override = profile.get("style", "auto")
    if (style_override in ("", "auto") and songstyle.for_track(track.id)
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
    if (explicit_theme and requested_scene and directors.get(requested_director)) or use_assigned_director:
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
    print(f"Style: {style_pkg.label(style_decision)} ({style_decision.get('basis')})"
          f" · Creative Director: {directors.current() or 'legacy'}")
    # Owner, 26 Nov: ONE theme per Reel (search words, roles, archive share, text line).
    theme = themes.choose(style_name, style_variant, previews, edition, features) if themes_enabled() else None
    if (remembered_scene and directors.current() == remembered_scene[0] and not os.getenv("CARLECOOL_THEME")
            and remembered_scene[1] not in os.getenv("CARLECOOL_THEME_EXCLUDE", "").split(",")):
        theme = remembered_scene[1]
    song_motif = themes.song_motif(track.id) if remembered_scene == (directors.current(), theme) else None
    if song_motif:
        print(f"Song motif: {song_motif['reference']} · {song_motif['brief']}")
    scene = (themes.get(style_name, style_variant, theme) or {}) if not classic_pipeline() else {}
    scene_prompts = scene.get("archive_prompts") if scene.get("scene_reject") else None
    global LAST_THEME
    LAST_THEME = theme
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
    print(f"Video search phrases: {keywords}")
    if config.coverr_key:
        apply_coverr_plan()
    candidates = gather_videos(config.coverr_key, features.mood, recent, wanted=32, keywords=keywords,
                               max_lanes=len(keywords), exact=style_pkg.search_ladders(style_words))
    # Across Reels: clips from the last MEMORY_REELS previews are only used when there are
    # not enough fresh ones (no extra Coverr requests: same search, re-ordered).
    long_memory = recent_video_ids(previews, limit=MEMORY_REELS)
    fresh = [v for v in candidates if v.id not in long_memory]
    if len(fresh) >= 16:
        candidates = fresh
    else:
        candidates = fresh + [v for v in candidates if v.id in long_memory]
    print(f"Clip memory: {len(fresh)} fresh candidates, "
          f"{len(candidates) - len(fresh)} seen in the last {MEMORY_REELS} Reels kept as reserve")
    from .curation import rank_candidates
    style_fit: dict[str, float] = {}
    candidates, prerank = rank_candidates(candidates, cover, output_dir / "thumbs", keep=18,
                                          world=style_name, style_fit=style_fit,
                                          ref_world=ref_world)
    if len(fresh) < 16:  # ranking must not pull stale clips in front of fresh ones
        candidates = ([v for v in candidates if v.id not in long_memory]
                      + [v for v in candidates if v.id in long_memory])
    if prerank:
        print(f"Pre-download ranking kept {len(prerank)} of the candidate clips")
    from .render import is_portrait
    from .video import MIN_PORTRAIT_CLIPS, allow_landscape, landscape_equal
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
    print(f"Planned shots: {planned_shots}; fetching up to {stock_limit} stock clips")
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
    from . import library
    footage_library = library.load()
    library_ids: set[str] = set()
    library_diag = {}
    for video in ([] if classic_pipeline() else library.candidates(
            footage_library, director=directors.current(), theme=theme,
            # 2 Dec: 67 Night clips with files, 0 used — the library is filled FROM the recent
            # Reels, so "not in the last 30 Reels" excluded nearly all of it. The library only
            # avoids the last few Reels (~3 days); fresh stock still avoids the last 30.
            exclude=set(recent_video_ids(previews, limit=library.MEMORY_REELS)) | set(recent),
            limit=int(stock_limit * library.LIBRARY_SHARE), diagnostics=library_diag)):
        motif = motif_of(video)
        if motif and motif_count[motif] >= MAX_PER_MOTIF:
            library_diag["post_motif_cap"] = library_diag.get("post_motif_cap", 0) + 1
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
    print("Library final filters:", dict(library_diag, used=len(library_ids), classic=classic_pipeline()))
    candidates = [v for v in candidates if v.id not in library_ids]
    for video in candidates:
        if len(paths) >= stock_limit:
            break
        motif = motif_of(video)
        if motif and motif_count[motif] >= MAX_PER_MOTIF:
            print(f"Clip skipped (already {MAX_PER_MOTIF} clips of '{motif}'): {video.id}")
            continue
        if coverr_blocked() and video.source == "coverr":
            print(f"Coverr {coverr_blocked()} — Coverr candidate skipped; other sources remain eligible")
            continue
        try:
            target = output_dir / f"stock_{len(paths) + len(landscape_reserve):02d}.mp4"
            path = fetch_owned_stock(video, target) if video.source == "owned" else download_video(video.url, target)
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
    # Free archival footage: public-domain Prelinger home movies (analog Americana) for
    # both worlds; NASA only when a Rubin cover clearly shows space. Never a bookend.
    archival = []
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
        if films and len(paths) < MIN_PORTRAIT_CLIPS:
            films += ARCHIVE_BONUS
            print(f"Few portrait stock clips ({len(paths)}): up to {films} archive films")
        if films:
            archival = fetch_archival(archive_key, set(recent_video_ids(previews, limit=12)) | recent,
                                      output_dir / "archive", run_key=edition, max_clips=films,
                                      attempts=24, titles=scene.get("prelinger_titles", ()),
                                      positive=scene_prompts or (), negative=scene.get("scene_reject", ()))
            if not scene_prompts:
                from .wikimedia import fetch_wikimedia
                archival += fetch_wikimedia(style_name, set(recent_video_ids(previews, limit=30)) | recent,
                                            output_dir / "wikimedia", run_key=edition, max_clips=1)
        else:
            print(f"Theme '{theme}': no archive footage")
    # U.S. National Archives Catalog (owner, 27 Nov): unrestricted public-domain films for
    # both directors, within the monthly API budget (nara.py).
    from . import nara
    # Owner goal 28 Nov: thin stock (e.g. Coverr throttled) → freely licensed Commons videos
    # found with the theme's own words (PD / CC0 / CC BY only), at most 3.
    if theme and not classic_pipeline() and len(paths) + len(archival) < max(8, int(0.75 * planned_shots)):
        from .wikimedia import fetch_theme
        info_t = themes.get(style_name, style_variant, theme) or {}
        theme_words = list(info_t.get("archive_words") or []) + [w for w in info_t.get("words") or []]
        archival += fetch_theme(theme_words, set(recent_video_ids(previews, limit=30)) | set(recent),
                                output_dir / "wikimedia_theme", night=style_variant == "night",
                                run_key=edition, max_clips=3)
    # PeerTube (owner, 30 Nov): CC BY / CC0 only, one clip at most, when stock is still thin
    if theme and not classic_pipeline() and len(paths) + len(archival) < max(8, int(0.75 * planned_shots)):
        from .peertube import fetch_peertube
        archival += fetch_peertube((themes.get(style_name, style_variant, theme) or {}).get("words") or [],
                                   set(recent_video_ids(previews, limit=30)) | set(recent),
                                   output_dir / "peertube", world=style_name, run_key=edition, max_clips=1)
    # Europeana (owner, 1 Dec): PD / CC0 / CC BY archive films, one clip, where the theme wants archive
    info_eu = (themes.get(style_name, style_variant, theme) or {}) if theme else {}
    if theme and not classic_pipeline() and int(info_eu.get("archive") or 0) > 0:
        from .europeana import fetch_europeana
        archival += fetch_europeana(list(info_eu.get("archive_words") or info_eu.get("words") or []),
                                    set(recent_video_ids(previews, limit=30)) | set(recent),
                                    output_dir / "europeana", run_key=edition, max_clips=1,
                                    allow=info_eu.get("archive_allow") or (),
                                    positive=info_eu.get("archive_prompts"))
    nara_max = NARA_CLIPS
    if theme:  # owner, 28 Nov (Reel #87): archive films only where the theme wants them
        nara_max = min(NARA_CLIPS, themes.archive_films(style_name, style_variant, theme, NARA_CLIPS))
    if nara.api_key() and style_name and nara_max > 0:
        nara_clips, _calls = nara.fetch_nara(directors.current(),
                                             set(recent_video_ids(previews, limit=30)) | set(recent),
                                             output_dir / "nara", run_key=edition, max_clips=nara_max,
                                             queries=(themes.get(style_name, style_variant, theme) or {}).get("archive_words"),
                                             positive=(themes.get(style_name, style_variant, theme) or {}).get("archive_prompts"),
                                             allow=(themes.get(style_name, style_variant, theme) or {}).get("archive_allow"))
        archival += nara_clips
    # DVIDS (owner, 30 Nov): real homecoming / reunion footage, only where the theme asks
    info_dv = (themes.get(style_name, style_variant, theme) or {}) if theme else {}
    if info_dv.get("dvids_queries") and not classic_pipeline():
        from . import dvids
        archival += dvids.fetch_dvids(info_dv["dvids_queries"], set(recent_video_ids(previews, limit=30)) | set(recent),
                                      output_dir / "dvids", run_key=edition, max_clips=2,
                                      allow=info_dv.get("archive_allow") or (), allow_family=bool(info_dv.get("family_reunions")))
    portrait_count = len(paths)
    portrait_paths = set(paths)
    # Landscape only fills up a thin portrait supply, and always after the portrait clips.
    if portrait_count < MIN_PORTRAIT_CLIPS:
        # Fill up to the normal clip count so a landscape-only catalogue still gives variety.
        fill_up(landscape_reserve, accept, lambda: len(paths) >= stock_limit)
    for video, path in landscape_reserve:
        if path not in paths and video.source != "owned":
            path.unlink(missing_ok=True)
    archival = [v for v in archival if unique(v, Path(v.path))]
    for video in archival:
        selected.append(video)
        paths.append(Path(video.path))
    print(f"Footage: {portrait_count} portrait + {len(paths) - portrait_count - len(archival)} landscape fill-in"
          f" + {len(archival)} archival clips")
    # Optional AI shot: appended LAST and excluded from the opening/closing shot,
    # because it is short (2 s) and low resolution (512×768).
    ai_mode = os.getenv("CARLECOOL_AI_VIDEO", "off")
    ai_facts = []
    if profile["ai_video"] and ai_mode in ("one", "multi") and os.getenv("AI_VIDEO_PUBLISH_LICENSE_CONFIRMED") != "true":
        print("AI footage skipped: production distribution permission is not confirmed")
        ai_facts.append({"status": "skipped", "reason": "distribution_permission_unconfirmed"})
        ai_mode = "off"
    if profile["ai_video"] and ai_mode in ("one", "multi"):
        from .ai_video import generate_one, AIUnavailable
        from .quality_gate import clip_metrics, ai_usable
        from .creative_director import ai_directions
        directions = ai_directions(style_name, style_variant, keywords, style_decision, edition)
        limit = 1 if ai_mode == "one" else (2 if reel_length < 21 else 3)
        for i, direction in enumerate(directions[:limit]):
            try:
                ai_path = generate_one(direction, output_dir / f"ai_experiment_{i}.mp4", timeout_seconds=190)
                metrics = clip_metrics(ai_path)
                if not ai_usable(metrics):
                    ai_facts.append({"index": i, "status": "rejected", "metrics": metrics})
                    continue
                if not unique(Video(f"ai-{edition}-{i}", "ai"), ai_path):
                    continue
                selected.append(Video(id=f"ai-{edition}-{i}", source="ai",
                                      title="LTX 2.3 original AI footage", path=str(ai_path)))
                paths.append(ai_path)
                ai_facts.append({"index": i, "status": "accepted", "metrics": metrics, "direction": direction})
            except Exception as exc:
                ai_facts.append({"index": i, "status": "unavailable", "reason": str(exc) if isinstance(exc, AIUnavailable) else type(exc).__name__})
                print("Free AI provider unavailable; no retries or paid fallback")
                break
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
    opening_pool = {i for i, v in enumerate(selected) if v.source in ("coverr", "pexels", "owned")}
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
    from . import pexels
    if signature.enabled() and (config.coverr_key or pexels.configured()):
        memory = recent_video_ids(previews, limit=signature.MEMORY_REELS)
        exclude = set(memory) | set(recent) | {v.id for v in selected}
        # Friends/couples, flag, car and Americana belong to BOTH worlds (owner: also in Rubin); priority order, and the
        # search stops once enough roles are filled (Coverr allows ~50 requests/hour).
        # Learned from platform numbers: roles that clearly help come first (also for the
        # ~40 % placement cap), roles that clearly hurt come last.
        signature.PRIORITY = performance.role_priority(signature.DEFAULT_PRIORITY, perf_model)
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
            if len(pool) < 4 and pexels.configured():
                from .stylegate import blocked_words, flag_mismatch
                alternatives = pexels.search_pexels(os.getenv("PEXELS_API_KEY", ""), ordered, exclude, wanted=8)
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
    out = output_dir / f"carlecool_{track.id}.mp4"
    from . import hooktext
    hook_line = hooktext.choose(style_name, style_variant, edition,
                                prefer=performance.preferred(perf_model, "text"),
                                lines=themes.lines(style_name, style_variant, theme) if theme else None)
    print(f"Text hook: {hook_line!r}" if hook_line else "Text hook: none (A/B test)")
    from . import reach
    # Hook Intelligence (owner, 1 Dec): balanced test of four openings, one factor each
    hook_strategy = ("push" if classic_pipeline()
                     else os.getenv("CARLECOOL_HOOK", "").strip().lower() if os.getenv("CARLECOOL_HOOK", "").strip().lower() in reach.HOOK_TESTS
                     else reach.hook_test(previews, edition))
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
    left_out: set[int] = set()
    if not classic_pipeline() and any(shot_dna):
        from . import coherence
        if scene_prompts:
            from . import storytelling
            from .semantic import load_clip, semantic_enabled
            scene_clip = load_clip() if semantic_enabled() else None
            left_out = storytelling.scene_outliers(shot_dna, scene_clip, scene_prompts, scene["scene_reject"])
            if len(paths) - len(left_out) < 5:
                raise QualityTooLow("Too few clips fit the selected Lana scene")
            for i in sorted(left_out):
                print(f"Lana scene: rejected {selected[i].id} ({selected[i].title[:50]})")
        # Owner, 28 Nov ("passen nur teilweise zusammen"): signature shots (flag, car, woman,
        # skater …) must fit the film too — only the analog-instrument close-up is protected.
        protected = {i for role, i in signature_slots.items() if role == "gear"}
        conditional = [m.lower() for m in (directors.get(directors.current()) or {}).get("conditional_motifs") or []]
        strict = {i for i, v in enumerate(selected) if (v.query or "").lower() in conditional}
        available_dna = [None if i in left_out else dna for i, dna in enumerate(shot_dna)]
        left_out |= coherence.outliers(available_dna, protected, keep_min=max(4, planned_shots // 3), strict=strict)
        for i in sorted(left_out):
            print(f"Coherence: left out {selected[i].id} '{selected[i].title[:50]}' (does not fit the other clips)")
        twins = coherence.near_duplicates([None if i in left_out else d for i, d in enumerate(shot_dna)],
                                          protected, keep_min=4)
        for i in sorted(twins):
            print(f"Coherence: left out {selected[i].id} '{selected[i].title[:50]}' (looks like another clip)")
        left_out |= twins
        dropped_roles = [role for role, i in signature_slots.items() if i in left_out]
        signature_slots = {role: i for role, i in signature_slots.items() if i not in left_out}
        if dropped_roles:
            print(f"Coherence: signature roles left out: {', '.join(dropped_roles)}")

    # Emotional storytelling (owner, 30 Nov): emotion score per clip from the director's prompts
    from . import storytelling
    director_config = directors.get(directors.current()) or {}
    story_cfg = storytelling.config({
        "storytelling": dict(director_config.get("storytelling", {}), **scene.get("storytelling", {}))
    })
    emotion = None
    if story_cfg["prompts"] and not classic_pipeline() and any(shot_dna):
        from .semantic import load_clip, semantic_enabled
        semantic_model = load_clip() if semantic_enabled() else None
        if os.getenv("CARLECOOL_HUMAN_ARC", "off").lower() in ("on", "true", "1"):
            emotion = storytelling.arc_scores(shot_dna, semantic_model, story_cfg["prompts"])
            print("Human arc experimental: temporal candidates", sum(e is not None for e in emotion))
        else:
            emotion = storytelling.emotion_scores(shot_dna, semantic_model, story_cfg["prompts"])
        emotion = [None if i in left_out else score for i, score in enumerate(emotion)]
        if any(e is not None for e in emotion):
            top = max((i for i, e in enumerate(emotion) if e is not None), key=lambda i: emotion[i])
            print(f"Emotional payoff candidate: {selected[top].id} '{selected[top].title[:50]}' ({emotion[top]})")

    moment_kind = None
    if not classic_pipeline() and info_dv.get("family_reunions"):
        reunion_scores = storytelling.documentary_scores(selected, left_out)
        emotion = reunion_scores
        moment_kind = "homecoming"
    elif song_motif and song_motif.get("gesture_prompts") and not classic_pipeline():
        from .semantic import load_clip, semantic_enabled
        gesture_scores = storytelling.arc_scores(
            shot_dna, load_clip() if semantic_enabled() else None, song_motif["gesture_prompts"])
        emotion = [None if i in left_out else score for i, score in enumerate(gesture_scores)]
        moment_kind = "gesture"
    if moment_kind:
        story_cfg.update(moment=moment_kind, hold=2.7)
        print(f"Human moment: {moment_kind}, {sum(score is not None for score in emotion)} candidates")

    def render_variant(rank: int, target: Path | None = None, **over) -> dict:
        return render_reel(audio, paths, features, target or out, reel_length,
                           pace=over.pop("pace", None) or style_pkg.pace_for(profile["pace"], style_name),
                           analog=profile["analog"], cover=cover,
                           no_bookend=no_bookend, fit_email=fit_email,
                           title_card=title_card,
                           style_grade=(style_pkg.grade_filters(style_name, style_variant)
                                        + list(over.pop("grade_extra", None) or [])),
                           signature_slots=signature_slots,
                           look=dict(style_pkg.look(style_name, style_variant)
                                     | scene.get("look", {}) | (over.pop("look_extra", None) or {})),
                           opening_pool=opening_pool, opening_fit=opening_fit,
                           hook_text=over.pop("hook_text", hook_line),
                           ref_world=ref_world, hook_strategy=over.pop("hook_strategy", None) or hook_strategy,
                           dna=shot_dna, variant_rank=rank, emotion=emotion, story=story_cfg, **over,
                           hdr_sources={i: d["hdr"] for i, d in enumerate(shot_dna) if d and d.get("hdr")},
                           exclude_sources=left_out,
                           soft_sources={i for i, v in enumerate(selected) if v.source in ("coverr", "pexels")})
    from . import critic
    pair = None
    hook_variants = []
    try:
        details = render_variant(0)
        verdict = critic.review(out, details)
        print(f"Visual critic: {verdict['score']} {verdict['issues'] or 'no issues'}")
        # Phase 4: at most TWO re-edits (next storyboards); the best verdict wins.
        rounds = 0
        reedit_cap = 2 if os.getenv("CARLECOOL_EXPERIMENTAL_REEDIT", "off").lower() in ("on", "true", "1") else 0
        while not hook_batch and verdict["retry"] and rounds < min(reedit_cap, len(details.get("storyboards") or []) - 1):
            rounds += 1
            best = out.with_name("best_edit.mp4")
            os.replace(out, best)
            again = render_variant(rounds)
            again_verdict = critic.review(out, again)
            print(f"Visual critic (re-edit {rounds}): {again_verdict['score']} {again_verdict['issues'] or 'no issues'}")
            if again_verdict["score"] > verdict["score"]:
                details, verdict = again, again_verdict
                best.unlink(missing_ok=True)
            else:
                os.replace(best, out)
                verdict["retry"] = verdict["retry"] and again_verdict["retry"]
            verdict["re_edited"] = rounds
        details["critic"] = verdict
        if hook_batch:
            from .quality_gate import inspect_reel

            for strategy in test_hooks[1:]:
                target = output_dir / f"hook_{strategy}" / out.name
                target.parent.mkdir(exist_ok=True)
                variant_details = render_variant(0, target, hook_strategy=strategy,
                                                 hook_base=details["edit_plan"],
                                                 hook_base_payoff=details.get("payoff"))
                variant_details["critic"] = critic.review(target, variant_details)
                variant_quality = inspect_reel(target, variant_details, reel_length)
                if variant_quality["errors"]:
                    raise QualityTooLow("Hook variant: " + "; ".join(variant_quality["errors"]))
                hook_variants.append((target, strategy, variant_details, variant_quality))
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
    from . import captions
    caption_copy = captions.variant(style_name, style_variant, edition)
    if performance.ask_question(perf_model, bool(caption_copy["question"])) != bool(caption_copy["question"]):
        caption_copy["question"] = (captions.QUESTIONS[0] if not caption_copy["question"] else "")
    reel_facts = {
        "style": style_name, "variant": style_variant, "style_basis": style_decision.get("basis"),
        "director": directors.current(), "hook_strategy": hook_strategy,
        "excerpt": excerpt_choice["excerpt"], "excerpt_start": round(float(features.excerpt_start), 2),
        "trend_mode": trend_decision.get("mode"), "trend_bucket": trend_decision.get("bucket"),
        "trend_id": (trend_decision.get("chosen") or {}).get("id") if trend_decision.get("mode") == "active" else None,
        "trend_idea": (next((c for c in trend_decision.get("considered") or [] if not c["veto"]), None) or {}).get("id"),
        "pipeline": "classic" if classic_pipeline() else "cinematic", "library_clips": len(library_ids),
        "coherence": details.get("coherence"),
        "critic": {k: details.get("critic", {}).get(k) for k in ("score", "technical", "aesthetic", "re_edited")},
        "storyboard": details.get("variant_rank"), "loop_sealed": bool(details.get("loop_sealed")),
        "payoff": details.get("payoff"),
        "length_s": round(reel_length, 2), "length_bucket": performance.bucket(reel_length),
        "scenes": details.get("scenes"), "bpm": features.bpm,
        "roles": sorted(r for r, n in (details.get("signature_shots") or {}).items() if n),
        "opening_clip": (selected[details["opening_clip"]].id if details.get("opening_clip") is not None else None),
        "archival": sum(1 for v in selected if v.source in ("prelinger", "nasa", "wikimedia", "nara", "dvids", "peertube", "europeana")),
        "question": bool(caption_copy["question"]), "hashtags": caption_copy["hashtags"],
        # hook facts for the learning system (25 Nov)
        "text_hook": bool(details.get("hook_text")), "hook_line": details.get("hook_text") or "",
        "theme": theme,
        "hook_at": round(float(getattr(features, "hook_at", 0.0) or 0.0), 2),
        "first_shot_s": details.get("first_shot_s"),
        # 27 Nov: reach effects (moving camera, opening push, flash cuts) — compare views before/after
        "reach_fx": bool(details.get("moving_shots")),
        "opening_source": (selected[details["opening_clip"]].source if details.get("opening_clip") is not None else None),
        "opening_motif": (selected[details["opening_clip"]].query if details.get("opening_clip") is not None else None),
    }
    if moment_kind:
        reel_facts["human_moment"] = (details.get("payoff") or {}).get("moment")
    if song_motif:
        reel_facts["song_motif"] = song_motif["reference"]
    metadata = {
        "track_id": track.id, "title": track.title, "permalink": track.permalink_url,
        "song_label": song_label(track.title),
        "features": vars(features), "video_ids": [v.id for v in selected],
        # licence proof per clip (+ search motif, so decisions.py can learn per motif)
        "footage_sources": [dict(licences.proof(v), motif=v.query or "",
                                 used=(i in set(details.get("used_sources") or range(len(selected)))),
                                 library=v.id in library_ids,
                                 shot_size=(shot_dna[i] or {}).get("shot_size") if i < len(shot_dna) else None,
                                 quality=(shot_dna[i] or {}).get("quality") if i < len(shot_dna) else None)
                            for i, v in enumerate(selected)],
        "caption": caption_for(track, selected, caption_copy), "caption_variant": caption_copy,
        "reel_facts": reel_facts, "length_bucket": reel_facts["length_bucket"],
        "creative_plan": dict(creative_plan.as_dict(), storyboard=details.get("slot_functions") or [],
                              **({"song_motif": song_motif} if song_motif else {})),
        "performance_summary": performance.summary(perf_model),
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
        "output": str(out), "sha256": hashlib.sha256(out.read_bytes()).hexdigest(), **details,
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
            opening = variant_details.get("opening_clip")
            opening_id = selected[opening].id if opening is not None else None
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
            variant["reel_facts"].update(
                hook_strategy=strategy, opening_clip=opening_id,
                opening_source=selected[opening].source if opening is not None else None,
                opening_motif=selected[opening].query if opening is not None else None,
                first_shot_s=variant_details.get("first_shot_s"),
                loop_sealed=bool(variant_details.get("loop_sealed")),
                coherence=variant_details.get("coherence"), scenes=variant_details.get("scenes"),
                payoff=variant_details.get("payoff"),
                human_moment=(variant_details.get("payoff") or {}).get("moment"),
                critic={key: variant_details["critic"].get(key)
                        for key in ("score", "technical", "aesthetic", "re_edited")})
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
        write_trend_variant(metadata, pair, selected)
    (output_dir / "reel_metadata.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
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


def write_trend_variant(metadata_a: dict, pair: dict, selected: list) -> Path:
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
    facts.update({
        "trend_mode": "pair", "trend_variant": "B", "trend_id": trend["id"], "trend_pair": trend["id"],
        "trend_bucket": "trend", "trend_score": trend["score"],
        "text_hook": bool(details.get("hook_text")), "hook_line": details.get("hook_text") or "",
        "scenes": details.get("scenes"), "coherence": details.get("coherence"),
        "critic": {k: (details.get("critic") or {}).get(k) for k in ("score", "technical", "aesthetic", "re_edited")},
        "storyboard": details.get("variant_rank"), "first_shot_s": details.get("first_shot_s"),
    })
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
    try:
        try:
            process(publish=args.mode == "publish")
        except QualityTooLow as exc:
            # Run 46240423202 (29 Nov): Night "Analog Studio" found only 4 usable clips and
            # the day got no Reel. Too little material for ONE theme → one more attempt with
            # another theme of the same director (never for a forced test theme).
            if not retry_theme_after(exc):
                raise
            # the first attempt's Coverr / NARA requests count against the hour / month:
            # write them down now (the retry's plan reads them), then count afresh
            from . import nara
            record_provider_usage()
            nara.RUN_CALLS = 0
            try:
                process(publish=args.mode == "publish")
            except QualityTooLow as again:
                # 29 Nov (runs 46204409547, 46244513010, 46284427334): Night failed with BOTH
                # themes — the day got no Reel. Last resort: the other director (Lana has
                # by far the most material). Owner goal: two proposals every day.
                if not retry_director_after(again):
                    raise
                record_provider_usage()
                nara.RUN_CALLS = 0
                process(publish=args.mode == "publish")
    finally:
        record_provider_usage()  # also after a failed run: the next run must know


def retry_theme_after(exc: Exception) -> bool:
    """Prepare one retry with another theme; False = give up (fail closed as before)."""
    if os.getenv("CARLECOOL_THEME", "").strip() or os.getenv("CARLECOOL_THEME_EXCLUDE") or not LAST_THEME:
        return False
    print(f"Theme '{LAST_THEME}' had too little material ({exc}); one more attempt with another theme")
    os.environ["CARLECOOL_THEME_EXCLUDE"] = LAST_THEME
    # 29 Nov (runs 46204409547, 46240423202, 46244513010): the retry kept the long
    # length (17 shots → 11 distinct clips) and failed again. A short Reel needs far
    # fewer clips and performs better on TikTok, so the retry is short unless forced.
    if os.getenv("CARLECOOL_LENGTH", "").strip().lower() not in ("short", "long"):
        os.environ["CARLECOOL_LENGTH"] = "short"
        print("Retry uses the short length (fewer shots, fewer distinct clips needed)")
    # run 46241194804 hit the job limit: the retry may wait for Coverr at most 20 min
    os.environ.setdefault("CARLECOOL_COVERR_MAX_WAIT_S", str(20 * 60))
    return True


def retry_director_after(exc: Exception) -> bool:
    """Prepare the last attempt with another active director; False = fail closed."""
    from . import directors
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
        print(f"PIPELINE FAILED (fail closed): {type(exc).__name__}: {exc}", file=sys.stderr)
        sys.exit(1)
