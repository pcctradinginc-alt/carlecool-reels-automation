"""Licence proof per clip (owner, 24 Nov).

For every clip in a Reel: source, clip ID, title, page of the clip, the licence that
applied when it was used, a link to that licence and the date of use. Stored twice:
in the approval issue (footage_sources) and, never trimmed, in data/licence-log.json
in the repository. With it a Content-ID or copyright claim on TikTok / Instagram /
YouTube can be answered right away. No download URLs (they can carry tokens), no
personal data.
"""
from __future__ import annotations

import base64
from datetime import datetime, timezone
import json
import re
import time

import requests

LOG_PATH = "data/licence-log.json"
DEFAULTS = {
    "coverr": ("Coverr License (free for commercial use)", "https://coverr.co/license"),
    "pixabay": ("Pixabay Content License (free for commercial use)", "https://pixabay.com/service/license-summary/"),
    "nasa": ("NASA media usage guidelines (not copyrighted)",
             "https://www.nasa.gov/nasa-brand-center/images-and-media/"),
    "prelinger": ("Public domain (Internet Archive)", "https://creativecommons.org/publicdomain/mark/1.0/"),
    "openverse": ("Creative Commons licence (via Openverse)", "https://creativecommons.org/licenses/"),
    "wikimedia": ("Wikimedia Commons free licence", "https://commons.wikimedia.org/wiki/Commons:Licensing"),
    "nara": ("Public domain – U.S. National Archives (use restriction: Unrestricted). This product uses the "
             "National Archives Catalog API but is not endorsed or certified by the National Archives and "
             "Records Administration.", "https://www.archives.gov/research/catalog/help/api"),
    "dvids": ("Public domain – U.S. DoD visual information via DVIDS (no usage restriction marked). The appearance "
              "of U.S. Department of War (DoW) visual information does not imply or constitute DoW endorsement.",
              "https://www.dvidshub.net/about/copyright"),
    "peertube": ("CC BY 4.0 or CC0 via PeerTube (licence of the clip recorded per entry)",
                 "https://creativecommons.org/licenses/by/4.0/"),
    "europeana": ("Public Domain Mark / CC0 / CC BY via Europeana (licence of the clip recorded per entry)",
                  "https://www.europeana.eu/en/rights"),
    "jfklibrary": ("Public domain – U.S. government work (John F. Kennedy Presidential Library and Museum, "
                   "National Archives)", "https://www.jfklibrary.org"),
    "owned": ("Own footage (CarleCool)", ""),
    # owner uploads (owner_footage.py): licence + page recorded per clip (release page / licence page)
    "upload": ("Own recording or licence of the owner (CarleCool)", ""),
    "ai": ("AI-generated footage (LTX-2.3); distribution subject to applicable terms", "https://huggingface.co/Lightricks/LTX-2.3/blob/main/LICENSE"),
}


CC_BY = re.compile(r"(?:Creative Commons Attribution|CC BY) (\d\.\d)")
PLACE = re.compile(r"\s*\(([^()]+)\)\s*$")     # "Name (YouTube)"


def needs_author(entry: dict) -> bool:
    """A scene of the private archive under CC BY: free to use as long as its author is named."""
    return bool(CC_BY.search(str((entry.get("provenance") or {}).get("licence") or "")))


def with_author(entry: dict) -> dict:
    """The author and the real licence of a CC BY scene as clip fields (31 Dec: the name was only kept in the private
    index, so the caption never carried the credit the licence asks for)."""
    if needs_author(entry):
        facts = entry["provenance"]
        named = str(facts.get("attribution") or "")
        place = PLACE.search(named)
        entry["creator_name"] = PLACE.sub("", named).strip()
        entry["licence"] = (f"CC BY {CC_BY.search(facts['licence'])[1]}" + (f" ({place[1]})" if place else ""))
        entry["licence_url"] = facts.get("licence_url") or entry.get("licence_url")
    return entry


def author_credit(sources) -> str:
    """"Name, Name (YouTube, CC BY 3.0, edited)" for the shown uploads that need it, one group per licence.
    `sources`: licence records (proof)."""
    groups: dict[str, list[str]] = {}
    for s in sources:
        licence = str(s.get("licence") or "")
        if s.get("provider") == "upload" and s.get("used", True) and licence.startswith("CC BY") and s.get("creator"):
            place = PLACE.search(licence)
            terms = ", ".join(([place[1]] if place else []) + [PLACE.sub("", licence), "edited"])
            groups.setdefault(terms, []).append(s["creator"])
    return " · ".join(f"{', '.join(dict.fromkeys(names))} ({terms})" for terms, names in groups.items())


def _contents_bytes(item, **kw):  # >1 MB files (review.contents_bytes); defined before any __main__ use
    from .review import contents_bytes
    return contents_bytes(item, **kw)


def proof(video, used_at: str | None = None) -> dict:
    """Licence record of one clip (also the issue's footage_sources entry)."""
    licence, licence_url = DEFAULTS.get(video.source, ("unknown", ""))
    page = video.page_url or video.creator_url or ""
    if video.source == "prelinger" and not page and str(video.id).startswith("pl-"):
        page = "https://archive.org/details/" + str(video.id)[3:]
    return {"id": video.id, "provider": video.source, "title": video.title,
            "page": page, "creator": video.creator_name or "",
            "licence": video.licence or licence, "licence_url": video.licence_url or licence_url,
            "used_at": used_at or datetime.now(timezone.utc).date().isoformat()}


def record_licence_log(metadata: dict, *, run_id: int, token: str, repo: str, session=None) -> bool:
    """Append this Reel's clips to data/licence-log.json (never trimmed); duplicate run = no-op."""
    from .review import github_request
    entry = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "run_id": run_id,
             "song": metadata.get("song_label") or str(metadata.get("track_id") or ""),
             "sha256": metadata.get("sha256"), "caption_credits": [
                 line for line in str(metadata.get("caption") or "").splitlines() if line.startswith("🎬")],
             "clips": metadata.get("footage_sources") or []}
    for attempt in range(4):
        try:
            current = github_request("GET", f"contents/{LOG_PATH}?ref=main", token=token, repo=repo,
                                     session=session)
            document, sha = json.loads(_contents_bytes(current, token=token, session=session).decode("utf-8")), current["sha"]
        except requests.HTTPError as exc:
            if exc.response is None or exc.response.status_code != 404:
                raise
            document, sha = {"version": 1, "reels": []}, None
        reels = list(document.get("reels") or [])
        if any(r.get("run_id") == run_id for r in reels):
            return False
        body = {"message": f"licences: record clips of run {run_id} [skip ci]",
                "content": base64.b64encode((json.dumps({"version": 1, "reels": reels + [entry]},
                                                        ensure_ascii=False, indent=1) + "\n").encode()).decode(),
                "branch": "main"}
        if sha:
            body["sha"] = sha
        try:
            github_request("PUT", f"contents/{LOG_PATH}", json_body=body, token=token, repo=repo, session=session)
            return True
        except requests.HTTPError as exc:
            if exc.response is None or exc.response.status_code not in (409, 422) or attempt == 3:
                raise
            time.sleep(min(2 ** attempt, 4))
    raise RuntimeError("Licence log update failed after concurrent writes")

