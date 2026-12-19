"""Cover-led footage curation: derive search phrases from the album cover and rank
candidate clips by their thumbnails BEFORE any video download.

With OpenCLIP (CARLECOOL_SEMANTIC=on): cover and thumbnails are embedded and compared;
the cover also chooses the closest art-direction phrases. Without it, a colour
fingerprint (warmth, brightness, saturation) is used. Every step is optional: on
failure the profile's own lane sampling and the original candidate order remain.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
import subprocess

import numpy as np
import requests

from .creative import CUES, LANES
from .video import Video, _check_host

MAX_THUMB_BYTES = 2_000_000


def _cover_rgb(path: Path, size: int = 32) -> np.ndarray:
    proc = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-frames:v", "1",
                           "-vf", f"scale={size}:{size}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                          capture_output=True, timeout=30, check=True)
    if len(proc.stdout) != size * size * 3:
        raise ValueError("Invalid image decode")
    return np.frombuffer(proc.stdout, dtype=np.uint8).reshape(-1, 3).astype(np.float64) / 255.0


def palette_traits(path: Path) -> dict:
    px = _cover_rgb(path)
    brightness = float(np.median(px.mean(axis=1)))
    saturation = float(np.mean(px.max(axis=1) - px.min(axis=1)))
    warmth = float(np.mean(px[:, 0] - px[:, 2]))
    greenness = float(np.mean(px[:, 1] - (px[:, 0] + px[:, 2]) / 2))
    return {"brightness": round(brightness, 3), "saturation": round(saturation, 3),
            "warmth": round(warmth, 3), "greenness": round(greenness, 3)}


def lane_scores_from_palette(traits: dict) -> dict:
    """Readable colour → mood mapping (no model): warm/bright → Americana, dark → night…"""
    b, s, w, g = (traits["brightness"], traits["saturation"], traits["warmth"], traits["greenness"])
    return {
        "americana": 1.0 + 4 * max(0.0, w) + 1.5 * max(0.0, b - 0.45),
        "nature": 1.0 + 6 * max(0.0, g) + 2 * max(0.0, 0.2 - s) + (0.5 if b > 0.55 else 0),
        "studio": 1.0 + 2 * max(0.0, 0.18 - s) + 1 * max(0.0, 0.45 - b),
        "skate": 0.8 + 1.5 * max(0.0, s - 0.25) + 1.0 * max(0.0, w),
        "y2k": 0.5 + 2 * max(0.0, s - 0.35),
        "night": 0.5 + 6 * max(0.0, 0.3 - b) + 3 * max(0.0, -w),
    }


def _pick_phrase(lane: str, key: str) -> str:
    phrases = CUES[lane]
    index = int.from_bytes(hashlib.sha256(f"{lane}|{key}".encode()).digest()[:2], "big")
    return phrases[index % len(phrases)]


def cover_queries(cover: Path, weights: dict, *, run_key: str = "", count: int = 2) -> dict:
    """Return {"queries": [...], "lanes": [...], "method": ...} chosen by the cover.

    Profile weights still matter (a lane weighted 0 is never chosen), but the cover decides
    which of the allowed directions comes first.
    """
    allowed = [lane for lane in LANES if int(weights.get(lane, 0)) > 0]
    if not allowed:
        return {"queries": [], "lanes": [], "method": "none"}
    from .semantic import load_clip, semantic_enabled
    clip = load_clip() if semantic_enabled() else None
    if clip is not None:
        try:
            import torch
            from .semantic import _frame
            model, preprocess, tokenizer = clip
            phrases = [(lane, phrase) for lane in allowed for phrase in CUES[lane]]
            with torch.no_grad():
                img = model.encode_image(preprocess(_frame(cover, 0)).unsqueeze(0))
                img = torch.nn.functional.normalize(img, dim=-1)
                txt = model.encode_text(tokenizer([f"A cinematic frame of {p}." for _, p in phrases]))
                txt = torch.nn.functional.normalize(txt, dim=-1)
                sims = (img @ txt.T)[0].tolist()
            prior = {lane: 0.002 * int(weights.get(lane, 0)) for lane in allowed}
            ranked = sorted(range(len(phrases)), key=lambda i: -(sims[i] + prior[phrases[i][0]]))
            queries, lanes = [], []
            for i in ranked:
                lane, phrase = phrases[i]
                if lane in lanes:
                    continue
                queries.append(phrase)
                lanes.append(lane)
                if len(queries) >= count:
                    break
            return {"queries": queries, "lanes": lanes, "method": "openclip"}
        except Exception as exc:
            print("Cover phrase selection via OpenCLIP failed:", type(exc).__name__)
    try:
        traits = palette_traits(cover)
    except (OSError, ValueError, subprocess.SubprocessError):
        return {"queries": [], "lanes": [], "method": "none"}
    scores = lane_scores_from_palette(traits)
    combined = {lane: scores[lane] * (0.5 + int(weights.get(lane, 0)) / 50) for lane in allowed}
    lanes = sorted(allowed, key=lambda lane: -combined[lane])[:count]
    return {"queries": [_pick_phrase(lane, run_key) for lane in lanes], "lanes": lanes,
            "method": "palette", "traits": traits}


def merge_queries(cover_choice: dict, profile_queries: list[str], limit: int = 3) -> list[str]:
    """Cover phrases first, then the profile's own sampling for variety."""
    out = []
    for phrase in list(cover_choice.get("queries", [])) + list(profile_queries):
        lane = next((l for l, items in CUES.items() if phrase in items), phrase)
        if phrase in out or any(lane == next((l for l, items in CUES.items() if q in items), q) for q in out):
            continue
        out.append(phrase)
        if len(out) >= limit:
            break
    for phrase in profile_queries:
        if len(out) >= limit:
            break
        if phrase not in out:
            out.append(phrase)
    return out[:limit]


