"""Create a GitHub approval issue and send a Gmail SMTP review email.

An email link NEVER performs a side effect. The repository owner must post the exact
/publish comment on the approval issue to trigger the separate publishing workflow.
"""
from __future__ import annotations

import base64

import argparse
import hashlib
from html import escape as html_escape
from email.message import EmailMessage
from email.utils import make_msgid
from . import creators, project
from .mailstore import MAX_ATTACHMENT_BYTES
import json
import os
from pathlib import Path
import re
import smtplib
import subprocess
import time

import requests

MARKER_START = '<!-- CARLECOOL_APPROVAL_JSON\n'
MARKER_END = '\nEND_CARLECOOL_APPROVAL_JSON -->'


def encode_issue_data(data: dict) -> str:
    # "@" as an escape: a creator's name in the public issue must never notify a GitHub user of that name
    return MARKER_START + json.dumps(data, ensure_ascii=False, sort_keys=True).replace("@", "\\u0040") + MARKER_END


def decode_issue_data(body: str) -> dict:
    if not body or body.count(MARKER_START) != 1 or body.count(MARKER_END) != 1:
        raise ValueError('Issue has no unique CarleCool approval payload')
    raw = body.split(MARKER_START, 1)[1].split(MARKER_END, 1)[0]
    data = json.loads(raw)
    if not isinstance(data, dict) or not isinstance(data.get('run_id'), int) or not str(data.get('sha256', '')):
        raise ValueError('Missing fixed approval identity')
    return data


READ_WAITS = (2, 8)  # seconds before the second and the third try of a read
PASSING = (429, 500, 502, 503, 504)  # answers that go away by themselves


def read_again(send):
    """Answer of a READ, tried again when GitHub fails for a moment.

    28 Dec (runs 52001835281, 52238974668): one failed read of the footage catalogue threw a
    finished Reel away. Only for reads: a write that is sent twice could post twice. Every
    other answer (404: the file is new, 401/403: no access) is raised at once, as before."""
    for wait in (*READ_WAITS, None):
        try:
            response = send()
            response.raise_for_status()
            return response
        except (requests.ConnectionError, requests.Timeout) as exc:
            asked = None
            problem = exc
        except requests.HTTPError as exc:
            asked = (getattr(exc.response, 'headers', None) or {}).get('Retry-After')
            status = getattr(exc.response, 'status_code', None)
            if status not in PASSING and not (status == 403 and asked):  # 403 + Retry-After: too fast
                raise
            problem = exc
        if wait is None:
            raise problem
        time.sleep(min(30, max(wait, int(asked))) if str(asked or '').isdigit() else wait)


def github_request(method: str, path: str, *, json_body=None, token=None, repo=None, session=None):
    repo = repo or os.environ['GITHUB_REPOSITORY']
    token = token or os.environ['GH_TOKEN']
    if not repo.count('/') == 1:
        raise ValueError('Invalid GitHub repository')
    session = session or requests

    def send():
        return session.request(method, f'https://api.github.com/repos/{repo}/{path.lstrip("/")}',
                               headers={'Authorization': f'Bearer {token}',
                                        'Accept': 'application/vnd.github+json',
                                        'X-GitHub-Api-Version': '2022-11-28'},
                               json=json_body, timeout=30)
    if method.upper() == 'GET':
        response = read_again(send)
    else:
        response = send()
        response.raise_for_status()
    return response.json() if response.content else {}


def contents_bytes(item: dict, *, token=None, session=None) -> bytes:
    """Bytes of a GitHub contents-API item, also for files over 1 MB.

    1 Dec: data/footage-library.json reached 1,044,213 bytes; for files of 1–100 MB the
    contents API returns an EMPTY "content" (encoding "none"), which was read as an empty
    catalogue and the library was overwritten with only the newest clips. Large files are
    fetched on their own; an unreadable file raises (never "empty").

    28 Dec: first the exact version the item names (`git_url`), then `download_url`, a cache
    that may be five minutes old. Both must match the item's size and checksum."""
    content = item.get("content") or ""
    if content and item.get("encoding", "base64") == "base64":
        return base64.b64decode(content)
    if item.get("size", 0) == 0 and not item.get("download_url"):
        return b""
    urls = [url for url, start in ((str(item.get("git_url") or ""), "https://api.github.com/repos/"),
                                   (str(item.get("download_url") or ""), "https://raw.githubusercontent.com/"))
            if url.startswith(start)]
    if not urls:
        raise ValueError("Large repository file without a raw download URL")
    token = token or os.environ.get("GH_TOKEN", "")
    headers = {"Accept": "application/vnd.github.raw+json"} | ({"Authorization": f"Bearer {token}"} if token else {})
    for url in urls:
        try:
            body = read_again(lambda: (session or requests).get(url, headers=headers, timeout=60)).content
            if item.get("size") and len(body) != int(item["size"]):
                raise ValueError("Repository file download is incomplete")
            sha = str(item.get("sha") or "")
            if re.fullmatch("[0-9a-f]{40}", sha) and hashlib.sha1(b"blob %d\0" % len(body) + body).hexdigest() != sha:
                raise ValueError("Repository file download is another version")
            return body
        except (requests.RequestException, ValueError) as exc:
            problem = exc
    raise problem


def make_preview(video: Path, destination: Path) -> Path | None:
    """Mail-friendly reduced-resolution preview, not the publishing original."""
    subprocess.run(['ffmpeg', '-y', '-hide_banner', '-loglevel', 'error', '-i', str(video),
                    '-vf', 'scale=720:1280:force_original_aspect_ratio=decrease:flags=lanczos,'
                           'pad=720:1280:(ow-iw)/2:(oh-ih)/2',
                    '-c:v', 'libx264', '-preset', 'medium', '-crf', '23', '-maxrate', '3500k',
                    '-bufsize', '7000k', '-pix_fmt', 'yuv420p',
                    '-c:a', 'aac', '-b:a', '160k', '-movflags', '+faststart',
                    str(destination)], check=True, stdout=subprocess.DEVNULL)
    return destination if destination.stat().st_size <= MAX_ATTACHMENT_BYTES else None


def make_full_hd_copy(video: Path, destination: Path) -> Path | None:
    """1080×1920 copy that fits a Gmail attachment (bitrate from the length) — the same
    quality the Reels were published in before the cached master existed."""
    p = subprocess.run(['ffmpeg', '-hide_banner', '-i', str(video)], capture_output=True, text=True)
    import re as _re
    m = _re.search(r'Duration: (\d+):(\d+):([\d.]+)', p.stderr)
    seconds = (int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))) if m else 30.0
    kbps = max(1500, int(MAX_ATTACHMENT_BYTES * 8 / max(1.0, seconds) / 1000 * 0.9) - 192)
    subprocess.run(['ffmpeg', '-y', '-hide_banner', '-loglevel', 'error', '-i', str(video),
                    '-c:v', 'libx264', '-preset', 'slow', '-b:v', f'{kbps}k', '-maxrate', f'{int(kbps * 1.15)}k',
                    '-bufsize', f'{kbps * 2}k', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '160k',
                    '-movflags', '+faststart', str(destination)], check=True, stdout=subprocess.DEVNULL)
    return destination if destination.stat().st_size <= MAX_ATTACHMENT_BYTES else None


def prepare_delivery(metadata: dict, run_id: int, metadata_path: Path | None = None) -> dict:
    """Store the master when configured, or use the Gmail-attached original."""
    from . import masterstore
    from .human_moments import is_family

    # Deliver family reels through Gmail even when the Actions cache is configured.
    if any(is_family(clip_id) for clip_id in metadata.get('video_ids') or []):
        if 'master_storage' in metadata:
            metadata = dict(metadata)
            metadata.pop('master_storage')
            if metadata_path is not None:
                metadata_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding='utf-8')
        return metadata
    if not masterstore.configured():
        return metadata
    location = masterstore.upload_master(Path(metadata['output']), run_id=run_id,
                                         sha256=metadata['sha256'])
    metadata = dict(metadata, master_storage=location)
    if metadata_path is not None:
        metadata_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding='utf-8')
    print('Full-quality master stored privately:', location['bytes'], 'bytes')
    return metadata


def _safe_public_link(url: str, *, host: str) -> str:
    """Reject injection, redirect tricks, and non-HTTPS links in private email."""
    from urllib.parse import urlsplit
    if not url:
        return ""
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or parsed.hostname != host or
            parsed.username or parsed.password or parsed.port not in (None, 443)
            or parsed.fragment or len(url) > 1000):
        return ""
    return url


