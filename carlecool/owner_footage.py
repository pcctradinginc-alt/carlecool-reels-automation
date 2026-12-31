"""Owner uploads: the owner's own footage (or footage he licensed) for a director's theme
(owner, 14 Dec: "Liste mit Material, das ich dann hochladen kann").

Path:
1. The owner attaches the video file to the GitHub release `owner-footage`
   (Releases → owner-footage → Edit → drag the files in, or
   `gh release upload owner-footage clip.mp4`). The release lives in the repository named
   by the variable OWNER_FOOTAGE_REPO (a PRIVATE repository is recommended: release files of
   a public repository can be downloaded by anyone) and falls back to this repository.
2. He adds one entry per file to data/owner-footage.json (file, title, director, theme,
   rights, consent). The title must name the theme (the same theme gate as every clip).
3. Library build with target `owner` downloads the files, checks the technical minimum
   (shorter side >= 720 px, >= 24 fps), cuts up to `segments` pieces spread over the file,
   measures every piece (shot_analysis quality) and catalogues the good pieces for exactly
   that director and theme. A lost cache file is cut again from the release original.

Binding: an entry without rights ("own-recording" or "licensed" with a licence page) or
without the owner's confirmation that recognisable people agreed is refused. Nothing is
published automatically: catalogued clips only become part of a Reel that the owner
approves by mail as before.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from urllib.parse import urlparse

PATH = Path(__file__).resolve().parent.parent / "data" / "owner-footage.json"
RELEASE_TAG = "owner-footage"
DOWNLOADS = Path("owner-footage")
SOURCE = "upload"
SEGMENT = 7.0
MAX_SEGMENTS = 8
MIN_SHORT_SIDE = 720
MIN_FPS = 23.5
MIN_QUALITY = 0.35
RIGHTS = {
    "own-recording": "Own recording of the owner (CarleCool) – all rights with the owner",
    "licensed": "Licensed by the owner (CarleCool) – licence recorded per clip",
}


def selected(rights, licence) -> bool:
    """Did the owner choose and deliver this video in person? (Films found under a free licence were chosen by search.)"""
    return rights == "own-recording" or (rights == "licensed" and str(licence or "").startswith("Owner confirmed "))


# the V2 directors and the sport director (owner, 14 Dec: hand-picked Pexels clips for sport)
V2 = ("dexter_navy", "woodkid", "anthony_mandler", "diamond_visuals", "sport", "visual_sampling")


def repo() -> str:
    return (os.getenv("OWNER_FOOTAGE_REPO") or os.getenv("GITHUB_REPOSITORY") or "").strip()


def release_page() -> str:
    r = repo()
    return f"https://github.com/{r}/releases/tag/{RELEASE_TAG}" if r else ""


def load() -> dict:
    try:
        return json.loads(PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"items": []}


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")[:40] or "clip"


def problems(item: dict) -> list[str]:
    """Why an entry may not be catalogued (empty = fine)."""
    from . import directors, theme_gate
    out = []
    name = str(item.get("file") or "")
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,120}\.(mp4|mov|m4v)", name, flags=re.I):
        out.append("file: a plain file name ending in .mp4 / .mov / .m4v (no spaces)")
    director, theme = str(item.get("director") or ""), str(item.get("theme") or "")
    themes = ((directors.get(director) or {}).get("themes") or {}) if director in V2 else {}
    if director not in V2:
        out.append("director: one of " + ", ".join(V2))
    elif theme not in themes:
        out.append(f"theme: one of {', '.join(sorted(themes))}")
    rights = item.get("rights")
    if rights not in RIGHTS:
        out.append("rights: 'own-recording' or 'licensed'")
    elif rights == "licensed":
        url = str(item.get("licence_url") or "")
        if urlparse(url).scheme != "https" or not str(item.get("licence") or "").strip():
            out.append("licensed: licence (name) and licence_url (https page of the licence) are required")
    if item.get("consent") is not True:
        out.append("consent: true – you hold the rights and recognisable people agreed to social-media use")
    title = str(item.get("title") or "").strip()
    if not title:
        out.append("title missing")
    elif director in V2 and theme in themes:
        rule = theme_gate.topic_rule(director, theme)
        why = theme_gate.topic_reason(title, "", rule) if rule else None
        if why:
            out.append(f"title does not name the theme '{theme}' ({why}); use a word like "
                       + ", ".join(sorted({w for t in (rule or {}).get('topics', []) for w in (rule['terms'].get(t) or [])[:3]})))
    return out


def probe(path: Path) -> dict:
    p = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(path)], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=60)
    dur = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", p.stderr)
    size = re.search(r"Video:.*?(\d{2,5})x(\d{2,5})", p.stderr)
    fps = re.search(r"(\d+(?:\.\d+)?) fps", p.stderr)
    rot = re.search(r"rotate\s*:\s*(-?\d+)|rotation of (-?\d+)", p.stderr)
    if not dur or not size:
        raise ValueError("file could not be read")
    h, m, s = dur.groups()
    w, hh = int(size.group(1)), int(size.group(2))
    if rot and abs(int(rot.group(1) or rot.group(2))) in (90, 270):
        w, hh = hh, w
    return {"duration": int(h) * 3600 + int(m) * 60 + float(s), "width": w, "height": hh,
            "fps": float(fps.group(1)) if fps else 0.0}


def technical_issue(info: dict) -> str | None:
    if min(info["width"], info["height"]) < MIN_SHORT_SIDE:
        return f"resolution {info['width']}x{info['height']} (shorter side under {MIN_SHORT_SIDE} px)"
    if info["fps"] and info["fps"] < MIN_FPS:
        return f"{info['fps']:g} fps (at least 24)"
    if info["duration"] < SEGMENT:
        return f"only {info['duration']:.1f} s (at least {SEGMENT:g} s)"
    return None


def starts(duration: float, n: int) -> list[float]:
    """n piece starts spread over the file (a short clip gives one piece)."""
    n = max(1, min(MAX_SEGMENTS, n, int(duration // (SEGMENT + 1)) or 1))
    hi = max(0.0, duration - SEGMENT - 0.2)
    if n == 1:
        return [round(min(hi, max(0.0, (duration - SEGMENT) / 2)), 2)]
    return [round(hi * i / (n - 1), 2) for i in range(n)]


def cut(src: Path, at: float, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{at:.2f}", "-i", str(src), "-t", str(SEGMENT),
                    "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-pix_fmt", "yuv420p",
                    str(out)], check=True, capture_output=True, timeout=300)


def video_for(item: dict, cid: str, piece: Path, info: dict):
    from .video import Video
    rights = item["rights"]
    licence = RIGHTS[rights] if rights == "own-recording" else f"{RIGHTS[rights]}: {item['licence']}"
    licence_url = release_page() if rights == "own-recording" else str(item["licence_url"])
    return Video(cid, SOURCE, path=str(piece), title=str(item["title"])[:120], creator_name="CarleCool (owner)",
                 creator_url=release_page(), page_url=release_page(), query=str(item["theme"]).replace("_", " "),
                 licence=licence, licence_url=licence_url, duration=SEGMENT,
                 vertical=info["height"] > info["width"])


def download(dest: Path = DOWNLOADS, pattern: str | None = None) -> bool:
    """Release files (all, or one) → dest. Token: OWNER_FOOTAGE_TOKEN for a private repository."""
    if not repo():
        return False
    dest.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    if os.getenv("OWNER_FOOTAGE_TOKEN"):
        env["GH_TOKEN"] = os.environ["OWNER_FOOTAGE_TOKEN"]
    args = ["gh", "release", "download", RELEASE_TAG, "--repo", repo(), "--dir", str(dest), "--skip-existing"]
    if pattern:
        args += ["--pattern", pattern]
    r = subprocess.run(args, capture_output=True, text=True, timeout=1800, env=env)
    if r.returncode != 0:
        print(f"Owner footage: release '{RELEASE_TAG}' in {repo()} unavailable:", r.stderr.strip()[:200])
    return r.returncode == 0


def build_owner(*, out_dir: Path, downloads: Path = DOWNLOADS, fetch: bool = True) -> dict:
    """Catalogue the checked pieces of the owner's uploads (library-build target 'owner')."""
    from . import library, shot_analysis, stylegate
    from .semantic import load_clip, semantic_enabled
    data = library.load()
    known = set((data.get("clips") or {}).keys())
    items = load().get("items") or []
    report = {"target": "owner", "files": 0, "added": 0, "refused": {}, "per_theme": {}}
    if not items:
        print("Owner footage: data/owner-footage.json lists no files yet")
    elif fetch:
        download(downloads)
    clip = load_clip() if semantic_enabled() else None
    for item in items:
        name = str(item.get("file") or "?")
        why = problems(item)
        path = downloads / name
        if not why and not path.is_file():
            why = [f"file not attached to the release '{RELEASE_TAG}'"]
        info = None
        if not why:
            try:
                info = probe(path)
                tech = technical_issue(info)
                why = [f"technical minimum: {tech}"] if tech else []
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                why = [f"unreadable ({type(exc).__name__})"]
        if why:
            report["refused"][name] = why
            print(f"Owner footage: {name} refused — {'; '.join(why)}")
            continue
        report["files"] += 1
        director, theme = item["director"], item["theme"]
        for k, at in enumerate(starts(info["duration"], int(item.get("segments") or 4))):
            cid = f"up-{slug(Path(name).stem)}-{k}"
            if cid in known:
                continue
            piece = out_dir / "owner" / f"{cid}.mp4"
            try:
                cut(path, at, piece)
                v = video_for(item, cid, piece, info)
                if stylegate.blocked_words(v):
                    print(f"Owner footage: {cid} blocked by the style block words")
                    continue
                dna = shot_analysis.analyze(piece, clip=clip)
                if float(dna.get("quality") or 0) < MIN_QUALITY:
                    print(f"Owner footage: {cid} skipped (quality {dna.get('quality')})")
                    continue
                dna = dict(dna, best_start=0.0, best_length=SEGMENT)
                if library.add(data, v, piece, dna, director=director, theme=theme, run_id="owner-footage"):
                    e = data["clips"][cid]
                    e.update(keep=True, upload_file=name, film_offset=round(at, 2), fps=info["fps"])
                    known.add(cid)
                    report["added"] += 1
                    key = f"{director}/{theme}"
                    report["per_theme"][key] = report["per_theme"].get(key, 0) + 1
                    print(f"Owner footage: + {cid} '{v.title[:60]}' ({key}) @ {at:.0f}s")
            except Exception as exc:  # one bad piece never stops the build
                print(f"Owner footage: {cid} unavailable: {type(exc).__name__}")
    library.save(data)
    print("Owner footage done:", json.dumps(report, ensure_ascii=False))
    return report


def restore(cid: str, entry: dict) -> bool:
    """A lost cache file of an uploaded clip is cut again from the release original."""
    from .library import file_for
    name = entry.get("upload_file")
    if entry.get("source") != SOURCE or not name or os.getenv("GITHUB_ACTIONS") != "true":
        return False
    work = Path("owner-footage")
    if not (work / name).is_file() and not download(work, pattern=name):
        return False
    try:
        target = file_for(cid)
        target.parent.mkdir(parents=True, exist_ok=True)
        cut(work / name, float(entry.get("film_offset") or 0), target)
        return target.is_file()
    except (OSError, subprocess.SubprocessError):
        return False
