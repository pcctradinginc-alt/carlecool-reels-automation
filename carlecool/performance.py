"""Performance learning from REAL platform numbers (Zernio analytics).

1. Collect (daily workflow `performance.yml`): for every Reel published via Zernio
   (data/state.json → provider_post_id) the post metrics are fetched at three
   checkpoints — 2, 7 and 28 days after publishing — with GET /v1/analytics?postId=…
   and stored in data/performance.json (views, shares, saves, comments, likes, average
   watch time, completion rate, replays — whatever the platform returns).
2. Score (owner goal 25 Nov: maximum views for song promotion): per post and platform,
   five parts, each relative to the median of the owner's own posts on that platform:
   reach (views) 30 %, watch time ÷ video length 25 %, completion rate 20 %,
   shares + saves + reposts per view 20 %, likes + comments per view 5 %. These are our
   own optimisation weights, not TikTok's. Missing values are left out (never counted
   as zero); watch time units are checked against the video length.
3. Learn (data/performance-model.json): one model PER PLATFORM (TikTok and Instagram
   react differently); main.py follows the TikTok model (the Reels' main target).
   Variants are compared only when BOTH sides have at least MIN_POSTS posts and differ by
   at least MIN_LIFT. Learned:
     * Reel length (short ≈15–20 s vs long ≈24–30 s) → used by the length test,
     * signature roles (gear, friends, flag, car …) → placement priority,
     * caption question yes/no → how often a question is asked,
     * on-screen text hook yes/no (hooktext.py) → how often a line is shown.
   Style worlds are only REPORTED: the owner's rules (cover/music/song memory) decide.
4. Owner choices (/revise, remembered song styles) always win over learned weights.
No personal data is stored: only public post metrics and our own Reel facts.
"""
from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import statistics
import time

DATA_PATH = Path("data/performance.json")
MODEL_PATH = Path("data/performance-model.json")
CHECKPOINTS = (("d1", 1), ("d2", 2), ("d7", 7), ("d28", 28))  # d1 = early indicator (25 Nov)
PRIMARY_PLATFORM = "tiktok"
PART_CAP = 3.0  # a score part counts at most 3x the platform median
WEIGHTS = {"reach": 0.30, "watch": 0.25, "completion": 0.20, "share": 0.20, "like": 0.05}
MIN_POSTS = 30          # per variant before anything is adjusted
MIN_LIFT = 0.15        # +15 % median score difference
# Audit 16 Dec: the Reels were too long (15–30 s) and the length test could not work (at
# 92 BPM "18 s" and "30 s" both became 20.87 s). Three length windows, whole bars inside
# each window, planned as 40 / 40 / 20 % of the production (per song, the most
# under-represented window comes next):
# Creative Engine V3: Micro 6–9 s, Short over 9–13 s, Narrative over 13–20 s (40/40/20, a starting
# experiment, not a proven optimum). "Over": the lower bound is exclusive by one output frame.
FRAME_S = 1 / 30
LENGTHS = {"very_short": (6.0, 9.0, 0.4), "short": (9.0 + FRAME_S, 13.0, 0.4),
           "narrative": (13.0 + FRAME_S, 20.0, 0.2)}
LENGTH_LABELS = {"very_short": "Micro", "short": "Short", "narrative": "Narrative", "long": "Long"}
MIN_DIRECTOR_OVERLAP = 1.0  # a window counts for a duo when it overlaps the duo's range by ≥ 1 s
LENGTH_ALIASES = {"long": "narrative", "xs": "very_short"}
SHORT_TARGET = 11.0  # middle of the "short" window (retry after thin material)
METRICS = ("views", "impressions", "reach", "likes", "comments", "shares", "saves", "reposts",
           "igReelsAvgWatchTime", "completionRate", "replays", "videoDurationSeconds", "engagementRate")


# ---------------------------------------------------------------- collecting

def due_checkpoints(published_at: str, done: dict, now: datetime | None = None) -> list[str]:
    now = now or datetime.now(timezone.utc)
    try:
        at = datetime.fromisoformat(published_at)
    except (TypeError, ValueError):
        return []
    latest_done = max((days for name, days in CHECKPOINTS if name in done), default=0)
    due = [(name, days) for name, days in CHECKPOINTS
           if name not in done and days > latest_done and now - at >= timedelta(days=days)]
    # A checkpoint long overdue (e.g. analytics were down) would get TODAY's numbers and
    # fake the growth curve: only the latest due checkpoint is filled then, older missed
    # ones are skipped (25 Nov).
    age_days = (now - at).total_seconds() / 86400
    fair = [n for n, d in due if age_days <= d * 1.5 + 1]
    return fair or ([due[-1][0]] if due else [])