def _style_line(metadata: dict) -> str:
    """'Lana / Americana · cover: a rider … · Skater ✓ · Frau ✓' for the review mail."""
    style = metadata.get("style") or {}
    parts = [str(style.get("label") or "v4 default")]
    if style.get("basis"):
        parts.append(str(style["basis"]))
    signature = metadata.get("signature") if isinstance(metadata.get("signature"), dict) else {}  # V3 sport: may be a bool
    for role, name in (("skater", "Skater"), ("friends", "Freunde"), ("flag", "Flagge"), ("gear", "Analog-Gear"),
                       ("woman", "Frau"), ("car", "Porsche/Klassiker"), ("americana", "Americana"),
                       ("motif", "Cover-Motiv")):
        parts.append(f"{name} {'✓' if role in signature else '–'}")
    facts = metadata.get("reel_facts") or {}
    if facts.get("length_bucket"):
        parts.append(f"Länge {facts.get('length_s')}s ({facts['length_bucket']})")
    if metadata.get("performance_summary"):
        parts.append(str(metadata["performance_summary"]))
    return " · ".join(parts) + "  (ändern: /revise stil lana|rubin|night|auto)"


WARNINGS_DE = {"actual montage has repeated sources": "Clips wiederholen sich"}
SEEN = (("woman", "Frau"), ("friends", "Freunde"), ("skater", "Skater"), ("car", "Klassiker"), ("flag", "Flagge"),
        ("gear", "Analog-Gear"), ("americana", "Americana"), ("motif", "Cover-Motiv"))


def _quality_short(metadata: dict) -> str:
    q = metadata.get("final_quality")
    if not q:
        return "nicht geprüft"
    out = ["Technik ✓" if not q["errors"] else "Technik ✗",
           f"{q['distinct_sources']} verschiedene Clips in {q['shots']} Einstellungen"]
    if q["warnings"]:
        out.append("Hinweis: " + ", ".join(WARNINGS_DE.get(w, w.replace("text in picture: shot", "Schrift im Bild: Einstellung"))
                                           for w in q["warnings"]))
    sync = metadata.get("motion_sync") or {}
    if sync.get("points"):  # audit 16 Dec: measured in the finished Reel, not the plan
        out.append(f"Bewegung auf Beat: {sync['within_one_frame']}/{sync['points']} exakt "
                   f"(Median {sync['median_abs_ms']} ms)")
    moved = [t for t in metadata.get("text_in_picture") or [] if t.get("action") != "unresolved"]
    if moved:
        out.append(f"Schrift im Bild weggezoomt/verschoben: {len(moved)} Einstellung(en)")
    return " · ".join(out)


def facts_rows(metadata: dict) -> list[tuple[str, str]]:
    """Owner, 10 Dec ("gestalte übersichtlicher"): the mail's fact block, one short line per point."""
    from collections import Counter
    style_name, _, theme_name = lineup(metadata).partition(" | ")
    style_name = style_name or str((metadata.get("style") or {}).get("label") or "–")
    signature = metadata.get("signature") if isinstance(metadata.get("signature"), dict) else {}  # V3 sport: may be a bool
    seen = [name for role, name in SEEN if role in signature]
    counts = Counter(str(x.get("provider") or "unbekannt") for x in metadata.get("footage_sources", []))
    sources = " · ".join(f"{k.capitalize()} {v}" for k, v in counts.most_common()) or "nicht dokumentiert"
    pace = {"slow": "Ruhig", "medium": "Musikalisch", "fast": "Dynamisch"}.get(
        (metadata.get("creative_profile") or {}).get("pace", "medium"), "Musikalisch")
    trend = (metadata.get("reel_facts") or {}).get("trend_id")
    v2_rows = director_rows(metadata)
    now = project.mail_rows(metadata)
    if v2_rows:
        return now + [("THEMA", theme_name or "–")] + chapter_row(metadata) + v2_rows + format_row(metadata) + v3_rows(metadata) + [("BILDER", sources),
                                                           ("QUALITÄT", _quality_short(metadata))] + _health_row()
    return now + [("STIL", style_name), ("THEMA", theme_name or "–"),
            ("VIDEO", f"{round(float(metadata.get('duration', 15) or 15))} s · 9:16"),
            ("IM BILD", ", ".join(seen) or "–"), ("BILDER", sources), ("SCHNITT", pace),
            ("TREND", str(trend).replace("-", " ").title() if trend else "–"),
            ("QUALITÄT", _quality_short(metadata))] + _health_row()


def v3_rows(metadata: dict) -> list[tuple[str, str]]:
    """Creative Engine V3 block of the mail: only measured values; a missing measurement says so."""
    brief = metadata.get("creative_brief") or {}
    v3r = metadata.get("v3") or {}
    if not brief and not v3r:
        return []
    facts = metadata.get("reel_facts") or {}
    val = v3r.get("validation") or {}
    rows = []
    if brief:
        rows.append(("DUO", f"{brief.get('creative_director')} × {brief.get('creative_partner')} · {brief.get('identity')}"))
        idea = chapter_idea(metadata)       # a Reel of the EP follows its chapter, not the director's own concept
        if idea or brief.get("creative_concept"):
            rows.append(("KONZEPT", idea or str(brief["creative_concept"])))
    dur = metadata.get("duration")
    req, got = facts.get("length_requested"), facts.get("length_achieved")
    rows.append(("DAUER", ("nicht gemessen" if dur is None else f"{float(dur):.2f} s gerendert")
                 + (f" · geplant {req}, erreicht {got}" if req else "")))
    feats = metadata.get("audio_features") or {}
    bpm = feats.get("bpm") or (metadata.get("reel_facts") or {}).get("bpm")
    rows.append(("MUSIK", f"{bpm if bpm is not None else '–'} BPM · Songstelle {facts.get('excerpt', '–')} ab "
                          f"{facts.get('excerpt_start', '–')} s · Grenzen laut Analyse auf erkannten Taktanfängen (Plan)"))

    def pct(x):
        return "nicht gemessen" if x is None else f"{round(100 * float(x))} %"
    if val and not val.get("error"):
        cov = val.get("cut_measurement_coverage")
        zoom = metadata.get("beat_zoom") or {}
        rows.append(("SYNC", f"Schnitte ±80 ms zum hörbaren Schlag im fertigen Video: {pct(val.get('cut_sync_within_80ms'))} "
                             f"({val.get('cuts_checked_against_audio', val.get('cuts_checked_against_music', 0))} von "
                             f"{(val.get('cuts_planned') or 0) - (val.get('cuts_intentionally_off_grid') or 0)} geprüft"
                             + (f", Abdeckung {pct(cov)}" if cov is not None else "")
                             + (f"; {val['cuts_not_found_in_picture']} im Bild nicht erkennbar" if val.get('cuts_not_found_in_picture') else "")
                             + (f"; {val['cuts_without_audible_accent']} ohne hörbaren Akzent" if val.get('cuts_without_audible_accent') else "")
                             + (f"; {val['cuts_intentionally_off_grid']} bewusst neben dem Schlag" if val.get('cuts_intentionally_off_grid') else "")
                             + ") · "
                             f"Bewegung ±80 ms: {pct(val.get('motion_sync_within_80ms'))} "
                             f"({val.get('motion_events_measured', 0)}/{val.get('motion_events_planned', 0)} gemessen) · "
                             f"Median {val.get('median_sync_error_ms', 'nicht gemessen')} ms"
                             + (f" · Kleiner Zoom auf dem Schlag, wo der Clip keine passende Bewegung hat: {zoom['within_80ms']} von "
                                f"{zoom['planned']} im Video nachgemessen" if zoom.get("planned") else "")
                             + (f" · Ton gegenüber Plan {val['audio_offset_vs_plan_ms']:+.0f} ms"
                                if val.get('audio_offset_vs_plan_ms') is not None else " · Ton gegenüber Plan nicht gemessen")))
        loop = val.get("loop") or {}
        state = ("verifiziert" if loop.get("verified") else "gemessen, nicht verifiziert" if loop.get("measured")
                 else "gerendert, nicht messbar" if loop.get("rendered") else "kein Loop")
        lae = val.get("loop_audio_error_ms")
        rows.append(must_loop(metadata) or ("LOOP", f"{state} · Bildnaht {loop.get('seam_ratio', '–')}× · Schlag über die Naht "
                             + ("nicht gemessen (" + str(val.get('loop_evidence') or 'keine Akzente') + ")" if lae is None
                                else f"{lae} ms neben dem Takt")
                             + (" · Tonende passt nicht zum Bild" if loop.get("av_end_ok") is False else "")))
    elif val.get("error"):
        rows.append(("SYNC", "Nachmessung fehlgeschlagen: " + str(val["error"])[:120]))
    tw = v3r.get("twist") or facts.get("twist") or {}
    if tw:
        rows.append(("TWIST", (f"{tw.get('type')} – " + ("umgesetzt" if tw.get("realised") else
                                                         "nicht umgesetzt (" + str(tw.get("reason")) + ")"))
                     if tw.get("active") else f"nicht aktiv ({tw.get('reason', '–')})"))
    eff = (v3r.get("sampling") or {}).get("effects") or []
    if eff:
        rows.append(("SAMPLING", " · ".join(f"E{e['shot']} {e['kind']}"
                                            + (" ✓" if e.get("verified") else " ✗" if e.get("verified") is False else " (n. messbar)")
                                            for e in eff)))
    mc = (v3r.get("match_cuts") or {}).get("measured") or []
    if mc:
        rows.append(("MATCH CUTS", " · ".join(f"{m['cut_s']:.2f} s: {m['similarity'] if m['similarity'] is not None else 'n. messbar'}"
                                              for m in mc)))
    op = v3r.get("opening") or {}
    if op.get("measured"):
        rows.append(("ERSTE 2 S", f"{op.get('strategy')} · Score {op.get('score')} · Schärfe {op.get('sharpness')} · "
                                  f"Bewegung {op.get('motion_first_0_5s')}" + (" · " + ", ".join(op["flags"]) if op.get("flags") else "")))
    exp = facts.get("experiment")
    rows.append(("EXPERIMENT", f"Faktor {exp}" if exp else "Kontrolle"))
    ver = val.get("verdict") or {}
    if metadata.get("must_haves"):
        rows += [("TECHNIK", must_line(metadata)), ("KREATIV", "deine Abnahme – die Technikprüfung ersetzt sie nicht")]
    elif ver:
        # audit 15 Dec: the technical check of the delivered file and the owner's creative
        # acceptance are two different things; gaps are named, never shown as a pass
        tech = ver.get("technical") or ("failed" if ver.get("violations") or ver.get("status") == "limited"
                                        else "unverified" if ver.get("unmeasured") else "passed")
        text = {"passed": "bestanden ✓", "failed": "nicht bestanden: " + "; ".join(ver.get("violations") or []),
                "unverified": "nicht vollständig prüfbar"}[tech]
        if ver.get("unmeasured"):
            text += " · Messlücken: " + ", ".join(ver["unmeasured"])
        corr = [c for c in (v3r.get("corrections") or []) if c.get("fix")]
        if corr:
            text += f" · {len(corr)} Korrektur(en) mit erneuter Prüfung"
        rows.append(("TECHNIK", text))
        rows.append(("KREATIV", "deine Abnahme – die Technikprüfung ersetzt sie nicht"))
    return rows


