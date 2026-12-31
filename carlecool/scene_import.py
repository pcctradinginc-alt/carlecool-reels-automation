"""Private, authorized URL -> silent portrait scenes. No publishing or public media cache."""

import hashlib
import ipaddress
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import requests

from . import (
    clip_motion,
    directors,
    library,
    owner_footage,
    quarantine,
    scene_commons,
    scene_store,
    scene_vision,
    semantic,
    shot_analysis,
    stylegate,
)
from .video import Video

MAX_SOURCE = 4_000_000_000


def digest(b):
    return hashlib.sha256(b).hexdigest()


def validate_rights(job):
    if (
        job.get("download_authorized") is not True
        or job.get("consent") is not True
        or job.get("rights") not in owner_footage.RIGHTS
    ):
        raise ValueError("Confirm download, rights and consent")
    if job["rights"] == "licensed":
        proof = urlsplit(job.get("licence_url", ""))
        if (
            not job.get("licence", "").strip()
            or proof.scheme != "https"
            or not proof.hostname
        ):
            raise ValueError("Missing licence evidence")


def source(job):
    validate_rights(job)
    url = job["url"]
    u = urlsplit(url)
    if (
        u.scheme != "https"
        or not u.hostname
        or u.username is not None
        or u.port
        or "\\" in url
    ):
        raise ValueError("Invalid source")
    if u.hostname in {"www.youtube.com", "m.youtube.com", "youtube.com", "youtu.be"}:
        vid = (
            u.path[1:]
            if u.hostname == "youtu.be"
            else u.path[8:]
            if u.path.startswith("/shorts/")
            else parse_qs(u.query).get("v", [""])[0]
            if u.path == "/watch"
            else ""
        )
        if not re.fullmatch(r"[a-zA-Z0-9_-]{11}", vid):
            raise ValueError("Single YouTube video required")
        return "youtube", "https://www.youtube.com/watch?v=" + vid
    if u.hostname == scene_commons.COMMONS:
        scene_commons.title(url)
        return "commons", url.split("#")[0].split("?")[0]
    if u.hostname == scene_commons.UPLOAD:
        return "direct", scene_commons.original(url)
    hosts = os.getenv("SCENE_MEDIA_HOSTS", "").lower().split(",")
    if u.hostname not in hosts or u.hostname != u.netloc.lower():
        raise ValueError("Direct media host not approved")
    return "direct", url


DOWNLOAD_PROBLEMS = (
    ("bot_check", ("not a bot", "sign in to confirm", "429", "too many requests")),
    ("age_or_login", ("age-restricted", "confirm your age", "members-only", "private video", "login")),
    ("unavailable", ("unavailable", "removed", "does not exist", "copyright")),
    ("format", ("requested format", "no video formats")),
    ("size", ("max-filesize", "larger than max")),
    ("js_runtime", ("javascript runtime", "n challenge", "signature")),
)


def download_problem(stderr):
    text = (stderr or "").lower()
    for name, needles in DOWNLOAD_PROBLEMS:
        if any(n in text for n in needles):
            return name
    return "other"


# YouTube answers GitHub's datacenter addresses with a bot check (19 Dec, run
# 50469386166: "bot_check"). The owner then downloads the authorised video on
# their own machine (scripts/stage_youtube_source.sh) into the private inbox; the
# import reads it from there. Provenance stays the YouTube URL of the request.
STAGED = re.compile(r"source-([A-Za-z0-9_-]{11})\.(mp4|webm)")


def staged_name(job, kind, url):
    name = job.get("stored")
    if name is None:
        return None
    m = STAGED.fullmatch(str(name))
    if not m or kind != "youtube" or not url.endswith("v=" + m.group(1)):
        raise ValueError("Staged source must be source-<YouTube id>.mp4 of the requested video")
    return name




def download(kind, url, path):
    if kind == "youtube":
        # No shell, playlist, login cookies, user config, or inherited cloud credentials.
        env = {k: os.environ[k] for k in ("PATH", "LANG", "HOME") if k in os.environ}
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "yt_dlp",
                "--ignore-config",
                "--no-playlist",
                "--no-progress",
                "--no-cache-dir",
                "--max-filesize",
                str(MAX_SOURCE),
                "-f",
                "bv[height<=1080]/b[height<=1080]/bv[height<=2160]/b[height<=2160]",
                "-o",
                str(path),
                "--",
                url,
            ],
            env=env,
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            timeout=3600,
        )
        if result.returncode:
            # Only a fixed category reaches the log: yt-dlp output can carry URLs.
            raise RuntimeError("YouTube download failed: " + download_problem(result.stderr))
    else:
        for record in socket.getaddrinfo(urlsplit(url).hostname, 443):
            if not ipaddress.ip_address(record[4][0]).is_global:
                raise ValueError("Non-public address")
        with requests.get(
            url, stream=True, allow_redirects=False, timeout=(10, 60),
            headers=scene_commons.HEADERS
        ) as response:
            if response.status_code != 200:
                raise ValueError("Direct download refused or redirected")
            with path.open("wb") as out:
                for chunk in response.iter_content(1024 * 1024):
                    if out.tell() + len(chunk) > MAX_SOURCE:
                        raise ValueError("File exceeds budget")
                    out.write(chunk)
    validate_media(path)


