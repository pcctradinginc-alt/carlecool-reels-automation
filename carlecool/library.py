"""CarleCool Footage Library (owner's plan, package B, 27 Nov): "Hochwertige, vorab geprüfte
Aufnahmen katalogisieren und wiederverwendbar machen — die Bibliothek wächst mit jeder
Produktion."

Every clip that passed the gates of a Reel (content block lists, style gate, de-dupe) is
stored with its Shot DNA (shot_analysis.py), its licence proof and the director / theme it
was found for:

* the catalogue — data/footage-library.json in the repository (metadata only, no media,
  no signed download URLs);
* the files — the clip's best window (H.264, CRF 16) in footage-cache/, kept between runs
  by the GitHub Actions cache (free, up to 10 GB per repository; pruned to MAX_FILES).

The next Reels of the same director take their best-matching library clips first: proven
material, no Coverr request (a reused file is not a new download), so each run can pick
from a growing pool instead of the ~17 fresh search hits of the day. Explicit owner blocks and recent clips are skipped; whole-Reel feedback only adjusts ranking.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess

PATH = Path("data/footage-library.json")
CACHE = Path(os.getenv("CARLECOOL_LIBRARY_DIR", "footage-cache"))
from .budgets import LIBRARY_FILES as MAX_FILES  # ~10–15 MB each → well inside the free Actions cache
MEMORY_REELS = 6
CATALOG_TARGET = 3000
LIBRARY_SHARE = 0.5        # at most half of a Reel's stock clips come from the library
PRIVATE_SHARE = 1.0        # owner, 26 Dec: own scenes may fill every slot, stock only fills up what is missing (22 Dec: 0.8)
LOW_OWN = 0.6              # fewer free scenes of the owner than this share of the wanted ones: say so in the mail
PER_FILM = 2               # scenes of one original film per Reel (main.MAX_PER_MOTIF)
MIN_QUALITY = 0.35         # shot_analysis quality of the kept window
FIELDS = ("id", "source", "title", "query", "page_url", "licence", "licence_url", "creator_name",
          "creator_url", "width", "height", "sport_session")


def enabled() -> bool:
    return os.getenv("CARLECOOL_LIBRARY", "on").strip().lower() not in ("off", "false", "0", "no")


def load(path: Path | None = None) -> dict:
    path = path or PATH  # resolved at call time (tests / tools may point PATH elsewhere)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) and isinstance(data.get("clips"), dict) else {"version": 1, "clips": {}}
    except (OSError, ValueError):
        return {"version": 1, "clips": {}}


def save(data: dict, path: Path | None = None) -> None:
    path = path or PATH
    # Private entries live only in the per-run overlay, never in the public JSON.
    if "clips" in data:
        data = dict(data, clips={k: v for k, v in data["clips"].items() if not v.get("private_scene")})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def shelf(director: str | None) -> str | None:
    """Library shelf of a director: a variant (\"library\": \"lana\", e.g. LANA GOODVIBES) shares
    its parent's stock instead of starting empty."""
    from . import directors
    return (directors.get(director) or {}).get("library") or director


def file_for(clip_id: str) -> Path:
    if str(clip_id).startswith("scene-"):
        from .scene_store import ID, local
        if ID.fullmatch(str(clip_id)):
            return local(str(clip_id))
    safe = "".join(ch for ch in str(clip_id) if ch.isalnum() or ch in "-_.")[:120]
    return CACHE / f"{safe}.mp4"


def add(data: dict, video, path: Path, dna: dict, *, director: str | None, theme: str | None,
        run_id: str | None) -> bool:
    """Catalogue one clip (already cut to its best window) and keep its file in the cache."""
    from .human_moments import is_family
    if is_family(video.id) or getattr(video, "source", "") in ("owned", "ai") or not dna:
        return False
    if dna.get("quality") is not None and float(dna["quality"]) < MIN_QUALITY:
        return False
    clips = data.setdefault("clips", {})
    entry = clips.get(str(video.id)) or {"added": _now(), "runs": []}
    entry.update({k: getattr(video, k) for k in FIELDS if getattr(video, k, None) not in (None, "")})
    from .licences import proof
    evidence = proof(video)
    entry["licence"] = evidence["licence"]
    entry["licence_url"] = evidence["licence_url"]
    entry["page_url"] = evidence["page"]
    entry["checked_at"] = _now()
    entry.update(director=shelf(director), theme=theme,
                 dna={k: v for k, v in dna.items() if k not in ("best_start", "best_length", "duration")},
                 seconds=dna.get("best_length") or dna.get("duration"))
    # owner, 11 Dec: enough to fetch the clip again when its cached file is gone
    if getattr(video, "url", None):
        entry["source_url"] = str(video.url)
    if dna.get("best_start") is not None:
        entry["window"] = [round(float(dna["best_start"]), 2), round(float(dna.get("best_length") or 0), 2)]
    if getattr(video, "offset", 0):
        entry["film_offset"] = round(float(video.offset), 2)
    if getattr(video, "source", "") in ARCHIVE_SOURCES:
        entry["keep"] = True  # rare archive footage stays in the cache (prune)
    if run_id and run_id not in entry["runs"]:
        entry["runs"] = (entry["runs"] + [str(run_id)])[-20:]
    entry["last_used"] = _now()
    clips[str(video.id)] = entry
    target = file_for(video.id)
    if not target.is_file():
        try:
            CACHE.mkdir(parents=True, exist_ok=True)
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(path), "-an", "-c:v", "libx264",
                            "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p", str(target)],
                           check=True, capture_output=True, timeout=300)
        except (OSError, subprocess.SubprocessError) as exc:
            print("Library: file not cached:", video.id, type(exc).__name__)
            target.unlink(missing_ok=True)
    return True