MUST_DE = {"text": "Schrift", "sound": "Ton", "cuts": "Schnitte", "loop": "Loop"}


def must_loop(metadata: dict) -> tuple[str, str] | None:
    """The one loop measurement that counts for a Reel with must-haves: played twice in a row. The older one (last clear beat
    against the first) also reports exact loops of syncopated songs; it stays in the attached metadata, not beside this."""
    item = next((i for i in metadata.get("must_haves") or [] if i.get("item") == "loop"), None)
    if item is None:
        return None
    twice = ((metadata.get("v3") or {}).get("validation") or {}).get("twice") or {}
    if item["ok"] is not True:
        return "LOOP", f"nicht nahtlos ✗ · {item['detail']}"
    beat = twice.get("beat_error_ms")
    return "LOOP", "nahtlos ✓ · zweimal hintereinander abgespielt, ohne Sprung in Bild oder Ton" + (
        f" · Takt an der Naht {str(beat).replace('.', ',')} ms" if beat is not None else "")


def must_line(metadata: dict) -> str:
    items = metadata["must_haves"]
    bad = [i for i in items if i["ok"] is not True]
    text = ("Pflichtprüfung nicht bestanden: " + "; ".join(f"{MUST_DE.get(i['item'], i['item'])} ({i['detail']})" for i in bad) if bad else
            "Pflichtprüfung bestanden ✓ (" + ", ".join(MUST_DE.get(i["item"], i["item"]) for i in items) + ")")
    ver = (((metadata.get("v3") or {}).get("validation") or {}).get("verdict") or {})
    notes = [v for v in ver.get("violations") or [] if not v.startswith("musical loop")]
    return text + (" · Hinweis: " + "; ".join(notes) if notes else "") \
        + (" · Messlücken: " + ", ".join(ver["unmeasured"]) if ver.get("unmeasured") else "")


CHAPTER_DE = {"00": "Unschärfe → Bewegung → Klarheit", "0x": "Spannung → Explosion → Ekstase", "ff": "Nachhall → Erinnerung → Auflösung",
              "cut": "nur der Schnitt", "effect": "ein Effekt", "long": "lange Einstellungen",
              "blur_to_sharp": "Unschärfe wird genau auf dem Drop scharf", "motion_echo": "Bewegungsecho hinter dem Akzent",
              "double_exposure": "Doppelbelichtung", "urban_raw": "Urban Raw", "cover_pastel": "Cover Pastel",
              "neon_pastel": "Electronic Accents", "ballet": "Ballett", "dance": "Tanz", "club": "Club", "light": "Lichtkunst"}


ENDING_DE = {"cover": "mit Cover (im Wechsel je Song)", "plain": "ohne Cover (im Wechsel je Song)",
             "title": "nur Titel, das Cover war nicht ladbar"}


def chapter_idea(metadata: dict) -> str:
    return CHAPTER_DE.get(str((metadata.get("chapter") or {}).get("code")), "")


def intro(metadata: dict) -> str:
    """One sentence about THIS film: the chapter of the EP, or the theme (it used to promise nostalgia and skate for every one)."""
    from . import blur_club
    if chapter_idea(metadata):
        c = metadata["chapter"]
        return f"[{c['code']}] {c.get('name')}: {chapter_idea(metadata)}. {blur_club.settings()['claim']}"
    theme = lineup(metadata).partition(" | ")[2]
    return f"Thema: {theme}." if theme else ""


def art_line(metadata: dict) -> str:
    """Where the pictures of the design video lie over the film (art_cuts.py)."""
    shown = metadata["art_cuts"].get("shown") or []
    if not shown:
        return "keine, im Schnitt war kein Platz dafür"
    de = lambda s, n: f"{s:.{n}f}".replace(".", ",")  # noqa: E731
    return f"{len(shown)} kurze Einblendungen aus einem Design-Video: " + " · ".join(
        f"bei {de(a['from_s'], 1)} s ({de(a['seconds'], 2)} s)" for a in shown)


def chapter_row(metadata: dict) -> list[tuple[str, str]]:
    """BLUR CLUB: which Reel of the EP this is, and whether its effect was found in the finished picture."""
    from .blur_club import GROUPS, settings
    c = metadata.get("chapter") or {}
    if not c.get("code"):
        return []
    say = lambda key: CHAPTER_DE.get(key, str(key))  # noqa: E731
    shown, text = c.get("effect_shown") or [], say(c.get("form"))
    if c.get("effect"):
        text = say(c["effect"]) + (" ✓" if True in shown else " ✗ nicht im Bild" if False in shown else
                                   " (n. messbar)" if shown else " – nicht umsetzbar in diesem Songteil")
    mix = metadata.get("blur_club_mix") or {}
    parts = [f"{say(g)} {round(100 * mix[g + '_share'])} %" for g in GROUPS if mix.get(g + "_share")]
    return [("KAPITEL", f"[{c['code']}] {c.get('name')} · Variante {c.get('variant')}: {text} · {say(c.get('colour'))}")] \
        + ([("ENDE", ENDING_DE[c["ending"]])] if c.get("ending") in ENDING_DE else []) \
        + ([("KUNST-SCHNITTE", art_line(metadata))] if metadata.get("art_cuts") else []) \
        + ([("BILDANTEILE", " · ".join(parts)), ("RICHTWERT", "über alle Reels, nicht je Reel: " + " · ".join(
            f"{say(g)} {round(100 * share)} %" for g, share in settings()["shares"][settings()["phase"]].items()))] if parts else [])


