"""Read owner-approved camera batches from the private footage repository."""
import base64
import hashlib
import json
import re
import tempfile
from pathlib import Path

from . import scene_store
from .scene_store_github import GitHubReleases


def blob(client, sha):
    if not isinstance(client, GitHubReleases) or not re.fullmatch("[0-9a-f]{40}", sha):
        raise ValueError("Invalid private blob")
    obj = client._json("GET", f"/repos/{client.repo}/git/blobs/{sha}")
    data = base64.b64decode(obj["content"])
    if obj["sha"] != sha or len(data) > 3_000_000:
        raise ValueError("Invalid part")
    return data


class CameraJob(dict):
    """Only instantiated from a private manifest, never from public input."""


def jobs(client, sha):
    items = json.loads(blob(client, sha))["items"]
    if not 1 <= len(items) <= 50:
        raise ValueError("Invalid batch")
    return [CameraJob(item) for item in items]


def restore(client, item, path):
    if not 1 <= len(item["parts"]) <= 500:
        raise ValueError("Invalid part count")
    checksum = hashlib.sha256()
    with path.open("xb") as out:
        for part in item["parts"]:
            data = blob(client, part)
            checksum.update(data)
            out.write(data)
    if checksum.hexdigest() != item["sha256"] or path.stat().st_size != int(item["size"]):
        raise ValueError("Camera file integrity check failed")


def import_camera(item, client, bucket):
    from .scene_import import run, validate_media, validate_rights

    validate_rights(item)
    if item["theme"] != "ballet_dance" or item["rights"] != "own-recording":
        raise ValueError("Unexpected camera collection")
    if item.get("verify_only") is True:
        return verify(item, client, bucket, {})
    key = scene_store.PREFIX + "inbox/" + item["sha256"] + ".mov"
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "camera.mov"
        restore(client, item, path)
        validate_media(path)
        # Keep the complete original alongside the silent editorial cuts.
        try:
            existing = client.get_object(Bucket=bucket, Key=key)["Body"].read()
        except FileNotFoundError:
            client.upload_file(str(path), bucket, key, ExtraArgs={"ContentType": "video/quicktime"})
            existing = client.get_object(Bucket=bucket, Key=key)["Body"].read()
        if hashlib.sha256(existing).hexdigest() != item["sha256"]:
            raise ValueError("Archive verification failed")
        del existing
        job = {k: v for k, v in item.items() if k != "parts"}
        stats = run(CameraJob(job), client, bucket, local_file=path)
        return verify(item, client, bucket, stats)


def verify(item, client, bucket, stats):
    index = scene_store.catalog(client, bucket)
    ids = {cid for cid, e in index.items() if e.get("shared_ballet")
           and e.get("source_hash") == item["sha256"]}
    if not ids:
        print("No matching cuts:", json.dumps(stats), flush=True)
        raise RuntimeError("No matching cuts")
    scene_store.runtime.cache_clear()
    for director, theme in ROUTES:
        data = {}
        scene_store.hydrate(data, director, theme, set(index) - ids,
                            set(), set(), 12)
        if not ids.intersection(data.get("clips", {})):
            raise RuntimeError("Private scene unavailable")
    stats["accepted"] = len(ids)
    stats["verified_directors"] = len(ROUTES)
    return stats


ROUTES = {(name, "ballet_dance") for name in (
    "sport", "woodkid", "the_blaze", "dexter_navy", "anthony_mandler"
)} | {("visual_sampling", "archive_remix")}


def montage_windows(duration, windows=None):
    """Preserve intentional edits in pre-cut owner montages, including quick inserts."""
    if windows:
        if len(windows) > 40:
            raise ValueError("Too many edit points")
        for start, length in windows:
            if not (0 <= start and 3 <= length <= 12 and start + length <= duration):
                raise ValueError("Invalid edit points")
            yield start, length
        return
    count = max(1, round(duration / 6))
    for i in range(count):
        yield round(i * duration / count, 3), round(duration / count, 3)