def download_thumbnail(url: str, destination: Path, *, session=None) -> Path | None:
    if not url:
        return None
    try:
        _check_host(url)
        session = session or requests.Session()
        response = session.get(url, timeout=(10, 20), stream=True, allow_redirects=False)
        try:
            if response.status_code != 200:
                return None
            data = bytearray()
            for chunk in response.iter_content(65536):
                data.extend(chunk)
                if len(data) > MAX_THUMB_BYTES:
                    return None
        finally:
            response.close()
        if len(data) < 512:
            return None
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(bytes(data))
        return destination
    except (requests.RequestException, OSError, ValueError):
        return None


def _palette_vector(path: Path) -> np.ndarray:
    px = _cover_rgb(path)
    brightness = px.mean(axis=1)
    saturation = px.max(axis=1) - px.min(axis=1)
    return np.concatenate([px.mean(axis=0), [np.median(brightness), np.mean(saturation)]])


def score_thumbnails(cover: Path | None, thumbs: list[Path | None], queries: list[str]) -> list[float]:
    """Higher is better. CLIP: 0.7·cover similarity + 0.3·query-text similarity."""
    from .semantic import load_clip, semantic_enabled
    clip = load_clip() if semantic_enabled() else None
    if clip is not None:
        try:
            import torch
            from PIL import Image
            model, preprocess, tokenizer = clip
            with torch.no_grad():
                cover_vec = None
                if cover is not None:
                    with Image.open(cover) as img:
                        cover_vec = torch.nn.functional.normalize(
                            model.encode_image(preprocess(img.convert("RGB")).unsqueeze(0)), dim=-1)
                unique = sorted(set(queries))
                text = torch.nn.functional.normalize(model.encode_text(
                    tokenizer([f"A cinematic frame of {q}." for q in unique])), dim=-1)
                text_index = {q: i for i, q in enumerate(unique)}
                scores = []
                for thumb, query in zip(thumbs, queries):
                    if thumb is None:
                        scores.append(-1.0)
                        continue
                    with Image.open(thumb) as img:
                        v = torch.nn.functional.normalize(
                            model.encode_image(preprocess(img.convert("RGB")).unsqueeze(0)), dim=-1)
                    text_sim = float((v @ text[text_index[query]].unsqueeze(1)).item())
                    cover_sim = float((v @ cover_vec.T).item()) if cover_vec is not None else text_sim
                    scores.append(round(0.7 * cover_sim + 0.3 * text_sim, 5))
                return scores
        except Exception as exc:
            print("Thumbnail CLIP scoring failed; palette fallback:", type(exc).__name__)
    if cover is None:
        return [0.0 if t is not None else -1.0 for t in thumbs]
    try:
        ref = _palette_vector(cover)
    except (OSError, ValueError, subprocess.SubprocessError):
        return [0.0 if t is not None else -1.0 for t in thumbs]
    out = []
    for thumb in thumbs:
        try:
            if thumb is None:
                raise ValueError("missing")
            distance = float(np.linalg.norm((_palette_vector(thumb) - ref) * [1, 1, 1, .5, .5]))
            out.append(round(1.0 - distance / 2.0, 5))
        except (OSError, ValueError, subprocess.SubprocessError):
            out.append(-1.0)
    return out


def _motorsport_focus() -> bool:
    from . import themes
    return bool(themes.focus()) and themes.focus_plan()[0] == "motorsport"


THEME_IMPLIED = ("empty landscape", "without people", "car", "porsche", "motorboat", "speedboat", "jet ski",
                 "busy street")