def parse_analytics(payload: dict) -> dict[str, dict]:
    """{platform: {metric: number, "url": …}} from a GET /v1/analytics?postId=… answer."""
    post = payload.get("post") if isinstance(payload.get("post"), dict) else payload
    if isinstance(payload.get("posts"), list) and payload["posts"]:
        post = payload["posts"][0]
    out: dict[str, dict] = {}
    for entry in (post or {}).get("platformAnalytics") or []:
        platform = str(entry.get("platform") or "").lower()
        stats = entry.get("analytics") or {}
        if not platform or not isinstance(stats, dict):
            continue
        values = {k: float(stats[k]) for k in METRICS
                  if isinstance(stats.get(k), (int, float)) and not isinstance(stats.get(k), bool)}
        if entry.get("platformPostUrl"):
            values["url"] = str(entry["platformPostUrl"])
        out[platform] = values
    if not out and isinstance((post or {}).get("analytics"), dict):
        stats = post["analytics"]
        out["all"] = {k: float(stats[k]) for k in METRICS if isinstance(stats.get(k), (int, float))}
    return out


class AnalyticsUnavailable(RuntimeError):
    pass


def fetch_post(post_id: str, *, session=None, key: str | None = None) -> dict[str, dict] | None:
    """Metrics of one Zernio post; None while Zernio is still syncing (202)."""
    import requests
    key = key or os.getenv("ZERNIO_API_KEY", "").strip()
    if not key:
        raise AnalyticsUnavailable("ZERNIO_API_KEY is not configured")
    session = session or requests.Session()
    r = session.get("https://zernio.com/api/v1/analytics", params={"postId": post_id},
                    headers={"Authorization": "Bearer " + key}, timeout=30)
    if r.status_code == 402:
        raise AnalyticsUnavailable("Zernio answered 402: the Analytics add-on is required for this plan")
    if r.status_code in (202, 424):
        return None
    if r.status_code == 429:
        time.sleep(float(r.headers.get("Retry-After") or 5))
        return None
    r.raise_for_status()
    return parse_analytics(r.json())


def collect(state: dict, data: dict, *, fetch=fetch_post, now: datetime | None = None) -> int:
    """Add due checkpoints for all Zernio posts; returns the number of new snapshots."""
    posts = data.setdefault("posts", {})
    added = 0
    for record in state.get("published", []):
        post_id = record.get("provider_post_id")
        if record.get("provider") != "zernio" or not post_id:
            continue
        entry = posts.setdefault(post_id, {"track_id": record.get("track_id"), "at": record.get("at"),
                                           "target": record.get("target"), "facts": record.get("reel_facts") or {},
                                           "checkpoints": {}})
        if record.get("reel_facts") and not entry.get("facts"):
            entry["facts"] = record["reel_facts"]
        checkpoints = entry["checkpoints"]
        if (entry.get("facts") or {}).get("hook_batch") and record.get("target") == "both":
            d2 = checkpoints.get("d2") or {}
            if not {"instagram", "tiktok"} <= d2.get("platforms", {}).keys():
                try:
                    age = ((now or datetime.now(timezone.utc))
                           - datetime.fromisoformat(record["at"])).total_seconds() / 3600
                except (KeyError, TypeError, ValueError):
                    age = 0
                if 40 <= age <= 60:
                    checkpoints = {key: value for key, value in checkpoints.items() if key != "d2"}
        for name in due_checkpoints(str(record.get("at") or ""), checkpoints, now):
            metrics = fetch(post_id)
            if metrics is None:
                print(f"Analytics for {post_id} not synced yet ({name}); next run retries")
                break
            fetched = now or datetime.now(timezone.utc)
            try:
                age_h = round((fetched - datetime.fromisoformat(str(record.get("at")))).total_seconds() / 3600, 1)
            except (TypeError, ValueError):
                age_h = None
            if name == "d2" and checkpoints is not entry["checkpoints"] and (
                    not {"instagram", "tiktok"} <= metrics.keys()):
                continue
            entry["checkpoints"][name] = {"fetched": fetched.isoformat(timespec="seconds"),
                                          "age_hours": age_h, "platforms": metrics}
            added += 1
            print(f"Analytics {post_id} {name}: " + ", ".join(
                f"{p}: {int(m.get('views', 0))} views, {int(m.get('shares', 0))} shares"
                for p, m in metrics.items()))
    data["updated"] = (now or datetime.now(timezone.utc)).isoformat(timespec="seconds")
    return added


# ---------------------------------------------------------------- scoring + model

def _num(metrics: dict, key: str) -> float | None:
    value = metrics.get(key)
    return float(value) if isinstance(value, (int, float)) else None


def watch_seconds(metrics: dict) -> float | None:
    """Average watch time in seconds. Zernio reports TikTok and Instagram in ms (2480 for a
    12.6 s video); a value that cannot be seconds (more than 3× the video) is ms."""
    avg, length = _num(metrics, "igReelsAvgWatchTime"), _num(metrics, "videoDurationSeconds")
    if avg is None or avg <= 0:
        return None
    if length and avg > 3 * length:
        return avg / 1000.0
    return avg if length else (avg / 1000.0 if avg > 100 else avg)


# Audit, 13 Dec: Instagram reported completionRate 0 on all 41 measurements, never a positive
# value — a placeholder, not a real zero; it is treated as missing
PLACEHOLDER_ZERO = {"instagram": ("completionRate",)}


