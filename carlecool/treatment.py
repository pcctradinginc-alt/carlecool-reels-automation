"""Song treatment, decided BEFORE the footage search (owner goal, 4 Dec).

Every song gets its own small music-video concept, worked out from the music itself:

* leitmotif  – the one visual idea that returns (song-motifs.json brief, else the theme)
* opening    – the first musical phrase: the leitmotif, clearly, on the "one"
* climax     – the phrase with the biggest energy lift inside the payoff window
* colour arc – Lana's melancholic, nostalgic palette (muted, cool shadows) warming up
               towards the climax, where it turns into a warm, carefree feel-good moment
               (golden highlights, fuller colour), then an afterglow that stays warm but faded

Phrases are whole groups of PHRASE_BARS bars on the analysed downbeat grid, so picture,
colour and cut density change where the music changes.

Deterministic, offline, zero cost: no hash, no network, no new dependency. Opt-in with
CARLECOOL_TREATMENT=on; with it off nothing in the production Reel changes. The binding
rules (docs/visual-direction.md) are untouched: a black-and-white Reel stays black and
white (the colour arc is skipped on B/W shots).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import os

TREATMENT_VERSION = 1
PHRASE_BARS = 4
PAYOFF_WINDOW = (0.40, 0.73)  # same window as storytelling.ARC["payoff"]

# Colour arc end points (applied after the director grade, small on purpose).
#   warmth 0 = Lana: slightly teal shadows, a little less colour
#   warmth 1 = good vibes: golden highlights and midtones, a little more colour
COOL = {"rs": -0.03, "bs": 0.03, "rm": 0.0, "bm": 0.0, "rh": 0.0, "bh": 0.0, "sat": 0.92}
WARM = {"rs": 0.0, "bs": 0.0, "rm": 0.03, "bm": -0.03, "rh": 0.06, "bh": -0.05, "sat": 1.10}
OPENING_WARMTH = 0.0
BUILD_WARMTH = 0.45   # the phrase right before the climax
CLIMAX_WARMTH = 1.0
AFTERGLOW_WARMTH = 0.65


def enabled() -> bool:
    return os.getenv("CARLECOOL_TREATMENT", "off").strip().lower() in ("on", "true", "1", "yes")


@dataclass(frozen=True)
class Phrase:
    index: int
    start: float
    end: float
    bars: int
    energy: float
    lift: float


def _median(values: list[float]) -> float:
    values = sorted(values)
    if not values:
        return 0.0
    mid = len(values) // 2
    return values[mid] if len(values) % 2 else (values[mid - 1] + values[mid]) / 2


def bar_grid(features, length: float) -> list[float]:
    """Bar starts inside [0, length): analysed downbeats, extended with the median bar."""
    downs = sorted({round(float(d), 4) for d in (getattr(features, "downbeats", ()) or ())
                    if 0 <= float(d) < length})
    beats = sorted(float(b) for b in (getattr(features, "beats", ()) or ()) if 0 <= float(b) < length)
    if len(downs) >= 2:
        bar = _median([b - a for a, b in zip(downs, downs[1:])])
    elif len(beats) >= 8:
        downs = beats[::4]
        bar = 4 * _median([b - a for a, b in zip(beats, beats[1:])])
    else:
        bpm = float(getattr(features, "bpm", 0) or 120.0)
        bar = 4 * 60.0 / max(60.0, min(200.0, bpm))
        downs = [float(getattr(features, "beat_phase", 0.0) or 0.0)]
    if bar <= 0.2:
        return downs
    grid = list(downs)
    while grid[-1] + bar < length - 1e-3:
        grid.append(round(grid[-1] + bar, 4))
    return grid


def _energy(features, t0: float, t1: float) -> float:
    beats = list(getattr(features, "beats", ()) or ())
    energy = list(getattr(features, "beat_energy", ()) or ())
    values = [float(e) for b, e in zip(beats, energy) if t0 - 1e-6 <= float(b) < t1]
    if values:
        return sum(values) / len(values)
    return float(getattr(features, "energy", 0.5) or 0.5)


def phrases(features, length: float, bars_per_phrase: int = PHRASE_BARS) -> list[Phrase]:
    """Whole musical phrases over the excerpt; a pickup before the first bar joins phrase 0,
    a short tail (< 2 bars) joins the last phrase."""
    length = float(length)
    grid = bar_grid(features, length)
    if not grid or length <= 0:
        return [Phrase(0, 0.0, round(length, 3), 0, round(_energy(features, 0.0, length), 3), 0.0)]
    starts = grid[::bars_per_phrase]
    starts[0] = 0.0
    bounds = starts + [length]
    spans = []
    for k, (a, b) in enumerate(zip(bounds, bounds[1:])):
        bars = sum(1 for g in grid if a - 1e-3 <= g < b - 1e-3) or 1
        spans.append([a, b, bars])
    if len(spans) > 1 and spans[-1][2] < 2:
        tail = spans.pop()
        spans[-1][1] = tail[1]
        spans[-1][2] += tail[2]
    out: list[Phrase] = []
    previous = None
    for k, (a, b, bars) in enumerate(spans):
        level = _energy(features, a, b)
        lift = 0.0 if previous is None else level - previous
        out.append(Phrase(k, round(a, 3), round(b, 3), int(bars), round(level, 3), round(lift, 3)))
        previous = level
    return out


def choose_climax(items: list[Phrase], length: float, hook_at: float = 0.0) -> tuple[int | None, str]:
    """(phrase index, reason). The emotional climax is never the opening phrase."""
    if len(items) < 2 or length <= 0:
        return None, "too few phrases"
    lo, hi = PAYOFF_WINDOW
    window = [p for p in items[1:] if lo * length - 1e-3 <= p.start <= hi * length + 1e-3]
    if window:
        best = max(window, key=lambda p: (p.lift, p.energy, -p.index))
        if best.lift > 0:
            return best.index, "largest energy lift in the payoff window"
        best = max(window, key=lambda p: (p.energy, -p.index))
        return best.index, "loudest phrase in the payoff window (no lift)"
    if hook_at > 0:
        inside = next((p for p in items[1:] if p.start - 1e-3 <= hook_at < p.end), None)
        if inside is not None:
            return inside.index, "phrase of the analysed hook"
    best = max(items[1:], key=lambda p: (p.energy, -p.index))
    return best.index, "loudest phrase after the opening"


def colour_arc(items: list[Phrase], climax: int | None) -> list[float]:
    """Warmth 0..1 per phrase: Lana opening → warming build → feel-good climax → afterglow."""
    n = len(items)
    if n == 0:
        return []
    if climax is None:
        return [round(BUILD_WARMTH * k / max(1, n - 1), 3) for k in range(n)]
    arc = []
    for k in range(n):
        if k == climax:
            w = CLIMAX_WARMTH
        elif k < climax:
            w = OPENING_WARMTH + (BUILD_WARMTH - OPENING_WARMTH) * (k / max(1, climax - 1)) if climax > 1 \
                else OPENING_WARMTH
        else:
            w = AFTERGLOW_WARMTH
        arc.append(round(w, 3))
    return arc


def warmth_at(treatment: dict | None, t: float) -> float | None:
    if not treatment or not treatment.get("phrases"):
        return None
    arc = treatment.get("colour_arc") or []
    for p, w in zip(treatment["phrases"], arc):
        if p["start"] - 1e-6 <= t < p["end"]:
            return float(w)
    return float(arc[-1]) if arc else None


def grade_filters(warmth: float | None) -> list[str]:
    """FFmpeg filters for one warmth value (colorbalance + saturation; both long-standing)."""
    if warmth is None:
        return []
    w = max(0.0, min(1.0, float(warmth)))
    mix = {k: COOL[k] + (WARM[k] - COOL[k]) * w for k in COOL}
    balance = ":".join(f"{k}={mix[k]:.4f}" for k in ("rs", "bs", "rm", "bm", "rh", "bh"))
    return [f"colorbalance={balance}", f"eq=saturation={mix['sat']:.3f}"]


def shot_grade(treatment: dict | None, start: float, duration: float, *, bw: bool = False) -> list[str]:
    """Grade of one shot from the colour arc at its middle. B/W shots keep their grade."""
    if bw:
        return []
    return grade_filters(warmth_at(treatment, float(start) + float(duration) / 2))


def _leitmotif(song_motif: dict | None, theme_info: dict | None, director: dict | None) -> dict:
    if song_motif and song_motif.get("brief"):
        words = list(song_motif.get("gesture_words") or [])
        if not words:
            words = list((theme_info or {}).get("words") or [])[:2]
        return {"source": "song-motifs.json", "brief": str(song_motif["brief"]),
                "reference": song_motif.get("reference"), "words": words[:4]}
    info = theme_info or {}
    lines = list(info.get("lines") or [])
    brief = lines[0] if lines else str(info.get("label") or (director or {}).get("summary") or "")
    return {"source": "theme", "brief": brief[:200], "reference": info.get("reference"),
            "words": list(info.get("words") or [])[:2]}


def build_treatment(features, length: float, *, song_motif: dict | None = None,
                    theme_info: dict | None = None, director: dict | None = None) -> dict:
    """The per-song concept as a plain dict (stored in the Creative Plan, drives search,
    payoff placement and the colour arc)."""
    length = float(length)
    items = phrases(features, length)
    hook_at = float(getattr(features, "hook_at", 0.0) or 0.0)
    climax, reason = choose_climax(items, length, hook_at)
    arc = colour_arc(items, climax)
    motif = _leitmotif(song_motif, theme_info, director)
    first = items[0]
    returns = [0.0]
    if climax is not None and climax - 1 > 0:
        returns.append(items[climax - 1].start)
    if len(items) > 1 and items[-1].start not in returns and (climax is None or items[-1].index != climax):
        returns.append(items[-1].start)
    return {
        "version": TREATMENT_VERSION,
        "leitmotif": motif,
        "opening": {"phrase": 0, "start": first.start, "end": first.end,
                    "cue": (song_motif or {}).get("preview_cue"),
                    "rule": "leitmotif clearly in the first image, one subject, calm camera"},
        "climax": ({"phrase": climax, "at": items[climax].start, "end": items[climax].end,
                    "lift": items[climax].lift, "energy": items[climax].energy, "reason": reason}
                   if climax is not None else {"phrase": None, "reason": reason}),
        "motif_returns": [round(t, 3) for t in returns],
        "phrases": [asdict(p) for p in items],
        "colour_arc": arc,
        "bars_per_phrase": PHRASE_BARS,
        # theme-level film plan (e.g. dynasty: homecoming route street -> dunes -> harbor)
        "route": [dict(stage) for stage in (theme_info or {}).get("route") or [] if isinstance(stage, dict)],
        "reunion": dict((theme_info or {}).get("reunion") or {}),
    }


def climax_at(treatment: dict | None) -> float | None:
    if not treatment:
        return None
    value = (treatment.get("climax") or {}).get("at")
    return float(value) if value is not None else None


def cut_on_phrases(intervals: list[float], treatment: dict | None, *, min_shot: float = 0.9,
                   tolerance: float = 0.12, fps: int = 24) -> list[float]:
    """Add a cut on every phrase start that has none yet, so a new musical phrase always
    opens with a new picture. Only where both resulting shots stay >= min_shot; the total
    length is unchanged and new cuts sit on whole frames."""
    if not treatment or not intervals:
        return intervals
    edges = [0.0]
    for d in intervals:
        edges.append(edges[-1] + float(d))
    total = edges[-1]
    for start in [p["start"] for p in treatment.get("phrases", [])[1:]]:
        b = round(float(start) * fps) / fps
        if not 0 < b < total or any(abs(e - b) <= tolerance for e in edges):
            continue
        before = max(e for e in edges if e < b)
        after = min(e for e in edges if e > b)
        if b - before >= min_shot and after - b >= min_shot:
            edges.append(b)
            edges.sort()
    out = [round(b - a, 4) for a, b in zip(edges, edges[1:])]
    out[-1] = round(total - sum(out[:-1]), 4)
    return out


def phrase_alignment(intervals: list[float], treatment: dict | None, tolerance: float = 0.12) -> float | None:
    """Share of phrase boundaries (after the first) that coincide with a cut — a measure for
    the before/after comparison (does the picture change where the music changes?)."""
    if not treatment or not intervals:
        return None
    bounds = [p["start"] for p in treatment.get("phrases", [])[1:]]
    if not bounds:
        return None
    cuts, t = [], 0.0
    for d in intervals[:-1]:
        t += float(d)
        cuts.append(t)
    hit = sum(1 for b in bounds if any(abs(c - b) <= tolerance for c in cuts))
    return round(hit / len(bounds), 3)


MIN_LEAD = 0.015  # a motif clip must stand out from the median (same margin as storytelling)

# Warm, carefree feel-good moments for the climax (added to the director's payoff prompts
# when the treatment is on). Owner, 4 Dec: preferably women; men, couples and children in special
# feel-good moments like these - never romance, kisses or nudity.
FEEL_GOOD_PROMPTS = (
    "women friends laughing together in golden sunlight",
    "a woman dancing freely at sunset",
    "friends jumping into a lake on a summer day",
    "hair blowing in the wind on a sunny coastal drive",
    "women walking arm in arm and laughing",
    "a woman on a bicycle with arms outstretched",
    "a family hugging at a joyful reunion",
    "friends of all ages laughing together at a picnic",
)


def best_motif_clip(treatment: dict | None, allowed=None) -> int | None:
    """Index of the clip that shows the leitmotif most clearly (treatment["motif_scores"],
    CLIP cosines per clip), only when it clearly stands out from the median."""
    scores = list((treatment or {}).get("motif_scores") or [])
    known = [s for s in scores if s is not None]
    pick = [(s, i) for i, s in enumerate(scores) if s is not None and (allowed is None or i in allowed)]
    if len(known) < 3 or not pick:
        return None
    median = sorted(known)[len(known) // 2]
    score, index = max(pick, key=lambda x: (x[0], -x[1]))
    return index if score >= median + MIN_LEAD else None


def place_leitmotif(shots, treatment: dict | None, durations: list[float], locked=None):
    """Visual rhyme: the leitmotif clip returns at the motif points (before the climax and
    before the end) with ANOTHER moment of the same take. Returns (shots, motif slots).
    The opening, the last shot (loop seam) and locked slots (payoff, signature) stay."""
    from .cinematic import Shot
    out = list(shots)
    best = best_motif_clip(treatment)
    if best is None or len(out) < 4 or best >= len(durations):
        return out, []
    locked = set(locked or ()) | {0, len(out) - 1}
    starts, t = [], 0.0
    for shot in out:
        starts.append(t)
        t += shot.duration
    placed = [k for k, s in enumerate(out) if s.source_index == best]
    for when in list((treatment or {}).get("motif_returns") or [])[1:]:
        k = min(range(len(out)), key=lambda i: abs(starts[i] - float(when)))
        if k == len(out) - 1:
            k -= 1  # the end return goes just before the loop seam
        if k in locked or k <= 0 or abs(starts[k] - float(when)) > 2.5:
            continue
        if out[k].source_index == best:
            placed.append(k)
            continue
        if out[k - 1].source_index == best or (k + 1 < len(out) and out[k + 1].source_index == best):
            continue  # never the same clip twice in a row
        room = float(durations[best]) - out[k].duration
        if room < 0:
            continue
        used = [s.source_offset for s in out if s.source_index == best]
        offset = max((0.0, room / 2, room), key=lambda o: min([abs(o - u) for u in used] or [0.0]))
        out[k] = Shot(best, round(offset, 3), out[k].duration)
        placed.append(k)
    return out, sorted(set(placed))


def route_stages(stage_scores: list[list[float | None]]) -> list[int | None]:
    """Journey stage per clip (e.g. street -> dunes -> harbor) from per-stage CLIP scores:
    the stage where the clip stands out most above that stage's median, else None."""
    if not stage_scores:
        return []
    n = max(len(col) for col in stage_scores)
    medians = []
    for col in stage_scores:
        known = sorted(v for v in col if v is not None)
        medians.append(known[len(known) // 2] if len(known) >= 3 else None)
    out: list[int | None] = []
    for i in range(n):
        best, margin = None, MIN_LEAD
        for s, col in enumerate(stage_scores):
            value = col[i] if i < len(col) else None
            if value is None or medians[s] is None:
                continue
            if value - medians[s] >= margin:
                best, margin = s, value - medians[s]
        out.append(best)
    return out


def order_route(shots, treatment: dict | None, durations: list[float], locked=None):
    """The film travels the route: clips with a journey stage are put in stage order
    (street -> dunes/coast -> harbor) on the free slots; durations stay with the slots,
    locked slots (opening, loop seam, payoff, leitmotif, signature) stay untouched."""
    from .cinematic import Shot
    stages = list((treatment or {}).get("route_stage") or [])
    out = list(shots)
    if not stages or len(out) < 4:
        return out
    locked = set(locked or ()) | {0, len(out) - 1}
    pos = [k for k, s in enumerate(out) if k not in locked
           and s.source_index < len(stages) and stages[s.source_index] is not None]
    if len(pos) < 2:
        return out
    ordered = sorted((out[k] for k in pos), key=lambda s: stages[s.source_index])
    for k, src in zip(pos, ordered):
        dur = shots[k].duration
        if float(durations[src.source_index]) < dur:
            return list(shots)
        offset = min(src.source_offset, max(0.0, float(durations[src.source_index]) - dur))
        out[k] = Shot(src.source_index, round(offset, 3), dur)
    idx = [s.source_index for s in out]
    if any(x == y for x, y in zip(idx, idx[1:])):
        return list(shots)  # never the same clip twice in a row
    return out


def reunion_scene(shots, slot: int | None, clip: int | None, durations: list[float], locked=None, *,
                  lead: float = 2.0, after: float = 1.6, embrace_at: float = 0.55):
    """One continuous take for the reunion: recognition and approach before the turning
    point, the embrace ON it (the payoff slot), the smile held briefly after. The slots
    around the payoff are merged into one shot of the reunion clip (total length kept),
    placed so the turning point meets the clip at `embrace_at` of its length.
    Returns (shots, new payoff slot)."""
    from .cinematic import Shot
    out = list(shots)
    if slot is None or clip is None or not 0 < slot < len(out) - 1 or clip >= len(durations):
        return out, slot
    locked = set(locked or ()) - {slot}
    starts, t = [], 0.0
    for shot in out:
        starts.append(t)
        t += shot.duration
    end = starts[slot] + out[slot].duration
    a = slot
    while a - 1 > 0 and a - 1 not in locked and starts[slot] - starts[a - 1] <= lead + 1e-6:
        a -= 1
    b = slot
    while b + 1 < len(out) - 1 and b + 1 not in locked and starts[b + 1] - end < after - 1e-6:
        b += 1
    source = float(durations[clip])
    total = sum(s.duration for s in out[a:b + 1])
    while total > source + 1e-6 and a < slot:
        total -= out[a].duration
        a += 1
    while total > source + 1e-6 and b > slot:
        total -= out[b].duration
        b -= 1
    if total > source + 1e-6:
        return out, slot
    lead_used = starts[slot] - starts[a]
    offset = min(max(0.0, source * embrace_at - lead_used), max(0.0, source - total))
    merged = out[:a] + [Shot(clip, round(offset, 3), round(total, 4))] + out[b + 1:]
    if (a > 0 and merged[a - 1].source_index == clip) or (a + 1 < len(merged) and merged[a + 1].source_index == clip):
        return out, slot
    return merged, a


def opening_prompts(treatment: dict | None) -> tuple[str, ...]:
    """CLIP prompts for the leitmotif (motif words; the brief only when there are none)."""
    motif = (treatment or {}).get("leitmotif") or {}
    words = [str(w).strip() for w in motif.get("words") or [] if str(w).strip()]
    if words:
        return tuple(f"a film still of {w}" for w in words[:4])
    brief = str(motif.get("brief") or "").strip()
    return (brief[:120],) if brief else ()


def opening_report(treatment: dict | None, opening_clip: int | None, dna: list | None, clip,
                   scorer=None) -> dict:
    """Report only (owner, 4 Dec): how clearly the opening clip shows the leitmotif.
    The score is the CLIP cosine of the clip to the motif prompts; it is not calibrated
    yet and never blocks a Reel."""
    prompts = opening_prompts(treatment)
    if not treatment or opening_clip is None or not prompts or not dna or not 0 <= opening_clip < len(dna):
        return {"checked": False, "blocking": False}
    if scorer is None:
        from .storytelling import emotion_scores as scorer
    score = scorer([dna[opening_clip]], clip, prompts)[0]
    return {"checked": score is not None, "score": score, "prompts": list(prompts), "blocking": False}


def motif_search_words(director: str | None, theme: str | None, path=None) -> list[str]:
    """Leitmotif words of every song whose brief belongs to this director/theme, so the
    footage library builder also looks for new material for the songs' own motifs."""
    import json
    from pathlib import Path
    path = Path(path) if path else Path(__file__).resolve().parent.parent / "data" / "song-motifs.json"
    try:
        motifs = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    words: list[str] = []
    for entry in (motifs.values() if isinstance(motifs, dict) else ()):
        if isinstance(entry, dict) and entry.get("director") == director and entry.get("theme") == theme:
            words += [str(w) for w in entry.get("gesture_words") or [] if str(w).strip()]
    return list(dict.fromkeys(words))


def summary(treatment: dict | None) -> str:
    if not treatment:
        return "Song treatment: off"
    climax = treatment.get("climax") or {}
    at = climax.get("at")
    return (f"Song treatment v{treatment.get('version')}: leitmotif '{treatment['leitmotif']['brief'][:60]}'"
            f" ({treatment['leitmotif']['source']}) · {len(treatment.get('phrases') or [])} phrases · "
            f"climax {'at %.2fs' % at if at is not None else 'none'} ({climax.get('reason')})")
