"""Clip list in every review mail (owner, 6 Dec: "neben den Freigabe-Knöpfen eine
Auflistung der einzelnen Bilder / Videos; wenn mir ein Bild nicht gefällt, möchte ich es
anklicken können und das Video wird neu gemacht ohne das ausgewählte Bild").

* `shots()`: every clip that is really in the Reel, in order of appearance, with the time
  of its first shot (edit plan) — the mail shows a still taken from the finished Reel at
  that moment, so the owner sees exactly the picture he means.
* `replace_links()`: one signed, 48-hour link per clip
  (`review/<issue>/<run>/<sha>/replace-<n>/<expiry>/<mac>`, n = footage_sources index).
  The approval worker shows all clips with check boxes (the clicked one ticked), asks for a
  second confirmation and posts `/revise replace <n>,<m>` as the owner.
* revise.py then re-renders the same song and theme: the chosen clips are blocked for good
  (data/blocked-clips.json, "rejected by the owner"), the other clips are preferred.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import hmac
import subprocess
from pathlib import Path

MAX_CLIPS = 40


def shots(metadata: dict) -> list[dict]:
    """Used clips in order of appearance: {n, at, id, title, provider, page, motif}."""
    sources = metadata.get("footage_sources") or []
    plan = metadata.get("edit_plan") or []
    out, seen, t = [], set(), 0.0
    for shot in plan:
        try:
            n, dur = int(shot.get("source_index")), float(shot.get("duration") or 0)
        except (TypeError, ValueError):
            continue
        if 0 <= n < len(sources) and n not in seen and n < MAX_CLIPS:
            seen.add(n)
            out.append(_entry(n, sources[n], round(t + min(dur / 2, 0.8), 2)))
        t += dur
    for n, src in enumerate(sources):  # no edit plan (old metadata): the used clips, unordered
        if not plan and src.get("used", True) and n < MAX_CLIPS:
            out.append(_entry(n, src, None))
    return out


def _entry(n: int, src: dict, at) -> dict:
    return {"n": n, "at": at, "id": str(src.get("id") or ""), "title": str(src.get("title") or "")[:80],
            "provider": str(src.get("provider") or ""), "page": str(src.get("page") or ""),
            "motif": str(src.get("motif") or "")}


def stills(video: Path, items: list[dict], workdir: Path) -> dict[int, bytes]:
    """One small JPEG per clip from the finished Reel (missing ones are simply left out)."""
    workdir.mkdir(parents=True, exist_ok=True)
    out = {}
    for item in items:
        if item.get("at") is None:
            continue
        target = workdir / f"clip_{item['n']:02d}.jpg"
        try:
            subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-ss", str(item["at"]),
                            "-i", str(video), "-frames:v", "1", "-vf", "scale=144:-2", "-q:v", "6", str(target)],
                           check=True, timeout=30, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            data = target.read_bytes()
            if 0 < len(data) < 200_000:
                out[item["n"]] = data
        except (OSError, subprocess.SubprocessError):
            continue
    return out


def replace_links(issue_url: str, metadata: dict, run_id: int, items: list[dict], *,
                  base_url: str | None = None, secret: str | None = None, now: int | None = None) -> dict[int, str]:
    """Signed replace link per clip — same origin, secret and checks as the approval links."""
    from .approval_links import MAX_TTL, approval_links
    probe = approval_links(issue_url, metadata, run_id, base_url=base_url, secret=secret, now=now)
    if not probe:
        return {}
    import os
    secret = secret if secret is not None else os.getenv("APPROVAL_LINK_SECRET", "")
    base = probe["discard"].split("/review/")[0]
    issue = issue_url.rstrip("/").rsplit("/", 1)[1]
    expiry = (int(datetime.now(timezone.utc).timestamp()) if now is None else now) + MAX_TTL
    links = {}
    for item in items:
        n = int(item["n"])
        if not 0 <= n < MAX_CLIPS:
            continue
        payload = f"review/{int(issue)}/{run_id}/{metadata['sha256']}/replace-{n}/{expiry}"
        mac = hmac.new(secret.encode("utf-8"), payload.encode("ascii"), hashlib.sha256).hexdigest()
        links[n] = f"{base}/{payload}/{mac}"
    return links


PROVIDER = {"coverr": "Coverr", "pexels": "Pexels", "pixabay": "Pixabay", "prelinger": "Internet Archive",
            "nara": "U.S. National Archives", "wikimedia": "Wikimedia Commons", "europeana": "Europeana",
            "peertube": "PeerTube", "openverse": "Openverse", "dvids": "DVIDS", "nasa": "NASA",
            "jfklibrary": "JFK Library"}


def html_section(items: list[dict], links: dict[int, str], cids: dict[int, str]) -> str:
    from html import escape
    h = lambda v: escape(str(v), quote=True)
    if not items:
        return ""
    rows = []
    for i, item in enumerate(items, 1):
        img = (f'<img src="cid:{h(cids[item["n"]])}" width="72" alt="Bild {i}" '
               'style="display:block;border-radius:6px;width:72px;height:auto">' if item["n"] in cids else "")
        name = item["title"] or item["motif"] or item["id"]
        link = links.get(item["n"])
        button = (f'<a href="{h(link)}" style="display:inline-block;border:1px solid #d9b9b0;border-radius:8px;'
                  'color:#8a3b2b;font-size:12px;font-weight:700;padding:7px 10px;text-decoration:none">'
                  'Ersetzen</a>' if link else "")
        rows.append(
            '<tr><td style="padding:6px 10px 6px 0;vertical-align:top;width:76px">' + img + '</td>'
            f'<td style="padding:6px 0;vertical-align:top;font-size:13px;color:#202b36">'
            f'<b>{i}.</b> {h(name)}<br><span style="font-size:11px;color:#79818e">'
            f'{h(PROVIDER.get(item["provider"], item["provider"]))}'
            + (f' · {h(item["at"])} s' if item["at"] is not None else "") + '</span></td>'
            f'<td style="padding:6px 0 6px 10px;vertical-align:top;text-align:right">{button}</td></tr>')
    note = ("Bild anklicken → auf der sicheren Seite weitere Bilder auswählen und bestätigen. Das Video wird mit "
            "demselben Song neu gemacht, die ausgewählten Bilder werden ersetzt und künftig nicht mehr verwendet."
            if links else "Ersetzen per Kommentar im GitHub-Entwurf: /revise replace 1,3 (Nummern aus dieser Liste).")
    return ('<p style="font-size:12px;font-weight:700;color:#202b36;margin-top:24px">BILDER IM VIDEO</p>'
            f'<p style="font-size:12px;color:#657080;line-height:1.5">{h(note)}</p>'
            '<table role="presentation" width="100%" cellpadding="0" cellspacing="0">' + "".join(rows) + '</table>')


def text_section(items: list[dict], links: dict[int, str]) -> str:
    if not items:
        return ""
    lines = ["BILDER IM VIDEO (Ersetzen-Link öffnet eine Bestätigungsseite):"]
    for i, item in enumerate(items, 1):
        name = item["title"] or item["motif"] or item["id"]
        lines.append(f"{i}. {name} ({PROVIDER.get(item['provider'], item['provider'])})"
                     + (f"\n   Ersetzen: {links[item['n']]}" if item["n"] in links else ""))
    return "\n".join(lines) + "\n"


def parse_replace(command: str, metadata: dict) -> list[str]:
    """`/revise replace 3,5` → clip ids (n = footage_sources index); ValueError if invalid."""
    import re
    m = re.fullmatch(r"/revise replace ([0-9]{1,2}(?:\s*,\s*[0-9]{1,2}){0,9})\s*", command.strip())
    if not m:
        raise ValueError("Use /revise replace <n>[,<n>…]")
    sources = metadata.get("footage_sources") or []
    ids = []
    for part in m.group(1).split(","):
        n = int(part)
        if not 0 <= n < len(sources) or not sources[n].get("id"):
            raise ValueError(f"Clip {n} is not part of this Reel")
        ids.append(str(sources[n]["id"]))
    return list(dict.fromkeys(ids))
