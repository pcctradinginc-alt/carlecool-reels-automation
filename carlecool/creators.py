"""Creators of the private scenes: who is seen or made it, what may be done with it, and how they are named.

One private file holds one record per ORIGINAL video: `catalog/creators.json` in the private footage repository, keyed by
the SHA-256 of the original. Every scene cut from it inherits the record through its source_hash, today and later, so a
correction needs no new import. The owner may edit the file on GitHub; the form "Creator data" does the same.

Rules (owner, 31 Dec):
* What text recognition read is not confirmed. Only a confirmed person with a known part in the film is named or linked.
* Whoever posted a video is not automatically its author: the part "uploader" is never named.
* Unclear or refused rights keep a scene out of every production. The owner's own release of a delivery stays what it is,
  an attestation of the owner; the mail says so.
* Post addresses, notes and permissions stay in the private repository and the private mail. The public approval issue
  only gets what the caption shows anyway.
"""
from __future__ import annotations

import base64
import html
import json
import os
import re

from . import licences

FILE = "catalog/creators.json"
PLATFORMS = {"instagram": ("Instagram", "https://www.instagram.com/{}/", re.compile(r"[a-z0-9._]{1,30}")),
             "tiktok": ("TikTok", "https://www.tiktok.com/@{}", re.compile(r"[a-z0-9._]{2,24}")),
             "youtube": ("YouTube", "https://www.youtube.com/@{}", re.compile(r"[a-z0-9._-]{3,30}"))}
ROLES = {"filmmaker": ("Film", "Film"), "choreographer": ("Choreography", "Choreografie"), "dancer": ("Dance", "Tanz"),
         "artist": ("Visual artists & dancers", "Künstler"), "uploader": (None, "hat das Video gepostet")}
PERMISSIONS = {"granted": "Erlaubnis des Creators", "licensed": "freie Lizenz mit Namensnennung", "own": "eigene Aufnahme",
               "owner_attested": "von dir bestätigt, kein Nachweis des Creators", "unclear": "ungeklärt", "denied": "abgelehnt"}
SCOPE = ("edit", "music", "promotion")      # what a creator's permission has to cover
CONFIDENCE = {"confirmed": "bestätigt", "read": "nur aus dem Bild gelesen", "unknown": "unbekannt"}
FIELDS = ("id", "creator_name", "creator_handle", "creator_handles", "creator_platform", "creator_role", "original_post_url",
          "additional_creators", "usage_permission", "permission_scope", "people_consent", "credit_required",
          "metadata_confidence", "clean_original_needed", "seen_counts", "note")
MAX_MENTIONS = 20       # Instagram's limit per caption


# ---- records ------------------------------------------------------------------------------------
def handle(value, platform: str) -> str:
    """A user name in the platform's own form, or "" when it cannot be one."""
    text = str(value or "").strip().lstrip("@").lower()
    return text if platform in PLATFORMS and PLATFORMS[platform][2].fullmatch(text) else ""


def person(raw: dict, confidence: str = "unknown", prefix: str = "") -> dict:
    """One creator: name, part, confidence and the user name on each platform where it is known."""
    get = lambda key: raw.get(prefix + key)     # noqa: E731
    platform = str(get("platform") or "").lower()
    handles = {platform: get("handle"), **(get("handles") or {})}
    role = str(get("role") or "").lower()
    own = str(raw.get("confidence") or confidence)
    return {"name": " ".join(str(get("name") or "").split())[:80], "role": role if role in ROLES else "",
            "confidence": own if own in CONFIDENCE else "unknown",
            "handles": {p: handle(h, p) for p, h in handles.items() if p in PLATFORMS and handle(h, p)}}


def people(record: dict | None) -> list[dict]:
    """The creator of the original and everybody else named with it."""
    record = record or {}
    sure = str(record.get("metadata_confidence") or "unknown")
    found = [person(record, sure, "creator_")] + [person(p, sure) for p in record.get("additional_creators") or []
                                                  if isinstance(p, dict)]
    return [p for p in found if p["name"] or p["handles"]]


