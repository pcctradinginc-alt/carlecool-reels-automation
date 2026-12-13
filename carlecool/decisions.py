"""Learning from the owner's decisions (26 Nov).

Every review issue ends in a decision: published (state.json `published`), discarded
("Nicht veröffentlichen" → `/reject` → "❌ Reel verworfen"), or none yet. The daily
performance job collects them into data/decisions.json; ranking (curation.py) reads it.

Signals are deliberately WEAK and gradual (one decision is not proof about every scene):
* published Reel → small plus for its clips and search motifs,
* discarded Reel → small minus for its clips and motifs,
* a motif only gets noticeably worse after repeated discards; nothing is ever banned.
Performance numbers stay a separate signal (performance.py).
"""
from __future__ import annotations

import json
from pathlib import Path

PATH = Path("data/decisions.json")
CLIP_STEP, CLIP_CAP = 0.10, 0.30       # per discard / max. penalty for one clip
MOTIF_STEP, MOTIF_CAP = 0.05, 0.25     # per net discard / max. penalty for a search motif
BONUS_STEP, BONUS_CAP = 0.03, 0.10     # per publication / max. bonus
FAVOURITE_WEIGHT = 3                    # an owner favourite (data/favourites.json) = 3 publications
THEME: str | None = None                # theme of the Reel being made (main.py): scene marks count only there


def set_theme(theme: str | None) -> None:
    global THEME
    THEME = theme


def _favourites() -> list[dict]:
    try:
        return list(json.loads(Path("data/favourites.json").read_text(encoding="utf-8")).get("reels") or [])
    except (OSError, ValueError):
        return []


def collect(issues: list[dict], published_issues: set[int], comments_of) -> dict:
    """issues: GitHub issues with body; comments_of(number) → list of comment bodies."""
    from .review import decode_issue_data
    out = []
    for issue in issues:
        try:
            data = decode_issue_data(issue.get("body") or "")
        except (ValueError, json.JSONDecodeError):
            continue
        number = int(issue["number"])
        comments = None
        if number in published_issues:
            decision = "published"
        else:
            comments = comments_of(number)
            if issue.get("state") == "closed" and any("Reel verworfen" in c for c in comments):
                decision = "discarded"
            elif any(c.strip().startswith("/revise") for c in comments):
                decision = "revision"  # Phase 5: a revision request is an artistic signal (sign 0)
            else:
                continue  # open / undecided: no signal
        facts = data.get("reel_facts") or {}
        sources = [s for s in data.get("footage_sources") or [] if s.get("used", True)]  # only clips really shown
        motifs = sorted({str(s.get("motif")).lower() for s in sources if s.get("motif")})
        shown = [str(s["id"]) for s in sources if s.get("id")] or list(data.get("video_ids") or [])
        out.append({"issue": number, "decision": decision, "video_ids": shown, "run_id": data.get("run_id"),
                    # audit, 13 Dec: production funnel and screen time next to the verdict
                    "production": facts.get("production_funnel"),
                    "motifs": motifs, "style": facts.get("style"), "variant": facts.get("variant"),
                    "theme": facts.get("theme"), "opening_clip": facts.get("opening_clip"),
                    "pipeline": facts.get("pipeline"), "critic": (facts.get("critic") or {}).get("score"),
                    "coherence": facts.get("coherence"),
                    # owner, 10 Dec: the parts, so calibration can learn which ones match the verdicts
                    "critic_parts": {k: (facts.get("critic") or {}).get(k) for k in ("technical", "aesthetic")},
                    "plan": facts.get("plan"), "archival": facts.get("archival"),
                    "hook_strategy": facts.get("hook_strategy"), "scenes": facts.get("scenes"),
                    "length_s": facts.get("length_s")})
    return {"version": 1, "decisions": sorted(out, key=lambda d: d["issue"])}