def validate_media(path):
    if not path.is_file() or path.stat().st_size > MAX_SOURCE:
        raise ValueError("No media within budget")
    with path.open("rb") as f:
        head = f.read(12)
    if head[4:8] != b"ftyp" and not head.startswith(bytes.fromhex("1a45dfa3")):
        raise ValueError("Expected MP4, MOV or WebM")


# Owner, 19 Dec: "unser eigenes kleines Szenenarchiv" — only the most relevant scenes of a
# film are kept: a still picture is no scene, and of the scenes that pass every gate only
# the best MAX_PER_SOURCE (relevance to the director's theme, then visual quality) are stored.
MIN_MOTION = 1.0        # mean grey difference between samples; below = a still picture
MAX_PER_SOURCE = 40
# Owner, 22 Dec: early films run at 16-20 fps. Cuts keep that rate; the 24 fps master repeats frames.
MIN_SOURCE_FPS = 16


def max_per_source():
    try:
        return max(1, int(os.getenv("SCENE_MAX_PER_SOURCE") or MAX_PER_SOURCE))
    except ValueError:
        return MAX_PER_SOURCE


def owner_reviewed(job, origin):
    from .camera_batch import CameraJob, licensed_archive
    return (isinstance(job, CameraJob) and job.get("owner_reviewed") is True
            and job.get("sha256") == origin and job.get("consent") is True
            and ((job.get("rights") == "own-recording" and job.get("theme") == "ballet_dance")
                 or licensed_archive(job)))


