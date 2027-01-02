"""Delivery of a Reel: the edit is ordered from the renderer, the result stored with caption, credits and evidence.

Nothing is published here: the owner approves by e-mail (review.py, approve.py)."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from . import creators, funnel, licences, reel_run
from .aesthetic import editorial_brief
from .edit_plan import PlanError
from .naming import song_label
from .reel_run import classic_pipeline, journal_note, prefer_clips, QualityTooLow, regular_slot
from .render import render_reel


def caption_for(track, videos, copy: dict | None = None) -> str:
    """The caption with all clips counted as shown (tests and tools; a Reel uses caption_parts and compose)."""
    return compose(caption_parts(track, videos, copy), [_source(v) for v in videos])["caption"]


def _source(video) -> dict:
    """The few licence facts of a clip the caption needs."""
    return {"provider": video.source, "creator": getattr(video, "creator_name", ""), "licence": getattr(video, "licence", "")}


def compose(parts: dict, sources: list[dict]) -> dict:
    """{"caption", "caption_tiktok"}: text, confirmed creators, hashtags, then ONE compact credits line at the very end
    (owner, 29 Nov: "Quellen schlichter und kleiner" — below the fold, the text stays readable). Creators and authors
    come from the clips that are shown. TikTok gets its own text only when a creator is called differently there."""
    author = licences.author_credit(sources)
    credits = "🎬 " + " · ".join(parts["credits"] + ([author] if author else [])) if parts["credits"] or author else ""

    def text(platform):
        people = creators.line(sources, platform)
        return "\n\n".join(x for x in (parts["head"].rstrip() + ("\n" + people if people else ""), parts["tags"], credits) if x)
    caption, tiktok = text("instagram"), text("tiktok")
    return {"caption": caption, "caption_tiktok": tiktok if tiktok != caption else None}


def caption_parts(track, videos, copy: dict | None = None) -> dict:
    """Song line (+ Spotify note / search line / question from captions.py when `copy` is given), hashtags and the
    credits of the stock and archive providers."""
    from . import captions
    caption = captions.head(song_label(track.title), copy, getattr(track, "permalink_url", "") or "") if copy else f"🎧 {song_label(track.title)}\n"
    if any(v.source == "ai" for v in videos):
        caption += "✨ Enthält KI-generierte Filmszenen (LTX-2.3)\n"
    tags = captions.tail(copy) if copy else "#carlecool #instrumental #electronic #rap #producer"
    return {"head": caption, "tags": tags, "credits": provider_credits(videos)}


def footage_credits(videos) -> str:
    """All licence credits in one short line, separated by " · "."""
    author = licences.author_credit([_source(v) for v in videos])
    parts = provider_credits(videos) + ([author] if author else [])
    return ("🎬 " + " · ".join(parts)) if parts else ""


def provider_credits(videos) -> list[str]:
    """What each provider asks for, in its own words."""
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
    return parts


def write_captions(metadata: dict, archive: dict) -> None:
    """Captions and the creator part of the private mail for the clips this version shows."""
    metadata.update(compose(metadata["caption_parts"], metadata["footage_sources"]),
                    creator_details=creators.details(metadata["footage_sources"], archive))
    creators.check(metadata)


def theme_gate_ids() -> set[str]:
    from .theme_gate import SIGNATURE_IDS
    return SIGNATURE_IDS


REF_WEIGHT = 0.1  # audit 13 Dec (F15): reference-film fit, ±0.1 on the director score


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
        thin = mixes.missing(mix, groups, left_out)
        if thin:
            raise QualityTooLow(f"{mix.LABEL}: too few usable clips of {', '.join(thin)}")
        story_cfg.update(mix_groups=groups, mix_theme=mix.THEME)
        if emotion:  # a clip of neither world is out of this Reel, so it cannot become the payoff
            emotion = [None if i in left_out else v for i, v in enumerate(emotion)]
        if hasattr(mix, "openers"):  # BLUR CLUB: a dancing body opens, a sharp dancing scene is the payoff
            story_cfg.update(mix.story())
            opening_pool = mix.openers(groups, shot_dna, left_out)
            sharp = mix.payoffs(groups, shot_dna, left_out)
            emotion = [sharp.get(i) for i in range(len(selected))]
            story_cfg["art"] = mix.art(run.take("footage_library"), run.take("used_at"), prefer_clips(), edition)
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

    # Sync V4: the small zoom on the beat must not decide a running comparison. Both arms of the one-scene test and
    # all hook variants go without it; in the opening test both arms open without it.
    zoom = "off" if hook_batch or run.take("edit") else "after_opening" if run.take("opening_arm") else "on"
    zoom = (story_cfg or {}).get("beat_zoom") or zoom

    def render_variant(rank: int, target: Path | None = None, **over) -> dict:
        try:
            return ordered(rank, target, **over)
        except PlanError as exc:  # nothing was rendered: another attempt instead of a slot without a Reel
            raise QualityTooLow(str(exc)) from exc

    def ordered(rank: int, target: Path | None, **over) -> dict:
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
                           exclude_sources=left_out, beat_zoom=zoom, end_card=(story_cfg or {}).get("end_card", True),
                           soft_sources={i for i, v in enumerate(selected) if v.source in ("coverr", "pixabay")})
    def leave_out(clips: set[int]) -> str:
        """The next render does without these clips. Returns why that is not possible, or ""."""
        nonlocal left_out, opening_pool, emotion
        without = set(left_out) | clips
        thin = mixes.missing(mix, groups, without) if mix else []
        if thin:
            return f"too few clips of {', '.join(thin)} would be left"
        left_out = without
        opening_pool = {i for i in opening_pool or () if i not in without} or None
        emotion = [None if i in without else v for i, v in enumerate(emotion)] if emotion else emotion
        return ""

    def other_opening(clip: int) -> bool:
        """The next render opens with another clip than this one, where there is another one that may open."""
        return bool(set(opening_pool or ()) - {clip}) and not leave_out({clip})
    from . import critic
    pair = None
    hook_variants = []
    try:
        if (story_cfg or {}).get("must"):
            _without_text({i: p for i, p in enumerate(paths) if i not in left_out}, leave_out)
            _only_the_gap({i: v.id for i, v in enumerate(selected) if i not in left_out}, leave_out)
        details = _with_must_haves(render_variant, out, leave_out, other_opening) if (story_cfg or {}).get("must") \
            else render_variant(0)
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
        if hasattr(mix, "flashing"):
            for edit, film in [(details, out)] + [(d, t) for t, _s, d, _q in hook_variants]:
                if mix.flashing(film):
                    raise QualityTooLow(f"{mix.LABEL}: the finished Reel flashes more than three times a second")
        if hasattr(mix, "signature"):
            details["chapter"] = mix.signature(details, groups, shot_dna)
            print(f"{mix.LABEL} chapter:", details["chapter"])
    if off_theme_used:  # last line of defence: no off-theme clip ever reaches a review mail
        raise QualityTooLow("Theme gate: the edit used clips outside the theme: " + ", ".join(off_theme_used)
                            + ". No review mail sent.")
    if (details.get("art_cuts") or {}).get("shown"):    # from here on a clip of this Reel like every other: licence, creators, memory
        selected.append(story_cfg["art"]["video"])
        details["used_sources"] = [*details["used_sources"], len(selected) - 1]
        used_clips = [*used_clips, selected[-1]]
    funnel.production(rendered=len(used_clips), screen_time=screen_time(details, selected),
                      library_rendered=sum(1 for v in used_clips if v.id in library_ids))
    search_rotation.note_selected(used_clips)  # adaptive search: terms whose clips are in the Reel
    search_rotation.save()
    run.keep(locals(), "details", "direction_report", "hook_variants", "pair", "quality", "used_clips")


def _without_text(paths: dict, leave_out) -> None:
    """Clips that show text stay out of the edit, as long as every world keeps enough clips."""
    from . import social_ui
    found = social_ui.with_text(paths)
    kept = [i for i in sorted(found, key=lambda i: ("app", "mark", "text").index(found[i])) if leave_out({i})]
    print(f"Text in the clips: {len(found)} of {len(paths)} show some, {len(found) - len(kept)} left out"
          + (f", {len(kept)} stay (too few others)" if kept else ""))


def _only_the_gap(there: dict, leave_out) -> None:
    """The owner had scenes of a Reel replaced: the others stay, and only as many new ones come in as are missing now, of the
    same worlds where there are some (2 Jan: one scene was to go, and all seven were new)."""
    from collections import Counter
    from . import blur_club, scene_store
    gone = {c for c in os.getenv("CARLECOOL_REPLACED_CLIPS", "").split(",") if c}
    if not gone:
        return
    before, index = prefer_clips() | gone, scene_store.runtime()[2]
    world = {cid: blur_club.group(index.get(cid, {})) for cid in before | set(there.values())}
    missing = [world[cid] for cid in before - set(there.values()) if not blur_club.design(index.get(cid, {}))]
    new, wanted = [i for i, cid in there.items() if cid not in before], Counter(missing)
    fits = [i for n, i in enumerate(new) if sum(world[there[j]] == world[there[i]] for j in new[:n]) < wanted[world[there[i]]]]
    stay = (fits + [i for i in new if i not in fits])[:len(missing)]
    kept = [i for i in new if i not in stay and leave_out({i})]
    print(f"Replace revision: {len(there) - len(new)} scenes of the last version stay, {len(stay) + len(kept)} new")


def _with_must_haves(render_variant, out: Path, leave_out, other_opening) -> dict:
    """The first edit that meets every must-have (quality_gate.deliverable), or no Reel at all."""
    from . import quality_gate, social_ui
    made: dict = {}

    def render(rank: int) -> dict:
        nonlocal made
        # One clip opens and closes the Reel: a repeat that shows would come back with the same clip (31 Dec: a recording
        # with every eighth picture held).
        if rank and (made.get("loop_seam") or 0) > quality_gate.SEAM and other_opening(made["edit_plan"][0]["source_index"]):
            print("Quality gate: the repair opens with another clip")
        made = render_variant(rank)
        return made

    try:
        return quality_gate.deliverable(
            render, lambda details: social_ui.finished(out, details["cut_times"], details.get("own_text") or ()), leave_out)
    except quality_gate.Rejected as exc:
        raise QualityTooLow(str(exc)) from exc


def _opening_facts(arm: str | None, details: dict) -> dict:
    from . import opening_test
    if not arm:
        return {}
    if opening_test.realised(arm, details):
        return {"opening_arm": arm}
    print("Opening test: this Reel does not count (the edit could not open on the planned moment)")
    return {"opening_arm_missed": arm}


def _write_metadata(run: "ReelRun") -> None:
    """Caption, reel facts, metadata of A and its variants, preview files."""
    from . import captions
    from . import directors
    from . import hook_experiment
    from . import performance
    from . import project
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
    if (details.get("chapter") or {}).get("code"):      # the EP has its own text and no part in the caption tests
        from . import blur_club
        caption_copy = dict(caption_copy, **blur_club.caption(details["chapter"]["code"], {
            g: (details.get("blur_club_mix") or {}).get(f"{g}_share") for g in blur_club.GROUPS} if details.get("blur_club_mix") else None))
        print("Hashtags (BLUR CLUB):", " ".join(caption_copy["hashtags"]))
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
        # the EP is no part of the hashtag test
        "hashtag_arm": None if (details.get("chapter") or {}).get("code") else caption_copy["arm"], "hashtag_content": caption_copy["content_tags"],
        "theme": theme, "project": project.mode(),
        "theme_group": (directors.theme_group(directors.current(), roof_theme) or {}).get("id"),
        "theme_group_label": (directors.theme_group(directors.current(), roof_theme) or {}).get("label"),
        # audit, 13 Dec: the one factor this Reel tests (performance compares only these Reels)
        "experiment": experiment, "experiment_overrides": sorted(set(experiment_overrides)),
        "theme_roof": roof_theme,  # owner, 11 Dec: theme = the world of this Reel, roof = rotation theme
        # owner, 22 Dec: one-scene test; only a Reel with a pair counts (edit_test.py)
        **({"edit_arm": run.take("edit")["arm"], "edit_pair": run.take("edit")["pair"],
            "edit_take": (run.take("edit_take") or {}).get("id")}
           if (run.take("edit") or {}).get("pair") else {}),
        # owner, 23 Dec: opening test; a peak Reel counts only when the edit really opens on it
        **_opening_facts(run.take("opening_arm"), details),
        # BLUR CLUB: chapter and variant, so the next Reel of the chapter is another one
        **({"ep": {"chapter": details["chapter"]["code"], "variant": details["chapter"]["variant"],
                   "carry": details["chapter"]["effect"], "colour_world": details["chapter"]["colour"],
                   "ending": details["chapter"]["ending"],
                   "art": len((details.get("art_cuts") or {}).get("shown") or ()) or "none"}} if (details.get("chapter") or {}).get("code") else {}),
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
    shown = set(details.get("used_sources") or range(len(selected)))
    archive = creators.entries(selected)        # private scenes only: creators and rights of their originals
    metadata = {
        "track_id": track.id, "title": track.title, "permalink": track.permalink_url,
        "song_label": song_label(track.title),
        "features": vars(features), "video_ids": [v.id for v in selected],
        # licence proof per clip (+ search motif, so decisions.py can learn per motif)
        "footage_sources": [dict(licences.proof(v), motif=v.query or "",
                                 signature=str(v.id) in theme_gate_ids(),
                                 used=(i in shown), creators=creators.public((archive.get(v.id) or {}).get("creators")),
                                 library=v.id in library_ids,
                                 shot_size=(shot_dna[i] or {}).get("shot_size") if i < len(shot_dna) else None,
                                 quality=(shot_dna[i] or {}).get("quality") if i < len(shot_dna) else None)
                            for i, v in enumerate(selected)],
        "caption_parts": caption_parts(track, selected, caption_copy), "caption_variant": caption_copy,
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
    write_captions(metadata, archive)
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
            write_captions(variant, archive)
            validate_footage_rights(variant)
            path = path.parent / "reel_metadata.json"
            path.write_text(json.dumps(variant, ensure_ascii=False, indent=2), encoding="utf-8")
            metadata["hook_variants"].append(str(path))
    if pair is not None:
        metadata["reel_facts"]["trend_variant"] = "A"
        metadata["reel_facts"]["trend_pair"] = pair["trend"]["id"]
        write_trend_variant(metadata, pair, selected, library_ids, archive=archive,
                            sport_report=(lambda d: sport_edit.reference_report(d, sport_session))
                            if "sport_references" in metadata["reel_facts"] else None)
    (output_dir / "reel_metadata.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    if metadata.get("creative_brief") or details.get("v3"):
        # Creative Engine V3: machine-readable production manifest (output/, never committed)
        from . import directors as _dirs_m, manifest
        dfile = _dirs_m.DIR / f"{v3_state.get('director_v2')}.json" if v3_state.get("director_v2") else None
        manifest.write(metadata, output_dir / "production_manifest.json", audio=v3_state.get("audio"),
                       director_file=dfile, features=features, started=reel_run.PRODUCTION_STARTED)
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
                        sport_report=None, archive: dict | None = None) -> Path:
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
    if meta.get("caption_parts"):
        write_captions(meta, archive or {})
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