def record_usage(data: dict, clip_id: str, row: dict) -> bool:
    """V2: what the final edit did with a catalogued clip (director, theme, screen time,
    position, opening / payoff, later owner verdict)."""
    entry = (data.get("clips") or {}).get(str(clip_id))
    if entry is None:
        return False
    usage = [u for u in entry.get("usage") or [] if u.get("run") != row.get("run")]
    entry["usage"] = (usage + [row])[-30:]
    return True


def to_video(entry: dict):
    from .video import Video
    path = file_for(entry["id"])
    kw = {k: entry.get(k) for k in FIELDS if k in entry and k not in ("id", "source")}
    kw = {k: v for k, v in kw.items() if v is not None}
    width, height = int(entry.get("width") or 0), int(entry.get("height") or 0)
    scene = tuple(str(k) for k in ((entry.get("catalog") or {}).get("keywords") or ()))
    proof = (entry.get("provenance") or {}) if entry.get("private_scene") is True else {}
    from . import owner_footage
    return Video(str(entry["id"]), str(entry.get("source") or "coverr"), path=str(path),
                 vertical=height > width > 0, duration=float(entry.get("seconds") or 0),
                 owner_selected=owner_footage.selected(proof.get("rights"), proof.get("licence")), scene_keywords=scene, **kw)


# Owner, 10 Dec (run 48553209896): sports themes take only library clips catalogued
# under the same theme — clips of other themes failed the sports scene check and the
# Reel fell below five usable clips.
SAME_THEME_ONLY = False


def v2_fit(entry: dict, director: str, theme: str | None, plan: dict | None, rule: dict | None,
           uses: int | None = None) -> dict:
    """Creative Director System V2: suitability of one catalogued clip for a director and theme,
    computed from the stored Shot DNA and title (no new download) and kept in the entry under
    director_fit[director] — one clip can serve several directors."""
    from . import director_scoring, theme_gate
    from .video import Video
    title, query = str(entry.get("title") or ""), str(entry.get("query") or "")
    reason = theme_gate.topic_reason(title, query, rule) if rule else None
    video = Video(str(entry.get("id") or ""), str(entry.get("source") or "coverr"), title=title)
    from . import direction
    _, result, _ = director_scoring.rated(direction.profile(director).get("scoring") or {}, video, entry.get("dna") or {},
                                          plan or {"director": director},
                                          topic_strength=theme_gate.topic_strength(title, query, rule) if rule else None,
                                          uses=uses if uses is not None else len(entry.get("runs") or []))
    fit = {"score": result["score"], "bar": result["bar"], "coverage": result["coverage"], "parts": result["parts"],
           "version": direction.version(director), "at": _now()}
    themes_ok = dict(((entry.get("director_fit") or {}).get(director) or {}).get("themes") or {})
    if theme:
        themes_ok[theme] = reason is None
        fit["themes"] = themes_ok
        if reason:
            fit.setdefault("rejected", {})[theme] = reason
    entry.setdefault("director_fit", {})[director] = fit
    return fit