def analyze(src, job, work, existing, clip, predict, publish, describe=None):
    from . import social_ui
    info = owner_footage.probe(src)
    with src.open("rb") as stream:
        origin = hashlib.file_digest(stream, "sha256").hexdigest()
    reviewed = owner_reviewed(job, origin)
    # Owner-reviewed originals can be framed without excluding lower-resolution footage.
    min_side = 480 if reviewed and job.get("active_rows") else 720
    if min(info["width"], info["height"]) < min_side or not MIN_SOURCE_FPS <= info["fps"] <= 120:
        raise ValueError("Invalid resolution or frame rate")
    if not 2 <= info["duration"] <= 7200:
        raise ValueError("Duration outside 2s-2h")
    # A recording that came in with the app around it before is cut anew: its old cuts do not count as the same picture.
    # So does a cut by an older version of the clean picture.
    marks = [e["marks"] for e in existing.values()
             if not (reviewed and job.get("app_surface") and e.get("source_hash") == origin
                     and social_ui.version(e) < social_ui.CUT)]
    stats = Counter()
    cap = max_per_source()
    kept = []  # (match, quality, cid, entry, piece, signature) — published at the end

    def trim(limit):
        kept.sort(key=lambda c: (-c[0], -c[1], c[2]))
        for cand in kept[limit:]:
            cand[4].unlink(missing_ok=True)
            stats["below_rank"] += 1
        del kept[limit:]

    from .camera_batch import CameraJob, montage_windows, overlay_zones
    zones = overlay_zones(job) if reviewed else []
    surface = job.get("app_surface") if reviewed else None      # recording with an app around the film (social_ui)
    area = None
    logos = [] if reviewed else scene_vision.watermarks(src, info["duration"])
    if logos:
        stats["logo_zones"] = len(logos)
    windows = (montage_windows(info["duration"], job.get("windows")) if isinstance(job, CameraJob)
               else scene_vision.windows(src, info["duration"]))
    for window in windows:
        stats["windows"] += 1
        if not window:
            stats["short"] += 1
            continue
        start, length = window
        cid = "scene-" + digest(f"{origin}:{start}:{length}{f':clean{social_ui.CUT}' if surface else ''}".encode())[:32]
        piece = work / (cid + ".mp4")
        if cid in existing:
            stats["duplicate"] += 1
            continue
        if reviewed and job.get("active_rows"):
            scene_vision.fit_letterbox(src, start, length, piece, job["active_rows"], zones)
            reason = None
        elif surface:
            shot = social_ui.framing(src, surface["areas"], surface["rows"], job["theme"], start, length)
            area = tuple(shot["area"])
            reason = shot["refused"].replace(" ", "_") or scene_vision.portrait(src, start, length, piece, allow_text=True, area=area)
            left = "" if reason else social_ui.left_over(piece)       # the finished cut is read once more
            reason = reason or ("app_left" if left == "app" else None)
        elif reviewed:
            reason = scene_vision.portrait(src, start, length, piece, avoid=zones, allow_text=True)
        else:
            reason = scene_vision.portrait(src, start, length, piece, avoid=logos)
        if reason == "text" and logos and isinstance(job, CameraJob) and job.get("windows"):
            # A different shot (e.g. dressing-room signage) can obscure the whole
            # source mask. Re-evaluate the selected take with the identical OCR gate.
            local_zones = scene_vision.watermarks(src, length, offset=start)
            reason = scene_vision.portrait(src, start, length, piece, avoid=local_zones)
        if reason:
            stats[reason] += 1
            piece.unlink(missing_ok=True)
            continue
        if piece.stat().st_size > scene_store.MAX_BYTES or quarantine.file_issue(piece):
            stats["invalid"] += 1
            piece.unlink(missing_ok=True)
            continue
        signature = scene_vision.fingerprints(piece)
        if scene_vision.duplicate(signature, marks):
            stats["duplicate"] += 1
            piece.unlink(missing_ok=True)
            continue
        dna = shot_analysis.analyze(piece, clip=clip)
        if (area or not reviewed) and (dna.get("quality") or 0) < library.MIN_QUALITY:
            stats["quality"] += 1
            piece.unlink(missing_ok=True)
            continue
        if not reviewed and dna.get("motion") is not None and dna["motion"] < MIN_MOTION:
            stats["still"] += 1
            piece.unlink(missing_ok=True)
            continue
        route = predict(dna)
        if not route and reviewed:
            # The owner supplied the category. Zero denotes no automatic match.
            route = (job.get("director") or "sport", job["theme"], 0.0)
        if not route:
            stats["off_topic_or_graphics"] += 1
            piece.unlink(missing_ok=True)
            continue
        director, theme, score = route
        spec = directors.get(director)["themes"][theme]
        words = spec.get("words") or []
        title = theme.replace("_", " ") + " " + " ".join(map(str, words[:2]))
        if reviewed and job.get("title"):
            # The clip keeps its editorial title: check that one. The theme's search words are
            # no description ("london paris london street" was refused for the word "london").
            title = str(job["title"])[:120]
        # Public production logs may include Video fields. Keep source URLs and
        # evidence only in the private manifest; use its stable reference externally.
        ref = "urn:carlecool:private:" + cid
        video = Video(
            cid,
            "upload",
            title=title.strip(),
            page_url=ref,
            licence_url=ref,
            licence=owner_footage.RIGHTS[job["rights"]],
            query=theme.replace("_", " "),
            width=int(dna.get("width") or 720) if area else 720,
            height=int(dna.get("height") or 1280) if area else 1280,
            duration=dna["duration"],
            vertical=True,
            owner_selected=owner_footage.selected(job["rights"], job.get("licence")),
        )
        if stylegate.blocked_words(video) or quarantine.rights_issue(video):
            stats["policy"] += 1
            piece.unlink(missing_ok=True)
            continue
        entry = {
            k: getattr(video, k) for k in library.FIELDS if getattr(video, k, None)
        }
        entry.update(
            private_scene=True,
            consent=True,
            id=cid,
            director=director,
            theme=theme,
            seconds=dna["duration"],
            dna=dna,
            marks=signature,
            match=score,
            film_offset=start,
            sha256=digest(piece.read_bytes()),
            source_hash=origin,
            added=library._now(),
            checked_at=library._now(),
            runs=[],
        )
        if describe:
            entry["catalog"] = describe(dna)
        # owner, 19 Dec: provenance per clip — source, timestamps in the film, licence
        # evidence and attribution (private index only; Video fields stay generic)
        entry["provenance"] = {
            "source_url": job.get("url"),
            "start_s": round(start, 2),
            "end_s": round(start + length, 2),
            "rights": job.get("rights"),
            "licence": job.get("licence") or owner_footage.RIGHTS[job["rights"]],
            "licence_url": job.get("licence_url"),
            "attribution": str(job.get("attribution") or "")[:200] or None,
        }
        if area:
            entry["prep"] = {"v": social_ui.CUT, "app": surface["app"], "width": shot["width"], "motion": shot["motion"],
                             "warnings": shot["warnings"] + (["Schrift im Bild"] if left == "text" else [])}
        # strongest first: relevance to the director's theme, then the "moment" (peak of
        # action / emotion inside the clip), then picture quality
        rank = score + 0.05 * (dna.get("moment") or 0) + 0.05 * (dna.get("quality") or 0)
        kept.append((round(rank, 6), dna.get("quality") or 0, cid, entry, piece, signature))
        marks.append(signature)  # no near-duplicate of a kept candidate either
        if len(kept) > 2 * cap:  # bounded disk use on long films
            trim(cap)
    trim(cap)
    for score, _, cid, entry, piece, _ in kept:
        publish(cid, entry, piece)
        piece.unlink(missing_ok=True)
        stats["accepted"] += 1
    stats["relevant_candidates"] = stats["accepted"] + stats["below_rank"]
    return dict(stats)