def format_row(metadata: dict) -> list[tuple[str, str]]:
    """Audit 16 Dec: the story format and whether the material allowed it."""
    from .formats import LABELS
    info = metadata.get("story_format") or {}
    name = info.get("format")
    if not name:
        return []
    text = LABELS.get(name, name)
    if not info.get("applied"):
        text += f" – nicht umsetzbar ({info.get('why_not') or 'Material'})"
    elif name == "unfinished_action":
        text += (f" – Einstieg in der Aktion, Auflösung in Einstellung {info['resolution_slot'] + 1} "
                 f"bei {info['accent_s']:.1f} s")
    elif name == "impossible_loop":
        seam = metadata.get("loop_seam")
        text += " – Ende fließt in den Anfang" + (f" (Naht {seam}×)" if seam is not None else "")
    elif name == "perfect_sync":
        sync = metadata.get("motion_sync") or {}
        text += f" – {info.get('sync_points', 0)} Bewegungen auf dem Beat" + (
            f", {sync['within_one_frame']}/{sync['points']} exakt" if sync.get("points") else "")
    return [("FORMAT", text)]


def _health_row() -> list[tuple[str, str]]:
    """Audit, 13 Dec: what went wrong in this run, visible in the mail."""
    from .health import mail_line
    line = mail_line()
    return [("LAUF", line.removeprefix("Lauf-Hinweise: "))] if line else []


def footage_summary(metadata):
    from collections import Counter
    counts = Counter(x.get("provider", "unknown") for x in metadata.get("footage_sources", []))
    return ", ".join(f"{k}: {v}" for k, v in sorted(counts.items())) or "nicht dokumentiert"


def quality_summary(metadata):
    q = metadata.get("final_quality")
    if not q:
        return "Keine Endproduktprüfung dokumentiert"
    return ("Technik: " + ("bestanden" if not q["errors"] else "Fehler")
            + "; Szenenquellen: " + str(q["distinct_sources"]) + "/" + str(q["shots"])
            + "; Hinweise: " + (", ".join(q["warnings"]) or "keine"))


def review_plain_text(issue_url: str, metadata: dict, *, direct_links: dict | None = None,
                      clip_text: str = "") -> str:
    """Copy-friendly alternatives to HTML mail, never publish on link open."""
    title = str(metadata.get("song_label") or metadata.get("title", "Neuer Track"))
    profile = metadata.get("creative_profile") or {}
    duration = round(float(metadata.get("duration", 15) or 15))
    ai = any(x.get("provider") == "ai" for x in metadata.get("footage_sources", []))
    footage_label = footage_summary(metadata)
    if issue_url:
        actions = (
            f"DEIN FREIGABELINK:\n{issue_url}\n\n"
            "Nach dem Öffnen bei GitHub EXAKT EINEN Kommentar eingeben:\n"
            "  /publish instagram     - nur Instagram\n"
            "  /publish tiktok        - nur TikTok\n"
            "  /publish both          - TikTok und Instagram\n\n"
            "Vor der Veröffentlichung werden Kontoverbindung über Zernio und Freigaben geprüft.\n"
            "Mit /publish tiktok oder /publish both bestätigst du ausdrücklich,\n"
            "dass du das MP4 geprüft hast und es öffentlich auf TikTok erscheinen darf.\n"
        )
    else:
        actions = (
            "TESTVORSCHAU – keine Freigabe und keine Veröffentlichung.\n"
            "Bei der echten Freigabe stehen Instagram, TikTok und beide Plattformen zur Wahl.\n"
        )
    tag = (variant_label(metadata).split(" – ")[0] + " ") if variant_label(metadata) else ""
    if issue_url and direct_links:
        actions = (
            "DEINE VIER SICHEREN FREIGABELINKS (48 Stunden gültig):\n"
            f"{tag}auf TikTok: {direct_links['tiktok']}\n"
            f"{tag}auf Instagram: {direct_links['instagram']}\n"
            f"{tag}auf TikTok & Instagram: {direct_links['both']}\n"
            f"Nicht veröffentlichen (Gründe auf der Seite wählen, Mehrfachauswahl): {direct_links['discard']}\n\n"
            "Jeder Link öffnet eine Bestätigungsseite. Erst ein zweiter Klick "
            "mit ausdrücklicher Zustimmung löst die Entscheidung aus.\n"
            "Die Ablehnung verwirft den Entwurf und meldet dein Urteil "
            "ans System zurück (es lernt daraus); die E-Mail bleibt im Postfach.\n"
            "Ohne Entscheidung schließt sich der Entwurf nach 3 Tagen von selbst (kein Urteil).\n"
        )
    elif issue_url:
        actions += "  /reject                       - Ablehnen / nicht veröffentlichen\n"
    return (
        "CARLECOOL  /  CREATIVE REVIEW\n\n"
        + (f"STIL | THEMA: {lineup(metadata)}\n\n" if lineup(metadata) else "")
        + (f"{variant_label(metadata).upper()}\n{_variant_note(metadata)}\n\n" if variant_label(metadata) else "")
        + f"{title}\n{duration} Sekunden · 9:16 Reel · MP4 im Anhang\n\n"
        "Ein neuer visueller Entwurf ist bereit. Bitte erst das Video ansehen, "
        "dann den nächsten Schritt auswählen.\n\n"
        + actions + "\n"
        + (clip_text + "\n" if clip_text else "")
        + "".join(f"{k:<9} {v}\n" for k, v in facts_rows(metadata)) + "\n"
        "Das MP4 ist nur dieser privaten Mail beigefügt. "
        "Ein Link allein löst niemals eine Veröffentlichung aus.\n\n"
        + _trend_line(metadata) +
        f"Musik: {metadata.get('permalink', '')}\n"
        + (f"Spotify (für die Bio): {_spotify()}\n" if _spotify() else "") + "\n"
        f"Caption:\n{metadata.get('caption', '')}\n\n" + creators.mail_text(metadata)
    )


def _trend_line(metadata: dict) -> str:
    """Trend scout in the review mail (owner, 28 Nov: shadow mode — suggestions only)."""
    facts = metadata.get("reel_facts") or {}
    mode = facts.get("trend_mode")
    if not mode or mode == "off":
        return ""
    idea = facts.get("trend_idea")
    applied = facts.get("trend_id")
    head = "TREND-SCOUT (nur Vorschlag)" if mode == "shadow" else "TREND"
    if applied:
        return f"{head}: angewendet – {applied} (Gruppe {facts.get('trend_bucket')})\n"
    if idea:
        return f"{head}: Idee – {idea} (Gruppe {facts.get('trend_bucket')}; nicht angewendet)\n"
    return f"{head}: kein passender Trend – das ist ein gültiges Ergebnis\n"


def variant_label(metadata: dict) -> str:
    """Owner, 28 Nov: two Reels per run — A without trend, B with trend. '' = single Reel."""
    facts = metadata.get("reel_facts") or {}
    if facts.get("hook_mode") in ("winner", "test"):
        mode = "Gewählter Einstieg" if facts["hook_mode"] == "winner" else "Einstiegstest"
        return f"{mode}: {facts['hook_strategy']}"
    v = facts.get("trend_variant")
    if v == "A":
        return "Variante A – ohne Trend"
    if v == "B":
        name = ((metadata.get("creative_plan") or {}).get("trend_variant") or {}).get("name") or facts.get("trend_id")
        return f"Video – mit Trend ({name})"  # owner, 10 Dec: "Video" instead of "Variante B"
    return ""


STYLE_NAMES = {"lana": "LANA", "night": "NIGHT", "lana_goodvibes": "LANA GOODVIBES",
               # Creative Director System V2 (13 Dec 2026)
               "dexter_navy": "DEXTER NAVY × GORDON VON STEINER", "woodkid": "WOODKID × FLEUR FORTUNÉ",
               "anthony_mandler": "ANTHONY MANDLER × RINGAN LEDWIDGE",
               "diamond_visuals": "DIAMOND VISUALS × PIETRO BIZ BIASIA × TYRUS",
               "the_blaze": "THE BLAZE (historical)", "sport": "RUPERT SANDERS × MARK ROMANEK × KIM GEHRIG",
               "visual_sampling": "FRANÇOIS ROUSSELET × OSCAR HUDSON"}