def components(metrics: dict, platform: str | None = None) -> dict[str, float] | None:
    """Raw score parts of one post; None below 20 views. Missing parts are absent."""
    views = _num(metrics, "views") or _num(metrics, "impressions") or 0.0
    if views < 20:
        return None
    out = {"reach": views}
    watch, length = watch_seconds(metrics), _num(metrics, "videoDurationSeconds")
    if watch is not None and length:
        out["watch"] = min(2.0, watch / max(1.0, length))
    completion = _num(metrics, "completionRate")
    if completion == 0 and "completionRate" in PLACEHOLDER_ZERO.get(platform or "", ()):
        completion = None
    if completion is not None:
        out["completion"] = completion / 100.0 if completion > 1 else completion
    shares = [_num(metrics, k) for k in ("shares", "saves", "reposts")]
    if any(v is not None for v in shares):
        out["share"] = sum(v or 0.0 for v in shares) / views
    likes = [_num(metrics, k) for k in ("likes", "comments")]
    if any(v is not None for v in likes):
        out["like"] = sum(v or 0.0 for v in likes) / views
    return out


def post_score(metrics: dict) -> float | None:
    """Absolute weighted score of one post (kept for reports; learning uses relative scores)."""
    parts = components(metrics)
    if parts is None:
        return None
    return sum(WEIGHTS[k] * v for k, v in parts.items() if k != "reach") + WEIGHTS["reach"] * (parts["reach"] / 1000.0)


# Phase 5 (audit D1): a checkpoint label must match the real age of the measurement.
WINDOWS = {"d1": (18, 36), "d2": (40, 60), "d7": (144, 192), "d28": (600, 720)}
COMPARE_AT = "d2"  # the model only compares posts measured at the same age


def _label_for(age_h: float | None) -> str | None:
    if age_h is None:
        return None
    return next((name for name, (lo, hi) in WINDOWS.items() if lo <= age_h <= hi), None)


def normalize_checkpoints(data: dict) -> list[str]:
    """Give every snapshot its real age and mark it valid only if the age fits its label.
    Wrongly labelled snapshots are relabelled when the right slot is free; the rest stay
    stored but are excluded from comparisons. Returns a migration log (also kept in data)."""
    log = []
    for post_id, entry in (data.get("posts") or {}).items():
        try:
            at = datetime.fromisoformat(str(entry.get("at")))
        except (TypeError, ValueError):
            continue
        cps = entry.get("checkpoints") or {}
        for name in list(cps):
            cp = cps[name]
            age = cp.get("age_hours")
            if age is None and cp.get("fetched"):
                try:
                    age = round((datetime.fromisoformat(cp["fetched"]) - at).total_seconds() / 3600, 1)
                    cp["age_hours"], cp["age_derived"] = age, True
                except (TypeError, ValueError):
                    pass
            true = _label_for(age)
            cp["valid"] = true == name
            if true and true != name and true not in cps:
                cps[true] = dict(cp, valid=True, relabelled_from=name)
                del cps[name]
                log.append(f"{post_id}: {name} → {true} (age {age} h)")
            elif not cp["valid"]:
                log.append(f"{post_id}: {name} invalid (age {age} h)")
    if log:
        data.setdefault("migrations", []).append(
            {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "checkpoint_fix": log})
    return log


def _latest(entry: dict, name: str | None = COMPARE_AT) -> dict:
    """Platforms of the comparable checkpoint (valid, at the same age for every post)."""
    cps = entry.get("checkpoints", {})
    if name is None:
        for n in ("d28", "d7", "d2"):
            if n in cps and cps[n].get("valid", True):
                return cps[n]["platforms"]
        return {}
    cp = cps.get(name) or {}
    return cp.get("platforms", {}) if cp.get("valid", True) and cp else {}


def observations(data: dict) -> list[dict]:
    """One row per (post, platform). `relative` = weighted mean of each score part divided
    by that platform's median of the part (1.0 = a typical post of the owner)."""
    rows = []
    # Audit, 13 Dec: ONE fixed measuring age (COMPARE_AT, day 2). Choosing "the checkpoint
    # most posts have" switched the basis between runs (d1 / d2 / d7) and made results of
    # different days incomparable. Posts without a valid d2 snapshot are simply not rows.
    at = COMPARE_AT
    for post_id, entry in (data.get("posts") or {}).items():
        for platform, metrics in _latest(entry, at).items():
            if platform == "all":
                continue
            parts = components(metrics, platform)
            if parts is not None:
                rows.append({"post": post_id, "track_id": entry.get("track_id"), "platform": platform, "parts": parts,
                             "score": post_score(metrics), "facts": entry.get("facts") or {}})
    for platform in {r["platform"] for r in rows}:
        mine = [r for r in rows if r["platform"] == platform]
        stats = {}
        for key in WEIGHTS:
            vals = [r["parts"][key] for r in mine if key in r["parts"]]
            if vals:
                mean = sum(vals) / len(vals)
                stats[key] = (statistics.median(vals), 0.25 * mean if mean > 0 else 1.0)
        for r in mine:
            num = den = 0.0
            for key, value in r["parts"].items():
                median, smooth = stats[key]
                # capped: one share against a median of 0 must not make a post "6.5x" (25 Nov)
                num += WEIGHTS[key] * min(PART_CAP, (value + smooth) / (median + smooth))
                den += WEIGHTS[key]
            r["relative"] = round(num / den, 4) if den else 1.0
    return rows


