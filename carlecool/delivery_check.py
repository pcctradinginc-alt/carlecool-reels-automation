"""Pre-delivery checklist (Creative Director System V2, owner brief 13 Dec 2026).

Runs in review.deliver BEFORE an approval issue is created or a mail is sent. Every item is
measured on the delivered metadata and file; a failed hard item stops the delivery
(fail closed: no mail, the slot stays open for a retry). The result is stored in the
metadata (``delivery_check``) and shown in the mail.

Items:
  file        the MP4 on disk has the SHA-256 the approval is bound to
  format      1080x1920, final quality gate without errors
  rights      every source passes approve.validate_footage_rights (licence / credit)
  director    a known director; a regular slot uses exactly the rotation's director and
              the director file's current version
  theme       the theme belongs to that director
  topic       every USED clip passes the binding theme rule (title / search query)
  hashtags    no caption hashtag names an excluded topic (#equestrian on motorsport)
  rules       the director's hard cut rules (min / max shot, special transitions) hold
  one_video   a regular slot delivers exactly one video (no variant B, no hook batch)
  slot        a regular slot is reserved for THIS run in the production journal

Only for the BLUR CLUB EP, all of them hard:
  text, sound, cuts, loop   the must-haves measured on the finished file (quality_gate.required); a Reel without
              these measurements is not delivered
  creators    exactly the confirmed creators of the shown clips are named, and no scene with open rights is in it
  project     song and theme belong to the active project
"""
from __future__ import annotations

import hashlib
from pathlib import Path


def _item(name: str, ok: bool | None, detail: str = "", hard: bool = True) -> dict:
    return {"item": name, "ok": ok, "detail": detail, "hard": hard}


def checklist(metadata: dict, *, slot: str | None = None, run_id: int | None = None,
              journal_record: dict | None = None) -> list[dict]:
    from . import direction, rotation, theme_gate
    out: list[dict] = []
    facts = metadata.get("reel_facts") or {}
    original = Path(str(metadata.get("output") or ""))
    if original.is_file():
        digest = hashlib.sha256(original.read_bytes()).hexdigest()
        out.append(_item("file", digest == metadata.get("sha256"), "SHA-256 of the rendered master"))
    else:
        out.append(_item("file", False, "rendered master missing"))
    quality = metadata.get("final_quality") or {}
    out.append(_item("format", metadata.get("resolution") == "1080x1920" and not quality.get("errors"),
                     f"{metadata.get('resolution')}, quality errors {quality.get('errors') or 'none'}"))
    try:
        from .approve import validate_footage_rights
        validate_footage_rights(metadata)
        out.append(_item("rights", True, f"{len(metadata.get('footage_sources') or [])} sources checked"))
    except Exception as exc:
        out.append(_item("rights", False, f"{type(exc).__name__}: {exc}"))

    director = facts.get("director")
    v2 = direction.is_v2(director)
    if slot:
        try:
            wanted = rotation.parse_key(slot).director
        except Exception as exc:
            wanted = None
            out.append(_item("director", False, f"slot {slot} unreadable: {exc}"))
        if wanted is not None:
            version_ok = facts.get("director_version") == direction.version(director)
            out.append(_item("director", director == wanted and version_ok,
                             f"slot {slot}: rotation {wanted}, Reel {director} v{facts.get('director_version')}"))
    else:
        out.append(_item("director", bool(director), f"manual test: {director}", hard=False))

    theme = facts.get("theme")
    if v2:
        from . import directors
        out.append(_item("theme", theme in ((directors.get(director) or {}).get("themes") or {}),
                         f"{director} / {theme}"))
        rule = theme_gate.topic_rule(director, theme)
        used = [s for s in metadata.get("footage_sources") or [] if s.get("used")]
        off = []
        for s in used:
            if s.get("signature"):  # wanted signature inserts (US flag, Range Rover)
                continue
            why = theme_gate.topic_reason(str(s.get("title") or ""), str(s.get("motif") or ""), rule) if rule else None
            if why:
                off.append(f"{s.get('id')}: {why}")
        out.append(_item("topic", rule is not None and not off,
                         f"{len(used)} used clips on theme" if not off else "; ".join(off[:5])))
        tags = list((metadata.get("caption_variant") or {}).get("hashtags") or facts.get("hashtags") or [])
        previous = theme_gate.TOPIC
        try:
            theme_gate.TOPIC = rule
            bad = theme_gate.hashtag_conflicts(tags)
        finally:
            theme_gate.TOPIC = previous
        out.append(_item("hashtags", not bad, "no conflicting hashtags" if not bad else " ".join(bad)))
        report = (facts.get("direction") or {}).get("compliance") or {}
        broken = direction.deviations(report)
        # owner, 14 Dec: director rules are reported deviations, never a stopped delivery
        out.append(_item("rules", bool(report) and not broken,
                         "director rules measured and kept" if report and not broken
                         else ("; ".join(broken) or "not measured"), hard=False))
        soft = [k[:-3] for k, v in report.items() if k.endswith("_ok") and v is False]
        out.append(_item("rules_soft", not soft, "outside the director's range: " + ", ".join(soft) if soft
                         else "all measured shares in range", hard=False))
    if (facts.get("theme") or "") == "blur_club":
        from . import creators, project
        measured = {i.get("item"): i for i in metadata.get("must_haves") or []}
        for name in ("text", "sound", "cuts", "loop"):
            found = measured.get(name) or {"ok": False, "detail": "not measured"}
            out.append(_item(name, found["ok"] is True, str(found["detail"])))
        try:
            creators.check(metadata)
            names = sorted(creators.expected(metadata.get("footage_sources") or [], "instagram"))
            out.append(_item("creators", True, "named: " + " ".join(names) if names else "no confirmed creator among the shown clips"))
        except RuntimeError as exc:
            out.append(_item("creators", False, str(exc)))
        why = project.locked(metadata.get("track_id"), facts.get("theme"))
        out.append(_item("project", not why, why or f"active project {project.mode()}"))
    if slot:
        one = facts.get("trend_variant") not in ("B",) and not metadata.get("hook_variants") \
            and not facts.get("hook_mode")
        out.append(_item("one_video", one, "one video for this production"))
        rec = journal_record or {}
        reserved = rec.get("status") in ("RESERVED", "FAILED") and str(rec.get("run_id")) == str(run_id) \
            and rec.get("director") == director
        out.append(_item("slot", reserved, f"journal {slot}: {rec.get('status')} run {rec.get('run_id')}"))
    return out


def hard_failures(items: list[dict]) -> list[str]:
    return [f"{i['item']}: {i['detail']}" for i in items if i["hard"] and i["ok"] is not True]


def mail_lines(items: list[dict]) -> list[str]:
    return [f"{'✓' if i['ok'] else ('–' if i['ok'] is None else '✗')} {i['item']}: {i['detail']}" for i in items]
