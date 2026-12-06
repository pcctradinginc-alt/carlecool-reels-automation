"""Owner-supplied archive films — the JFK Library route (owner, 6 Dec: "Löse das JFK Library
Problem abschließend …, im Zweifel mit Umwegen").

Why a manual step: jfklibrary.org answers every automated request with a Cloudflare
challenge and its robots.txt shuts out automated agents. The pipeline does not get around
either. A person may of course open the library's digital collections in a normal browser
and download films the library offers for download. The White House films of the Kennedy
years (White House Naval Photographic Center, Army Signal Corps, Cecil Stoughton) and the
USIA films are works of the U.S. government and therefore in the public domain.

How it works:
1. The owner downloads a film (MP4) in his browser and attaches it to the GitHub release
   `archive-imports` (Releases → archive-imports → Edit → attach files, or
   `gh release upload archive-imports film.mp4`).
2. He adds one entry to data/archive-imports.json: file name, title, page on
   jfklibrary.org (or catalog.archives.gov), theme and `"rights": "us-government-work"`.
3. Library build with target `imports` downloads the release files, cuts up to
   `segments` 9-second pieces spread over the film and catalogues only pieces that pass
   the same gates as every library clip (no political scene in the title, style block
   words, OpenCLIP content check, quality, Lana reference). Catalogued pieces are used by
   the daily Reels of that theme like every other library clip (source "jfklibrary").
Two verified White House films can also be fetched from their official archive download links.
Entries with other rights (Kennedy family home movies are usually copyrighted by the
donor) are refused.
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from urllib.parse import urlparse

PATH = Path(__file__).resolve().parent.parent / "data" / "archive-imports.json"
RELEASE_TAG = "archive-imports"
DOWNLOADS = Path("imports")
SOURCE = "jfklibrary"
CREDIT = "John F. Kennedy Presidential Library and Museum"
PAGE_HOSTS = ("www.jfklibrary.org", "jfklibrary.org", "catalog.archives.gov")
RIGHTS = {
    # licence URL = the film's own page there (recorded per clip)
    "us-government-work": "Public domain – U.S. government work (John F. Kennedy Presidential Library and "
                          "Museum, National Archives)",
}
ARCHIVE_DOWNLOADS = {
    ("JFKPPP-34-MI_WR.mp4", "https://www.jfklibrary.org/asset-viewer/archives/jfkppp-34"):
        "b2875a47bdf5d497ae46267dc39b8b3f",
    ("JFKPPP-19-MI_WR.mp4", "https://www.jfklibrary.org/asset-viewer/archives/jfkppp-19"):
        "f8a6bcec6e8b49906a4dd1071343ac02",
}
SEGMENT = 9.0
MAX_SEGMENTS = 6
POSITIVE = ("a vintage film of people on a sailboat or at the sea",
            "a vintage color film of a woman outdoors in summer",
            "an old film of a family on vacation by the water",
            "a vintage film of an elegant garden party or a summer house")
NEGATIVE = ("a person giving a speech at a podium", "a press conference or a crowd with signs",
            "soldiers, weapons or a military parade", "a funeral or a coffin",
            "a title card with large text", "a black or blank screen", "a document or a map",
            "a child or a baby as the main subject")


def load() -> dict:
    try:
        return json.loads(PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"items": []}


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")[:40] or "film"


def problems(item: dict) -> list[str]:
    """Why an entry may not be imported (empty = fine)."""
    from .search_terms import rejected
    out = []
    name = str(item.get("file") or "")
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,120}\.(mp4|mov|m4v|webm)", name):
        out.append("file: a plain file name ending in .mp4 / .mov / .m4v / .webm")
    page = str(item.get("page") or "")
    if urlparse(page).scheme != "https" or (urlparse(page).hostname or "") not in PAGE_HOSTS:
        out.append("page: the film's page on jfklibrary.org or catalog.archives.gov (https)")
    if item.get("rights") not in RIGHTS:
        out.append("rights: only 'us-government-work' (public domain) is accepted")
    title = str(item.get("title") or "")
    if not title:
        out.append("title missing")
    else:
        why = rejected(title, item.get("theme"), archive=True)
        if why:
            out.append(f"title: {why}")
    from .nara import EXCLUDE
    hard = [w for w in EXCLUDE if w not in ("president", "kennedy", "jfk", "onassis", "white house", "news")
            and re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", title.lower())]
    if hard:
        out.append(f"title: political / military / disturbing scene ({hard[0]})")
    return out


def fetch_archive_download(path: Path, item: dict) -> bool:
    """Fetch an explicitly matched public archive MP4 into the import directory."""
    asset_id = ARCHIVE_DOWNLOADS.get((path.name, item["page"]))
    if not asset_id:
        return False
    url = f"https://customer-zfvk87n0pz2x23y7.cloudflarestream.com/{asset_id}/downloads/default.mp4"
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".mp4.part")
    try:
        subprocess.run(["curl", "--fail", "--silent", "--show-error", "--location",
                        "--proto", "=https", "--proto-redir", "=https", "--max-redirs", "3",
                        "--connect-timeout", "15", "--max-time", "180", "--max-filesize", "524288000",
                        "--output", str(partial), url], check=True, timeout=190)
        with partial.open("rb") as media:
            if media.read(8)[4:] != b"ftyp":
                return False
        partial.replace(path)
        return True
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"Imports: {path.name} download unavailable ({type(exc).__name__})")
        return False
    finally:
        partial.unlink(missing_ok=True)


def duration_of(path: Path) -> float:
    p = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(path)], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=60)
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", p.stderr)
    if not m:
        raise ValueError("film could not be read")
    h, mi, s = m.groups()
    return int(h) * 3600 + int(mi) * 60 + float(s)


def starts(duration: float, n: int) -> list[float]:
    """n segment starts spread over 8 %–92 % of the film (no title cards / end slates)."""
    n = max(1, min(MAX_SEGMENTS, n, int(max(0.0, duration - 2) // (SEGMENT + 3)) or 1))
    lo, hi = duration * 0.08, max(duration * 0.08, duration * 0.92 - SEGMENT)
    if duration < SEGMENT + 1:
        return []
    return [round(lo + (hi - lo) * (i + 0.5) / n, 2) for i in range(n)]


def build_imports(*, out_dir: Path, downloads: Path = DOWNLOADS) -> dict:
    """Catalogue checked pieces of the owner's imported films (library-build target 'imports')."""
    from . import directors, library, shot_analysis, stylegate, themes
    from .archives import margin_for, _remote_frame
    from .semantic import load_clip, semantic_enabled
    from .video import Video
    from .library_builder import MIN_QUALITY, MIN_REF
    directors.use("lana")
    data = library.load()
    known = set((data.get("clips") or {}).keys())
    clip = load_clip() if semantic_enabled() else None
    report = {"target": "imports", "added": 0, "films": 0, "refused": {}}
    items = load().get("items") or []
    if not items:
        print("Imports: data/archive-imports.json lists no films yet")
    for item in items:
        name = str(item.get("file") or "?")
        why = problems(item)
        if why:
            report["refused"][name] = why
            print(f"Imports: {name} refused — {'; '.join(why)}")
            continue
        if clip is None:
            print("Imports: OpenCLIP unavailable — films are never catalogued unchecked")
            break
        path = downloads / name
        if not path.is_file() and not fetch_archive_download(path, item):
            report["refused"][name] = ["no release file or verified archive download available"]
            continue
        theme = str(item.get("theme") or "dynasty")
        info = themes.get("lana", None, theme) or {}
        refs = stylegate.load_neighbors(info.get("references") or "lana")
        report["films"] += 1
        licence, licence_url = RIGHTS[item["rights"]], item["page"]
        try:
            duration = duration_of(path)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            print(f"Imports: {name} unreadable ({type(exc).__name__})")
            continue
        for k, at in enumerate(starts(duration, int(item.get("segments") or 4))):
            cid = f"jfk-{slug(Path(name).stem)}-{k}"
            if cid in known:
                continue
            piece = out_dir / "imports" / f"{cid}.mp4"
            piece.parent.mkdir(parents=True, exist_ok=True)
            try:
                subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{at:.2f}", "-i", str(path), "-t", str(SEGMENT),
                                "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-pix_fmt", "yuv420p",
                                str(piece)], check=True, capture_output=True, timeout=180)
                margins = [margin_for(_remote_frame(str(piece), t), POSITIVE, NEGATIVE) for t in (0.5, 4.5, 8.4)]
                if not all(m == m and m > 0 for m in margins):
                    print(f"Imports: {cid} rejected by the content check ({[round(m, 3) for m in margins]})")
                    continue
                v = Video(cid, SOURCE, path=str(piece), title=str(item["title"])[:120], creator_name=CREDIT,
                          creator_url=item["page"], page_url=item["page"], query=theme, licence=licence,
                          licence_url=licence_url, duration=SEGMENT)
                if stylegate.blocked_words(v):
                    continue
                dna = shot_analysis.analyze(piece, clip=clip, references=refs)
                if (float(dna.get("quality") or 0) < MIN_QUALITY or dna.get("ref_score") is None
                        or float(dna["ref_score"]) < MIN_REF):
                    print(f"Imports: {cid} skipped (quality {dna.get('quality')}, ref {dna.get('ref_score')})")
                    continue
                if library.add(data, v, piece, dna, director="lana", theme=theme, run_id="imports"):
                    known.add(cid)
                    report["added"] += 1
                    print(f"Imports: + {cid} '{v.title[:60]}' @ {at:.0f}s")
            except Exception as exc:  # one bad piece never stops the build
                print(f"Imports: {cid} unavailable: {type(exc).__name__}")
    library.save(data)
    print("Imports done:", json.dumps(report, ensure_ascii=False))
    return report