def below_floor(fit: dict, plan: dict | None) -> bool:
    """Is a measured part of the fit under the director's quality floor?"""
    parts = fit.get("parts") or {}
    return any(parts.get(k) is not None and parts[k] < float(v)
               for k, v in ((plan or {}).get("quality_floor") or {}).items())


def refused(entry: dict, director: str, theme: str | None, plan: dict | None) -> str | None:
    """Why candidates() would refuse this clip, from the catalogue alone (no file needed)."""
    from . import direction, theme_gate
    from .stylegate import blocked_words, flag_mismatch
    video = to_video(entry)
    if blocked_words(video):
        return "blocked_content"
    if flag_mismatch(video):
        return "flag_mismatch"
    if direction.is_v2(director):
        rule = theme_gate.topic_rule(director, theme)
        if rule and theme_gate.topic_reason(str(entry.get("title") or ""), str(entry.get("query") or ""), rule):
            return "off_theme"
        if below_floor(v2_fit(dict(entry), director, theme, plan, rule), plan):
            return "below_director_floor"
    return None


def candidates(data: dict, *, director: str | None, theme: str | None, exclude: set[str],
               limit: int, diagnostics: dict | None = None, plan: dict | None = None,
               used_at: dict | None = None, prefer: set[str] = frozenset()) -> list:
    """Best library clips for this Reel (file present, not excluded, not blocked / discarded).

    V2 directors read the WHOLE library (old LANA / NIGHT shelves included): a clip qualifies
    by the binding theme membership of its title / query, and is ranked by its director fit.
    `prefer` (with `used_at`): clips the owner kept in a "replace" revision come before the ones shown longest ago."""
    from collections import Counter
    counts = Counter(total=len(data.get("clips") or {}))
    def finish(result):
        counts["selected"] = len(result)
        if diagnostics is not None:
            diagnostics.update(counts)
        print("Library filters: " + json.dumps(dict(counts), sort_keys=True))
        return result
    if not enabled() or limit <= 0:
        counts["disabled_or_zero_limit"] = counts["total"]
        return finish([])
    from .stylegate import blocked_words, flag_mismatch
    from . import decisions, quarantine
    clip_scores, motif_scores = decisions.scores()
    from . import replaced, score_audit
    # weaknesses learned from exchanged clips: only when they were proven on later exchanges
    floors = {s: replaced.learned_floors() if score_audit.decides("clips", "learned_traits", s) else {}
              for s in ("stock", "private")}
    pool = []
    entries = data.get("clips") or {}
    creators = Counter(e.get("creator_name") for e in entries.values()
                       if e.get("creator_name") and not e.get("private_scene"))      # there it is a credit, no series
    from . import direction, theme_gate
    v2 = direction.is_v2(director)
    rule = theme_gate.topic_rule(director, theme) if v2 else None
    for cid, e in entries.items():
        if v2:
            if rule and theme_gate.topic_reason(str(e.get("title") or ""), str(e.get("query") or ""), rule):
                counts["off_theme"] += 1
                continue
        elif e.get("director") != shelf(director):
            counts["other_director"] += 1
            continue
        if SAME_THEME_ONLY and theme and not v2 and e.get("theme") != theme:
            counts["other_theme"] += 1
            continue
        if cid in exclude:
            counts["recent_or_history"] += 1
            continue
        if not file_for(cid).is_file():
            counts["missing_cache"] += 1
            from . import funnel
            funnel.note(e.get("source") or funnel.source_of(cid), "missing_cache")
            continue
        video = to_video(dict(e, id=cid))
        # 4 Dec: clips with unclear rights or a broken cached file never reach a Reel
        issue = (quarantine.rights_issue(video) or quarantine.file_issue(file_for(cid))) if quarantine.enabled() else None
        if issue:
            counts["quarantined"] += 1
            quarantine.note(cid, issue, video.source)
            continue
        if blocked_words(video):
            counts["blocked_content"] += 1
            continue
        if flag_mismatch(video):
            counts["flag_mismatch"] += 1
            continue
        dna = e.get("dna") or {}
        if v2:
            fit = v2_fit(dict(e, id=cid), director, theme, plan, rule)
            e.setdefault("director_fit", {})[director] = fit  # persisted with the catalogue
            if below_floor(fit, plan):
                counts["below_director_floor"] += 1
                continue
            score = float(fit["score"] if fit["score"] is not None else 0.5)
        else:
            score = float(dna.get("ref_score") or 0) + 0.5 * float(dna.get("quality") or 0)
            score += 0.05 if theme and e.get("theme") == theme else 0.0
        score += COMMONS_BONUS if e.get("source") == "wikimedia" else 0.0  # owner, 11 Dec: use Commons
        score += decisions.adjustment(video, clip_scores, motif_scores)
        score -= replaced.trait_penalty(dna, floors[score_audit.source_of([cid])])
        if clip_scores.get(cid, 0) < 0:
            counts["negative_feedback_ranked_not_banned"] += 1
        score += 0.02 * max(0, min(3, creators.get(e.get("creator_name"), 0) - 1))  # Phase 2: clips of the same producer / series fit together
        pool.append((score, video))
    pool.sort(key=lambda x: -x[0])
    from .scene_store import rotate_sources, source_of
    if used_at and any(source_of(entries[v.id]) for _, v in pool):
        ranked = {v.id: (score, v) for score, v in pool}
        ordered = rotate_sources([(v.id, entries[v.id]) for _, v in pool], used_at, prefer, ())
        pool = [ranked[cid] for cid, _ in ordered]
    # one clip per search motif first (variety), then the rest by score
    counts["eligible"] = len(pool)
    chosen, motifs, deferred = [], set(), []
    for score, v in pool:
        motif = source_of(entries.get(v.id, {})) or v.query
        if motif and motif in motifs:
            deferred.append(v)
            counts["motif_deferred"] += 1
            continue
        chosen.append(v)
        motifs.add(motif)
    return finish((chosen + deferred)[:limit])


