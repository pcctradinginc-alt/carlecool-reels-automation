"""Art cuts: for about half a second a picture from the owner's design videos lies over the film (BLUR CLUB, owner, 2 Jan).

Two to four of them per Reel, each starting on a cut that is on the music anyway and ending on the next accent or, where
none is heard soon, on the next beat, all from ONE design video, so a Reel has one style. They come last, over the finished shots, like the cover at the end: the edit
below them (cuts, movements on the music, loop) is planned, rendered and checked without them and is the same with and
without. Never in the opening, on the payoff, in a break, on an effect, over a movement that lands on the music, at the
end or on the seam of the loop. How many, how long and from which recordings: data/blur-club.json, "art".
"""
from __future__ import annotations

import subprocess
from pathlib import Path

from .cinematic import FPS
from .hooktext import SIGNATURE_UNTIL
from .song_structure import calm_spans, sure
from .titlecard import COVER_CARD_SECONDS
from .validation import MATCH_WINDOW_S

LOOK_W, LOOK_H = 27, 48      # size at which a design video is looked at
NEW_PICTURE = 10.0           # mean change of grey (0–255) from one frame to the next: another picture begins
ALIKE = 0.6                  # likeness (correlation) from which two pictures are the same one for the eye
CONTRAST = 20.0              # spread of grey a picture needs to be seen in half a second; less is a black or a flat one
CLEAR_S = 0.12               # a movement on the music keeps this distance from an art cut
ON_ACCENT_S = 0.08           # an art cut begins and ends at most this far from an accent (quality_gate: cuts)


def check(rules: dict) -> dict:
    """The settings, or ValueError."""
    lo, hi = rules["count"]
    short, long = rules["seconds"]
    if not (isinstance(rules["on"], bool) and 1 <= lo <= hi <= 4 and 0.25 <= short < long <= 0.7
            and 0 < rules["total_s"] <= 2.0 and rules["apart_s"] >= 1.0 and rules["recordings"]):
        raise ValueError("blur-club.json, art: on, count, seconds, total_s, apart_s or recordings")
    return rules


def pictures(path, seconds: float) -> list[tuple[int, int]]:
    """(first frame, frames) at 24 fps of the stretches that show one picture without a change for `seconds` up to one second:
    the clearest first, and one that looks like another only after all that do not. A video that moves all the time has no
    changes; there a new stretch begins every second."""
    import numpy as np
    size, need = LOOK_W * LOOK_H, round(seconds * FPS)
    p = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vf",
                        f"fps={FPS}:start_time=0,scale={LOOK_W}:{LOOK_H}:flags=area,format=gray", "-f", "rawvideo", "-"],
                       capture_output=True, timeout=120, check=True)
    n = len(p.stdout) // size
    if n < need:
        return []
    frames = np.frombuffer(p.stdout[:n * size], dtype=np.uint8).reshape(n, size).astype(np.float32)
    changes = np.abs(np.diff(frames, axis=0)).mean(axis=1)
    edges = [0, *(int(k) + 1 for k in np.flatnonzero(changes > NEW_PICTURE)), n]
    found = [(a, min(FPS, hi - a)) for lo, hi in zip(edges, edges[1:]) for a in range(lo, hi - need + 1, FPS)]
    clear = {a: float(frames[a:a + n].std(axis=1).min()) for a, n in found}
    new, again = [], []
    for a, n in sorted((f for f in found if clear[f[0]] >= CONTRAST), key=lambda f: (-clear[f[0]], f[0])):
        like = [float(np.corrcoef(frames[a], frames[b])[0, 1]) for b, _ in new]
        (again if like and max(like) >= ALIKE else new).append((a, n))
    return new + again


def places(starts, lengths, accents: dict, points, rules: dict, shortest: float, barred=(), calm=(), beats=()) -> list[dict]:
    """[{"shot", "start_s", "frames"}]: where art may lie, on the strongest accents, `apart_s` between them.

    `accents`: {second: strength} that people hear; `beats`: of the song, heard or not (after many cuts of the EP nothing
    is heard for most of a second); `barred`: shots that stay as they are; `calm`: breaks of the song;
    `shortest`: what has to be left of the shot below. The strongest accent comes first."""
    total = sum(lengths)
    short, long = rules["seconds"]
    fits = []
    for i, (start, length) in enumerate(zip(starts, lengths)):
        if i in barred or start < SIGNATURE_UNTIL or any(a - 0.02 <= start < b - 0.02 for a, b in calm):
            continue
        here = [s for t, s in accents.items() if abs(t - start) <= ON_ACCENT_S]
        fitting = lambda times: [t for t in times if short - 1e-6 <= t - start <= long + 1e-6]  # noqa: B023,E731
        # a beat beside an accent that is heard would be a cut next to the music (reel_check.cuts_on_music)
        ends = fitting(accents) or [b for b in fitting(beats) if all(abs(t - b) > MATCH_WINDOW_S for t in accents)]
        if not here or not ends:
            continue
        frames = round((max(ends, key=lambda t: (accents.get(t, 0.0), -t)) - start) * FPS)
        over = frames / FPS
        if length - over < shortest - 1e-6 or start + over > total - COVER_CARD_SECONDS \
                or any(start - CLEAR_S < p < start + over + CLEAR_S for p in points):
            continue
        fits.append({"shot": i, "start_s": round(start, 4), "frames": frames, "strength": max(here)})
    out: list[dict] = []
    for p in sorted(fits, key=lambda p: (-p["strength"], p["start_s"])):
        if len(out) < rules["count"][1] and sum(q["frames"] for q in out) + p["frames"] <= rules["total_s"] * FPS + 1e-6 \
                and all(abs(p["start_s"] - q["start_s"]) >= rules["apart_s"] for q in out):
            out.append(p)
    return out


