"""Footage library builder (owner goal, 28 Nov: "hoch professionelle Videos … ohne Kosten").

The biggest limit of every Reel is the material of the day: one run sees ~20 search hits,
and after the gates only a handful fit together. This off-peak job fills the footage
library between the Reels, for one director and its least-covered theme per run:

  search (Coverr, within a small budget; NARA where the theme wants archive films)
  → the same gates as a Reel (block lists, style gate, motif relevance, reference floor)
  → download → Shot DNA → keep only good, on-brief windows → catalogue + Actions cache.

The next Reels of that director then pick from a growing pool of proven clips (library.py)
— no extra requests at Reel time. Free: public-repo Actions minutes, Coverr's free API
inside its hourly allowance (provider memory), NARA inside its monthly budget.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import os
import re
from pathlib import Path

RUN_COVERR = 15          # Coverr requests per builder run (Reels keep the rest of the hour)
NEW_PER_RUN = 8          # new library clips per run at most
MIN_QUALITY = 0.45
MIN_REF = 0.30   # 30 Nov: a coffee machine (0.278) got in at 0.24; on-brief clips scored 0.31–0.40
MAX_WAIT_S = 25 * 60     # first nightly build (29 Nov) skipped Coverr: the evening Reels had used the hour


def ref_ok(dna: dict, refs) -> bool:
    """Reference look check. V2 directors have no reference image set (yet): without
    references the look is judged by the director scoring at selection time, not here."""
    if refs is None and THEME_RULE is not None:
        return True
    return dna.get("ref_score") is not None and float(dna["ref_score"]) >= MIN_REF


THEME_RULE = None  # V2: binding theme membership of the build target (theme_gate.topic_rule)


def off_theme(v) -> str | None:
    if THEME_RULE is None:
        return None
    from . import theme_gate
    return theme_gate.topic_reason(getattr(v, "title", "") or "", getattr(v, "query", "") or "", THEME_RULE)


def pick_target(library_data: dict, now: datetime | None = None) -> tuple[str, str]:
    """(director, theme): directors alternate by day half; the theme with fewest clips."""
    from . import directors, themes
    now = now or datetime.now(timezone.utc)
    names = directors.active() or ["lana"]
    director = names[(now.timetuple().tm_yday * 2 + (now.hour >= 12)) % len(names)]
    forced = os.getenv("CARLECOOL_LIBRARY_TARGET", "").strip()  # "lana/club" (manual start)
    if "/" in forced:
        d_name, t_name = forced.split("/", 1)
        if d_name in names and t_name in themes.THEMES.get(d_name, {}):
            return d_name, t_name
    # owner plan, 6 Dec: measure what is really available (file in cache, passes the filters),
    # not catalogue entries — and fill the theme that lacks it most
    from . import library
    theme_names = [t for t, i in themes.THEMES.get(director, {}).items() if i.get("rotation") != "off"]
    stock = {t: library.theme_stock(library_data, director, t) for t in theme_names}
    table = themes.THEMES.get(director, {})
    # owner, 11 Dec ("Bestand für Ranch ausbauen"): a theme marked build_focus is filled first
    # until its stock is ready; then the fewest-usable rule applies again
    def focus(t):
        return 0 if table[t].get("build_focus") and not stock[t]["ready"] else 1
    theme = min(theme_names, key=lambda t: (focus(t), stock[t]["usable"], theme_names.index(t))) if theme_names else None
    return director, theme


def gap_words(library_data: dict, director: str, theme: str, words: list[str], run_key: str, n: int = 6) -> list[str]:
    """The theme's search motifs with the fewest usable clips first (owner plan, 6 Dec: "wenn
    Hamptons schon fünf Dünenclips hat und Tennis fehlt, soll der nächste Build Tennis suchen");
    ties rotate per run so every motif gets its turn."""
    import hashlib
    from . import library
    have = Counter()
    for cid, e in (library_data.get("clips") or {}).items():
        if e.get("director") == director and e.get("theme") == theme and library.file_for(cid).is_file():
            have[str(e.get("query") or "").lower()] += 1
    def tie(w):
        return hashlib.sha256(f"{run_key}|gap|{w}".encode()).hexdigest()
    return sorted(dict.fromkeys(words), key=lambda w: (have[w.lower()], tie(w)))[:n]


def coverr_go(plan: dict, sleep=None) -> dict:
    """Wait for Coverr's hourly window (within the job's time limit) instead of skipping."""
    if plan.get("action") == "wait" and int(plan.get("wait_s") or 0) <= MAX_WAIT_S:
        import time
        print(f"Library build: waiting {int(plan['wait_s']) // 60} min for Coverr's hourly window")
        (sleep or time.sleep)(int(plan["wait_s"]))
        return dict(plan, action="go")
    return plan


def build(*, out_dir: Path = Path("output/library_build"), now: datetime | None = None) -> dict:
    from . import directors
    try:
        target = os.getenv("CARLECOOL_LIBRARY_TARGET", "").strip().lower()
        pre_errors = _refetch()
        if target == "persons":
            report = build_persons(out_dir=out_dir)
        elif target == "archive":  # owner, 11 Dec: archive library builder
            report = build_archive(out_dir=out_dir)
        elif target == "imports":  # owner's JFK Library downloads (imports.py)
            from .imports import build_imports
            report = build_imports(out_dir=out_dir)
        elif target == "owner":  # owner's own uploads (owner_footage.py, owner 14 Dec)
            from .owner_footage import build_owner
            report = build_owner(out_dir=out_dir)
        else:
            report = None
        if report is not None:
            report = dict(report or {})
            report["errors"] = pre_errors + list(report.get("errors") or [])
            return report
        report = _build(out_dir=out_dir, now=now)
        report["errors"] = pre_errors + list(report.get("errors") or [])
        # Owner, 10 Dec: every library run also looks for reunion clips (homecoming / Army
        # reunion) for the themes with a reunion config — hamptons today
        try:
            report["reunion"] = build_reunion(out_dir=out_dir / "reunion")
        except Exception as exc:  # one source never stops the build
            print("Library reunion pass failed:", type(exc).__name__, exc)
            report["errors"].append(f"reunion: {type(exc).__name__}")
        return report
    finally:
        directors.use(None)  # the director in use is process state: never leak it
        from . import themes
        themes.use_world(None, None, None, None)


REFETCH_TIME_S = 8 * 60


def _refetch() -> list[str]:
    """Owner, 11 Dec: lost library files are fetched again before every build."""
    import time
    from . import library
    try:
        data = library.load()
        from .semantic import load_clip, semantic_enabled
        library.refetch_missing(data, limit=12, deadline=time.monotonic() + REFETCH_TIME_S,
                                clip=load_clip() if semantic_enabled() else None)
        library.save(data)
        return []
    except Exception as exc:
        print("Library refetch failed:", type(exc).__name__, exc)
        return [f"refetch: {type(exc).__name__}"]


def _build(*, out_dir: Path, now: datetime | None) -> dict:
    from . import directors, library, nara, providers, shot_analysis, stylegate, themes
    from . import video as video_mod
    from .curation import rank_candidates
    from .semantic import load_clip, semantic_enabled
    data = library.load()
    director, theme = pick_target(data, now)
    directors.use(director)
    d = directors.get(director) or {}
    world, variant = d.get("world"), d.get("variant")
    # owner, 11 Dec: a Reel uses one world, so the library fills a world with its own motifs
    # (the ranch with ranch words — not the Yosemite fishing or desert words merged into it)
    themes.use_world(world, variant, theme, theme)
    info = themes.get(world, variant, theme) or {}
    base_words = list(info.get("words") or [])
    sports = info.get("people") == "all"
    global THEME_RULE
    from . import theme_gate, direction
    THEME_RULE = theme_gate.use_topic(director, theme) if direction.is_v2(director) else None
    if THEME_RULE is not None:
        stylegate.PEOPLE_ALL = True  # V2 themes allow men; the theme rule decides membership
        sports = False  # the theme's own words, not the V1 adaptive sports lanes
    if sports:  # owner, 10 Dec: sports themes build from the adaptive sports search (gap-first)
        from . import pixabay, search_rotation
        stylegate.PEOPLE_ALL = True
        pixabay.CATEGORY = "sports"
        rot_key = f"{themes.key_for(world, variant)}/{theme}"
        search_rotation.THEME_KEY = rot_key
        base_words = themes.sports_words(rot_key, os.getenv("GITHUB_RUN_ID", "lb"), 24, theme)
    words = gap_words(data, director, theme, base_words, os.getenv("GITHUB_RUN_ID", "lb"),
                      n=12 if sports else 6)
    print(f"Library build: {director} / {theme} — gap motifs {words}")
    print("Library theme stock:", library.theme_stock(data, director, theme))
    out_dir.mkdir(parents=True, exist_ok=True)
    catalogued = set((data.get("clips") or {}).keys())
    inventory = library.cache_inventory(data)
    # Provider search can rediscover an evicted ID. It must pass all current gates again.
    # Bounded recovery of evicted stock IDs through original provider keywords.
    recover = [cid for cid, e in (data.get("clips") or {}).items()
               if cid in inventory["missing_ids"] and e.get("director") == director
               and e.get("theme") == theme and e.get("source") in ("coverr", "pixabay") and e.get("query")]
    recover.sort(key=lambda cid: str(data["clips"][cid].get("last_used") or ""), reverse=True)
    recover = recover[:2]
    known = catalogued - set(recover)
    words = list(dict.fromkeys([data["clips"][cid]["query"] for cid in recover] + words))[:8]
    print("Library inventory:", {k: v for k, v in inventory.items() if k != "missing_ids"})
    if len(catalogued) >= library.CATALOG_TARGET and not recover:
        return {"added": 0, "restored": 0, "catalogued": len(catalogued), "resident": len(known),
                "target": library.CATALOG_TARGET, "status": "target_reached"}
    added = 0
    report = {"director": director, "theme": theme, "added": 0, "coverr_requests": 0, "nara_calls": 0}
    clip = load_clip() if semantic_enabled() else None
    refs = None
    if clip is not None:
        from .stylegate import load_neighbors
        refs = load_neighbors(info.get("references") or d.get("references") or director)
    # owner plan, 6 Dec: why a motif yields nothing — no hits, download failed, licence,
    # content (block words / flag), quality, reference look — per search motif
    outcomes: dict[str, Counter] = {}
    def note(motif, reason):
        outcomes.setdefault(str(motif or "?"), Counter())[reason] += 1
    def admit(v, path, dna):
        nonlocal added
        from .licences import proof
        evidence = proof(v)
        if added >= NEW_PER_RUN or v.id in known:
            return False
        if not evidence["page"] or not evidence["licence_url"] or evidence["licence"] == "unknown":
            reason = "licence unclear"
        elif stylegate.blocked_words(v) or stylegate.flag_mismatch(v):
            reason = "content rejected"
        elif off_theme(v):
            reason = "off theme"
        elif float(dna.get("quality") or 0) < MIN_QUALITY:
            reason = "quality too low"
        elif not ref_ok(dna, refs):
            reason = "off the reference look"
        elif variant == "night" and float(dna.get("luma") or 0) > 0.45:
            reason = "too bright for night"
        else:
            reason = None
        if reason:
            note(v.query, reason)
            return False
        if library.add(data, v, Path(path), dna, director=director, theme=theme,
                       run_id=os.getenv("GITHUB_RUN_ID")):
            added += 1
            known.add(v.id)
            note(v.query, "added")
            if not library.file_for(v.id).is_file():
                note(v.query, "file not cached")
            return True
        return False

    def fetch_and_admit(v, tag):
        try:
            raw = video_mod.download_video(v.url, out_dir / f"raw_{v.id}.mp4")
        except Exception as exc:
            note(v.query, "download failed")
            print(f"Library {tag} candidate unavailable: {type(exc).__name__}")
            return False
        try:
            dna = shot_analysis.analyze(raw, clip=clip, references=refs)
            cut = shot_analysis.cut_to_window(raw, dna, out_dir / f"win_{v.id}.mp4")
            ok = admit(v, cut, dna)
            if ok:
                print(f"Library: + {v.id} '{(v.title or '')[:50]}' ({tag}, motif '{v.query}')")
            return ok
        except Exception as exc:
            note(v.query, "analysis failed")
            print(f"Library {tag} candidate unavailable: {type(exc).__name__}")
            return False
        finally:
            raw.unlink(missing_ok=True)

    def note_hits(candidates, motifs):
        found = Counter(str(c.query or "").lower() for c in candidates)
        for m in motifs:
            if not found[m.lower()]:
                note(m, "no hits")

    # Pixabay (free API, key already in the workflow; owner plan 6 Dec: themes without stock,
    # e.g. the ranch, need more than Coverr's small catalogue). Phrase first, then its motif.
    from .pixabay import search_pixabay
    pxb_key = os.getenv("PIXABAY_API_KEY", "").strip()
    if pxb_key and clip is not None:
        candidates = [c for c in search_pixabay(pxb_key, words, set(known), wanted=24, per_lane_minimum=3)
                      if not stylegate.blocked_words(c) and not stylegate.flag_mismatch(c) and not off_theme(c)]
        note_hits(candidates, words)
        ranked, _ = rank_candidates(candidates, None, out_dir / "pxb_thumbs", keep=10,
                                    world=world, strict=True, ref_world=d.get("references"))
        before = added
        for v in ranked:
            if added - before >= 4 or added >= NEW_PER_RUN:
                break
            fetch_and_admit(v, "Pixabay")
        report["pixabay_added"] = added - before
    key = os.getenv("COVERR_API_KEY", "")
    plan = coverr_go(providers.coverr_plan()) if key else {"action": "skip", "budget": 0}
    if key and plan["action"] == "go":
        video_mod.COVERR_REQUESTS = 0
        video_mod.COVERR_MAX_REQUESTS = min(RUN_COVERR, int(plan["budget"]))
        cands = video_mod.search_coverr(key, "", known, wanted=40, keywords=words, max_lanes=len(words))
        note_hits(cands, words)
        cands = [c for c in cands if c.id not in known and not stylegate.blocked_words(c)
                 and not stylegate.flag_mismatch(c) and not off_theme(c)]
        ranked, _ = rank_candidates(cands, None, out_dir / "thumbs", keep=NEW_PER_RUN * 2, world=world, strict=True,
                                    ref_world=d.get("references"))
        for v in ranked:
            if added >= NEW_PER_RUN or video_mod.coverr_blocked():
                break
            if v.source != "coverr" or not v.url:
                continue
            try:
                raw = video_mod.download_video(v.url, out_dir / f"raw_{v.id}.mp4")
                dna = shot_analysis.analyze(raw, clip=clip, references=refs)
                ok = (float(dna.get("quality") or 0) >= MIN_QUALITY and ref_ok(dna, refs)
                      and not (variant == "night" and float(dna.get("luma") or 0) > 0.45))
                if ok:
                    cut = shot_analysis.cut_to_window(raw, dna, out_dir / f"win_{v.id}.mp4")
                    video_mod.record_coverr_download(v.id, key)
                    if admit(v, cut, dna):
                        print(f"Library: + {v.id} '{v.title[:50]}' (quality {dna.get('quality')}, ref {dna.get('ref_score')})")
                else:
                    note(v.query, "quality too low" if float(dna.get("quality") or 0) < MIN_QUALITY
                         else "too bright for night" if variant == "night" and float(dna.get("luma") or 0) > 0.45
                         else "off the reference look")
                    print(f"Library: skipped {v.id} (quality {dna.get('quality')}, ref {dna.get('ref_score')})")
                raw.unlink(missing_ok=True)
            except Exception as exc:  # one bad clip never stops the build
                print(f"Library: {v.id} unavailable: {type(exc).__name__}")
        report["coverr_requests"] = video_mod.COVERR_REQUESTS
        providers.record(video_mod.COVERR_REQUESTS, video_mod.coverr_blocked(), os.getenv("GITHUB_RUN_ID"))
    else:
        print(f"Library build: Coverr {plan['action']} — skipped this run")
    # Wikimedia Commons (PD / CC0 / CC BY videos) by the theme's own words — free, no budget issue
    from . import wikimedia
    archive_words = list(info.get("archive_words") or [])
    from . import search_terms as _terms
    lb_key = os.getenv("GITHUB_RUN_ID", "lb")
    wm = wikimedia.fetch_theme(_terms.source_queries(info, "wikimedia", lb_key,
                                                     archive_words + [w for w in words if w not in ("american flag",)]),
                               set(known), out_dir / "wm",
                               night=variant == "night", run_key=os.getenv("GITHUB_RUN_ID", "lb"),
                               max_clips=max(0, NEW_PER_RUN - added))
    for v in wm:
        dna = shot_analysis.analyze(Path(v.path), clip=clip, references=refs)
        admit(v, Path(v.path), dna)
    from .peertube import fetch_peertube
    for v in fetch_peertube(_terms.source_queries(info, "peertube", lb_key, words), set(known), out_dir / "peertube", world=world,
                            run_key=os.getenv("GITHUB_RUN_ID", "lb"), max_clips=max(0, min(2, NEW_PER_RUN - added))):
        dna = shot_analysis.analyze(Path(v.path), clip=clip, references=refs)
        admit(v, Path(v.path), dna)
    archive = int(info.get("archive") or 0)
    if archive > 0:
        from .europeana import fetch_europeana
        for v in fetch_europeana(_terms.source_queries(info, "europeana", lb_key, archive_words or words),
                                 set(known), out_dir / "europeana",
                                 run_key=os.getenv("GITHUB_RUN_ID", "lb"), max_clips=2,
                                 allow=info.get("archive_allow") or (), positive=info.get("archive_prompts"),
                                 years=info.get("years") or ()):
            dna = shot_analysis.analyze(Path(v.path), clip=clip, references=refs)
            admit(v, Path(v.path), dna)
    if nara.api_key() and archive > 0:
        clips, calls = nara.fetch_nara(director, set(known), out_dir / "nara", run_key=os.getenv("GITHUB_RUN_ID", "lb"),
                                       max_clips=min(2, archive),
                                       queries=_terms.source_queries(info, "nara", "", archive_words) or None,
                                       positive=info.get("archive_prompts"), allow=info.get("archive_allow"),
                                       years=info.get("years") or ())
        report["nara_calls"] = calls
        nara.record(calls, os.getenv("GITHUB_RUN_ID"))
        for v in clips:
            dna = shot_analysis.analyze(Path(v.path), clip=clip, references=refs)
            admit(v, Path(v.path), dna)
    # Prelinger / Internet Archive home movies by the theme's own titles (owner plan, 6 Dec:
    # the retro cowgirl needs dude-ranch and rodeo home movies), within the theme's period
    if archive > 0 and info.get("prelinger") is not False and variant != "night" and added < NEW_PER_RUN:
        from .archives import fetch_archival
        titles = _terms.source_queries(info, "prelinger_titles", lb_key, info.get("prelinger_titles") or [])
        if titles:
            for v in fetch_archival("lana", set(known), out_dir / "prelinger", run_key=lb_key,
                                    max_clips=min(2, NEW_PER_RUN - added), attempts=8, titles=titles,
                                    positive=info.get("archive_prompts") or (), negative=info.get("scene_reject") or (),
                                    years=info.get("years") or ()):
                dna = shot_analysis.analyze(Path(v.path), clip=clip, references=refs)
                admit(v, Path(v.path), dna)
    if info.get("dvids_queries"):
        from . import dvids
        for v in dvids.fetch_dvids(info["dvids_queries"], set(known), out_dir / "dvids",
                                   run_key=os.getenv("GITHUB_RUN_ID", "lb"), max_clips=2,
                                   allow=info.get("archive_allow") or (),
                                   allow_family=bool(info.get("family_reunions"))):
            dna = shot_analysis.analyze(Path(v.path), clip=clip, references=refs)
            admit(v, Path(v.path), dna)
    library.save(data)
    final = library.cache_inventory(data)
    report["restored"] = len(inventory["missing_ids"] - final["missing_ids"])
    report["added"] = len(set(data.get("clips") or {}) - catalogued)
    report["catalogued"] = final["catalogued"]
    report["resident"] = final["resident"]
    report["target"] = final["target"]
    report["recovery_targets"] = len(recover)
    report["milestone"] = "1500" if final["catalogued"] < 1500 else "3000"
    report["motifs"] = {m: dict(c) for m, c in outcomes.items()}
    report["theme_stock"] = library.theme_stock(data, director, theme)
    for m, c in report["motifs"].items():
        print(f"Library motif '{m}': {dict(c)}")
    print("Library progress:", report)
    print(f"Library build done: {report['added']} new, {report['restored']} restored for {director}/{theme}; "
          f"{len(data.get('clips') or {})} catalogued")
    from . import search_rotation as _rot
    _rot.save()  # what the build searched feeds the adaptive term ranking
    return report


# Owner, 6 Dec: "schalte frei für Archivmaterial: Personen (Kennedy, Grace Kelly, Royals) …
# lade alles vorhandene Material". Target "persons" (library-build input) collects the
# person archive films theme by theme — NARA (incl. the JFK Library's holdings, use status
# "Unrestricted" only), Wikimedia Commons (PD / CC0 / CC BY) and Europeana — through the
# same quality / style / licence gates as every library clip. Every run continues where
# the last one stopped (catalogued clips are skipped, the search words rotate per run).
PERSON_THEMES = ("dynasty", "riviera", "royals", "hollywood", "hamptons", "club", "newengland", "summer")
PERSONS_PER_THEME = 6
PERSONS_TIME_S = 35 * 60   # the job has 45 min


PERSONS_NARA_QUERIES = 6


def person_words(info: dict, run_key: str) -> list[str]:
    """Person search terms, short first: archive catalogues title films "Kennedy family" or
    "Hyannis Port", not "kennedy sailing manitou" (run 47639024525: 162 NARA calls, 0 clips)."""
    from .search_terms import PERSON_NAMES, PRESIDENCY, _has
    pool = list((info.get("source_queries") or {}).get("nara") or ()) + list(info.get("archive_words") or ())
    words = []
    for w in pool:
        if any(_has(w.lower(), n) for n in PERSON_NAMES + PRESIDENCY) and w.lower() not in (x.lower() for x in words):
            words.append(w)
    words.sort(key=lambda w: len(w.split()) > 2)  # stable: short catalogue terms first
    if not words:
        return []
    import hashlib
    short = [w for w in words if len(w.split()) <= 2]
    long_ = [w for w in words if len(w.split()) > 2]
    def rot(items, tag):
        if not items:
            return []
        start = int.from_bytes(hashlib.sha256(f"{run_key}|{tag}".encode()).digest()[:2], "big") % len(items)
        return items[start:] + items[:start]
    return rot(short, "persons") + rot(long_, "persons-long")


def build_persons(*, out_dir: Path, clock=None) -> dict:
    import time
    from . import directors, library, nara, shot_analysis, stylegate, themes, wikimedia
    from .europeana import fetch_europeana
    from . import search_terms as _terms
    from .licences import proof
    from .semantic import load_clip, semantic_enabled
    clock = clock or time.monotonic
    started = clock()
    run_key = os.getenv("GITHUB_RUN_ID", "lb")
    directors.use("lana")
    d = directors.get("lana") or {}
    data = library.load()
    known = set((data.get("clips") or {}).keys())
    clip = load_clip() if semantic_enabled() else None
    report = {"target": "persons", "added": 0, "nara_calls": 0, "themes": {}}
    for theme in PERSON_THEMES:
        if clock() - started > PERSONS_TIME_S:
            print("Library persons: time budget used — the next run continues")
            break
        info = themes.get("lana", None, theme) or {}
        words = person_words(info, run_key)
        if not words:
            continue
        refs = stylegate.load_neighbors(info.get("references") or d.get("references") or "lana") if clip else None
        print(f"Library persons: {theme} — {words[:6]}")
        found = []
        for chunk in range(3):  # Commons searches 4 words per call
            found += wikimedia.fetch_theme(words[chunk * 4:(chunk + 1) * 4], known, out_dir / f"wm_{theme}_{chunk}",
                                           run_key=run_key, max_clips=2)
        from .archives import fetch_archival
        found += fetch_archival("newsreels", known, out_dir / f"newsreels_{theme}", run_key=run_key, max_clips=2,
                                attempts=6, titles=_terms.source_queries(info, "newsreels", run_key),
                                years=info.get("years") or ())
        found += fetch_europeana(words, known, out_dir / f"eu_{theme}", run_key=run_key, max_clips=2,
                                 allow=info.get("archive_allow") or (), positive=info.get("archive_prompts"),
                                 years=info.get("years") or ())
        if nara.api_key():
            clips, calls = nara.fetch_nara("lana", known, out_dir / f"nara_{theme}", run_key=run_key,
                                           max_clips=PERSONS_PER_THEME, queries=words[:PERSONS_NARA_QUERIES],
                                           positive=info.get("archive_prompts"), allow=info.get("archive_allow"),
                                           years=info.get("years") or ())
            report["nara_calls"] += calls
            found += clips
        added, tried = 0, set()
        for v in found:
            # 6 Dec: the same Commons file came twice (two search chunks) — skipped once, then added
            if added >= PERSONS_PER_THEME or v.id in known or v.id in tried:
                continue
            tried.add(v.id)
            # persons are period footage only: no political title, no film from 1990 on
            if nara._blocked_title(v.title or "", ("persons",)) or re.search(r"(?<![0-9])(199[0-9]|20[0-9]{2})(?![0-9])",
                                                                          v.title or ""):
                print(f"Library persons: refused {v.id} '{(v.title or '')[:60]}' (political / not period)")
                continue
            try:
                dna = shot_analysis.analyze(Path(v.path), clip=clip, references=refs)
                evidence = proof(v)
                if (not evidence["page"] or evidence["licence"] == "unknown" or stylegate.blocked_words(v)
                        or float(dna.get("quality") or 0) < MIN_QUALITY
                        or dna.get("ref_score") is None or float(dna["ref_score"]) < MIN_REF):
                    print(f"Library persons: skipped {v.id} (quality {dna.get('quality')}, ref {dna.get('ref_score')})")
                    continue
                if library.add(data, v, Path(v.path), dna, director="lana", theme=theme, run_id=run_key):
                    known.add(v.id)
                    added += 1
                    print(f"Library persons: + {v.id} '{v.title[:60]}' ({v.source})")
            except Exception as exc:  # one bad clip never stops the build
                print(f"Library persons: {v.id} unavailable: {type(exc).__name__}")
        report["themes"][theme] = added
        report["added"] += added
    if report["nara_calls"]:
        nara.record(report["nara_calls"], os.getenv("GITHUB_RUN_ID"))
    library.save(data)
    print("Library persons done:", report)
    return report


REUNION_PER_RUN = 3          # new reunion clips per theme and run at most
REUNION_NARA_QUERIES = 4     # NARA searches per theme and run (two calls each at most)
REUNION_PROMPTS = ("a family hugging at a joyful reunion", "soldiers greeting their families at a homecoming",
                   "a woman embracing a returning sailor on a pier")


def reunion_targets() -> list[tuple[str, str, dict]]:
    """(director, theme, reunion config) for every theme with a reunion config."""
    from . import directors, themes
    out = []
    for name, doc in directors.load_all().items():
        if doc.get("extends"):  # variants share the base director's shelf
            continue
        for theme in (doc.get("themes") or {}):
            info = themes.get(doc.get("world"), doc.get("variant"), theme) or {}
            cfg = info.get("reunion") or {}
            if cfg.get("archive_queries") or cfg.get("dvids_queries"):
                out.append((name, theme, cfg))
    return out


def _rotated(items: list[str], key: str) -> list[str]:
    import hashlib
    if not items:
        return []
    start = int.from_bytes(hashlib.sha256(key.encode()).digest()[:2], "big") % len(items)
    return items[start:] + items[:start]


def build_reunion(*, out_dir: Path) -> dict:
    """Owner, 10 Dec ("gezielt nach Wiedersehens-Clips für hamptons"): NARA and DVIDS searched
    with the reunion words of each such theme; clips pass the same licence, content, quality
    and look gates as every library clip and go to that theme's shelf."""
    from . import directors, dvids, library, nara, shot_analysis, stylegate, themes
    from .licences import proof
    from .semantic import load_clip, semantic_enabled
    run_key = os.getenv("GITHUB_RUN_ID", "lb")
    targets = reunion_targets()
    report = {"added": 0, "nara_calls": 0, "themes": {}}
    if not targets:
        return report
    data = library.load()
    known = set((data.get("clips") or {}).keys())
    clip = None
    for director, theme, cfg in targets:
        directors.use(director)
        d = directors.get(director) or {}
        info = themes.get(d.get("world"), d.get("variant"), theme) or {}
        allow = list(info.get("archive_allow") or ()) + list(cfg.get("archive_allow") or ())
        words = _rotated([str(w) for w in cfg.get("archive_queries") or ()], f"{run_key}|reunion")
        print(f"Library reunion: {director}/{theme} — {words[:REUNION_NARA_QUERIES]}")
        found = []
        if nara.api_key() and words:
            clips, calls = nara.fetch_nara(director, known, out_dir / f"nara_{theme}", run_key=run_key,
                                           max_clips=REUNION_PER_RUN, queries=words[:REUNION_NARA_QUERIES],
                                           priority=words[:REUNION_NARA_QUERIES], positive=REUNION_PROMPTS,
                                           allow=allow)
            report["nara_calls"] += calls
            found += clips
        if cfg.get("dvids_queries"):
            found += dvids.fetch_dvids(list(cfg["dvids_queries"]), known, out_dir / f"dvids_{theme}",
                                       run_key=run_key, max_clips=REUNION_PER_RUN, allow=allow, allow_family=True)
        added = 0
        if found and clip is None and semantic_enabled():  # the model only loads when there is a clip
            clip = load_clip()
        refs = stylegate.load_neighbors(info.get("references") or d.get("references") or director) if (found and clip) else None
        for v in found:
            if added >= REUNION_PER_RUN or v.id in known:
                continue
            try:
                dna = shot_analysis.analyze(Path(v.path), clip=clip, references=refs)
                evidence = proof(v)
                why = ("licence unclear" if not evidence["page"] or evidence["licence"] == "unknown"
                       else stylegate.blocked_words(v) or None)
                if why is None and float(dna.get("quality") or 0) < MIN_QUALITY:
                    why = "quality too low"
                if why is None and (dna.get("ref_score") is None or float(dna["ref_score"]) < MIN_REF):
                    why = "off the reference look"
                if why:
                    print(f"Library reunion: skipped {v.id} '{(v.title or '')[:50]}' ({why})")
                    continue
                if library.add(data, v, Path(v.path), dna, director=director, theme=theme, run_id=run_key):
                    known.add(v.id)
                    added += 1
                    print(f"Library reunion: + {v.id} '{(v.title or '')[:60]}' ({v.source})")
            except Exception as exc:  # one bad clip never stops the build
                print(f"Library reunion: {v.id} unavailable: {type(exc).__name__}")
        report["themes"][f"{director}/{theme}"] = added
        report["added"] += added
    if report["nara_calls"]:
        nara.record(report["nara_calls"], os.getenv("GITHUB_RUN_ID"))
    if report["added"]:
        library.save(data)
    print("Library reunion done:", report)
    return report