def private_first(pool: list, entries: dict, limit: int, private_limit: int, director: str | None = None) -> list:
    """Private scenes first (at most PER_FILM per film, `private_limit` in all); the other
    library clips only fill up to `limit`: archives in the owner's order (source_order), then good
    stock, weak stock only at the very end. The order inside every group is kept."""
    from collections import Counter
    from .scene_store import source_of
    films: Counter = Counter()
    private, other = [], []
    for v in pool:
        entry = entries.get(v.id) or {}
        if entry.get("private_scene") is not True:
            other.append(v)
            continue
        film = source_of(entry)
        if film and films[film] >= PER_FILM:
            continue
        films[film] += 1
        private.append(v)
    from . import scene_store, sync_v4
    if sync_v4.enabled() and private:   # hits for the accents, calm clips for the breaks
        by_id = {v.id: v for v in private}
        private = [by_id[c] for c in scene_store.beat_mix(by_id, private_limit, scene_store.motion())]
    private = private[:private_limit]
    from . import source_order
    other.sort(key=lambda v: (source_order.rank(v), source_order.is_stock(v)
                              and not source_order.good_entry(entries.get(v.id) or {}, director)))
    return private + other[:max(0, limit - len(private))]


def candidates_fresh_first(data: dict, *, director: str | None, theme: str | None, exclude: set[str],
                           locked: set[str], used_at: dict[str, str], limit: int,
                           diagnostics: dict | None = None, prefer: set[str] = frozenset(),
                           plan: dict | None = None, private_limit: int = 0) -> list:
    """Owner, 22 Dec: private scenes go first and may fill `private_limit` slots (more than the
    `limit` of the other library clips), but only while they are not locked: a small theme gets
    fewer private scenes, never the same ones again.
    Owner, 6 Dec (too many repeats): library clips from the locked days only fill up
    what unlocked clips cannot, and then the clip used longest ago comes first.
    `prefer`: clips the owner kept in a "replace" revision come first (lock does not apply)."""
    from .history import oldest_first
    reachable = os.getenv("CARLECOOL_PRIVATE_SCENES") == "on"
    if reachable:
        from .scene_store import hydrate
        try:
            hydrate(data, director, theme, exclude, prefer, locked, max(limit, private_limit), used_at=used_at, plan=plan)
        except Exception as exc:
            print("::warning::Private scene selection failed:", type(exc).__name__)
            from .scene_store import report_failure
            report_failure(exc)
            reachable = False
    if prefer:
        pool = candidates(data, director=director, theme=theme, exclude=set(exclude) - set(prefer),
                          limit=max(limit * 4, 40), plan=plan)
        kept = [v for v in pool if v.id in prefer][:limit]
        print(f"Library: {len(kept)} of {len(prefer)} kept clips of the previous version available")
        rest = candidates_fresh_first(data, director=director, theme=theme,
                                      exclude=set(exclude) | {v.id for v in kept}, locked=locked,
                                      used_at=used_at, limit=limit - len(kept), diagnostics=diagnostics,
                                      plan=plan, private_limit=max(0, private_limit - len(kept)))
        return kept + rest
    fresh = candidates(data, director=director, theme=theme, exclude=set(exclude) | set(locked),
                       limit=len(data.get("clips") or {}) if private_limit else limit,
                       diagnostics=diagnostics, plan=plan, used_at=used_at)
    if private_limit:
        fresh = private_first(fresh, data["clips"], limit, private_limit, director)
        own = sum((data["clips"].get(v.id) or {}).get("private_scene") is True for v in fresh)
        if reachable and own < private_limit * LOW_OWN:     # owner, 26 Dec: "sag, wenn irgendwo Material eng ist"
            from .health import note
            note("Eigenes Material", f"knapp für {(theme or '?').replace('_', ' ')}: {own} freie Szenen, "
                 f"gewünscht sind {private_limit}. Den Rest füllen freie Archive, danach gutes Stockmaterial")
        if diagnostics is not None:
            diagnostics["selected"] = len(fresh)
    if len(fresh) >= limit or not locked:
        return fresh
    reserve = candidates(data, director=director, theme=theme,
                         exclude=set(exclude) | {v.id for v in fresh}, limit=max(limit * 4, 20), plan=plan)
    if private_limit:       # owner, 26 Dec: a stock clip is not shown again soon unless it is really good
        from .source_order import good_entry, is_stock
        reserve = [v for v in reserve if not is_stock(v) or good_entry(data["clips"].get(v.id) or {}, director)]
    picked = oldest_first(reserve, used_at)[:limit - len(fresh)]
    if diagnostics is not None:  # audit, 13 Dec: "3 eligible, 4 used" = 3 unlocked + 1 locked reserve
        diagnostics["reserve_locked"] = len(picked)
    print(f"Library clip lock: {len(fresh)} unlocked clips, {len(picked)} locked ones as reserve (oldest use first)")
    return fresh + picked