def named(record: dict | None) -> list[dict]:
    """Those who may appear in the caption."""
    return [p for p in people(record) if p["confidence"] == "confirmed" and ROLES.get(p["role"], (None,))[0]]


def permission(entry: dict) -> str:
    """What the scene is used on: its own record first, else how the delivery was recorded."""
    given = str((entry.get("creators") or {}).get("usage_permission") or "").lower()
    if given:
        return given if given in PERMISSIONS else "unclear"
    if licences.needs_author(entry):
        return "licensed"
    return "own" if (entry.get("provenance") or {}).get("rights") == "own-recording" else "owner_attested"


def blocked(entry: dict) -> str:
    """Why this scene of the private archive must not be used, or ""."""
    record, right = entry.get("creators") or {}, permission(entry)
    if right in ("unclear", "denied"):
        return "Nutzungsrechte " + PERMISSIONS[right]
    if right == "granted" and not set(SCOPE) <= set(record.get("permission_scope") or ()):
        return "Erlaubnis deckt Bearbeitung, Musik und Promotion nicht ganz ab"
    if right == "licensed" and not (entry.get("creator_name") or named(record)):
        return "freie Lizenz ohne bekannten Urheber"
    if record.get("people_consent") is False:
        return "Einwilligung einer erkennbaren Person fehlt"
    if record.get("clean_original_needed") is True:
        return "Wasserzeichen oder Signatur im Bild, saubere Originaldatei nötig"
    if record.get("credit_required") is True and not (named(record) or entry.get("creator_name")):
        return "Nennung verlangt, Creator aber nicht bestätigt"
    return ""


# ---- the private file ---------------------------------------------------------------------------
def _path(client) -> str:
    return f"/repos/{client.repo}/contents/{FILE}"


def read(client) -> tuple[dict, str | None]:
    """(records by SHA-256 of the original, blob SHA). No file yet = no records; any other fault is raised, because
    a scene whose creator refused must not slip through."""
    if not hasattr(client, "repo"):         # S3 store: no private repository with a catalogue
        return {}, None
    try:
        item = client._json("GET", _path(client))
    except RuntimeError as exc:
        if "HTTP 404" in str(exc):
            return {}, None
        raise
    if not item.get("content"):             # over 1 MB the contents API leaves the text out
        item = dict(client._json("GET", f"/repos/{client.repo}/git/blobs/{item['sha']}"), sha=item["sha"])
    document = json.loads(base64.b64decode(item["content"]))
    records = document.get("originals")
    if not isinstance(records, dict) or not all(isinstance(r, dict) for r in records.values()):
        raise ValueError("Creator file unreadable")
    return records, item["sha"]


def write(client, change, message: str) -> int:
    """Applies `change(records)` -> number of changed records, and stores the file; a parallel edit is never lost."""
    for attempt in range(4):
        records, sha = read(client)
        changed = change(records)
        if not changed:
            return 0
        body = json.dumps({"version": 1, "note": "One record per original video, see docs/creators.md", "originals": records},
                          ensure_ascii=False, indent=1, sort_keys=True) + "\n"
        try:
            client._json("PUT", _path(client), {"message": message, "content": base64.b64encode(body.encode()).decode(),
                                                **({"sha": sha} if sha else {})})
            return changed
        except RuntimeError as exc:
            if attempt == 3 or "HTTP 409" not in str(exc):
                raise
    return 0


def merge(old: dict | None, new: dict) -> dict:
    """A new reading adds what is missing and renews earlier readings; it never touches what was confirmed or set by hand."""
    old, new = dict(old or {}), {k: v for k, v in new.items() if k in FIELDS and v not in (None, "", [], {})}
    if old.get("metadata_confidence") == "read" and new.get("metadata_confidence") in ("read", "confirmed"):
        return {**old, **new, **{k: old[k] for k in ("usage_permission", "permission_scope", "people_consent", "note") if k in old}}
    return {**new, **{k: v for k, v in old.items() if v not in (None, "", [], {})}}