def main() -> int:
    """Owner review, 11 Dec: a failed build must not look green. Exit 1 when the build
    raised, or when sources failed and nothing was added; partial failures are annotated."""
    import atexit
    from . import funnel
    funnel.META["theme"] = os.getenv("CARLECOOL_LIBRARY_TARGET") or "library"
    atexit.register(lambda: funnel.save("library"))
    try:
        report = build() or {}
    except Exception as exc:
        print(f"::error::Library build failed: {type(exc).__name__} {exc}")
        return 1
    errors = list(report.get("errors") or [])
    for e in errors:
        print(f"::warning::Library source failed: {e}")
    if report.get("failed"):
        print(f"::error::Library build failed: {report['failed']}")
        return 1
    if errors and not report.get("added"):
        print("::error::Library build added nothing and sources failed")
        return 1
    return 0



# ---------------------------------------------------------------- archive library (owner, 11 Dec)
# Archive search, cutting and checking cost a Reel run a lot of time; this pass does it between
# the Reels, for every archive source as a regular source (Prelinger with several scenes per
# film, Wikimedia Commons incl. style icons / sports legends, PeerTube, Europeana, NARA).
ARCHIVE_TIME_S = 26 * 60
ARCHIVE_THEMES_PER_RUN = 3
ARCHIVE_PER_THEME = 6
ARCHIVE_SCENES = 3