def mail_subject(metadata: dict) -> str:
    """V2: "CARLECOOL | THE BLAZE | Motorsport | Songtitel"; V1 Reels keep their old subject."""
    from . import direction
    facts = metadata.get("reel_facts") or {}
    song = metadata.get("song_label") or metadata.get("title") or ""
    if direction.is_v2(facts.get("director")):
        name, _, theme = lineup(metadata).partition(" | ")
        test = "" if facts.get("production") == "regular" else " | TEST"
        ep = facts.get("ep") or {}
        if ep:   # three Reels of one EP: the subject says which one this is
            theme = f"BLUR CLUB [{ep.get('chapter')}] {ep.get('variant')}"
        return f"CARLECOOL | {name} | {theme or '–'} | {song}{test}"
    line = lineup(metadata)
    return f"CarleCool | {line + ' | ' if line else ''}Video zur Freigabe: {song}"


def director_rows(metadata: dict) -> list[tuple[str, str]]:
    """V2 fact rows: director, theme, song, song part, length, clips, idea, image world,
    measured rule check and the pre-delivery checklist."""
    from . import direction
    facts = metadata.get("reel_facts") or {}
    if not direction.is_v2(facts.get("director")):
        return []
    d = facts.get("direction") or {}
    comp = d.get("compliance") or {}
    dram = d.get("dramaturgy") or {}
    used = [s for s in metadata.get("footage_sources") or [] if s.get("used")]
    excerpt = {"hook": "Hook", "second": "zweiter Teil", "start": "Anfang"}.get(str(facts.get("excerpt")),
                                                                                str(facts.get("excerpt") or "–"))
    def pct(x):
        return "–" if x is None else f"{round(100 * float(x))} %"

    def measured(name, label):
        # P0 13 Dec: never a bare "100 %" measured on a fraction of the Reel
        share = comp.get(f"{name}_share")
        if share is None:
            return ""
        cov = comp.get(f"{name}_coverage")
        if cov is None or cov >= 0.995:
            return f" · {label} {pct(share)}"
        low, high = (comp.get(f"{name}_share_bounds") or [None, None])[:2]
        return f" · {label} {pct(share)} (gemessen {pct(cov)} der Laufzeit, gesamt {pct(low)}–{pct(high)})"
    rule_line = (f"Ø Szene {comp.get('avg_shot_s', '–')} s · Slow Motion {pct(comp.get('slowmo_share'))} · "
                 f"S/W {pct(comp.get('bw_share'))} · Archiv {pct(comp.get('archive_share'))}"
                 + measured("people", "Menschen") + measured("emotion", "Emotion (Schätzung)"))
    off = [k[:-3] for k, v in comp.items() if k.endswith("_ok") and v is False]
    checks = metadata.get("delivery_check") or []
    rows = [("REGISSEUR", f"{STYLE_NAMES.get(facts['director'], facts['director'])} (v{d.get('version') or '–'})"
             + (" · regulärer Slot " + str(facts.get("slot")) if facts.get("slot") else " · manueller Test")),
            ("SONG", f"{metadata.get('song_label') or metadata.get('title')} · Songstelle {excerpt} "
                     f"ab {facts.get('excerpt_start', '–')} s"),
            ("LÄNGE", f"{facts.get('length_s', '–')} s · {len(used)} Clips · {comp.get('shots', '–')} Einstellungen"),
            ("IDEE", f"{d.get('identity') or '–'}: Einstieg {dram.get('opening', '–')}, Höhepunkt "
                     f"{dram.get('payoff', '–')}, Ende {dram.get('ending', '–')}"),
            ("BILDWELT", " · ".join(x for x in (str(d.get("bildwelt") or ""), str(d.get("dominant_colour") or ""),
                                                str(d.get("colour_hex") or "")) if x) or "–"),
            ("REGELN", rule_line + (" · außerhalb: " + ", ".join(off) if off else " · alle gemessenen Regeln ✓"))]
    devs = comp.get("rule_deviations") or [f"quota: {x}" for x in comp.get("quota_deviations") or []]
    if devs:
        rows.append(("ABWEICHUNG", "Director-Regel nicht erreicht (gemeldet, nicht blockierend): " + ", ".join(devs)))
    if facts.get("edit_arm"):
        rows.append(("TEST", "Ein-Szenen-Test, Paar " + str(facts["edit_pair"]) + ": "
                     + ("eine Szene ohne Schnitt" if facts["edit_arm"] == "one_scene" else "Montage (Vergleich)")))
    if facts.get("opening_arm") or facts.get("opening_arm_missed"):
        rows.append(("TEST", "Anfangs-Test: " + (
            "zählt nicht, der geplante Einstieg war mit diesem Material nicht möglich" if facts.get("opening_arm_missed")
            else "stärkstes Bild zuerst" if facts["opening_arm"] == "peak" else "bisheriger Einstieg (Vergleich)")))
    if facts.get("material_fallback"):
        rows.append(("MATERIAL", str(facts["material_fallback"])))
    if checks:
        bad = [c["item"] for c in checks if c.get("ok") is not True]
        rows.append(("PRÜFLISTE", f"{len(checks) - len(bad)}/{len(checks)} ✓" + (" · offen: " + ", ".join(bad) if bad else "")))
    return rows


def lineup(metadata: dict) -> str:
    """Owner, 10 Dec: style and theme in every mail ("LANA | Sport") so results can be compared."""
    facts = metadata.get("reel_facts") or {}
    director, theme = facts.get("director"), facts.get("theme")
    if not director:
        return ""
    name = STYLE_NAMES.get(director, str(director).upper())
    if not theme:
        return name
    try:
        from . import themes, directors
        label = str((themes.THEMES.get(director, {}).get(theme) or {}).get("label") or theme)
        roof = themes.ALIASES.get(director, {}).get(theme)  # owner, 11 Dec: "roof · world"
        if roof:
            roof_label = str((themes.THEMES.get(director, {}).get(roof) or {}).get("label") or roof)
            label = f"{roof_label.split(' (')[0]} · {label.split(' (')[0]}"
        group = facts.get("theme_group_label") or (directors.theme_group(director, facts.get("theme_roof") or theme) or {}).get("label")
        if group and not label.upper().startswith(group.upper()):
            label = f"{group} · {label}"
    except Exception:
        label = str(theme)
    turn = " + Good Vibes" if facts.get("goodvibes_turn") else ""  # owner, 11 Dec: warm climax turn
    return f"{name} | {label.split(' (')[0]}{turn}"


def _variant_note(metadata: dict) -> str:
    v = (metadata.get("reel_facts") or {}).get("trend_variant")
    if v == "B" and metadata.get("single_b"):
        return ("Mit Trend geschnitten (Textzeile, eigener Look, Einstieg). Die Variante ohne "
                "Trend wird nicht mehr verschickt.")
    return _variant_text(v) + _preference_text() if v in ("A", "B") else ""


def _preference_text() -> str:
    from .verdicts import load, trend_preference
    pref = trend_preference(load())
    if not pref["with"] and not pref["without"]:
        return ""
    return f" Bisher veröffentlicht: {pref['without']}× ohne Trend, {pref['with']}× mit Trend."


def _variant_text(v) -> str:
    if v == "A":
        return ("Dieser Lauf hat zwei Videos aus demselben Material: A ohne Trend (diese Mail) und "
                "B mit Trend (eigene Mail). Du kannst pro Plattform wählen, z. B. A auf TikTok und "
                "B auf Instagram. Deine Wahl wird als Feedback gespeichert (mit oder ohne Trend).")
    if v == "B":
        return ("Gleiches Material wie Variante A, aber mit dem Trend-Mechanismus geschnitten "
                "(Textzeile, Schnittdichte, Körnung, Einstieg). Deine Wahl wird als Feedback "
                "gespeichert (mit oder ohne Trend).")
    return ""


def _spotify() -> str:
    from .captions import links
    return str(links().get("spotify_artist") or "")