def heard(sync, strengths: dict) -> dict[float, float]:
    """{second: strength} of the accents people hear, a drop first of all. `strengths`: of the accents in the music."""
    drops = [e["time_s"] for e in sure(sync.song_events, "drop")]
    out = {}
    for t in sync.heard or ():
        near = min(strengths, key=lambda a: abs(a - t), default=None)
        out[t] = (strengths[near] if near is not None and abs(near - t) <= 0.06 else 0.3) + any(abs(t - d) <= 0.06 for d in drops)
    return out


def plan(story: dict, edit, sync, strengths: dict, beats, shortest: float) -> tuple[dict, dict]:
    """({shot: {"from_frame", "frames", "held"}}, report) for the finished edit. `story`: rules plus "path", "id", "title"."""
    report = {"clip": story["id"], "title": story.get("title"), "shown": [], "why": ""}
    last = len(edit.shots) - 1
    barred = {0, last, edit.payoff.get("slot"), (edit.format or {}).get("resolution_slot"), *edit.effects}
    barred |= {i for i, item in enumerate(edit.look) if item["leak"] or item["dissolve_in"]}    # its own way into the shot
    ears, calm = heard(sync, strengths), calm_spans(sync.song_events, edit.frames / FPS)
    found, least = places(edit.starts, [s.duration for s in edit.shots], ears, sync.points, story, shortest, barred, calm,
                          beats), story["count"][0]
    near = lambda times, s: " ".join(f"{t - s:+.2f}" for t in times if -0.1 <= t - s <= 0.8)  # noqa: E731
    print(f"Art cuts, accents after each cut (kept as they are: {sorted(i + 1 for i in barred if i is not None)}): " + "; ".join(
        f"{i + 1} [{near(ears, s)}]" + (f" movement {m}" if (m := near(sync.points, s)) else "") for i, s in enumerate(edit.starts)))
    shots = {}
    if len(found) < least:
        report["why"] = f"only {len(found)} accents with room for one"
    else:
        offers = pictures(story["path"], story["seconds"][0])[:len(found)]
        if len(offers) < least:
            report["why"] = f"only {len(offers)} clear pictures in this design video"
        else:       # every picture once, in its own order; the strongest accents keep theirs
            shots = {p["shot"]: {"from_frame": a, "frames": p["frames"], "held": min(n, p["frames"])}
                     for p, (a, n) in zip(sorted(found[:len(offers)], key=lambda p: p["shot"]), sorted(offers))}
    print("Art cuts: " + (", ".join(f"shot {i + 1} at {edit.starts[i]:.2f} s for {a['frames'] / FPS:.2f} s" for i, a in shots.items())
                          if shots else f"none ({report['why']})"))
    return shots, report


def hides(art: dict, start: float, points) -> bool:
    """Does this art cut lie over a movement that is on the music? A shot may get another moment while it is rendered."""
    return any(start - CLEAR_S < p < start + art["frames"] / FPS + CLEAR_S for p in points)


def lay_over(part: Path, out: Path, source: Path, art: dict, width: int, height: int, finish, encode) -> list[str]:
    """ffmpeg arguments: the picture over the first frames of a finished shot, its last frame longer where the design video
    goes on to another picture before (`held`). `finish`: grade and grain of the Reel. (fps twice: tpad counts with the
    frame rate, and setpts forgets it.)"""
    a, b = art["from_frame"], art["from_frame"] + art["held"]
    chain = ",".join([f"fps={FPS}:start_time=0", f"trim=start_frame={a}:end_frame={b}", "setpts=PTS-STARTPTS",
                      f"fps={FPS}", "tpad=stop_duration=1:stop_mode=clone", f"trim=end_frame={art['frames']}",
                      f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos", f"crop={width}:{height}",
                      "setsar=1", *finish])
    return ["-i", str(part), "-i", str(source), "-filter_complex",
            f"[1:v]{chain},format=yuv420p[art];[0:v][art]overlay=0:0:eof_action=pass,format=yuv420p[out]",
            "-map", "[out]", *encode, str(out)]