def archive_targets(data: dict) -> list[tuple[str, str]]:
    """(director, theme) pairs with the fewest usable archive clips first."""
    from . import directors, library, themes
    have = Counter()
    for cid, e in (data.get("clips") or {}).items():
        if e.get("source") in library.ARCHIVE_SOURCES and library.file_for(cid).is_file():
            have[(e.get("director"), e.get("theme"))] += 1
    pairs = [(d, t) for d in (directors.active() or ["lana"]) for t, i in themes.THEMES.get(d, {}).items()
             if i.get("rotation") != "off"]
    run = os.getenv("GITHUB_RUN_ID", "lb")
    return sorted(pairs, key=lambda p: (have[p], _rotated([f"{p[0]}/{p[1]}"], run)))


def build_archive(*, out_dir: Path, clock=None) -> dict:
    import time
    from . import directors, funnel, library, nara, shot_analysis, stylegate, themes, wikimedia
    from . import search_terms as _terms
    from .archives import fetch_archival
    from .europeana import fetch_europeana
    from .licences import proof
    from .peertube import fetch_peertube
    from .semantic import load_clip, semantic_enabled
    clock = clock or time.monotonic
    started = clock()
    run_key = os.getenv("GITHUB_RUN_ID", "lb")
    data = library.load()
    known = set((data.get("clips") or {}).keys())
    clip = load_clip() if semantic_enabled() else None
    report = {"target": "archive", "added": 0, "themes": {}, "nara_calls": 0, "errors": []}
    for director, theme in archive_targets(data)[:ARCHIVE_THEMES_PER_RUN]:
        if clock() - started > ARCHIVE_TIME_S:
            print("Archive library: time budget used — the next run continues")
            break
        directors.use(director)
        d = directors.get(director) or {}
        variant = "night" if director == "night" else None
        info = themes.get(director, variant, theme) or themes.THEMES.get(director, {}).get(theme) or {}
        sports = info.get("people") == "all"
        stylegate.PEOPLE_ALL = sports
        global THEME_RULE
        from . import theme_gate, direction
        THEME_RULE = theme_gate.use_topic(director, theme) if direction.is_v2(director) else None
        if THEME_RULE is not None:
            sports = False  # the theme rule replaces the V1 sports-title check
        words = list(dict.fromkeys(list(info.get("archive_words") or []) + list(info.get("words") or [])))
        extra = themes.legend_words(run_key, 4) if sports else themes.icon_words(theme, run_key, 4)
        refs = stylegate.load_neighbors(info.get("references") or d.get("references") or director) if clip else None
        work = out_dir / f"archive_{director}_{theme}"
        print(f"Archive library: {director}/{theme} — words {words[:6]}, people {extra}")
        # owner review, 11 Dec: every source on its own (one failure never skips the others)
        def prelinger():
            return fetch_archival("lana", known, work / "prelinger", run_key=run_key, max_clips=ARCHIVE_PER_THEME,
                                  attempts=10, scenes=ARCHIVE_SCENES,
                                  titles=_terms.source_queries(info, "prelinger_titles", run_key,
                                                               info.get("prelinger_titles", ())),
                                  positive=info.get("archive_prompts") or (),
                                  negative=info.get("scene_reject", ()), years=info.get("years") or ())

        def commons_people():
            return wikimedia.fetch_theme(extra, known, work / "wm_people", night=director == "night",
                                         run_key=run_key, max_clips=2, people=True) if extra else []

        def ia_people():  # owner, 11 Dec: films about the icons / legends in all IA collections
            return fetch_archival("people", known, work / "ia_people", run_key=run_key, max_clips=2,
                                  attempts=6, scenes=2, titles=extra) if extra else []

        def commons():
            return wikimedia.fetch_theme(_terms.source_queries(info, "wikimedia", run_key, words) or words,
                                         known, work / "wm", night=director == "night", run_key=run_key, max_clips=3)

        def peertube():
            return fetch_peertube(_terms.source_queries(info, "peertube", run_key, words) or words, known,
                                  work / "pt", world=director, run_key=run_key, max_clips=2)

        def europeana():
            return fetch_europeana(words, known, work / "eu", run_key=run_key, max_clips=2,
                                   allow=info.get("archive_allow") or (), positive=info.get("archive_prompts"),
                                   years=info.get("years") or ())

        def national_archives():
            if not nara.api_key():
                return []
            clips, calls = nara.fetch_nara(director, known, work / "nara", run_key=run_key, max_clips=2,
                                           queries=words[:2], positive=info.get("archive_prompts"),
                                           allow=info.get("archive_allow"), years=info.get("years") or ())
            report["nara_calls"] += calls
            return clips

        def dvids_peaceful():  # owner, 11 Dec: DVIDS scenes without combat, weapons or casualties
            from . import dvids
            sport_words = ("basketball game", "football game", "softball game", "boxing", "marathon",
                           "track meet", "volleyball", "rugby", "tennis", "fun run")
            calm_words = ("sunset", "beach", "ocean", "band concert", "fourth of july", "fireworks")
            qs = list(info.get("dvids_words") or (sport_words if sports else calm_words))
            return dvids.fetch_dvids(qs, known, work / "dvids", run_key=run_key, max_clips=2, peaceful=True)

        per_source: dict[str, list] = {}
        for name, fetch in (("prelinger", prelinger), ("wikimedia_people", commons_people), ("internet_archive_people", ia_people), ("wikimedia", commons),
                            ("peertube", peertube), ("europeana", europeana), ("nara", national_archives),
                            ("dvids", dvids_peaceful)):
            if clock() - started > ARCHIVE_TIME_S:
                break
            try:
                per_source[name] = list(fetch() or [])
            except Exception as exc:
                report["errors"].append(f"{director}/{theme} {name}: {type(exc).__name__}")
                print(f"Archive library: {name} failed: {type(exc).__name__} {exc}")
        # round robin over the sources: no source fills all slots before the next one is reached
        found = []
        lists = [list(v) for v in per_source.values() if v]
        while any(lists):
            for lst in lists:
                if lst:
                    found.append(lst.pop(0))
        added, tried = 0, set()
        for v in found:
            if added >= ARCHIVE_PER_THEME or v.id in known or v.id in tried:
                continue
            tried.add(v.id)
            if sports and not themes.sports_title_ok(v.title, v.query or ""):
                funnel.note(v, "scene_failed")
                continue
            try:
                dna = shot_analysis.analyze(Path(v.path), clip=clip, references=refs)
                evidence = proof(v)
                if not evidence["page"] or evidence["licence"] == "unknown":
                    funnel.note(v, "licence_excluded")
                    continue
                if stylegate.blocked_words(v) or off_theme(v):
                    funnel.note(v, "content_excluded")
                    continue
                if float(dna.get("quality") or 0) < MIN_QUALITY or not ref_ok(dna, refs):
                    funnel.note(v, "quality_failed")
                    print(f"Archive library: skipped {v.id} (quality {dna.get('quality')}, ref {dna.get('ref_score')})")
                    continue
                if library.add(data, v, Path(v.path), dna, director=director, theme=theme, run_id=run_key):
                    known.add(v.id)
                    added += 1
                    print(f"Archive library: + {v.id} '{(v.title or '')[:60]}' ({v.source})")
            except Exception as exc:
                funnel.note(v, "download_errors")
                print(f"Archive library: {v.id} unavailable: {type(exc).__name__}")
        report["themes"][f"{director}/{theme}"] = added
        report["added"] += added
    stylegate.PEOPLE_ALL = False
    THEME_RULE = None
    if report["nara_calls"]:
        nara.record(report["nara_calls"], os.getenv("GITHUB_RUN_ID"))
    library.save(data)
    print("Archive library done:", report)
    return report


if __name__ == "__main__":
    raise SystemExit(main())
