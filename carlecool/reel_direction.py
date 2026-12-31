"""Creative direction of a Reel: song, director and theme, the shots the edit may use, hook and story.

These stages decide WHAT the Reel is about and wants; the clips come from reel_footage.py, the exact edit from edit.py.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from . import reel_run
from .analysis import analyze_audio
from .audio import locate_original
from .config import Settings
from .creative import choose_shots, load_profile, validate_profile
from .history import last_used, load_preview_history, locked_video_ids, pick_preview_track, recent_video_ids
from .reel_run import classic_pipeline, journal_note, needed_distinct, QualityTooLow, regular_slot
from .soundcloud import fetch_tracks
from .state import load_state


def themes_enabled() -> bool:
    """One theme per Reel (owner, 26 Nov); CARLECOOL_THEMES=off restores the word mix."""
    return os.getenv("CARLECOOL_THEMES", "on").strip().lower() not in ("off", "false", "0", "no")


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
    from . import mixes, songpool
    own_songs = mixes.of(os.getenv("CARLECOOL_THEME", "").strip().lower())
    own_songs = own_songs if hasattr(own_songs, "song_pool") else None   # BLUR CLUB: the songs of its EP
    pool = own_songs.song_pool() if own_songs else songpool.load()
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
    chapter = own_songs.use(track.id, os.getenv("CARLECOOL_VARIANT", ""), previews, edition) if own_songs else None
    if chapter:
        experiment = "chapter"  # the variant is the one factor: no running test counts this Reel
    # Opening test (owner, 23 Dec): while it runs it is the one factor of every normal Reel
    from . import opening_test
    opening_arm = (None if edit or hook_batch or winner or classic_pipeline() or chapter
                   else opening_test.assign(previews, director_v2, edition))
    if opening_arm:
        experiment = "opening"
        print(f"Opening test: arm {opening_arm}")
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
    if chapter:
        from . import song_markers
        part = own_songs.song_part(chapter, song_markers.load(str(track.id)).get("bpm") or 140.0)
        fixed_start = part["fixed_start"]
        length_choice = {"bucket": performance.bucket(part["target"]), "target": part["target"], "min": part["min"],
                         "max": part["max"], "reason": f"chapter {chapter['code']}, {chapter['bars']} bars"}
    print(f"Reel length: {length_choice['bucket']} ({length_choice['min']:.0f}–{length_choice['max']:.0f} s, "
          f"whole bars; {length_choice['reason']})")
    from .verdicts import avoid_excerpt
    avoid_part = avoid_excerpt(track.id)
    if fixed_start is not None:
        excerpt_choice = {"excerpt": "chapter", "reason": f"variant {chapter['variant']}"} if chapter else \
            {"excerpt": "start", "reason": "profile: beginning"}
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
             "reel_length", "state", "test_hooks", "track", "winner", "learning", "edit", "edit_take", "opening_arm")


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
    reel_run.LAST_DIRECTOR = directors.current()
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
    from . import mixes, v3 as v3_mod
    direction_plan = (_direction.reel_plan(director_v2, theme, previews, edition,
                                           feedback=_director_feedback(theme, director_v2),
                                           bildwelt=(getattr(mixes.of(theme), "REEL", None) or {}).get("colour"))
                      if director_v2 else {})
    if hasattr(mixes.of(theme), "direct"):
        direction_plan = mixes.of(theme).direct(direction_plan)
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
        from . import opening_test
        peak_opening = (run.take("opening_arm") == "peak"
                        or os.getenv("CARLECOOL_HOOK", "").strip().lower() == opening_test.STRATEGY)
        if peak_opening and twist_choice.get("means") == "impossible_loop":
            twist_choice = {"active": False, "reason": "opening test: the twist needs its own opener"}
        sport_duo = director_v2 == "sport"
        if twist_choice.get("means") == "impossible_loop" and not forced_format:
            format_choice = {"format": "impossible_loop", "reason": "twist circular_narrative"}
            twist_choice["realised"] = None  # judged after rendering (story_format.applied + loop)
        else:
            format_choice = formats_mod.choose(edition, sport=sport_duo,
                                               weights=v3_mod.format_weights(director_v2, sport=sport_duo))
        if peak_opening and format_choice["format"] in opening_test.OWN_OPENER:
            format_choice = {"format": "perfect_sync",
                             "reason": f"opening test: {format_choice['format']} has its own opener"}
        if getattr(mixes.of(theme), "REEL", None):   # BLUR CLUB: the variant is the idea, nothing on top of it
            twist_choice = {"active": False, "reason": "chapter variant"}
            format_choice = {"format": "perfect_sync", "reason": "chapter variant"}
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
    # the most moving stretch of every clip, a moving opener) — see edit_plan.action_mode.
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
    reel_run.LAST_THEME = roof_theme  # a retry for lack of material skips the whole roof theme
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


REF_DIR_V2 = Path(__file__).resolve().parent.parent / "data" / "style-refs"
STEER_BONUS = 0.2  # audit 13 Dec (F04): pull towards the profile's minimum shares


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
    scores, feats_all, checked = {}, {}, {}
    people, emotion = {}, {}
    from .emotion_calibration import threshold as emotion_threshold
    moment_cut, probe_cut = emotion_threshold("moment"), emotion_threshold("probe", director_v2)
    for i, video in enumerate(selected):
        dna = shot_dna[i] if i < len(shot_dna) else None
        feats_all[i], scores[i], checked[i] = director_scoring.rated(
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

    def drop(candidates, why, limit=None, floor=None):
        n = 0
        for i in candidates:
            if len(usable) - len(left) <= (quota_floor if floor is None else floor) or (limit is not None and n >= limit):
                break
            if i in left:
                continue
            if mix_groups and floor is None and not mix.keeps_mix(
                    i, mix_groups, [j for j in usable if j not in left], max(planned_shots + 2, quota_floor)):
                continue  # a quota never empties one of the worlds
            left.add(i)
            n += 1
            print(f"Director {director_v2}: left out {selected[i].id} ({why}; score {scores[i]['score']})")
    floor = direction_plan.get("quality_floor") or {}
    if floor:
        below = [i for i in usable if any(checked[i].get(k) is not None and checked[i][k] < float(v)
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
        return (shot_dna[i] or {}).get("quality") if i < len(shot_dna) else None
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
    from . import opening_test, reach
    # Hook Intelligence (owner, 1 Dec): balanced test of four openings, one factor each
    forced_hook = os.getenv("CARLECOOL_HOOK", "").strip().lower()
    hook_strategy = ("push" if classic_pipeline()
                     else forced_hook if forced_hook in reach.HOOK_TESTS + (opening_test.STRATEGY,)
                     else opening_test.STRATEGY if run.take("opening_arm") == "peak"
                     else reach.hook_test(previews, edition) if experiment == "hook_strategy"
                     else experiments.CONTROL["hook_strategy"])
    if forced_hook in reach.HOOK_TESTS + (opening_test.STRATEGY,) or classic_pipeline():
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


def prefer_clips() -> set[str]:
    """Clips the owner kept in a "replace" revision (CARLECOOL_PREFER_CLIPS, comma list)."""
    return {c.strip() for c in os.getenv("CARLECOOL_PREFER_CLIPS", "").split(",") if c.strip()}
