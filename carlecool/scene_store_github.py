"""Private scene storage in GitHub Releases of a PRIVATE repository (no extra provider, no fee).

Owner, 18 Dec: "kostenloser GitHub-Speicher" instead of S3/R2. This class speaks the few
boto3 calls scene_store / scene_import use, so both stores share one code path:

    get_object, put_object, upload_file, download_file, get_paginator("list_objects_v2"),
    delete_object (bundles only: every other file of the archive is refused)

Mapping of an S3 key ``scene-import/v1/<folder>/<name>`` to GitHub:
  * one release per folder (tag ``scenes-v1-<folder>``), the file is a release asset;
  * ``motion`` holds the movement data of the clips (clip_motion.py), apart from the index;
  * ``bundle`` holds copies of all index and motion files in one zip (scene_bundle.py);
  * clips are spread over 16 releases by the first hex digit of the scene id
    (``scenes-v1-clips-0`` … ``-f``): GitHub allows 1,000 assets per release, each < 2 GiB;
  * when a release is nearly full, new files go to ``<tag>-part2``, then ``-part3`` … Files never
    move, and every listing, read and replacement covers all parts.

Safety: the repository must report ``private: true`` or every call is refused; the token is
sent to api.github.com / uploads.github.com only, never to the signed download host the API
redirects to, and no URL is ever printed (signed links stay out of the logs).
"""

from __future__ import annotations

import io
import time
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

API = "https://api.github.com"
UPLOADS = "https://uploads.github.com"
PREFIX = "scene-import/v1/"
REPO = re.compile(r"[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}")
NAME = re.compile(r"[A-Za-z0-9_.-]{1,200}")
MAX_ASSET = 2 * 1024**3 - 1
# GitHub: "Up to 1000 release assets may be associated with a single release". The room left is for
# an upload of another run that is not in this listing yet.
FULL = 950


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # the token must not follow a redirect
        return None


class AccessDenied(RuntimeError):
    """The token is expired, revoked or wrong (HTTP 401): nothing of the archive can be read."""


def expiry(value: str | None) -> datetime | None:
    """GitHub's `github-authentication-token-expiration` header ("2026-12-25 08:19:33 UTC" or "… +0100")."""
    text = (value or "").strip().replace(" UTC", " +0000")
    for form in ("%Y-%m-%d %H:%M:%S %z", "%Y-%m-%d %H:%M:%S"):
        try:
            at = datetime.strptime(text, form)
        except ValueError:
            continue
        return at if at.tzinfo else at.replace(tzinfo=timezone.utc)
    return None