def load(path: Path = PATH) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def published_targets() -> dict[int, str]:
    """Issue → where it was published (tiktok / instagram / both), from data/state.json."""
    try:
        state = json.loads(Path("data/state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {}
    for p in state.get("published") or []:
        if p.get("approval_issue"):
            out[int(p["approval_issue"])] = str(p.get("target") or "")
    return out


def strength(issue: int, targets: dict[int, str] | None = None) -> int:
    """Owner, 10 Dec (internal rating only): a Reel published on TikTok AND Instagram is
    stronger than one published on a single platform (TikTok only is the weakest yes)."""
    t = (published_targets() if targets is None else targets).get(int(issue), "")
    return 2 if t == "both" else 1


def scores(data: dict | None = None) -> tuple[dict[str, int], dict[str, int]]:
    """(clip id → net score, motif → net score); +1 per publication, −1 per discard."""
    clips: dict[str, int] = {}
    motifs: dict[str, int] = {}
    for fav in _favourites():  # owner's favourite Reels: like three publications each
        for vid in fav.get("clips") or []:
            clips[str(vid)] = clips.get(str(vid), 0) + FAVOURITE_WEIGHT
        for m in fav.get("motifs") or []:
            motifs[str(m).lower()] = motifs.get(str(m).lower(), 0) + FAVOURITE_WEIGHT
    # Owner, 10 Dec: the reason on the reject button says WHAT was bad. "Bild und Ton passen
    # nicht" blames the edit, not the clips (no clip / motif penalty); "Bildmaterial / Thema"
    # blames the pictures (double penalty).
    try:
        from .verdicts import load as _verdicts, reason_set
        rows = _verdicts().get("verdicts") or []
        reasons = {int(v["issue"]): reason_set(v) for v in rows}
        # audit, 13 Dec: marked scenes are the precise verdict on the pictures
        marked = {int(v["issue"]): v for v in rows if v.get("scene_clips")}
    except Exception:
        reasons, marked = {}, {}
    targets = published_targets()
    for d in (load() if data is None else data).get("decisions") or []:
        sign = strength(d.get("issue") or 0, targets) if d.get("decision") == "published" else \
            -1 if d.get("decision") == "discarded" else 0
        reason = reasons.get(int(d.get("issue") or 0))
        row = marked.get(int(d.get("issue") or 0)) if sign < 0 else None
        if row is not None:
            # Only the marked scenes lose, and only in the theme they were rejected for.
            # Marked without a reason: the scenes were bad (−1); "Bild passt nicht zum Thema" −2;
            # editing reasons alone leave the pictures alone.
            loss = 2 if (reason or set()).intersection({"footage_or_theme", "off_theme"}) else 0 if reason else 1
            if loss and (THEME is None or not row.get("theme") or row["theme"] == THEME):
                for vid in row["scene_clips"]:
                    clips[str(vid)] = clips.get(str(vid), 0) - loss
            continue
        if sign < 0:
            # Multiple reasons still describe a single decision. Editing faults never blacklist footage.
            # Audit, 13 Dec: a rejection WITHOUT reason and without marked scenes (old button,
            # 33 such Reels) does not say which picture was bad — it no longer costs every clip
            # of the Reel a point; only "Bildmaterial / Thema" or marked scenes blame pictures.
            sign = -2 if (reason or set()).intersection({"footage_or_theme", "off_theme"}) else 0
        for vid in d.get("video_ids") or []:
            clips[str(vid)] = clips.get(str(vid), 0) + sign
        for m in d.get("motifs") or []:
            motifs[m] = motifs.get(m, 0) + sign
    try:  # owner, 10 Dec: replaced scenes are the most precise verdict (replaced.py)
        from .replaced import motif_scores as _replaced_motifs
        for m, v in _replaced_motifs().items():
            motifs[m] = motifs.get(m, 0) + v
    except Exception as exc:
        from .health import note
        note("learning", "replaced-scene verdicts not read", "warn", exc)
    return clips, motifs


def adjustment(video, clip_scores: dict[str, int], motif_scores: dict[str, int]) -> float:
    """Ranking adjustment for one candidate (negative = later). Never a ban."""
    clip = clip_scores.get(str(getattr(video, "id", "")), 0)
    motif = motif_scores.get(str(getattr(video, "query", "") or "").lower(), 0)
    adj = 0.0
    if clip < 0:
        adj -= min(CLIP_CAP, CLIP_STEP * -clip)
    if motif < 0:
        adj -= min(MOTIF_CAP, MOTIF_STEP * -motif)
    positives = max(0, clip) + max(0, motif)
    return adj + min(BONUS_CAP, BONUS_STEP * positives)


def summary(data: dict) -> str:
    """Audit, 13 Dec: revision requests are neither publications nor rejections."""
    count = {k: sum(1 for d in data.get("decisions") or [] if d.get("decision") == k)
             for k in ("published", "discarded", "revision")}
    return f"{count['published']} published, {count['discarded']} discarded, {count['revision']} revision requests"


def refresh(request=None, state: dict | None = None) -> dict:
    """Read all review issues and write data/decisions.json (performance job, daily)."""
    if request is None:
        from .review import github_request as request
    if state is None:
        from .state import load_state
        state = load_state()
    published = {int(p["approval_issue"]) for p in state.get("published", []) if p.get("approval_issue")}
    issues, page = [], 1
    while page <= 10:
        batch = request("GET", f"issues?labels=carlecool-review&state=all&per_page=100&page={page}") or []
        issues += [i for i in batch if "pull_request" not in i]
        if len(batch) < 100:
            break
        page += 1

    def comments_of(number):
        return [c.get("body") or "" for c in request("GET", f"issues/{number}/comments?per_page=100") or []]
    data = collect(issues, published, comments_of)
    PATH.parent.mkdir(parents=True, exist_ok=True)
    PATH.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("Decisions: " + summary(data))
    return data
