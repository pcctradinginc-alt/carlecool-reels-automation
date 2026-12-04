"""Asset quarantine (owner goal, 4 Dec): broken files and assets with unclear rights are
blocked BEFORE they can reach a Reel.

Until now the rights check (approve.validate_footage_rights) ran after rendering, so one
clip without a source page failed the whole Reel late, and the footage library only checked
that a cached file exists. The quarantine runs earlier, at every entry point:

* fresh stock search results: rights checked before the download (no request wasted)
* every downloaded file: checked before it is used (empty, truncated, an HTML/JSON error
  page instead of a video)
* footage-library clips: rights and cached file checked before selection

Rights are unclear when the licence record (licences.proof) has no source page, no
licence URL, an unknown licence, or the provider is not a known footage source. Owned
material and AI clips keep their own, separate rules.

Deterministic and stateless: the same clip is blocked again on every run for as long as
the problem exists; each run's blocks are listed in the Reel metadata (`quarantine`).
CARLECOOL_QUARANTINE=off switches it off (default on).
"""
from __future__ import annotations

import os
from pathlib import Path

MIN_BYTES = 20_000
# MP4/MOV atoms that may open a file, and the EBML magic of WebM/Matroska
_ATOMS = (b"ftyp", b"moov", b"mdat", b"wide", b"free", b"skip", b"pnot")
_EBML = b"\x1a\x45\xdf\xa3"
_EXEMPT = ("owned", "ai")
_NOTES: dict[str, dict] = {}


def enabled() -> bool:
    return os.getenv("CARLECOOL_QUARANTINE", "on").strip().lower() not in ("off", "false", "0", "no")


def rights_issue(video) -> str | None:
    """Why the rights of this clip are unclear, or None when the licence record is complete."""
    source = str(getattr(video, "source", "") or "")
    if source in _EXEMPT:
        return None
    from .licences import DEFAULTS, proof
    if source not in DEFAULTS:
        return f"unknown footage source '{source}'"
    record = proof(video)
    if not str(record.get("page") or "").strip():
        return "no source page"
    if not str(record.get("licence_url") or "").strip():
        return "no licence URL"
    if str(record.get("licence") or "").strip().lower() in ("", "unknown"):
        return "licence unknown"
    return None


def file_issue(path) -> str | None:
    """Why this media file is broken, or None when it looks like a real video file."""
    p = Path(path)
    try:
        size = p.stat().st_size
    except OSError:
        return "file missing"
    if size < MIN_BYTES:
        return f"file too small ({size} bytes)"
    try:
        with p.open("rb") as handle:
            head = handle.read(12)
    except OSError:
        return "file unreadable"
    if head[4:8] in _ATOMS or head[:4] == _EBML:
        return None
    if head.lstrip()[:1] in (b"<", b"{", b"["):
        return "error page instead of a video"
    return "not a video container"


def note(clip_id: str, reason: str, source: str | None = None) -> None:
    _NOTES[str(clip_id)] = {"reason": reason, "source": source}


def report() -> dict:
    """The clips this run blocked, for the Reel metadata (cleared per process)."""
    return {str(k): dict(v) for k, v in _NOTES.items()}


def reset() -> None:
    _NOTES.clear()