# A new theme joins the daily rotation only with usable stock (owner plan, 6 Dec):
# 12 selectable clips from at least 6 original videos, spread over at least 4 motifs.
READY = {"usable": 12, "origins": 6, "motifs": 4}


def theme_stock(data: dict, director: str | None, theme: str | None) -> dict:
    """What a theme really has: catalogued, file in the cache, passing the block / licence
    filters ("usable"), from how many original videos and search motifs.
    V2 directors: every catalogued clip whose title / query belongs to the theme counts."""
    from .stylegate import blocked_words
    from . import direction, theme_gate
    rule = theme_gate.topic_rule(director, theme) if direction.is_v2(director) else None
    out = {"catalogued": 0, "missing_cache": 0, "blocked": 0, "licence_unknown": 0, "usable": 0}
    origins, motifs = set(), set()
    for cid, e in (data.get("clips") or {}).items():
        if rule is not None:
            if theme_gate.topic_reason(str(e.get("title") or ""), str(e.get("query") or ""), rule):
                continue
        elif e.get("director") != shelf(director) or e.get("theme") != theme:
            continue
        out["catalogued"] += 1
        if not file_for(cid).is_file():
            out["missing_cache"] += 1
        elif blocked_words(to_video(dict(e, id=cid))):
            out["blocked"] += 1
        elif str(e.get("licence") or "unknown") == "unknown":
            out["licence_unknown"] += 1
        else:
            out["usable"] += 1
            origins.add(str(e.get("page_url") or e.get("creator_name") or cid).split("#")[0])
            motifs.add(str(e.get("query") or "").lower())
    out["origins"], out["motifs"] = len(origins), len(motifs - {""})
    out["ready"] = all(out[k] >= v for k, v in READY.items())
    return out