def review_html(issue_url: str, metadata: dict, *, direct_links: dict | None = None,
                clip_html: str = "") -> str:
    """Responsive Gmail-safe, Apple-clean email; all text escaped, no tracking."""
    h = lambda v: html_escape(str(v), quote=True)
    trend_html = (f'<br><b>TREND</b> {h(_trend_line(metadata).strip())}' if _trend_line(metadata) else '')
    title = h(metadata.get("song_label") or metadata.get("title", "Neuer Track"))
    profile = metadata.get("creative_profile") or {}
    pace = {"slow": "Ruhig", "medium": "Musikalisch", "fast": "Dynamisch"}.get(
        profile.get("pace", "medium"), "Musikalisch")
    preset = str(profile.get("preset", "rubin_analog_lana_skate")).replace("_", " ").title()
    duration = h(round(float(metadata.get("duration", 15) or 15)))
    analog = h(profile.get("analog", 65))
    ai = any(x.get("provider") == "ai" for x in metadata.get("footage_sources", []))
    footage_label = footage_summary(metadata)
    source = _safe_public_link(str(metadata.get("permalink") or ""), host="soundcloud.com")
    song = (
        f'<a href="{h(source)}" style="color:#606d81;text-decoration:underline">Song auf SoundCloud</a>'
        if source else ""
    )
    url = _safe_public_link(issue_url, host="github.com")
    if issue_url and not url:
        raise ValueError("Review URL must be an exact HTTPS github.com link")
    if url:
        # With a configured Worker each card opens a safe confirmation page.
        # Otherwise preserve the owner-authenticated GitHub issue fallback.
        tag = variant_label(metadata).split(" – ")[0]
        publication_options = (
            (f"{tag} auf TikTok" if tag else "Nur TikTok", "tiktok", "/publish tiktok"),
            (f"{tag} auf Instagram" if tag else "Nur Instagram", "instagram", "/publish instagram"),
            (f"{tag} auf TikTok & Instagram" if tag else "TikTok & Instagram", "both", "/publish both"),
            # owner, 15 Dec: one button only; the reasons are ticked on the page it opens
            ("Nicht veröffentlichen" if direct_links else
             "Ablehnen – nicht veröffentlichen", "discard", "/reject"),
        )
        choice_rows = ''.join(
            '<tr><td style="padding:7px 0">'
            f'<a href="{h((direct_links or {}).get(choice) or url)}" style="display:inline-block;background:#f6f3ef;'
            'border:1px solid #e4ded7;border-radius:9px;color:#202b36;'
            f'font-size:14px;font-weight:700;padding:12px 14px;text-decoration:none">{h(name)}</a>'
            f'<span style="padding-left:12px;font-size:12px;color:#5d6774">'
            f'{("Gründe auf der Seite wählen (Mehrfachauswahl)" if choice == "discard" else "Bestätigungsseite öffnen") if (direct_links or {}).get(choice) else "Kommentar: " + command}</span>'
            '</td></tr>' for name, choice, command in publication_options
        )
        action_area = (
            ("" if direct_links else
            f'<a href="{h(url)}" style="display:inline-block;background:#1f2937;'
            'color:#fff;font-size:15px;font-weight:700;padding:15px 24px;'
            'border-radius:10px;text-decoration:none">Freigabe auf GitHub öffnen</a>'
            '<p style="font-size:12px;color:#79818e;margin-top:13px">'
            'Öffnet ausschließlich die GitHub-Freigabe. Kein automatisches Posting.</p>') +
            '<p style="font-size:12px;font-weight:700;color:#202b36;margin-top:24px">'
            'ENTSCHEIDUNG AUSWÄHLEN</p>'
            '<p style="font-size:12px;color:#657080;line-height:1.5">'
            + ('Bei Ablehnung alle passenden Gründe auf der sicheren Seite ankreuzen und bestätigen. '
               'Ein Linkklick allein löst nichts aus.</p>' if direct_links else
               'Gewünschte Plattform anklicken, auf GitHub den zugehörigen Kommentar '
               'eingeben und bestätigen. Nur der Kommentar ist die Freigabe.</p>') +
            '<table role="presentation" width="100%" cellpadding="0" cellspacing="0">'
            + choice_rows + '</table>' +
            '<p style="font-size:12px;color:#8a6860;line-height:1.5">'
            'Vor der Veröffentlichung werden die Kontoverbindungen über Zernio und die Freigaben geprüft. '
            'Bei „beide“ wird vorab geprüft; bis dahin erfolgt auch kein Instagram-Post. '
            'Der Kommentar für TikTok bestätigt die Prüfung des MP4 und deine ausdrückliche '
            'Einwilligung zur öffentlichen TikTok-Veröffentlichung.</p>'
            '<p style="font-size:12px;color:#79818e;line-height:1.5">'
            'Ohne Entscheidung schließt sich der Entwurf nach 3 Tagen von selbst – ohne Urteil.</p>'
            # owner, 26 Nov: the "Überarbeiten / Gefällt mir / Verwerfen" block is gone —
            # the platform choice above is the only decision in the mail
        )
    else:
        action_area = (
            '<p style="font-size:14px;color:#5c6775">'
            'Nur eine technische Testvorschau – kein Freigabelink und keine Veröffentlichung.</p>'
        )
    return (
        '<!doctype html><html lang="de"><head><meta charset="utf-8"></head>'
        '<body style="margin:0;padding:24px 12px;background:#f4f2ee;'
        'font-family:-apple-system,BlinkMacSystemFont,Segoe UI,Arial,sans-serif;color:#202b36">'
        '<table role="presentation" cellpadding="0" cellspacing="0" width="100%"'
        ' style="max-width:600px;margin:0 auto;background:#fff;border:1px solid #e9e5df;'
        'border-radius:16px"><tr><td style="padding:34px 34px 28px">'
        '<p style="margin:0 0 36px;font-size:11px;letter-spacing:3px;'
        'font-weight:800;color:#333c48">CARLECOOL<span style="color:#bb8e72"> / STUDIO</span></p>'
        '<p style="font-size:11px;letter-spacing:2px;color:#aa826c;'
        'font-weight:700;margin:0 0 12px">NEUER VIDEOENTWURF</p>'
        + (f'<p style="font-size:15px;font-weight:800;letter-spacing:1px;color:#202b36;margin:0 0 12px">'
           f'{h(lineup(metadata))}</p>' if lineup(metadata) else '')
        + (f'<p style="display:inline-block;background:{"#1f2937" if variant_label(metadata).startswith("Video") else "#f6f3ef"};'
           f'color:{"#fff" if variant_label(metadata).startswith("Video") else "#202b36"};border-radius:8px;'
           f'font-size:13px;font-weight:800;padding:8px 12px;margin:0 0 10px">{h(variant_label(metadata))}</p>'
           f'<p style="font-size:13px;color:#616c79;line-height:1.6;margin:0 0 18px">{h(_variant_note(metadata))}</p>'
           if variant_label(metadata) else '') +
        f'<h1 style="font-size:34px;letter-spacing:-1.3px;line-height:1.1;margin:0 0 18px">'
        f'{title}</h1>'
        '<p style="color:#616c79;font-size:15px;line-height:1.7;margin:0 0 20px">'
        f'Dein neuer {duration}-Sekunden-Film ist da. {h(intro(metadata))} Schau dir erst den '
        'MP4-Anhang an – anschließend entscheidest du über den nächsten Schnitt.</p>'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0"'
        ' style="background:#f8f6f2;border:1px solid #efebe5;border-radius:10px">'
        + ''.join('<tr><td style="padding:7px 10px 7px 18px;width:84px;font-size:11px;letter-spacing:1px;'
                  f'font-weight:800;color:#202b36;vertical-align:top">{h(k)}</td>'
                  f'<td style="padding:7px 18px 7px 0;font-size:13px;line-height:1.5;color:#4b5563">{h(v)}</td></tr>'
                  for k, v in facts_rows(metadata))
        + '</table>'
        '<p style="font-size:13px;color:#79818e;margin:22px 0 20px">'
        + ('▶ Dein Video liegt als <b>CarleCool-Preview.mp4</b> in Full HD im Anhang. Veröffentlicht würde das Original in voller Qualität.</p>'
           if metadata.get("master_storage") else '▶ Dein Video liegt als <b>CarleCool-Original.mp4</b> im Anhang.</p>')
        + action_area + clip_html + creators.mail_html(metadata) +
        f'<p style="margin:28px 0 0;font-size:12px;color:#87909a">{song}</p>'
        '<p style="border-top:1px solid #eeeae4;margin:26px 0 0;padding-top:20px;'
        'font-size:11px;line-height:1.6;color:#9499a2">'
        'Private Vorschau · Keine automatische Instagram-Veröffentlichung · '
        'Verlinkungen enthalten keine eingebetteten Trackingbilder.</p>'
        '</td></tr></table></body></html>'
    )


def _clip_list(issue_url: str, metadata: dict, run_id: int, video: Path) -> tuple[str, str, list]:
    """Clip list with stills and replace links (owner, 6 Dec); never blocks the mail."""
    try:
        from . import clip_review
        items = clip_review.shots(metadata)
        if not items:
            return "", "", []
        links = clip_review.replace_links(issue_url, metadata, run_id, items) if issue_url else {}
        images = clip_review.stills(video, items, video.with_name("clip_stills"))
        cids = {n: f"clip{n}.{str(metadata.get('sha256', ''))[:12]}@carlecool" for n in images}
        return (clip_review.html_section(items, links, cids), clip_review.text_section(items, links),
                [(cids[n], data) for n, data in images.items()])
    except Exception as exc:  # the review mail itself matters more than the list
        print("Clip list unavailable:", type(exc).__name__, exc)
        return "", "", []