def _compare(rows, predicate) -> dict | None:
    yes_rows = [r for r in rows if predicate(r["facts"]) is True]
    no_rows = [r for r in rows if predicate(r["facts"]) is False]
    # Collapse repeated releases of the same song to avoid pseudo-replication.
    def per_track(group):
        clusters = {}
        for i, row in enumerate(group):
            key = ("track", str(row["track_id"])) if row.get("track_id") else ("post", str(row.get("post", i)))
            clusters.setdefault(key, []).append(row["relative"])
        return [statistics.median(v) for v in clusters.values()]
    yes, no = per_track(yes_rows), per_track(no_rows)
    result = {"n_yes": len(yes), "n_no": len(no), "posts_yes": len(yes_rows), "posts_no": len(no_rows)}
    if len(yes) < MIN_POSTS or len(no) < MIN_POSTS:
        return dict(result, decided=False)
    import random
    def effect(a, b):
        return statistics.median(a) / max(1e-9, statistics.median(b)) - 1
    lift = effect(yes, no)
    rng = random.Random(20261202)
    # Conservative percentile interval, family-wise correction for 11 comparisons.
    # Observational association only; song, style and publication time may confound it.
    draws = sorted(effect(rng.choices(yes, k=len(yes)), rng.choices(no, k=len(no))) for _ in range(4000))
    tail = .05 / (2 * 11)
    lo, hi = draws[int(tail * len(draws))], draws[min(len(draws)-1, int((1-tail)*len(draws)))]
    decided = lo >= MIN_LIFT or hi <= -MIN_LIFT
    return dict(result, lift=round(lift, 3), interval=[round(lo, 3), round(hi, 3)],
                method="bootstrap_bonferroni_11_observational", decided=decided)