def cache_inventory(data: dict) -> dict:
    """Catalogue entries and local files are distinct, including after cache eviction."""
    ids = set(data.get("clips") or {})
    resident = {cid for cid in ids if file_for(cid).is_file()}
    return {"catalogued": len(ids), "resident": len(resident), "missing": len(ids - resident),
            "target": CATALOG_TARGET, "missing_ids": ids - resident}


ARCHIVE_SOURCES = ("prelinger", "nara", "wikimedia", "openverse", "europeana", "peertube", "dvids", "nasa", "jfk")
KEEP_EXTRA = 80   # owner, 11 Dec: valuable archive / published clips beyond MAX_FILES


COMMONS_BONUS = 0.04


def valuable(entry: dict, clip_scores: dict | None = None) -> bool:
    """Archive footage and clips of published Reels are kept for good."""
    return bool(entry.get("keep")) or (clip_scores or {}).get(str(entry.get("id")), 0) > 0


def prune(data: dict) -> int:
    """Keep the MAX_FILES most recently used files plus up to KEEP_EXTRA valuable ones
    (archive footage, clips of published Reels); the catalogue entries stay."""
    if not CACHE.is_dir():
        return 0
    try:
        from . import decisions
        scores = decisions.scores()[0]
    except Exception:
        scores = {}
    clips = data.get("clips", {})
    files = sorted(CACHE.glob("*.mp4"), key=lambda p: (clips.get(p.stem, {}).get("last_used") or "",
                                                       p.stat().st_mtime), reverse=True)
    keep = [p for p in files if valuable(dict(clips.get(p.stem, {}), id=p.stem), scores)][:MAX_FILES + KEEP_EXTRA]
    rest = [p for p in files if p not in keep]
    files = keep + rest
    removed = 0
    for p in files[max(MAX_FILES, len(keep)):]:
        p.unlink(missing_ok=True)
        removed += 1
    return removed


# ---------------------------------------------------------------- durable copies (owner review, 11 Dec)
# The Actions cache can evict files. Valuable archive clips are also attached to the GitHub
# release KEEP_RELEASE. The repository is public, so only PUBLIC-DOMAIN / CC0 material is
# stored there (re-sharing is allowed); stock (Pixabay/Coverr licences forbid
# redistributing the files) and CC BY clips are never uploaded.
KEEP_RELEASE = "footage-keep"
PERSIST_PER_RUN = 20


def shareable(entry: dict) -> bool:
    lic = f"{entry.get('licence') or ''} {entry.get('licence_url') or ''}".lower()
    return (entry.get("source") in ARCHIVE_SOURCES
            and any(k in lic for k in ("public domain", "publicdomain", "cc0", "not copyrighted")))


def _gh(*args, timeout: int = 300) -> subprocess.CompletedProcess:
    return subprocess.run(["gh", *args], capture_output=True, text=True, timeout=timeout)


def persist_valuable(data: dict, limit: int = PERSIST_PER_RUN) -> int:
    """Upload valuable, shareable clips that have no durable copy yet; returns the count."""
    if os.getenv("GITHUB_ACTIONS") != "true":
        return 0
    repo = os.getenv("GITHUB_REPOSITORY", "")
    if _gh("release", "view", KEEP_RELEASE, "--repo", repo).returncode != 0:
        made = _gh("release", "create", KEEP_RELEASE, "--repo", repo, "--title", "Footage library: durable copies",
                   "--notes", "Public-domain / CC0 archive clips of the footage library (licences: data/footage-library.json).")
        if made.returncode != 0:
            print("Library: durable release unavailable:", made.stderr[:200])
            return 0
    n = 0
    for cid, e in (data.get("clips") or {}).items():
        if n >= limit:
            break
        f = file_for(cid)
        if e.get("release_asset") or not f.is_file() or not valuable(dict(e, id=cid)) or not shareable(e):
            continue
        up = _gh("release", "upload", KEEP_RELEASE, str(f), "--repo", repo, "--clobber")
        if up.returncode == 0:
            e["release_asset"] = f.name
            n += 1
        else:
            print(f"Library: durable copy of {cid} failed:", up.stderr[:160])
    if n:
        print(f"Library: {n} clips stored durably (release {KEEP_RELEASE})")
    return n