def remember(client, sha256: str, found: dict) -> int:
    """Stores what was read from one original, or given with its delivery."""
    if not hasattr(client, "repo"):
        return 0

    def change(records):
        now = merge(records.get(sha256), found)
        if now == records.get(sha256):
            return 0
        records[sha256] = now
        return 1
    return write(client, change, "Creator data of one original")


def attach(clips: dict, client) -> dict:
    """Every scene inherits the record of its original (private index overlay, never written to the public library)."""
    records, _ = read(client)
    for entry in clips.values():
        record = records.get(entry.get("source_hash"))
        if record:
            entry["creators"] = record
            if licences.needs_author(entry) and not entry.get("creator_name"):
                entry["creator_name"] = str(record.get("creator_name") or "")
        if blocked(entry):
            entry["consent"] = False        # the one flag every selection of the archive already asks for
    return clips


# ---- caption ------------------------------------------------------------------------------------
def public(record: dict | None) -> list[dict]:
    """The part that goes into the approval issue: only what the caption shows."""
    return [{"name": p["name"], "role": p["role"], "handles": p["handles"]} for p in named(record)]


def mention(p: dict, platform: str) -> str:
    """@name where the person has an account on this platform; elsewhere the name, never a guessed account."""
    if p["handles"].get(platform):
        return "@" + p["handles"][platform]
    if p["name"]:
        return p["name"]
    other, name = next(iter(p["handles"].items()))
    return f"{name} ({PLATFORMS[other][0]})"


def line(sources, platform: str) -> str:
    """"🎬 Film: @a · Dance: @b @c" from the clips that are really shown; "" when nobody is confirmed."""
    groups: dict[str, list[str]] = {}
    for source in sources:
        if source.get("used", True):
            for p in source.get("creators") or []:
                groups.setdefault(p["role"], []).append(mention(p, platform))
    seen: set[str] = set()
    parts, count = [], 0
    for role, (label, _) in ROLES.items():
        names = [n for n in dict.fromkeys(groups.get(role) or []) if not (n in seen or seen.add(n))][:MAX_MENTIONS - count]
        if label and names:
            count += len(names)
            plain = any(not n.startswith("@") for n in names)
            parts.append(f"{label}: " + (", " if plain else " ").join(names))
    return ("🎬 " + " · ".join(parts)) if parts else ""


def expected(sources, platform: str) -> set[str]:
    return set(re.findall(r"@[a-z0-9._-]+", line(sources, platform)))


def check(metadata: dict) -> None:
    """Before the mail and again before publication: no blocked scene, and every @name in the caption belongs to a
    confirmed creator of a clip that is shown (or to the artist)."""
    for detail in metadata.get("creator_details") or []:
        if detail.get("blocked"):
            raise RuntimeError("Scene without cleared rights in the Reel: " + detail["blocked"])
    from .captions import own_handle
    sources, own = metadata.get("footage_sources") or [], own_handle()
    for key, platform in (("caption", "instagram"), ("caption_tiktok", "tiktok")):
        text = metadata.get(key)
        if not text:
            continue
        head, _, _ = str(text).partition("\n#")
        found = {m.rstrip(".") for m in re.findall(r"(?<![\w/])@[a-z0-9._-]+", head)} - {"@" + own}
        wanted = {m.rstrip(".") for m in expected(sources, platform)}
        if found != wanted:
            raise RuntimeError(f"Mentions of the {platform} caption do not match the confirmed creators")