def run(job, client, bucket, *, local_file=None):
    from .camera_batch import CameraJob, import_camera
    if isinstance(job, CameraJob) and local_file is None:
        return import_camera(job, client, bucket)
    if local_file is None:
        kind, url = source(job)
    else:
        validate_rights(job)
        local_file = Path(local_file).resolve(strict=True)
        validate_media(local_file)
        kind, url = "local", "urn:carlecool:local"
    if kind == "commons":
        media_url, metadata = scene_commons.resolve(url, MAX_SOURCE)
        job = dict(job, commons_metadata=metadata)
    req = dict(job, url=url)
    key = digest(json.dumps(req, sort_keys=True).encode())
    prefix = scene_store.PREFIX
    existing = scene_store.catalog(client, bucket)
    with tempfile.TemporaryDirectory() as td:
        work = Path(td)
        src = local_file if local_file is not None else work / "source.media"
        stored = staged_name(job, kind, url) if kind == "youtube" else None
        if stored:
            client.download_file(bucket, prefix + "inbox/" + stored, str(src))
            validate_media(src)
        elif kind == "commons":
            download("direct", media_url, src)
        elif kind != "local":
            download(kind, url, src)
        clip = semantic.load_clip()
        if not clip:
            raise RuntimeError("CLIP unavailable")
        predict = scene_vision.classifier(clip, job)
        moves = {}
        index = {
            "clips": {},
            "request": {k: v for k, v in req.items() if k != "url"},
            "source": url.split("?")[0] if kind == "direct" else url,
        }

        def publish(cid, entry, piece):
            if isinstance(job, CameraJob) and job.get("sha256") == entry["source_hash"]:
                if job["theme"] == "ballet_dance":
                    entry["shared_ballet"] = True
                else:
                    from .camera_batch import archive_routes
                    entry["shared_archive_routes"] = [list(r) for r in archive_routes(job["theme"])]
                entry["title"] = job["title"][:120]
                entry["camera_id"] = job["id"]
                entry["provenance"]["source_url"] = "urn:sha256:" + job["sha256"]
            client.upload_file(
                str(piece),
                bucket,
                prefix + "clips/" + cid + ".mp4",
                ExtraArgs={"ContentType": "video/mp4"},
            )
            index["clips"][cid] = entry
            try:  # movement data for Sync V4; the import never depends on it
                moves[cid] = clip_motion.measure(piece)
            except Exception as exc:  # noqa: BLE001
                print("Movement not measured:", type(exc).__name__)

        describe = scene_vision.describer(clip)
        analysis_job = CameraJob(job) if isinstance(job, CameraJob) else dict(job)
        analysis_job["url"] = index["source"]
        stats = analyze(src, analysis_job, work, existing, clip, predict, publish, describe)
        index["stats"] = stats
        if index["clips"]:
            # Separate immutable batches so reruns cannot replace old manifests.
            index_key = (
                prefix
                + "index/"
                + key
                + "-"
                + digest(json.dumps(index["clips"]).encode())[:16]
                + ".json"
            )
            client.put_object(
                Bucket=bucket,
                Key=index_key,
                Body=json.dumps(index).encode(),
                ContentType="application/json",
            )
            if (
                scene_store.read_json(client, bucket, index_key)["clips"].keys()
                != index["clips"].keys()
            ):
                raise RuntimeError("Index verification failed")
            try:
                clip_motion.put_batch(client, bucket, moves)
            except Exception as exc:  # noqa: BLE001 - the backfill picks these clips up later
                print("Movement data not stored:", type(exc).__name__)
        return stats