def restore_durable(cid: str, entry: dict) -> bool:
    """Fetch a lost file from the durable release copy."""
    if not entry.get("release_asset") or os.getenv("GITHUB_ACTIONS") != "true":
        return False
    CACHE.mkdir(parents=True, exist_ok=True)
    r = _gh("release", "download", KEEP_RELEASE, "--repo", os.getenv("GITHUB_REPOSITORY", ""),
            "--pattern", entry["release_asset"], "--dir", str(CACHE), "--clobber")
    return r.returncode == 0 and file_for(cid).is_file()


REFETCH_SOURCES = ("pixabay", "coverr", "wikimedia", "prelinger")


def refetch_missing(data: dict, *, limit: int = 12, deadline: float | None = None, clip=None) -> dict:
    """Owner, 11 Dec: fetch catalogued clips whose cached file is gone again — already
    checked, good material. Most valuable first (published, archive, quality)."""
    import time
    from . import funnel, quarantine
    from .stylegate import blocked_clips
    try:
        from . import decisions
        scores = decisions.scores()[0]
    except Exception:
        scores = {}
    blocked = set(blocked_clips())
    report = {"tried": 0, "refetched": 0, "skipped_no_source": 0, "errors": 0}
    missing = [(cid, e) for cid, e in (data.get("clips") or {}).items()
               if not file_for(cid).is_file() and cid not in blocked
               and (e.get("source") in REFETCH_SOURCES + ("upload",) or e.get("release_asset"))]
    missing.sort(key=lambda ce: (-scores.get(ce[0], 0), not ce[1].get("keep"),
                                 -float((ce[1].get("dna") or {}).get("quality") or 0)))
    work = CACHE.parent / "refetch"
    for cid, e in missing:
        if report["refetched"] >= limit or (deadline and time.monotonic() > deadline):
            break
        src = e.get("source")
        if src == "upload":  # owner's uploads: cut again from the release original
            from .owner_footage import restore
            if restore(cid, e):
                report["refetched"] += 1
                funnel.note(src, "refetched")
            else:
                report["skipped_no_source"] += 1
            continue
        if restore_durable(cid, e):
            report["refetched"] += 1
            funnel.note(src, "refetched")
            print(f"Library: restored {cid} from the durable copy")
            continue
        win = list(e.get("window") or [])[:2]
        start, length = (win + [None, None])[:2]
        if src == "prelinger" and (e.get("window") is None or "film_offset" not in e):
            report["skipped_no_source"] += 1
            continue
        if src != "prelinger" and not e.get("source_url"):
            report["skipped_no_source"] += 1
            continue
        report["tried"] += 1
        try:
            work.mkdir(parents=True, exist_ok=True)
            raw = work / f"{file_for(cid).stem}_raw.mp4"
            seconds = float(length or e.get("seconds") or 6)
            if src == "prelinger":
                from .archives import cut_segment, prelinger_media
                ident = str(e.get("page_url") or "").rstrip("/").rsplit("/", 1)[-1] or cid[3:]
                url, _d = prelinger_media({"identifier": ident})
                cut_segment(url, float(e["film_offset"]) + float(start), raw, seconds)
                start = 0.0
            else:
                from .video import download_video
                download_video(str(e["source_url"]), raw)
            issue = quarantine.file_issue(raw) if quarantine.enabled() else None
            if issue:
                raise ValueError(issue)
            if start is None:  # older entries: find the best window again
                from .shot_analysis import analyze
                dna = analyze(raw, clip=clip)
                start, seconds = float(dna.get("best_start") or 0), float(dna.get("best_length") or seconds)
                e["window"] = [round(start, 2), round(seconds, 2)]
            CACHE.mkdir(parents=True, exist_ok=True)
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{float(start):.2f}", "-i", str(raw),
                            "-t", f"{seconds:.2f}", "-an", "-c:v", "libx264", "-preset", "medium", "-crf", "16",
                            "-pix_fmt", "yuv420p", str(file_for(cid))], check=True, capture_output=True, timeout=300)
            raw.unlink(missing_ok=True)
            report["refetched"] += 1
            funnel.note(src, "refetched")
            print(f"Library: fetched again {cid} ({src})")
        except Exception as exc:  # one lost source never stops the build
            report["errors"] += 1
            funnel.note(src, "download_errors")
            file_for(cid).unlink(missing_ok=True)
            print(f"Library: {cid} could not be fetched again: {type(exc).__name__}")
    print("Library refetch:", report)
    return report