# ---- approval mail ------------------------------------------------------------------------------
def entries(videos) -> dict:
    """Archive records of the Reel's private scenes (read once per run, together with the archive)."""
    from . import scene_store
    ids = [str(v.id) for v in videos if scene_store.ID.fullmatch(str(v.id))]
    if not ids or not scene_store.configured():
        return {}
    index = scene_store.runtime()[2]
    return {cid: index[cid] for cid in ids if cid in index}


def details(sources, found: dict) -> list[dict]:
    """What the private mail shows, one entry per original of the shown clips."""
    out: dict[str, dict] = {}
    for i, source in enumerate(sources):
        entry = found.get(source.get("id")) or {}
        if not source.get("used", True) or not entry.get("private_scene"):
            continue
        record = entry.get("creators") or {}
        key = str(entry.get("source_hash") or source["id"])
        row = out.setdefault(key, {
            "original": record.get("id") or entry.get("camera_id") or key[:12], "clips": [], "people": people(record),
            "post": str(record.get("original_post_url") or ""), "permission": permission(entry),
            "scope": list(record.get("permission_scope") or ()), "people_consent": record.get("people_consent"),
            "licence_author": entry.get("creator_name") or "", "licence": entry.get("licence") or "",
            "blocked": blocked(entry), "prep": []})
        row["clips"].append(i + 1)
        row["prep"] += [w for w in (entry.get("prep") or {}).get("warnings") or [] if w not in row["prep"]]
    return list(out.values())


def _say(row: dict) -> tuple[list[tuple[str, str]], list[str]]:
    """((text, link) for every person, remarks) of one original."""
    who = []
    for p in row["people"]:
        label = p["name"] or "@" + next(iter(p["handles"].values()))
        part = ROLES[p["role"]][1] if p["role"] else "Rolle offen"
        links = [(f"@{h} ({PLATFORMS[k][0]})", PLATFORMS[k][1].format(h)) for k, h in p["handles"].items()]
        who.append((f"{label} – {part}, {CONFIDENCE[p['confidence']]}", ""))
        who += links
    if row["licence_author"]:
        who.append((f"{row['licence_author']} – {row['licence']}", ""))
    notes = ["Rechte: " + PERMISSIONS.get(row["permission"], "ungeklärt")]
    if not who:
        notes.append("Creator unbekannt")
    elif any(p["confidence"] != "confirmed" for p in row["people"]):
        notes.append("nicht in der Caption, weil unbestätigt")
    if row["people_consent"] is None and row["permission"] != "licensed":
        notes.append("Einwilligung erkennbarer Personen nicht hinterlegt")
    return who, notes + row["prep"]


def edit_link() -> str:
    repo = os.getenv("GITHUB_REPOSITORY", "")
    return f"https://github.com/{repo}/actions/workflows/creator-data.yml" if repo else ""


def mail_text(metadata: dict) -> str:
    rows = metadata.get("creator_details") or []
    lines = []
    for row in rows:
        who, notes = _say(row)
        lines.append(f"- {row['original']} (Clip {', '.join(map(str, row['clips']))}): "
                     + "; ".join([t + (f" {u}" if u else "") for t, u in who] + notes)
                     + (f"; Beitrag: {row['post']}" if row["post"] else ""))
    text = ("CREATOR\n" + "\n".join(lines) + "\n") if lines else ""
    if lines and edit_link():
        text += f"Nachtragen oder berichtigen: {edit_link()}\n"
    if metadata.get("caption_tiktok"):
        text += f"\nCaption auf TikTok:\n{metadata['caption_tiktok']}\n"
    return text + ("\n" if text else "")


