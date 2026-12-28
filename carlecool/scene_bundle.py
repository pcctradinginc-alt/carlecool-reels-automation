"""One file with every index and movement file of the private archive.

27 Dec: a run read 446 index files and 182 movement files one by one: 638 GitHub requests and four
minutes, of 5,000 requests an hour that all runs and imports share. The bundle is a zip with exact
copies of these files. It only saves requests and never decides what is in the archive:

  * the listing of the store stays the truth: a file that is gone there is not used, a new one is read;
  * a copy counts only if its SHA-256 is the one GitHub lists for the file, else the file itself is read;
  * without a usable bundle every file is read as before.

The single files are never changed or removed. A bundle is named after its content and written before
an older one goes; only bundles can be deleted (scene_store_github.delete_object). An S3 store lists no
SHA-256 and has no such quota: there every file is read as before.

    python -m carlecool.scene_bundle            # how many files are bundled
    python -m carlecool.scene_bundle --apply    # write a new bundle if something is missing
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor

from . import scene_store

FOLDERS = ("index/", "motion/")
FILE = re.compile(r"(?:index|motion)/[A-Za-z0-9_.-]{1,200}\.json")
BUNDLE = re.compile(r"/bundle/catalogue-([0-9a-f]{64})\.zip$")
KEEP = 3                        # a run that listed the store before an import still finds its bundle
MAX_BYTES = 1_000_000_000       # unpacked; 16 MB on 27 Dec
WORKERS = 8


def listing(client, bucket, folder: str) -> list[dict]:
    pages = client.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=scene_store.PREFIX + folder)
    return [obj for page in pages for obj in page.get("Contents", [])]


def _raw(client, bucket, key: str) -> bytes:
    body = client.get_object(Bucket=bucket, Key=key)["Body"]
    try:
        return body.read()
    finally:
        body.close()


def _name(obj: dict) -> str:
    return obj["Key"][len(scene_store.PREFIX):]


def _same(obj: dict, data: bytes | None) -> bool:
    """These bytes are the listed file, by the SHA-256 the store itself reports."""
    digest = obj.get("Digest")
    return data is not None and bool(digest) and digest == "sha256:" + hashlib.sha256(data).hexdigest()


def _bundles(client, bucket) -> list[dict]:
    """Oldest first."""
    return sorted((o for o in listing(client, bucket, "bundle/") if BUNDLE.search(o["Key"])),
                  key=lambda o: (o.get("LastModified") or "", o["Key"]))


def unpack(body: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(body)) as z:
        infos = z.infolist()
        if sum(i.file_size for i in infos) > MAX_BYTES or not all(FILE.fullmatch(i.filename) for i in infos):
            raise ValueError("Unexpected bundle content")
        return {i.filename: z.read(i) for i in infos}


def pack(files: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name in sorted(files):     # fixed date: the same files give the same bundle
            z.writestr(zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0)), files[name], zipfile.ZIP_DEFLATED)
    return out.getvalue()


def files(client, bucket) -> dict[str, bytes]:
    """{file name: bytes} of the newest bundle, read once per client; {} when there is none to use."""
    known = getattr(client, "_bundle_files", None)
    if known is not None:
        return known
    found: dict[str, bytes] = {}
    try:
        newest = _bundles(client, bucket)[-1:]
        if newest:
            body = _raw(client, bucket, newest[0]["Key"])
            if hashlib.sha256(body).hexdigest() != BUNDLE.search(newest[0]["Key"]).group(1):
                raise ValueError("Damaged bundle")
            found = unpack(body)
    except Exception as exc:  # noqa: BLE001 - never echo storage details; the single files are all there
        print("::warning::Archive bundle not usable, reading every file:", type(exc).__name__)
        found = {}
    client._bundle_files = found
    return found


def read_all(client, bucket, objects: list[dict]) -> list[dict]:
    """The JSON of these listed files in the order given: from the bundle, else file by file."""
    packed = files(client, bucket) if any(o.get("Digest") for o in objects) else {}
    single = 0

    def one(obj):
        data = packed.get(_name(obj))
        if _same(obj, data):
            return json.loads(data), 0
        return scene_store.read_json(client, bucket, obj["Key"]), 1
    with ThreadPoolExecutor(WORKERS) as pool:
        out = []
        for value, read in pool.map(one, objects):
            out.append(value)
            single += read
    if packed:
        print(f"Archive bundle: {len(objects) - single} of {len(objects)} files, {single} read one by one")
    return out


def state(client, bucket) -> tuple[dict[str, bytes], list[dict], bool]:
    """(files the bundle holds unchanged, listed files it lacks, whether it holds files that are gone)."""
    packed = files(client, bucket)
    objects = [o for folder in FOLDERS for o in listing(client, bucket, folder) if FILE.fullmatch(_name(o))]
    current = {_name(o): packed[_name(o)] for o in objects if _same(o, packed.get(_name(o)))}
    return current, [o for o in objects if _name(o) not in current], len(packed) > len(current)


def refresh(client, bucket) -> str:
    """Write a new bundle when files are missing in it or were removed. Returns a line for the log."""
    if not hasattr(client, "delete_object") or not hasattr(client, "locate"):
        return "not needed for this store"
    current, missing, stale = state(client, bucket)
    if not missing and not stale:
        return f"up to date, {len(current)} files"
    with ThreadPoolExecutor(WORKERS) as pool:
        for obj, data in zip(missing, pool.map(lambda o: _raw(client, bucket, o["Key"]), missing)):
            if obj.get("Digest") and not _same(obj, data):
                raise RuntimeError("Archive file changed while reading")
            current[_name(obj)] = data
    body = pack(current)
    key = f"{scene_store.PREFIX}bundle/catalogue-{hashlib.sha256(body).hexdigest()}.zip"
    # also when the name is there already: that one is damaged, or older than the newest
    client.put_object(Bucket=bucket, Key=key, Body=body, ContentType="application/zip")
    if _raw(client, bucket, key) != body:
        raise RuntimeError("Bundle verification failed")
    client._bundle_files = current
    others = [o["Key"] for o in _bundles(client, bucket) if o["Key"] != key]
    for old in others[:max(0, len(others) - (KEEP - 1))]:
        client.delete_object(Bucket=bucket, Key=old)
    return f"written, {len(current)} files, {len(missing)} of them read one by one, {len(body) / 1e6:.1f} MB"


def refresh_after_import() -> None:
    """With a new client, so that the listing is the store's own; an import never fails because of it."""
    try:
        print("Archive bundle:", refresh(*scene_store.store()), flush=True)
    except Exception as exc:  # noqa: BLE001 - never echo storage details
        print("::warning::Archive bundle not renewed (the runs read the missing files one by one):",
              type(exc).__name__, flush=True)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Bundle of the private archive's index and movement files")
    ap.add_argument("--apply", action="store_true", help="write a new bundle if needed (default: only count)")
    args = ap.parse_args(argv)
    if not scene_store.configured():
        print("::error::Private storage is not configured")
        return 1
    client, bucket = scene_store.store()
    if args.apply:
        print("Archive bundle:", refresh(client, bucket))
        return 0
    current, missing, stale = state(client, bucket)
    print(f"Archive bundle: {len(current)} files bundled, {len(missing)} not yet, removed files in it: {stale}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