def merge(remote: dict, local: dict) -> dict:
    if not isinstance(remote, dict) or not isinstance(remote.get("clips"), dict):
        raise ValueError("Invalid remote footage catalogue")
    clips = dict(remote["clips"])
    for cid, e in (local.get("clips") or {}).items():
        old = clips.get(cid) or {}
        runs = list(dict.fromkeys((old.get("runs") or []) + (e.get("runs") or [])))[-20:]
        latest = e if str(e.get("last_used") or "") >= str(old.get("last_used") or "") else old
        merged = {**old, **e, **latest, "runs": runs}
        # V2: director suitability and usage rows of both sides survive (newest per key)
        fits = dict(old.get("director_fit") or {})
        for name, fit in (e.get("director_fit") or {}).items():
            if str(fit.get("at") or "") >= str((fits.get(name) or {}).get("at") or ""):
                fits[name] = fit
        if fits:
            merged["director_fit"] = fits
        usage = {str(u.get("run")): u for u in (old.get("usage") or []) + (e.get("usage") or [])}
        if usage:
            merged["usage"] = list(usage.values())[-30:]
        clips[cid] = merged
    return {"version": 1, "clips": clips}


def main() -> int:
    """`python -m carlecool.library` (workflow, always): prune the cache, commit the catalogue."""
    data = load()
    removed = prune(data)
    if removed:
        print(f"Library: {removed} old files removed from the cache")
    if not PATH.is_file() or os.getenv("GITHUB_ACTIONS") != "true":
        print("Library: nothing to record")
        return 0
    try:
        import base64
        from .performance import commit_json
        from .review import github_request
        try:
            item = github_request("GET", f"contents/{PATH.as_posix()}?ref=main")
            remote = json.loads(_contents_bytes(item).decode("utf-8"))
        except Exception as exc:
            # 1 Dec: an unreadable remote catalogue was treated as empty and main was
            # overwritten with this run's clips only (198 → 7). Never again: no commit.
            status = getattr(getattr(exc, "response", None), "status_code", None)
            print("Library: main catalogue unreadable, nothing committed:", type(exc).__name__, status or "")
            return 1
        try:  # owner review, 11 Dec: durable copies of valuable public-domain clips
            persist_valuable(data)
        except Exception as exc:
            print("Library: durable copies skipped:", type(exc).__name__)
        merged = merge(remote, data)
        if len(merged.get("clips", {})) < len((remote or {}).get("clips", {})):
            print("Library: merge would shrink the catalogue, nothing committed")
            return 1
        save(merged)
        commit_json(PATH, "library: catalogue clips of this run [skip ci]", merge_remote=merge)
        try:  # fingerprints of replaced clips that were catalogued only now (replaced.py)
            from . import replaced
            if replaced.backfill():
                commit_json(replaced.file_now(), "replaced: fingerprints of replaced clips [skip ci]",
                            merge_remote=replaced.merge)
        except Exception as exc:
            from .health import note
            note("library", "replaced-clip fingerprints not stored", "warn", exc)
        print(f"Library recorded: {len(load().get('clips', {}))} clips catalogued")
    except Exception as exc:  # never fail the run for bookkeeping
        from .health import note
        note("library", "catalogue not stored", "error", exc)
        return 1
    return 0


def _contents_bytes(item, **kw):  # >1 MB files (review.contents_bytes)
    from .review import contents_bytes
    return contents_bytes(item, **kw)

if __name__ == "__main__":
    raise SystemExit(main())