def send_review_email(issue_url: str, metadata: dict, original_path: Path | None = None,
                      *, message_id: str | None = None, run_id: int | None = None,
                      before_send=None) -> bool:
    """Send exact hashed original + metadata privately; never upload a GitHub artifact."""
    project.require(metadata)       # no mail for a Reel of another project
    sender = os.getenv('GMAIL_ADDRESS', '').strip()
    password = os.getenv('GMAIL_APP_PASSWORD', '').replace(' ', '')
    recipient = os.getenv('REVIEW_EMAIL', '').strip()
    if not all([sender, password, recipient]):
        print('Review email not sent: configure GMAIL_ADDRESS, GMAIL_APP_PASSWORD, REVIEW_EMAIL secrets.')
        return False
    if not original_path or not original_path.is_file() or not message_id or run_id is None:
        raise RuntimeError('Private review email requires original MP4, Message-ID and run ID')
    import hashlib
    if not metadata.get('master_storage') and original_path.stat().st_size > MAX_ATTACHMENT_BYTES:
        raise RuntimeError('Gmail attachment is too large; cannot safely deliver original Reel')
    if hashlib.sha256(original_path.read_bytes()).hexdigest() != metadata.get('sha256'):
        raise RuntimeError('Original video differs from approved review metadata')
    if metadata.get('master_storage'):
        if (metadata['master_storage'] or {}).get('provider') == 'actions-cache':
            preview = make_full_hd_copy(original_path, original_path.with_name('email_copy.mp4'))
        else:
            preview = make_preview(original_path, original_path.with_name('email_preview.mp4'))
        if preview is None:
            raise RuntimeError('Email preview too large for Gmail')
        video_bytes, video_name = preview.read_bytes(), 'CarleCool-Preview.mp4'
        metadata = dict(metadata, preview_sha256=hashlib.sha256(video_bytes).hexdigest())
    else:
        video_bytes, video_name = original_path.read_bytes(), 'CarleCool-Original.mp4'
    if len(video_bytes) > MAX_ATTACHMENT_BYTES:
        raise RuntimeError('Gmail attachment is too large; cannot safely deliver original Reel')
    msg = EmailMessage()
    msg['From'] = sender
    msg['To'] = recipient
    msg['Message-ID'] = message_id
    msg['X-CarleCool-Run-ID'] = str(run_id)
    msg['X-CarleCool-SHA256'] = metadata['sha256']
    label = variant_label(metadata)
    line = lineup(metadata)
    msg['Subject'] = mail_subject(metadata)
    direct_links = {}
    if issue_url:
        from .approval_links import approval_links
        direct_links = approval_links(issue_url, metadata, run_id)
    clip_html, clip_text, stills = _clip_list(issue_url, metadata, run_id, original_path)
    msg.set_content(review_plain_text(issue_url, metadata, direct_links=direct_links, clip_text=clip_text))
    msg.add_alternative(review_html(issue_url, metadata, direct_links=direct_links, clip_html=clip_html),
                        subtype="html")
    html_part = msg.get_payload()[-1]
    for cid, data in stills:  # inline previews of the clip list (cid:…)
        html_part.add_related(data, maintype="image", subtype="jpeg", cid=f"<{cid}>")
    msg.add_attachment(video_bytes, maintype='video', subtype='mp4', filename=video_name)
    meta_bytes = json.dumps(metadata, ensure_ascii=False, sort_keys=True).encode('utf-8')
    msg.add_attachment(meta_bytes, maintype='application', subtype='json', filename='reel_metadata.json')
    with smtplib.SMTP_SSL('smtp.gmail.com', 465, timeout=40) as smtp:
        smtp.login(sender, password)
        if before_send is not None and not before_send():
            return False
        refused = smtp.send_message(msg)
        if refused:
            raise RuntimeError('SMTP refused review recipient')
    return True


def mentions_as_text(caption: str) -> str:
    """The caption in a public GitHub issue: "@name" would notify a GitHub user of that name, who has nothing to do with it."""
    return re.sub(r"@(?=[A-Za-z0-9])", "@\u200b", str(caption))


def create_review(metadata: dict, *, run_id: int, token: str, repo: str,
                  mail_message_id: str | None = None, session=None) -> dict:
    if not metadata.get('sha256') or not metadata.get('track_id'):
        raise ValueError('Render metadata incomplete')
    if run_id <= 0:
        raise ValueError('Need a real GitHub Actions run ID')
    project.require(metadata)       # no approval for a Reel of another project
    # The GitHub issue is the single persistent awaiting-review record.
    payload = {'run_id': run_id, 'sha256': metadata['sha256'], 'track_id': metadata['track_id'],
               'video_ids': metadata['video_ids'], 'footage_sources': metadata['footage_sources'],
               'caption': metadata['caption'], 'created_from': 'daily-review',
               **({'caption_tiktok': metadata['caption_tiktok']} if metadata.get('caption_tiktok') else {}),
               'mail_message_id': mail_message_id or make_msgid(domain='carlecool.invalid'),
               'creative_profile': metadata.get('creative_profile'),
               'master_storage': metadata.get('master_storage'),
               'song_label': metadata.get('song_label'),
               'cover_frame_ms': metadata.get('cover_frame_ms'),
               'reel_facts': metadata.get('reel_facts'),
               'trend_variant': (metadata.get('reel_facts') or {}).get('trend_variant'),
               'pair_of': metadata.get('pair_of'),
               'revision_number': metadata.get('creative_profile', {}).get('revision', 0)}
    name = 'carlecool-review'
    try:
        github_request('POST', 'labels', json_body={'name': name, 'color': '1f6feb',
                        'description': 'CarleCool Reel awaiting human approval'},
                       token=token, repo=repo, session=session)
    except requests.HTTPError as e:
        if e.response is None or e.response.status_code != 422:
            raise
    body = (f"## CarleCool – Reel zum Freigeben\n\n"
            f"**Track:** {metadata.get('song_label') or metadata['title']}\n\n"
            "**Privates Original:** Gmail-Anhang, nicht bei GitHub gespeichert.\n\n"
            f"**Caption:**\n\n{mentions_as_text(metadata['caption'])}\n\n"
            + (f"**Caption auf TikTok:**\n\n{mentions_as_text(metadata['caption_tiktok'])}\n\n" if metadata.get('caption_tiktok') else '') +
            f"**Creative Profile:** `{metadata.get('creative_profile', {}).get('preset', 'default')}` "
            f"· Tempo `{metadata.get('creative_profile', {}).get('pace', 'medium')}` "
            f"· Analog `{metadata.get('creative_profile', {}).get('analog', 65)}%`\n\n"
            "**Plattform wählen (als Repository-Eigentümer kommentieren):**\\n"
            "- `/publish instagram` – nur Instagram\\n"
            "- `/publish tiktok` – nur TikTok (Verbindung und Rechte werden geprüft)\\n"
            "- `/publish both` – Instagram und TikTok (beide Verbindungen werden geprüft)\\n\\n"
            "`/approve` und `/publish` sind alte Kurzformen nur für Instagram. "
            "Die Instagram-Veröffentlichung bleibt zusätzlich gesperrt, "
            "solange `PUBLISH_ENABLED` nicht bewusst aktiviert wurde. "
            "Das exakte Original wird aus Gmail Sent abgerufen und per SHA-256 geprüft. "
            "Eine Linköffnung allein veröffentlicht nichts.\n\n"
            + ("**Überarbeiten:** `/revise slower_cuts`. " if chapter_idea(metadata) else
               "**Überarbeiten:** `/revise mehr natur, weniger skate` oder z.B. "
               "`/revise preset_rubin_lana`, `/revise more_mpc`, "
               "`/revise slower_cuts`, `/revise more_americana`. ") +
            "Der neue Entwurf erhält einen eigenen Prüfwert und eine neue Freigabe.\n\n"
            "**Verwerfen:** `/reject` kommentieren.\n\n"
            "**Achtung:** Die Originaldatei bleibt nur in deinem privaten Gmail-Postfach. "
            "Lösche die gesendete E-Mail erst nach Freigabe/Verwerfen.\n\n" + encode_issue_data(payload))
    label = variant_label(metadata)
    if label:
        body = f"### {label}\n\n{_variant_note(metadata)}\n\n" + body
    return github_request('POST', 'issues', json_body={'title': f"🎬 Freigabe{' ' + lineup(metadata) if lineup(metadata) else ''}: "
                                                                 f"{metadata.get('song_label') or metadata['title']}",
                         'body': body, 'labels': [name]},
                          token=token, repo=repo, session=session)