class GitHubReleases:
    expires: datetime | None = None     # end of the token, when GitHub names one

    def __init__(self, repo: str, token: str, *, opener=None):
        if not REPO.fullmatch(repo or ""):
            raise ValueError("FOOTAGE_REPO must be owner/name")
        if not token:
            raise ValueError("FOOTAGE_TOKEN missing")
        self.repo, self._token = repo, token
        self._open = opener or urllib.request.build_opener(_NoRedirect).open
        self._releases: dict[str, dict] = {}
        self._assets: dict[str, dict[str, dict]] = {}      # per folder, all parts together
        self._parts: dict[str, dict[str, int]] = {}        # per folder: {release tag: files in it}
        self._further: dict[str, list[int]] | None = None  # per folder: numbers of its further parts
        info = self._json("GET", f"/repos/{repo}")
        if info.get("private") is not True:
            raise PermissionError("The footage repository must be private")

    # ---- HTTP -------------------------------------------------------------------------------
    def _request(self, method, url, *, data=None, headers=None, auth=True):
        h = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
             "User-Agent": "carlecool-scene-store"}
        if auth:
            h["Authorization"] = f"Bearer {self._token}"
        h.update(headers or {})
        req = urllib.request.Request(url, data=data, method=method, headers=h)
        for attempt in range(4):
            try:
                return self._open(req, timeout=300)
            except urllib.error.HTTPError as exc:
                if exc.code in (301, 302, 303, 307, 308):
                    return exc
                if exc.code == 401:
                    raise AccessDenied(f"GitHub storage: HTTP 401 on {method}") from None
                headers = exc.headers or {}
                limited = exc.code == 429 or (exc.code == 403 and (
                    headers.get("Retry-After") or headers.get("X-RateLimit-Remaining") == "0"))
                if attempt == 3 or not (limited or (method == "GET" and exc.code in (502, 503, 504))):
                    raise RuntimeError(f"GitHub storage: HTTP {exc.code} on {method}") from None
                delay = int(headers.get("Retry-After") or (60 if limited else 2) * 2**attempt)
                if limited and headers.get("X-RateLimit-Remaining") == "0":
                    delay = max(delay, int(headers.get("X-RateLimit-Reset") or 0) - int(time.time()) + 2)
                exc.close()
                if hasattr(data, "seek"):
                    data.seek(0)
                time.sleep(min(delay, 3605))

    def _json(self, method, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        with self._request(method, API + path, data=data,
                           headers={"Content-Type": "application/json"} if data else None) as r:
            raw = r.read()
            found = expiry((getattr(r, "headers", None) or {}).get("github-authentication-token-expiration"))
            self.expires = found or self.expires
        return json.loads(raw) if raw else {}

    # ---- key mapping ------------------------------------------------------------------------
    @staticmethod
    def locate(key: str) -> tuple[str, str]:
        if not key.startswith(PREFIX):
            raise ValueError("Key outside the scene store")
        folder, _, name = key[len(PREFIX):].partition("/")
        if folder not in ("clips", "index", "inbox", "motion", "bundle") or not NAME.fullmatch(name) or "/" in name:
            raise ValueError("Invalid scene store key")
        tag = f"scenes-v1-{folder}"
        if folder == "clips":
            m = re.fullmatch(r"scene-([0-9a-f])[0-9a-f]{31}\.mp4", name)
            if not m:
                raise ValueError("Invalid clip name")
            tag += "-" + m.group(1)
        return tag, name

    def _release(self, tag: str, create: bool) -> dict | None:
        if tag in self._releases:
            return self._releases[tag]
        try:
            rel = self._json("GET", f"/repos/{self.repo}/releases/tags/{tag}")
        except RuntimeError as exc:
            if "HTTP 404" not in str(exc):
                raise
            if not create:
                return None
            rel = self._json("POST", f"/repos/{self.repo}/releases",
                             {"tag_name": tag, "name": tag, "prerelease": True,
                              "body": "Private scene storage (carlecool). Do not make this repository public."})
        self._releases[tag] = rel
        return rel

    def _further_parts(self, tag: str) -> list[int]:
        """Numbers of the parts after the first, asked once for the whole store (one request). Asked and
        not guessed from how full a release is: files can be withdrawn from an earlier part."""
        if self._further is None:
            found: dict[str, list[int]] = {}
            for ref in self._json("GET", f"/repos/{self.repo}/git/matching-refs/tags/scenes-v1-"):
                m = re.fullmatch(r"refs/tags/(scenes-v1-.+)-part([1-9][0-9]*)", ref["ref"])
                if m:
                    found.setdefault(m.group(1), []).append(int(m.group(2)))
            self._further = found
        return sorted(self._further.get(tag, []))

    def _list(self, tag: str) -> dict[str, dict]:
        """Every file of a folder, whichever of its releases it is in."""
        if tag in self._assets:
            return self._assets[tag]
        assets: dict[str, dict] = {}
        parts: dict[str, int] = {}
        for part in [tag, *(f"{tag}-part{n}" for n in self._further_parts(tag))]:
            found = self._assets_of(part)
            parts[part] = len(found)
            assets.update(found)
        self._parts[tag] = parts
        self._assets[tag] = assets
        return assets

    def _room(self, tag: str) -> str:
        """The release for a new file: the first part with room, else the next number."""
        self._list(tag)
        parts = self._parts.setdefault(tag, {tag: 0})
        for part, count in parts.items():
            if count < FULL:
                return part
        n = max([1, *self._further_parts(tag)]) + 1
        self._further.setdefault(tag, []).append(n)
        parts[f"{tag}-part{n}"] = 0
        return f"{tag}-part{n}"

    def _assets_of(self, release: str) -> dict[str, dict]:
        rel = self._release(release, create=False)
        assets: dict[str, dict] = {}
        page = 1
        while rel:
            batch = self._json("GET", f"/repos/{self.repo}/releases/{rel['id']}/assets?per_page=100&page={page}")
            for a in batch:
                assets[a["name"]] = a
            if len(batch) < 100:
                break
            page += 1
        return assets

    def _fetch(self, key: str) -> bytes:
        tag, name = self.locate(key)
        asset = self._list(tag).get(name)
        if not asset:
            raise FileNotFoundError("No such scene store object")
        r = self._request("GET", f"{API}/repos/{self.repo}/releases/assets/{asset['id']}",
                          headers={"Accept": "application/octet-stream"})
        location = r.headers.get("Location") if hasattr(r, "headers") else None
        if location:
            r.close()
            if urllib.parse.urlparse(location).scheme != "https":
                raise RuntimeError("GitHub storage: unexpected redirect")
            r = self._request("GET", location, auth=False)  # signed link: no token
        with r:
            return r.read()

    def _upload(self, key: str, data, size: int, content_type: str) -> None:
        if size > MAX_ASSET:
            raise ValueError("File too large for a release asset")
        tag, name = self.locate(key)
        old = self._list(tag).get(name)
        part = self._room(tag)
        rel = self._release(part, create=True)
        if old:  # S3 semantics: a put replaces the object, in whichever part it is
            self._request("DELETE", f"{API}/repos/{self.repo}/releases/assets/{old['id']}").close()
        url = f"{UPLOADS}/repos/{self.repo}/releases/{rel['id']}/assets?" + urllib.parse.urlencode({"name": name})
        with self._request("POST", url, data=data,
                           headers={"Content-Type": content_type, "Content-Length": str(size)}) as r:
            asset = json.loads(r.read())
        if asset.get("name") != name or int(asset.get("size", -1)) != size:
            raise RuntimeError("GitHub storage: upload verification failed")
        self._assets[tag][name] = asset
        self._parts[tag][part] += 1

    # ---- the boto3 subset -------------------------------------------------------------------
    def get_object(self, Bucket, Key):
        return {"Body": io.BytesIO(self._fetch(Key))}

    def put_object(self, Bucket, Key, Body, ContentType="application/octet-stream", **_):
        body = Body if isinstance(Body, bytes) else Body.encode()
        self._upload(Key, body, len(body), ContentType)

    def upload_file(self, Filename, Bucket, Key, ExtraArgs=None):
        path = Path(Filename)
        with path.open("rb") as fh:
            self._upload(Key, fh, path.stat().st_size,
                         (ExtraArgs or {}).get("ContentType", "application/octet-stream"))

    def download_file(self, Bucket, Key, Filename):
        Path(Filename).write_bytes(self._fetch(Key))

    def delete_object(self, Bucket, Key):
        """Bundles only: they are copies of files that stay. Nothing else in the archive can be deleted here."""
        tag, name = self.locate(Key)
        if tag != "scenes-v1-bundle":
            raise PermissionError("Only a bundle may be deleted")
        asset = self._list(tag).get(name)
        if asset:
            self._request("DELETE", f"{API}/repos/{self.repo}/releases/assets/{asset['id']}").close()
            del self._assets[tag][name]

    def get_paginator(self, name):
        if name != "list_objects_v2":
            raise NotImplementedError(name)
        store = self

        class _Pages:
            @staticmethod
            def paginate(Bucket, Prefix):
                folder = Prefix[len(PREFIX):].rstrip("/") if Prefix.startswith(PREFIX) else ""
                tags = ([f"scenes-v1-clips-{h}" for h in "0123456789abcdef"] if folder == "clips"
                        else [f"scenes-v1-{folder}"] if folder in ("index", "inbox", "motion", "bundle") else [])
                yield {"Contents": [{"Key": PREFIX + folder + "/" + n, "Size": a.get("size"),
                                     "Digest": a.get("digest"), "LastModified": a.get("created_at")}
                                    for t in tags for n, a in sorted(store._list(t).items())]}
        return _Pages()


def from_env() -> tuple[GitHubReleases, str]:
    repo = os.getenv("FOOTAGE_REPO", "").strip()
    return GitHubReleases(repo, os.getenv("FOOTAGE_TOKEN", "")), repo