def requests_for_run(client, bucket):
    raw = os.getenv("REQUEST", "").strip()
    if raw:
        if re.fullmatch(r"[a-zA-Z0-9_-]{1,80}\.json", raw):
            return [
                scene_store.read_json(
                    client, bucket, scene_store.PREFIX + "inbox/" + raw
                )
            ]
        return [json.loads(raw)]
    names = (Path(os.environ["RUNNER_TEMP"]) / "added.txt").read_text().splitlines()
    jobs = []
    for name in sorted(names):
        if re.fullmatch(r"data/scene-inbox/[a-zA-Z0-9_-]{1,80}\.json", name):
            path = Path(name)
            if path.is_symlink() or path.stat().st_size > 8192:
                raise ValueError("Invalid ticket")
            item = json.loads(path.read_text())
            if set(item) == {"camera_batch"}:
                from .camera_batch import jobs as camera_jobs
                jobs.extend(camera_jobs(client, item["camera_batch"]))
                continue
            if "inbox" in item:
                key = item["inbox"]
                if not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}\.json", key):
                    raise ValueError("Invalid inbox name")
                item = scene_store.read_json(
                    client, bucket, scene_store.PREFIX + "inbox/" + key
                )
            else:
                kind, url = source(item)
                if kind == "direct" and (item.get("public_url") is not True
                                         or urlsplit(url).query or urlsplit(url).fragment):
                    raise ValueError("Use private inbox for private or signed direct links")
            jobs.append(item)
    return jobs


# owner, 21 Dec: failed imports said only "ValueError"; these fixed messages carry no
# URL, token or cloud text and may be logged
SAFE_ERRORS = frozenset({
    "Confirm download, rights and consent", "Missing licence evidence", "Invalid source",
    "Single YouTube video required", "Direct media host not approved",
    "Staged source must be source-<YouTube id>.mp4 of the requested video", "Non-public address",
    "Direct download refused or redirected", "File exceeds budget", "No media within budget",
    "Expected MP4, MOV or WebM", "Invalid resolution or frame rate", "Duration outside 2s-2h",
    "Invalid ticket", "Invalid inbox name", "Use private inbox for private or signed direct links",
    "No matching cuts", "Private scene unavailable", "Archive verification failed",
    "Invalid scene id", "Private clip integrity check failed", "FOOTAGE_REPO must be owner/name",
    "FOOTAGE_TOKEN missing", "File too large for a release asset", "No frames", "Invalid active image",
    "Incomplete scene", "Cannot fingerprint", "Unknown director or theme", "Missing visual embedding",
})


def main():
    if not scene_store.configured():
        print(
            "::error::Configure private storage (FOOTAGE_REPO + FOOTAGE_TOKEN with "
            "CARLECOOL_SCENE_STORE=github, or STOCK_S3_BUCKET) and CARLECOOL_PRIVATE_SCENES=on"
        )
        return 1
    client, bucket = scene_store.store()
    try:
        jobs = requests_for_run(client, bucket)
    except Exception as exc:  # noqa: BLE001 - never echo private URLs
        print("::error::Invalid or inaccessible request", type(exc).__name__)
        return 1
    if not jobs:
        print("::error::No new request found")
        return 1
    failed = False
    for i, job in enumerate(jobs, 1):
        try:
            stats = run(job, client, bucket)
            msg = json.dumps(stats)
            failed |= not (stats.get("accepted") or stats.get("duplicate"))
        except Exception as exc:  # noqa: BLE001 - prevent signed URLs in logs
            # URLs, metadata and cloud errors may contain private credentials.
            msg = "Import failed: " + type(exc).__name__
            if re.fullmatch(r"GitHub storage: HTTP [0-9]{3} on (GET|POST|DELETE)", str(exc)):
                msg += " " + str(exc)
            if isinstance(job, dict) and (job.get("windows") or job.get("collection_check") or job.get("selection_review") or job.get("archive_review")):
                import traceback
                msg += " " + " ".join(
                    f"{f.name}:{f.lineno}" for f in traceback.extract_tb(exc.__traceback__)
                    if Path(f.filename).name in {"camera_batch.py", "scene_import.py",
                                                 "scene_store_github.py", "scene_vision.py"}
                )
            if str(exc) in SAFE_ERRORS:  # fixed texts only, never URLs or cloud messages
                msg += " (" + str(exc) + ")"
            if str(exc).startswith("YouTube download failed: "):
                msg += " (" + str(exc).split(": ", 1)[1] + ")"  # fixed category only
            failed = True
        print(f"Request {i}: {msg}", flush=True)
        if os.getenv("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as out:
                print(f"- Request {i}: {msg}", file=out)
    from .scene_bundle import refresh_after_import
    refresh_after_import()
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
