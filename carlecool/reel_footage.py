"""Footage of a Reel: search, own library, archives and stock, licences and quality minimum, theme check.

Everything that takes a clip into the Reel or leaves it out happens here."""
from __future__ import annotations

import os
from pathlib import Path

from . import funnel, search_terms as _terms
from .history import oldest_first, recent_video_ids
from .reel_run import check_quality, classic_pipeline, needed_distinct, QualityTooLow
from .video import download_video, fetch_owned_stock, gather_videos, record_coverr_download


MEMORY_REELS = 30  # clips shown in the last 30 preview mails are avoided (fresh ones first)
PRELINGER_CLIPS = 2  # public-domain home movies per Reel (4 made the edit a collage)
MAX_PER_MOTIF = 2
ARCHIVE_BONUS = 2  # extra archive films when the portrait stock is thin
NARA_CLIPS = 2  # National Archives segments per Reel (27 Nov)


def motif_of(video) -> str:
    """Search word a stock clip came from (its motif); "" for clips without one."""
    query = (getattr(video, "query", "") or "").strip().lower()
    return "" if video.source in ("owned", "ai") or query.startswith("wikimedia:") else query


def theme_gate_mark(video_id) -> None:
    """Owner, 14 Dec: signature inserts are exempt from every theme check."""
    from .theme_gate import mark_signature
    mark_signature(video_id)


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
                # 27 Dec: every quality check keeps it; the ranking adds it back while it is not proven
                # (director_scoring.rated)
                from .replaced import trait_penalty
                pen = trait_penalty(dna)
                if pen and dna.get("quality") is not None:
                    dna = {**dna, "quality": round(float(dna["quality"]) - pen, 4), "learned_penalty": pen}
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
    from .media import is_portrait
    from .video import allow_landscape, landscape_equal
    selected = []
    paths = []
    # Within a Reel: one clip per shot. Count the shots first and fetch enough clips
    # (signature + archival clips cover ~4–6 of them).
    from .edit import plan_intervals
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
    from .media import is_portrait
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


def text_screen_on() -> bool:
    return os.getenv("CARLECOOL_TEXT_AVOID", "on").strip().lower() not in ("off", "false", "0", "no")
