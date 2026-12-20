"""Private scene catalogue. Only the renderer hydrates files, outside footage-cache."""

import hashlib
import json
import os
import re
import tempfile
from functools import lru_cache
from pathlib import Path

PREFIX = "scene-import/v1/"
ID = re.compile(r"scene-[0-9a-f]{32}")
MAX_BYTES = 480_000_000


def backend():
    """"github" (private repo releases, free) when CARLECOOL_SCENE_STORE=github, else "s3"."""
    return "github" if os.getenv("CARLECOOL_SCENE_STORE", "").strip().lower() == "github" else "s3"


def configured():
    """Private storage set up AND switched on by the owner (CARLECOOL_PRIVATE_SCENES=on)."""
    if os.getenv("CARLECOOL_PRIVATE_SCENES") != "on":
        return False
    if backend() == "github":
        return bool(os.getenv("FOOTAGE_REPO") and os.getenv("FOOTAGE_TOKEN"))
    return bool(os.getenv("STOCK_S3_BUCKET"))


def store():
    if not configured():
        raise RuntimeError(
            "Set FOOTAGE_REPO + FOOTAGE_TOKEN (CARLECOOL_SCENE_STORE=github) or STOCK_S3_BUCKET, "
            "and confirm private storage with CARLECOOL_PRIVATE_SCENES=on"
        )
    if backend() == "github":
        from .scene_store_github import from_env

        return from_env()
    import boto3

    bucket = os.environ["STOCK_S3_BUCKET"]
    from botocore.config import Config

    return boto3.client(
        "s3",
        endpoint_url=os.getenv("S3_ENDPOINT_URL") or None,
        config=Config(connect_timeout=5, read_timeout=35, retries={"max_attempts": 2}),
    ), bucket


def read_json(client, bucket, key):
    body = client.get_object(Bucket=bucket, Key=key)["Body"]
    try:
        return json.loads(body.read(16 * 1024 * 1024))
    finally:
        body.close()


def catalog(client, bucket):
    clips = {}
    for page in client.get_paginator("list_objects_v2").paginate(
        Bucket=bucket, Prefix=PREFIX + "index/"
    ):
        for obj in page.get("Contents", []):
            if obj["Key"].endswith(".json"):
                clips.update(read_json(client, bucket, obj["Key"])["clips"])
    return clips


@lru_cache(maxsize=1)
def runtime():
    client, bucket = store()
    return client, bucket, catalog(client, bucket)


@lru_cache(maxsize=1)
def scratch():
    return tempfile.TemporaryDirectory(prefix="private-scenes-")


def local(cid):
    if not ID.fullmatch(cid):
        raise ValueError("Invalid scene id")
    return Path(scratch().name) / (cid + ".mp4")


def hydrate(data, director, theme, exclude, prefer, locked, limit):
    """Bound downloads per selection. Keep the existing theme, history and quality gates."""
    if not limit or not director or not theme:
        return
    from .camera_batch import ROUTES
    client, bucket, clips = runtime()
    matches = [
        (cid, e)
        for cid, e in clips.items()
        if ID.fullmatch(cid)
        and e.get("private_scene") is True
        and (cid not in exclude or cid in prefer)
        and e.get("consent") is True
        and ((e["director"] == director and e["theme"] == theme)
             or (e.get("shared_ballet") is True and e["theme"] == "ballet_dance"
                 and (director, theme) in ROUTES))
        and e["source"] == "upload"
    ]
    matches.sort(
        key=lambda pair: (
            pair[0] not in prefer,
            pair[0] in locked,
            -pair[1]["dna"]["quality"],
            pair[0],
        )
    )
    for cid, e in matches[: min(24, limit * 2)]:
        path = local(cid)
        if not path.exists():
            tmp = path.with_suffix(".part")
            client.download_file(bucket, PREFIX + "clips/" + cid + ".mp4", str(tmp))
            if (
                tmp.stat().st_size > MAX_BYTES
                or hashlib.sha256(tmp.read_bytes()).hexdigest() != e["sha256"]
            ):
                tmp.unlink()
                raise ValueError("Private clip integrity check failed")
            tmp.replace(path)
        data.setdefault("clips", {}).setdefault(cid, dict(e))