def _remember_sent_preview(metadata: dict, run_id: int, kind: str) -> None:
    """Persist only after successful private Gmail delivery, not on a failed render."""
    if os.getenv("GITHUB_ACTIONS") != "true":
        return
    from .history import record_preview_delivery
    changed = record_preview_delivery(
        metadata, run_id=run_id, kind=kind,
        token=os.getenv("GH_TOKEN", ""), repo=os.getenv("GITHUB_REPOSITORY", ""),
    )
    print("Preview rotation history:", "recorded" if changed else "already recorded")
    _remember_licences(metadata, run_id)


def _remember_licences(metadata: dict, run_id: int) -> None:
    """Licence proof per clip, kept for good in data/licence-log.json (also in the issue)."""
    if os.getenv("GITHUB_ACTIONS") != "true":
        return
    from .licences import record_licence_log
    try:
        changed = record_licence_log(metadata, run_id=run_id, token=os.getenv("GH_TOKEN", ""),
                                     repo=os.getenv("GITHUB_REPOSITORY", ""))
        print("Licence log:", "recorded" if changed else "already recorded")
    except Exception as exc:  # the mail is out; the issue still holds the same proof
        print("Warning: licence log not stored (proof remains in the approval issue):", type(exc).__name__)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--metadata', default='output/reel_metadata.json')
    parser.add_argument('--dry-run-email', action='store_true', help='Send private test preview, no approval issue')
    args = parser.parse_args()
    path = Path(args.metadata)
    journal_dates = os.getenv("CARLECOOL_PRODUCTION_DATE", "").split()
    batch_doc = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    if batch_doc.get("hook_variants") and not journal_dates:
        # manual hook experiment (V2): separate test mails, never a regular slot, no journal
        for variant in [path, *(Path(item) for item in batch_doc["hook_variants"])]:
            deliver(variant, batch=True)
        return
    if journal_dates:
        batch = batch_doc
        if "hook_variants" in batch:
            from . import production_journal as journal

            paths = [path, *(Path(item) for item in batch["hook_variants"])]
            available = [date for date in journal_dates if not journal.check(date)]
            from hashlib import sha256

            # Vary delivery order across rounds to reduce a fixed time-of-day bias.
            run_id = os.environ["GITHUB_RUN_ID"]
            offset = int(sha256(run_id.encode()).hexdigest(), 16) % len(paths)
            paths = paths[offset:] + paths[:offset]
            for variant, date in zip(paths, available):
                deliver(variant, journal_date=date, batch=True)
            return
    deliver(path, dry_run_email=args.dry_run_email, journal_date=next(iter(journal_dates), None))


def deliver(path: Path, *, dry_run_email=False, journal_date=None, batch=False):
    b_path = path.parent / 'variant_b' / 'reel_metadata.json'
    regular = bool(journal_date) or os.getenv('CARLECOOL_REGULAR') == '1'
    only_b = not batch and not regular and deliver_mode() == 'b' and b_path.is_file()
    if only_b:
        path = b_path
        print('Delivering variant B only (with trend)')
    metadata = json.loads(path.read_text(encoding='utf-8'))
    if only_b:
        metadata = dict(metadata, single_b=True)
    original = Path(metadata['output'])
    if os.getenv('CARLECOOL_OFFLINE_SMOKE') == '1' or metadata.get('resolution') != '1080x1920':
        raise RuntimeError('Offline or non-production render cannot be delivered')
    run_id = int(os.environ['GITHUB_RUN_ID'])
    metadata = prepare_delivery(metadata, run_id, path)
    message_id = make_msgid(domain='carlecool.invalid')
    if dry_run_email:
        if not send_review_email('', metadata, original, message_id=message_id, run_id=run_id):
            raise RuntimeError('Gmail configuration is missing; no preview was sent')
        _remember_sent_preview(metadata, run_id, 'test')
        print('Private dry-run email sent; no approval issue, no Instagram call')
        return
    from . import production_journal as journal
    if journal_date and journal.check(journal_date):
        print("Daily delivery already confirmed; no duplicate email")
        return
    # Creative Director System V2: pre-delivery checklist, before any issue or mail exists
    from . import delivery_check
    record = journal.read(journal_date)[0] if journal_date and not batch else None
    checks = delivery_check.checklist(metadata, slot=journal_date if not batch else None,
                                      run_id=run_id, journal_record=record)
    for line in delivery_check.mail_lines(checks):
        print("Delivery check:", line)
    broken = delivery_check.hard_failures(checks)
    if broken:
        raise RuntimeError("Pre-delivery checklist failed (no mail sent): " + "; ".join(broken))
    metadata = dict(metadata, delivery_check=checks)
    issue = create_review(metadata, run_id=run_id,
                          token=os.environ['GH_TOKEN'], repo=os.environ['GITHUB_REPOSITORY'],
                          mail_message_id=message_id)

    def close_issue():
        try:
            github_request('PATCH', f"issues/{issue['number']}",
                           json_body={'state': 'closed'}, token=os.environ['GH_TOKEN'],
                           repo=os.environ['GITHUB_REPOSITORY'])
        except Exception as cleanup_error:
            print('Warning: review issue cleanup failed:', type(cleanup_error).__name__)
    # Reserve the SMTP attempt only once the message is built and login succeeded.
    # After send_message starts, even an exception may mean Gmail accepted the mail.
    started = False
    duplicate = False

    def before_send():
        nonlocal started, duplicate
        started = journal.begin(journal_date, run_id, message_id, metadata["sha256"])
        duplicate = not started
        return started

    try:
        if not send_review_email(issue['html_url'], metadata, original,
                                 message_id=message_id, run_id=run_id,
                                 before_send=before_send if journal_date else None):
            if duplicate:
                close_issue()
                print("Slot delivered meanwhile; approval issue closed, no duplicate email")
                return
            raise RuntimeError('Gmail configuration is missing; no preview was sent')
    except Exception:
        if not started:
            close_issue()
        raise
    if journal_date:
        journal.complete(journal_date, run_id)
    _remember_sent_preview(metadata, run_id, 'daily')
    print('Private review email delivered; approval issue:', issue['html_url'])
    regular = bool(journal_date) or os.getenv('CARLECOOL_REGULAR') == '1'
    if not batch and not only_b and not regular:
        # V2: a regular production is exactly one video; variant B only for manual tests
        deliver_variant_b(b_path, run_id, pair_issue=issue.get('number'))


def deliver_mode() -> str:
    """'b' (default): only variant B is mailed; 'pair': A and B (CARLECOOL_DELIVER)."""
    mode = os.getenv('CARLECOOL_DELIVER', 'b').strip().lower()
    return mode if mode in ('b', 'pair') else 'b'


def deliver_variant_b(path: Path, run_id: int, *, pair_issue=None) -> dict | None:
    """Trend variant B (owner, 28 Nov): its own review issue and mail, the same gates as A
    (own SHA-256, own Message-ID, same delivery rules). Never fails the run —
    variant A is already delivered."""
    if not path.is_file():
        return None
    issue = None
    try:
        metadata = json.loads(path.read_text(encoding='utf-8'))
        if metadata.get('resolution') != '1080x1920':
            raise RuntimeError('non-production render')
        metadata = dict(metadata, pair_issue=pair_issue)
        metadata = prepare_delivery(metadata, run_id, path)
        message_id = make_msgid(domain='carlecool.invalid')
        issue = create_review(metadata, run_id=run_id, token=os.environ['GH_TOKEN'],
                              repo=os.environ['GITHUB_REPOSITORY'], mail_message_id=message_id)
        if not send_review_email(issue['html_url'], metadata, Path(metadata['output']),
                                 message_id=message_id, run_id=run_id):
            raise RuntimeError('Gmail configuration is missing')
        print('Trend variant B delivered; approval issue:', issue['html_url'])
        return issue
    except Exception as exc:
        print('Warning: trend variant B not delivered (variant A is):', type(exc).__name__, exc)
        if issue:
            try:
                github_request('PATCH', f"issues/{issue['number']}", json_body={'state': 'closed'},
                               token=os.environ['GH_TOKEN'], repo=os.environ['GITHUB_REPOSITORY'])
            except Exception:
                pass
        return None


if __name__ == '__main__':
    main()