def build_model(data: dict) -> dict:
    """Model for the primary platform (TikTok) on top, every platform separately inside."""
    rows = observations(data)
    per_platform = {p: _model_for([r for r in rows if r["platform"] == p])
                    for p in sorted({r["platform"] for r in rows})}
    primary = PRIMARY_PLATFORM if PRIMARY_PLATFORM in per_platform else (next(iter(per_platform), None))
    model = dict(per_platform.get(primary) or _model_for([]))
    from datetime import datetime, timezone
    model.update({"version": 2, "platform": primary, "platforms": per_platform,
                  "observations_all": len(rows), "compare_at": COMPARE_AT,
                  "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    from . import within_song  # audit, 13 Dec: every song is its own control (report only)
    model["within_song"] = within_song.report(rows)
    from . import edit_test  # owner, 22 Dec: one uncut scene against the montage (report only)
    model["edit_test"] = edit_test.report(data, PRIMARY_PLATFORM, COMPARE_AT)
    from . import opening_test  # owner, 23 Dec: strongest picture first against today's opening (report only)
    model["opening_test"] = opening_test.report(data, PRIMARY_PLATFORM, COMPARE_AT)
    from . import ending_test  # owner, 1 Jan: the EP with and without its cover at the end (report only)
    model["ending_test"] = ending_test.report(data, PRIMARY_PLATFORM, COMPARE_AT)
    return model


HASHTAG_ARMS = ("control", "content")  # captions.HASHTAG_ARMS
TAG_MIN_POSTS = 5   # a single hashtag is listed from this many test posts on


def hashtag_report(rows: list[dict]) -> dict:
    """Owner, 20 Dec: which hashtags work. Only Reels of the hashtag test (random set per
    Reel) count; older Reels tied tags to style and theme. Views and relative score per
    set, and per single tag (report only, an association, not a proof)."""
    test = [r for r in rows if r["facts"].get("hashtag_arm") in HASHTAG_ARMS]
    if not test:
        return {}
    arms, tags = {}, {}
    for r in test:
        arms.setdefault(r["facts"]["hashtag_arm"], []).append(r)
        for t in r["facts"].get("hashtags") or ():
            if str(t).lower() != "#carlecool":
                tags.setdefault(str(t).lower(), []).append(r["relative"])
    out = {"hashtag_arm": {a: {"n": len(v), "median_relative": round(statistics.median([r["relative"] for r in v]), 3),
                               "median_views": round(statistics.median([r["parts"]["reach"] for r in v])),
                               "enough": len(v) >= MIN_POSTS} for a, v in arms.items()}}
    listed = {t: {"n": len(v), "median_relative": round(statistics.median(v), 3)}
              for t, v in tags.items() if len(v) >= TAG_MIN_POSTS}
    if listed:
        out["hashtag"] = dict(sorted(listed.items(), key=lambda x: -x[1]["median_relative"]))
    return out


def _model_for(rows: list[dict]) -> dict:
    model = {"observations": len(rows), "min_posts": MIN_POSTS, "min_lift": MIN_LIFT,
             "length": None, "roles": {}, "question": None, "text": None, "styles": {}}
    # Audit, 13 Dec: test factors are judged only on Reels that tested exactly that factor
    # (experiments.py); Reels that changed several factors at once no longer count here.
    from .experiments import rows_for
    # Audit 16 Dec: length is a planned 40/40/20 mix, no longer a test factor. Pooled over all
    # Reels it would be confounded with song, footage and the tested factor, so it is judged
    # only per song (within_song report, length_bucket per song and platform).
    for role in ("gear", "friends", "flag", "car", "americana", "skater", "woman", "friends2"):
        cmp_ = _compare(rows, lambda f, r=role: None if "roles" not in f else r in f["roles"])
        if cmp_:
            model["roles"][role] = cmp_
    question = _compare(rows, lambda f: None if "question" not in f else bool(f["question"]))
    if question:
        model["question"] = question
    text = _compare(rows_for(rows, "text_hook"), lambda f: None if "text_hook" not in f else bool(f["text_hook"]))
    if text:
        model["text"] = dict(text, prefer=("text" if text.get("lift", 0) > 0 else "none")
                             if text.get("decided") else None)
    # Phase 5: factors of the new pipeline — REPORTED only (no automatic weight change below
    # MIN_POSTS per side; too few posts give spurious correlations).
    report = {}
    for factor in ("pipeline", "director", "theme", "hook_strategy", "excerpt", "trend_bucket", "trend_id", "trend_variant"):
        groups: dict = {}
        for r in (rows_for(rows, factor) if factor in ("hook_strategy", "excerpt") else rows):
            v = r["facts"].get(factor)
            if v:
                groups.setdefault(str(v), []).append(r["relative"])
        if groups:
            report[factor] = {k: {"n": len(v), "median_relative": round(statistics.median(v), 3),
                                  "enough": len(v) >= MIN_POSTS} for k, v in groups.items()}
    # Only observed, comparable final storyboard facts: missing historical facts are unknown.
    emotional = {}
    for r in rows:
        facts = r["facts"]
        if "payoff" not in facts:
            continue
        payoff = facts.get("payoff") or {}
        label = "present" if payoff.get("clip") is not None and payoff.get("score") is not None else "absent"
        emotional.setdefault(label, []).append(r["relative"])
    if emotional:
        report["emotional_payoff"] = {k: {"n": len(v), "median_relative": round(statistics.median(v), 3),
                                         "enough": len(v) >= MIN_POSTS} for k, v in emotional.items()}
    report.update(hashtag_report(rows))
    hashtags = _compare(rows, lambda f: None if f.get("hashtag_arm") not in HASHTAG_ARMS
                        else f["hashtag_arm"] == "content")
    if hashtags:  # report only: the owner decides which hashtag set stays
        model["hashtags"] = hashtags
    model["report"] = report
    for world in ("lana", "rubin", "night"):  # report only
        vals = [r["relative"] for r in rows
                if (("night" if r["facts"].get("variant") == "night" else r["facts"].get("style")) == world)]
        if vals:
            model["styles"][world] = {"n": len(vals), "median_relative": round(statistics.median(vals), 3)}
    return model


def load_model(path: Path = MODEL_PATH) -> dict:
    try:
        model = json.loads(path.read_text(encoding="utf-8"))
        return model if isinstance(model, dict) and model.get("version") in (1, 2) else {}
    except (OSError, ValueError):
        return {}


# ---------------------------------------------------------------- applying (main.py)

def bucket(length: float) -> str:
    length = float(length)
    if length <= 9.0 + FRAME_S / 2:
        return "very_short"
    if length <= 13.0 + FRAME_S / 2:
        return "short"
    return "narrative" if length <= 20.0 + FRAME_S / 2 else "long"


def length_name(value: str) -> str | None:
    v = (value or "").strip().lower()
    v = LENGTH_ALIASES.get(v, v)
    return v if v in LENGTHS else None


def _length_choice(name: str, reason: str, windows: dict | None = None) -> dict:
    lo, hi = (windows or {}).get(name) or LENGTHS[name][:2]
    return {"bucket": name, "target": round((lo + hi) / 2, 2), "min": lo, "max": hi, "reason": reason}


def _share(key: str) -> float:
    return int.from_bytes(hashlib.sha256(key.encode()).digest()[:2], "big") / 65535.0


def director_windows(director: str | None) -> dict[str, tuple[float, float]]:
    """Global windows intersected with the duo's preferred range (v3.duration); windows that
    overlap it by less than MIN_DIRECTOR_OVERLAP drop out. Without a v3 range: the global ones."""
    from . import v3
    rng = v3.duration(director)
    out = {}
    for k, (lo, hi, _) in LENGTHS.items():
        if rng is None:
            out[k] = (lo, hi)
            continue
        a, b = max(lo, rng[0]), min(hi, rng[1])
        if b - a >= MIN_DIRECTOR_OVERLAP - 1e-9:
            out[k] = (round(a, 4), round(b, 4))
    return out or {k: (lo, hi) for k, (lo, hi, _) in LENGTHS.items()}


def choose_length(track_id: str, previews: list[dict], long_target: float, run_key: str,
                  model: dict | None = None, director: str | None = None) -> dict:
    """Length window of this Reel: 6–9 s / 9–13 s / 13–20 s planned 40 / 40 / 20 %. Per song,
    the window furthest below its share comes next (ties: by run key); a learned preference
    (report-only today) would take 70 %. CARLECOOL_LENGTH forces one (manual runs)."""
    forced = length_name(os.getenv("CARLECOOL_LENGTH", ""))
    if forced:
        return _length_choice(forced, "manual")  # owner override beats the duo's range
    windows = director_windows(director)
    if os.getenv("CARLECOOL_LENGTH_TEST", "on").strip().lower() in ("off", "false", "0", "no"):
        return _length_choice("short" if "short" in windows else next(iter(windows)), "length plan off",
                              windows)
    used = [p.get("length_bucket") for p in previews
            if str(p.get("track_id")) == str(track_id) and p.get("length_bucket") in windows]
    n = len(used) + 1
    total = sum(LENGTHS[k][2] for k in windows)
    deficit = {k: LENGTHS[k][2] / total * n - used.count(k) for k in windows}
    order = sorted(windows, key=lambda k: (-round(deficit[k], 6), _share(f"{run_key}|{k}")))
    counts = ", ".join(f"{used.count(k)}× {k}" for k in windows)
    scope = f"duo range {director}" if len(windows) < len(LENGTHS) or director else "plan 40/40/20"
    return _length_choice(order[0], f"{scope} (this song so far: {counts})", windows)


LEARNING_MODES = ("off", "report_only", "controlled_application")
EXPLORATION = 0.3  # controlled application: 70 % apply the confirmed result, 30 % explore


def learning_mode() -> str:
    """CARLECOOL_LEARNING (default report_only): never switched on by historical data."""
    v = os.getenv("CARLECOOL_LEARNING", "report_only").strip().lower()
    return v if v in LEARNING_MODES else "report_only"


MAX_MODEL_AGE_DAYS = 14  # an older model is not applied (platform behaviour moves on)


def _confident(info: dict | None) -> bool:
    """A result production may follow: decided by the model AND every evidence field present
    (both sides >= MIN_POSTS songs, |lift| >= MIN_LIFT, a bootstrap interval clear of it)."""
    info = info or {}
    lo, hi = (info.get("interval") or [None, None])[:2] if isinstance(info.get("interval"), list) else (None, None)
    return bool(info.get("decided") and (info.get("n_yes") or 0) >= MIN_POSTS and (info.get("n_no") or 0) >= MIN_POSTS
                and abs(info.get("lift") or 0) >= MIN_LIFT and lo is not None and hi is not None
                and (lo >= MIN_LIFT or hi <= -MIN_LIFT))


def model_gate(model: dict | None, now=None) -> str | None:
    """Why this model may NOT steer production (None = it may). Audit 15 Dec: version, age,
    platform and evidence are checked, "decided" alone is not enough."""
    from datetime import datetime, timezone
    if not model:
        return "no model"
    if model.get("version") != 2:
        return f"model version {model.get('version')} (needs 2)"
    if model.get("platform") != PRIMARY_PLATFORM:
        return f"model platform {model.get('platform')} (needs {PRIMARY_PLATFORM})"
    if (model.get("observations") or 0) < 2 * MIN_POSTS:
        return f"{model.get('observations') or 0} observations (needs {2 * MIN_POSTS})"
    try:
        built = datetime.fromisoformat(str(model.get("built_at")))
    except ValueError:
        return "model has no build time"
    now = now or datetime.now(timezone.utc)
    if built.tzinfo is None:
        built = built.replace(tzinfo=timezone.utc)
    if (now - built).days > MAX_MODEL_AGE_DAYS:
        return f"model {(now - built).days} days old (max {MAX_MODEL_AGE_DAYS})"
    return None


def applied_model(model: dict | None, run_key: str, now=None) -> tuple[dict, dict]:
    """(what production MAY use, record of it). Only confident results of a current, version-2,
    primary-platform model are handed on ("eligible"); "applied" stays empty here and is filled
    by the caller only for a change that was really executed (note_applied). Length is not
    handed on: choose_length does not use the model. Owner overrides are read before and win."""
    mode = learning_mode()
    if mode != "controlled_application" or not model:
        return {}, {"mode": mode, "applied": []}
    blocked = model_gate(model, now)
    if blocked:
        return {}, {"mode": mode, "applied": [], "blocked": blocked, "model_version": model.get("version")}
    if _share(f"{run_key}|explore") < EXPLORATION:
        return {}, {"mode": mode, "applied": [], "exploration": True}
    keep, eligible = {}, []
    for key in ("question", "text"):
        if _confident(model.get(key)):
            keep[key] = model[key]
            eligible.append(key)
    roles = {r: i for r, i in (model.get("roles") or {}).items() if _confident(i)}
    if roles:
        keep["roles"] = roles
        eligible += [f"role:{r}" for r in roles]
    return keep, {"mode": mode, "applied": [], "eligible": eligible, "exploration": False,
                  "model_version": model.get("version"), "platform": model.get("platform"),
                  "built_at": model.get("built_at"), "observations": model.get("observations")}


def note_applied(learning: dict | None, key: str, before, after) -> None:
    """Record a learned result as applied ONLY when it changed what production does."""
    if learning is not None and before != after and key not in learning.setdefault("applied", []):
        learning["applied"].append(key)


def choose_excerpt(track_id: str, previews: list[dict], run_key: str, avoid: str | None = None) -> dict:
    """Owner, 28 Nov: try different parts of each song and compare the numbers. Every song
    gets the hook (drop), another strong part and its opening in turn (fair A/B/C per song);
    CARLECOOL_EXCERPT=hook|second|start forces one."""
    from .analysis import EXCERPTS
    forced = os.getenv("CARLECOOL_EXCERPT", "").strip().lower()
    if forced in EXCERPTS:
        return {"excerpt": forced, "reason": "manual"}
    used = [p.get("excerpt") for p in previews if str(p.get("track_id")) == str(track_id) and p.get("excerpt")]
    counts = {e: used.count(e) for e in EXCERPTS}
    low = min(counts.values())
    tied = [e for e in EXCERPTS if counts[e] == low]
    if avoid in EXCERPTS:  # owner feedback "Songstelle passt nicht": another part of the same song
        others = [e for e in EXCERPTS if e != avoid]
        tied = [e for e in tied if e != avoid] or [min(others, key=lambda e: counts[e])]
    pick = tied[int(_share(f"{run_key}|excerpt") * len(tied)) % len(tied)]
    note = f"; owner feedback: not '{avoid}'" if avoid in EXCERPTS else ""
    return {"excerpt": pick, "reason": f"A/B/C test (this song so far: {counts}){note}"}


def role_priority(default: tuple[str, ...], model: dict | None) -> tuple[str, ...]:
    """Roles that clearly help move forward, roles that clearly hurt move back."""
    roles = (model or {}).get("roles") or {}

    def weight(role):
        info = roles.get(role) or {}
        if info.get("decided"):
            return -1 if info.get("lift", 0) > 0 else 1
        return 0
    return tuple(sorted(default, key=lambda r: (weight(r), default.index(r))))


def preferred(model: dict | None, key: str) -> str | None:
    """Learned winner of an A/B test ("text" / "none" for the text hook), else None."""
    return ((model or {}).get(key) or {}).get("prefer")


def ask_question(model: dict | None, default: bool) -> bool:
    info = (model or {}).get("question") or {}
    if info.get("decided"):
        return info.get("lift", 0) > 0
    return default


def summary(model: dict | None) -> str:
    """One line for the review mail."""
    model = model or {}
    n = model.get("observations", 0)
    if not n:
        return "Performance: noch keine Plattform-Zahlen"
    platform = model.get("platform")
    parts = [f"Performance aus {n} Post-Messungen" + (f" ({platform})" if platform else "")]
    parts.append("Länge: Plan 6–9 / 9–13 / 13–20 s (40/40/20), Vergleich je Song")
    good = [r for r, i in (model.get("roles") or {}).items() if i.get("decided") and i.get("lift", 0) > 0]
    if good:
        parts.append("stärker mit: " + ", ".join(good))
    if model.get("music_interest"):
        from .clicks import summary as click_summary
        parts.append(click_summary(model["music_interest"]))
    arms = (model.get("report") or {}).get("hashtag_arm") or {}
    if arms:
        names = {"content": "Inhalt", "control": "Kontrolle"}
        parts.append("Hashtag-Test: " + " / ".join(
            f"{names.get(a, a)} {i['n']} Posts, Median {i['median_views']} Views"
            for a, i in sorted(arms.items())))
    if model.get("edit_test"):
        from .edit_test import summary as edit_summary
        parts.append(edit_summary(model["edit_test"]))
    if model.get("opening_test"):
        from .opening_test import summary as opening_summary
        parts.append(opening_summary(model["opening_test"]))
    if model.get("ending_test"):
        from .ending_test import summary as ending_summary
        parts.append(ending_summary(model["ending_test"]))
    if model.get("within_song"):
        from .within_song import summary as within
        parts.append(within(model, platform or "tiktok"))
    return " · ".join(parts)


# ---------------------------------------------------------------- persistence + CLI

def commit_json(path: Path, message: str, *, request=None, retries: int = 4, merge_remote=None,
                replace: bool = False) -> None:
    """Write a data file to main via the contents API (re-read + retry on conflicts).

    Audit, 13 Dec: every write states how it treats a concurrent change on main —
    `merge_remote(remote, local)` combines both (accumulating files: verdicts, clicks,
    performance snapshots, replaced clips …), `replace=True` is only for files that are
    recomputed in full from their inputs (model, decisions, calibration). Without either,
    a retry used to overwrite whatever another run had written in between."""
    if merge_remote is None and not replace:
        raise ValueError(f"commit_json({path}): pass merge_remote or replace=True")
    import requests
    if request is None:
        from .review import github_request as request
    # owner analysis, 13 Dec: modules pass absolute paths (funnel, search rotation, replaced
    # clips) — the contents API needs the path inside the repository (422 "contents//home/…")
    root = Path(__file__).resolve().parent.parent
    target = Path(path)
    if target.is_absolute():
        try:
            target = target.resolve().relative_to(root)
        except ValueError:  # audit, 13 Dec: never invent a repository path for a foreign file
            raise ValueError(f"{path} is outside the repository; not stored") from None
    rel = target.as_posix()
    if rel.startswith("../") or "/../" in rel:
        raise ValueError(f"{rel} leaves the repository; not stored")
    original = path.read_text(encoding="utf-8")
    for attempt in range(retries):
        desired = original
        sha = None
        try:
            current = request("GET", f"contents/{rel}?ref=main")
            sha = current["sha"]
            remote_text = _contents_bytes(current).decode("utf-8")
            if merge_remote is not None:
                desired = json.dumps(merge_remote(json.loads(remote_text), json.loads(original)),
                                     ensure_ascii=False, indent=1) + "\n"
            if remote_text == desired:
                if merge_remote is not None:
                    path.write_text(desired, encoding="utf-8")
                return
        except requests.HTTPError as exc:
            if getattr(exc.response, "status_code", None) != 404:
                raise  # 404: the file is new on main (11 Dec: the first funnel file failed here)
        body = {"message": message, "branch": "main",
                "content": base64.b64encode(desired.encode("utf-8")).decode("ascii")}
        if sha:
            body["sha"] = sha
        try:
            request("PUT", f"contents/{rel}", json_body=body)
            if merge_remote is not None:
                path.write_text(desired, encoding="utf-8")
            return
        except requests.HTTPError as exc:
            if getattr(exc.response, "status_code", None) not in (409, 422) or attempt == retries - 1:
                raise
            time.sleep(min(2 ** attempt, 4))


def merge_data(remote: dict, local: dict) -> dict:
    """performance.json: posts of both sides; per post the local checkpoints win, checkpoints
    only the other run fetched stay (audit, 13 Dec)."""
    out = dict(remote or {})
    out.update({k: v for k, v in (local or {}).items() if k != "posts"})
    posts = dict((remote or {}).get("posts") or {})
    for pid, entry in ((local or {}).get("posts") or {}).items():
        merged = dict(posts.get(pid) or {})
        cps = dict(merged.get("checkpoints") or {})
        merged.update({k: v for k, v in entry.items() if k != "checkpoints"})
        cps.update(entry.get("checkpoints") or {})
        merged["checkpoints"] = cps
        posts[pid] = merged
    out["posts"] = posts
    return out


def main() -> int:
    from .state import load_state
    state = load_state()
    try:
        data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {"version": 1, "posts": {}}
    try:
        added = collect(state, data)
    except AnalyticsUnavailable as exc:
        print(f"Performance collection unavailable: {exc}")
        return 1
    fixed = normalize_checkpoints(data)
    if fixed:
        print(f"Checkpoint fix: {len(fixed)} snapshots relabelled or marked invalid")
    from .hook_experiment import learn

    model = build_model(data)
    model["song_hooks"] = learn(data, load_model().get("song_hooks"))
    from . import clicks  # audit, 13 Dec: counted bio links (report only)
    click_data = clicks.load()
    clicks_failed, rows = None, None
    try:
        rows = clicks.fetch()
        if rows is not None:  # a successful fetch, also without rows (= genuinely no clicks)
            click_data = clicks.merge(click_data, rows, datetime.now(timezone.utc).isoformat(timespec="seconds"))
            clicks.PATH.write_text(json.dumps(click_data, indent=1) + "\n", encoding="utf-8")
    except Exception as exc:
        rows, clicks_failed = None, type(exc).__name__
        print("Song clicks not fetched:", clicks_failed)
        # visible in the run summary (audit 13 Dec: an HTTP 500 hid in the log for days)
        print(f"::warning::Song clicks not measured ({clicks_failed}): music interest uses stored data only",
              flush=True)
        from .health import note
        note("clicks", "song clicks not measured", "warn", exc)
    model["music_interest"] = clicks.music_interest(click_data, data, failed=clicks_failed)
    print(clicks.summary(model["music_interest"]))
    DATA_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    MODEL_PATH.write_text(json.dumps(model, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(summary(model))
    if os.getenv("GITHUB_ACTIONS") == "true":
        commit_json(DATA_PATH, f"performance: {added} new analytics snapshots [skip ci]", merge_remote=merge_data)
        commit_json(MODEL_PATH, "performance: update learned model [skip ci]", replace=True)
        if rows is not None:
            commit_json(clicks.PATH, "clicks: song link counts [skip ci]", merge_remote=clicks.merge_files)
        try:  # owner's publish / discard decisions (decisions.py, 26 Nov)
            from . import decisions
            data_d = decisions.refresh()
            commit_json(decisions.PATH, "decisions: owner's publish / discard decisions [skip ci]", replace=True)
        except Exception as exc:
            print("ERROR: decisions not refreshed:", type(exc).__name__)
            return 1
        try:  # which scores may decide (score_audit.py, 27 Dec)
            from . import library, replaced, score_audit, verdicts
            report = score_audit.audit(data_d, verdicts.load(), replaced.load(), library.load().get("clips") or {})
            score_audit.PATH.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
            commit_json(score_audit.PATH, f"score audit: {len(score_audit.proven(report))} scores proven [skip ci]", replace=True)
        except Exception as exc:
            print("ERROR: score audit not refreshed:", type(exc).__name__)
            return 1
    return 0


def _contents_bytes(item, **kw):  # >1 MB files (review.contents_bytes)
    from .review import contents_bytes
    return contents_bytes(item, **kw)

if __name__ == "__main__":
    raise SystemExit(main())