def _title_on_theme(video) -> bool:
    """The clip's own title (not only its search query) names the binding V2 theme."""
    from . import theme_gate
    rule = theme_gate.TOPIC
    if not rule:
        return False
    try:
        return theme_gate.topic_strength(video.title or "", "", rule) == 1.0 and \
            theme_gate.topic_reason(video.title or "", video.query or "", rule) is None
    except (KeyError, TypeError):
        return False


# owner, 19 Dec: on a dance / ballet theme a solo dancer reads as "a lone model posing" and a
# fast routine as "a fast montage" — implied by the theme when the title names the dance
DANCE_IMPLIED = ("posing", "montage", "fashion model", "catwalk", "lookbook")


def _theme_implied(prompt: str) -> bool:
    p = (prompt or "").lower()
    if any(w in p for w in THEME_IMPLIED):
        return True
    from . import theme_gate
    topics = set((theme_gate.TOPIC or {}).get("topics") or ())
    return bool(topics & {"ballet", "dance"}) and any(w in p for w in DANCE_IMPLIED)


def rank_candidates(candidates: list[Video], cover: Path | None, workdir: Path, *,
                    keep: int = 7, session=None, world: str | None = None,
                    style_fit: dict | None = None, ref_world: str | None = None,
                    strict: bool = False) -> tuple[list[Video], list[dict]]:
    """Pick the `keep` best candidates before downloading any full video.

    Keeps at least one clip per search lane when possible (variety), then fills by score.
    Candidates without a thumbnail (e.g. owned fallback stock) keep a neutral score and
    stay after the scored stock clips.
    """
    remote = [c for c in candidates if c.source in ("coverr", "pixabay")]
    others = [c for c in candidates if c.source not in ("coverr", "pixabay")]
    # Style/content gate first (see stylegate.py): words, then the thumbnail itself.
    from . import stylegate
    from . import funnel as _funnel
    kept = []
    for c in remote:
        word = stylegate.blocked_words(c)
        if not word:
            word = stylegate.flag_mismatch(c)  # US flag only, in every slot
        if word:
            print(f"Clip rejected ('{word}'): {c.id} '{c.title[:50]}'")
            _funnel.note(c, "content_excluded")
        else:
            kept.append(c)
    remote = kept
    gate = world is not None
    if len(remote) <= keep and not gate:
        return remote + others, []
    thumbs = [download_thumbnail(c.thumb_url, workdir / f"thumb_{i:02d}.jpg", session=session)
              for i, c in enumerate(remote)]
    ref_sims: list = [None] * len(remote)
    if gate:
        from .semantic import load_clip, semantic_enabled
        clip_model = load_clip() if semantic_enabled() else None
        verdicts = stylegate.clip_verdicts(thumbs, world, clip_model)
        ref_all = stylegate.reference_similarity(thumbs, ref_world or world, clip_model)
        rel = stylegate.relevance(thumbs, [c.query for c in remote], clip_model)
        # Owner, 14 Dec (run 49255458811: "go-kart track, kart racing" dropped for not showing
        # 'formula racing', "race track, motor racing" for "an empty landscape without people"):
        # a clip whose OWN title names the binding theme is not dropped for missing one search
        # phrase, nor for a people / vehicle look that the theme itself implies.
        titled = {i for i, c in enumerate(remote) if _title_on_theme(c)}
        # worst first, and only while enough candidates remain (never starve the Reel)
        off_motif = sorted((i for i in range(len(remote)) if rel[i] is not None and rel[i] < stylegate.RELEVANCE_MARGIN
                            and i not in titled), key=lambda i: rel[i])
        # strict (library build): every off-motif clip goes — the library is not under time pressure
        dropped = set(off_motif) if strict else set(off_motif[:max(0, len(remote) - keep)])
        keep_idx = []
        for i, verdict in enumerate(verdicts):
            if i in dropped:
                print(f"Clip rejected (does not show '{remote[i].query}', {rel[i]}): {remote[i].id} '{remote[i].title[:50]}'")
                _funnel.note(remote[i], "content_excluded")
                if thumbs[i] is not None:
                    thumbs[i].unlink(missing_ok=True)
                continue
            if (stylegate.rejected(verdict)
                    and not (verdict[1] in stylegate.MALE_PROMPTS and stylegate.men_allowed(remote[i].title))
                    and not (verdict[1] in stylegate.PEOPLE_PROMPTS and stylegate.is_feel_good(remote[i].title))
                    # focus Reel on a racing driver: race cars are the point (owner, 11 Dec)
                    and not ("car" in verdict[1] and _motorsport_focus())
                    and not (i in titled and _theme_implied(verdict[1]))):
                print(f"Clip rejected (looks like {verdict[1]}): {remote[i].id} '{remote[i].title[:50]}'")
                _funnel.note(remote[i], "content_excluded")
                if thumbs[i] is not None:
                    thumbs[i].unlink(missing_ok=True)
            else:
                keep_idx.append(i)
                if style_fit is not None and verdict is not None:
                    style_fit[remote[i].id] = verdict[0]
        # Too far from the owner's reference images → out, as long as enough clips remain
        # (cars are judged by the car profiles in signature.py, not by the world's images).
        far = [i for i in keep_idx if ref_all[i] is not None and ref_all[i] < stylegate.REF_FLOOR
               and not stylegate.is_car_query(remote[i].query)]
        if far and len(keep_idx) - len(far) >= keep:
            for i in far:
                _funnel.note(remote[i], "content_excluded")
                print(f"Clip rejected (far from the reference images, {ref_all[i]:.2f}): "
                      f"{remote[i].id} '{remote[i].title[:50]}'")
                if thumbs[i] is not None:
                    thumbs[i].unlink(missing_ok=True)
            keep_idx = [i for i in keep_idx if i not in far]
        if ref_world == "night":  # Night Reels: no daylight clips (Reel #55)
            bright = {i: stylegate.too_bright_for_night(thumbs[i]) for i in keep_idx if thumbs[i] is not None}
            dark_ok = [i for i in keep_idx if bright.get(i) is None]
            for i in keep_idx:
                if bright.get(i) is not None:
                    _funnel.note(remote[i], "content_excluded")
                    print(f"Clip rejected (daylight in a Night Reel, luma {bright[i]}): "
                          f"{remote[i].id} '{remote[i].title[:50]}'")
            keep_idx = dark_ok
        remote = [remote[i] for i in keep_idx]
        thumbs = [thumbs[i] for i in keep_idx]
        ref_sims = [ref_all[i] for i in keep_idx]
        known = sorted(x for x in ref_sims if x is not None)
        if known and style_fit is not None:
            mid = known[len(known) // 2]
            for c, sim in zip(remote, ref_sims):  # owner's references also steer the opening clip
                if sim is not None:
                    style_fit[c.id] = style_fit.get(c.id, 0.0) + (sim - mid)
        if len(remote) <= keep:
            for thumb in thumbs:
                if thumb is not None:
                    thumb.unlink(missing_ok=True)
            return remote + others, []
    scores = score_thumbnails(cover, thumbs, [c.query or c.title for c in remote])
    for thumb in thumbs:
        if thumb is not None:
            thumb.unlink(missing_ok=True)
    if not any(score > -1 for score in scores):
        # No thumbnail could be scored: keep discovery order, never lose all stock.
        return remote[:keep] + others, []
    # Portrait clips always rank ahead of landscape fill-ins (which need a 9:16 crop).
    known = sorted(x for x in ref_sims if x is not None)
    ref_mid = known[len(known) // 2] if known else 0.0
    from .video import landscape_equal
    portrait_bonus = 0.0 if landscape_equal() else 1.0  # owner 25 Nov: landscape is fine
    from . import decisions  # owner's publish / discard decisions: weak, gradual (26 Nov)
    clip_s, motif_s = decisions.scores()
    from collections import Counter
    series = Counter(r.creator_name for r in remote if r.creator_name)
    rank = [scores[i] + (portrait_bonus if remote[i].vertical else 0.0)
            # owner, 28 Nov: a recurring motif — clips of the same producer / series fit together
            + (0.05 if remote[i].creator_name and series[remote[i].creator_name] >= 2 else 0.0)
            + (stylegate.REF_WEIGHT * (ref_sims[i] - ref_mid) if ref_sims[i] is not None else 0.0)
            + decisions.adjustment(remote[i], clip_s, motif_s)
            for i in range(len(remote))]
    order = sorted(range(len(remote)), key=lambda i: (-rank[i], i))
    chosen: list[int] = []
    for lane in dict.fromkeys(c.query for c in remote):
        # Variety per search word only for clips at least as close to the references as
        # the median (Reel #46: the "sailboat" lane's best clip was a modern speedboat).
        best = next((i for i in order if remote[i].query == lane and scores[i] > -1
                     and (portrait_bonus == 0.0 or remote[i].vertical or not any(r.vertical for r in remote))
                     and (ref_sims[i] is None or ref_sims[i] >= ref_mid)), None)
        if best is not None and best not in chosen:
            chosen.append(best)
    for i in order:
        if len(chosen) >= keep:
            break
        if i not in chosen and scores[i] > -1:
            chosen.append(i)
    chosen = sorted(chosen[:keep], key=lambda i: -rank[i])
    report = [{"id": remote[i].id, "query": remote[i].query, "score": scores[i]} for i in chosen]
    from dataclasses import replace
    picked = [replace(remote[i], score=float(scores[i])) for i in chosen]
    return picked + others, report