def mail_html(metadata: dict) -> str:
    """Creators with their profiles, rights and open points, and the captions as they would be posted."""
    h = lambda v: html.escape(str(v), quote=True)       # noqa: E731
    head = '<p style="font-size:12px;font-weight:700;color:#202b36;margin:24px 0 6px">{}</p>'
    small = 'style="font-size:13px;line-height:1.55;color:#4b5563;margin:0 0 8px"'
    link = lambda text, url: f'<a href="{h(url)}" style="color:#606d81;text-decoration:underline">{h(text)}</a>'    # noqa: E731
    out = ""
    rows = metadata.get("creator_details") or []
    if rows:
        out += head.format("CREATOR")
        for row in rows:
            who, notes = _say(row)
            parts = [link(t, u) if u else h(t) for t, u in who] + [h(n) for n in notes]
            if row["post"].startswith("https://"):
                parts.append(link("Originalbeitrag", row["post"]))
            out += f'<p {small}><b>{h(row["original"])}</b> · Clip {h(", ".join(map(str, row["clips"])))}<br>{" · ".join(parts)}</p>'
        if edit_link():
            out += f'<p {small}>{link("Creator nachtragen oder berichtigen", edit_link())}</p>'
    for key, label in (("caption", "CAPTION"), ("caption_tiktok", "CAPTION AUF TIKTOK")):
        if metadata.get(key):
            out += head.format(label) + f'<p {small}>{h(metadata[key]).replace(chr(10), "<br>")}</p>'
    return out


# ---- correction by hand -------------------------------------------------------------------------
FORM = {"name": "creator_name", "handle": "creator_handle", "platform": "creator_platform", "role": "creator_role",
        "permission": "usage_permission"}


def correct(records: dict, clips: dict, which: str, given: dict) -> int:
    """The owner's correction for one original (its id, a scene id, the start of its checksum) or for every original on
    which the user name `which` was read. What the owner enters counts as confirmed."""
    which = which.strip()
    ids = {str(e.get("camera_id") or ""): e.get("source_hash") for e in clips.values()}
    ids |= {cid: e.get("source_hash") for cid, e in clips.items()}
    known = {e.get("source_hash") for e in clips.values()} | set(records)
    hits = {ids[which]} if which in ids and which else set()
    if not hits and len(which) >= 12:
        hits = {s for s in known if s and s.startswith(which.lower())}
    if not hits:
        name = which.lstrip("@").lower()
        hits = {s for s, r in records.items() if any(name in p["handles"].values() for p in people(r))}
    if not hits:
        raise ValueError("No original found for this entry")
    change = {FORM[k]: v.strip() for k, v in given.items() if k in FORM and str(v or "").strip() not in ("", "unverändert")}
    if given.get("tiktok_handle"):
        change["creator_handles"] = {"tiktok": given["tiktok_handle"].strip()}
    for key in ("creator_role", "creator_platform", "usage_permission"):
        if key in change:
            change[key] = change[key].split(" ")[0].lower()
    probe = person(change, "confirmed", "creator_")
    if ("creator_handle" in change and not probe["handles"]) or ("creator_role" in change and not probe["role"]) \
            or change.get("usage_permission", "granted") not in PERMISSIONS or not change:
        raise ValueError("Entry incomplete or not valid")
    if change.get("usage_permission") == "granted":
        change["permission_scope"] = list(SCOPE)        # the form asks for exactly this permission
    if any(k.startswith("creator_") for k in change):
        change["metadata_confidence"] = "confirmed"
    by_hash = {e.get("source_hash"): e.get("camera_id") for e in clips.values()}
    for sha in hits:
        records[sha] = {**({"id": by_hash[sha]} if by_hash.get(sha) else {}), **records.get(sha, {}), **change}
    return len(hits)


def main() -> int:
    """The form's step: reads the entries from the event file, so that nothing of them appears in the public log."""
    from . import scene_store
    with open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8") as stream:
        given = json.load(stream).get("inputs") or {}
    client, _, clips = scene_store.runtime()
    which = str(given.get("original") or "")
    try:
        count = write(client, lambda records: correct(records, clips, which, given), "Creator data corrected by the owner")
    except ValueError as exc:
        print("::error::" + str(exc))       # fixed texts only
        return 1
    print(f"Creator data stored for {count} original(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
