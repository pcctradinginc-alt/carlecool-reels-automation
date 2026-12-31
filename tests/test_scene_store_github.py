"""Free private scene storage in GitHub Releases: behaviour against a simulated GitHub API."""

import hashlib
import io
import json
import urllib.error
import urllib.parse

import pytest

from carlecool import scene_store
from carlecool.scene_store_github import FULL, GitHubReleases, PREFIX

REPO = "owner/carlecool-footage"


class FakeGitHub:
    """Just enough of the REST API: repo, releases by tag, assets, upload, download, delete."""

    def __init__(self, private=True):
        self.private = private
        self.releases = {}      # tag -> {"id", "assets": {name: (id, bytes)}}
        self.next_id = 100
        self.calls = []

    def _resp(self, code, body=b"", headers=None):
        r = io.BytesIO(body if isinstance(body, bytes) else json.dumps(body).encode())
        r.headers = headers or {}
        r.status = code
        return r

    def _err(self, code, headers=None):
        return urllib.error.HTTPError("https://x", code, "err", headers or {}, io.BytesIO(b""))

    def open(self, req, timeout=None):
        url = urllib.parse.urlparse(req.full_url)
        auth = req.get_header("Authorization")
        self.calls.append((req.get_method(), url.netloc, url.path, auth))
        if url.netloc == "signed.example":                      # the redirect target
            assert auth is None, "token must never follow the redirect"
            asset_id = int(url.path.strip("/"))
            for rel in self.releases.values():
                for aid, data in rel["assets"].values():
                    if aid == asset_id:
                        return self._resp(200, data)
            raise self._err(404)
        assert auth == "Bearer t0ken" and url.netloc in ("api.github.com", "uploads.github.com")
        m, p = req.get_method(), url.path
        if m == "GET" and p == f"/repos/{REPO}":
            return self._resp(200, {"private": self.private})
        refs = f"/repos/{REPO}/git/matching-refs/tags/"
        if m == "GET" and p.startswith(refs):
            return self._resp(200, [{"ref": f"refs/tags/{t}"} for t in sorted(self.releases) if t.startswith(p[len(refs):])])
        if m == "GET" and p.startswith(f"/repos/{REPO}/releases/tags/"):
            tag = p.rsplit("/", 1)[1]
            if tag not in self.releases:
                raise self._err(404)
            return self._resp(200, {"id": self.releases[tag]["id"], "tag_name": tag})
        if m == "POST" and p == f"/repos/{REPO}/releases":
            body = json.loads(req.data)
            self.next_id += 1
            self.releases[body["tag_name"]] = {"id": self.next_id, "assets": {}}
            return self._resp(201, {"id": self.next_id, "tag_name": body["tag_name"]})
        rel = next(((t, r) for t, r in self.releases.items() if f"/releases/{r['id']}/assets" in p), None)
        if m == "GET" and rel:
            page = int(urllib.parse.parse_qs(url.query).get("page", ["1"])[0])
            items = [{"id": aid, "name": n, "size": len(d)} for n, (aid, d) in sorted(rel[1]["assets"].items())]
            return self._resp(200, items[(page - 1) * 100: page * 100])
        if m == "POST" and rel and url.netloc == "uploads.github.com":
            name = urllib.parse.parse_qs(url.query)["name"][0]
            data = req.data if isinstance(req.data, bytes) else req.data.read()
            assert name not in rel[1]["assets"], "upload over an existing asset must delete it first"
            if len(rel[1]["assets"]) >= 1000:                    # GitHub's limit for one release
                raise self._err(422)
            self.next_id += 1
            rel[1]["assets"][name] = (self.next_id, data)
            return self._resp(201, {"id": self.next_id, "name": name, "size": len(data)})
        if p.startswith(f"/repos/{REPO}/releases/assets/"):
            aid = int(p.rsplit("/", 1)[1])
            for r in self.releases.values():
                for n, (i, d) in list(r["assets"].items()):
                    if i == aid:
                        if m == "DELETE":
                            del r["assets"][n]
                            return self._resp(204)
                        raise self._err(302, {"Location": f"https://signed.example/{aid}"})
            raise self._err(404)
        raise AssertionError(f"unexpected call {m} {p}")


def make(private=True):
    gh = FakeGitHub(private)
    return gh, GitHubReleases(REPO, "t0ken", opener=gh.open)


def test_refuses_a_public_repository():
    with pytest.raises(PermissionError):
        make(private=False)


def test_round_trip_list_replace_and_shards(tmp_path):
    gh, store = make()
    cid = "scene-" + "a" * 32
    clip = tmp_path / "c.mp4"
    clip.write_bytes(b"\x00video" * 1000)
    store.upload_file(str(clip), REPO, PREFIX + "clips/" + cid + ".mp4", ExtraArgs={"ContentType": "video/mp4"})
    assert "scenes-v1-clips-a" in gh.releases                       # sharded by the first hex digit
    out = tmp_path / "back.mp4"
    store.download_file(REPO, PREFIX + "clips/" + cid + ".mp4", str(out))
    assert hashlib.sha256(out.read_bytes()).digest() == hashlib.sha256(clip.read_bytes()).digest()

    key = PREFIX + "index/batch-1.json"
    store.put_object(Bucket=REPO, Key=key, Body=json.dumps({"clips": {cid: {"x": 1}}}).encode(),
                     ContentType="application/json")
    store.put_object(Bucket=REPO, Key=key, Body=json.dumps({"clips": {cid: {"x": 2}}}).encode())   # replace
    assert scene_store.read_json(store, REPO, key)["clips"][cid]["x"] == 2
    assert scene_store.catalog(store, REPO) == {cid: {"x": 2}}       # the same code path as S3
    pages = list(store.get_paginator("list_objects_v2").paginate(Bucket=REPO, Prefix=PREFIX + "clips/"))
    assert [c["Key"] for c in pages[0]["Contents"]] == [PREFIX + "clips/" + cid + ".mp4"]
    # the signed download host never saw the token
    assert all(auth is None for _, host, _, auth in gh.calls if host == "signed.example")


def test_listing_follows_asset_pages():
    gh, store = make()
    for i in range(130):
        store.put_object(Bucket=REPO, Key=f"{PREFIX}index/b{i:03d}.json", Body=b"{}")
    fresh = GitHubReleases(REPO, "t0ken", opener=gh.open)
    pages = list(fresh.get_paginator("list_objects_v2").paginate(Bucket=REPO, Prefix=PREFIX + "index/"))
    assert len(pages[0]["Contents"]) == 130


@pytest.mark.parametrize("key", ["other/x.json", PREFIX + "clips/evil.mp4", PREFIX + "index/../x",
                                 PREFIX + "secret/x.json", PREFIX + "index/a/b.json"])
def test_rejects_keys_outside_the_store(key):
    with pytest.raises(ValueError):
        GitHubReleases.locate(key)


def test_missing_object_is_reported_without_a_url():
    gh, store = make()
    with pytest.raises(FileNotFoundError):
        store.get_object(Bucket=REPO, Key=PREFIX + "inbox/none.json")


def test_backend_selection_and_configuration(monkeypatch):
    for k in ("CARLECOOL_SCENE_STORE", "FOOTAGE_REPO", "FOOTAGE_TOKEN", "STOCK_S3_BUCKET", "CARLECOOL_PRIVATE_SCENES"):
        monkeypatch.delenv(k, raising=False)
    assert scene_store.backend() == "s3" and not scene_store.configured()
    monkeypatch.setenv("CARLECOOL_SCENE_STORE", "github")
    monkeypatch.setenv("FOOTAGE_REPO", REPO)
    monkeypatch.setenv("FOOTAGE_TOKEN", "t0ken")
    assert scene_store.backend() == "github" and not scene_store.configured()   # owner switch still off
    monkeypatch.setenv("CARLECOOL_PRIVATE_SCENES", "on")
    assert scene_store.configured()
    monkeypatch.delenv("FOOTAGE_TOKEN")
    assert not scene_store.configured()
    with pytest.raises(RuntimeError):
        scene_store.store()


def test_workflows_pass_the_token_only_to_the_steps_that_need_it():
    from pathlib import Path
    import re
    text = Path(".github/workflows/daily-reel.yml").read_text()
    before, jobs = text.split("\njobs:\n")
    assert "secrets.FOOTAGE_TOKEN" not in before
    parts, with_token = re.split(r"^  ([a-z_]+):\n", jobs, flags=re.M)[1:], []
    assert parts[::2] == ["approve_test", "guard", "reel"]
    for name, job in zip(parts[::2], parts[1::2]):
        head, steps = job.split("\n    steps:\n")
        assert "secrets.FOOTAGE_TOKEN" not in head      # job-level env holds no secret
        with_token += [(name, step) for step in re.split(r"^      - ", steps, flags=re.M) if "secrets.FOOTAGE_TOKEN" in step]
    assert text.count("secrets.FOOTAGE_TOKEN") == len(with_token) == 3
    # the render step, and the private copy of a test video that comes for approval (put there, fetched from there)
    assert [name for name, _ in with_token] == ["approve_test", "approve_test", "reel"]
    fetch, keep, render = (step for _, step in with_token)
    assert "gh release download" in fetch and "gh release create" in keep and "--jq .private" in keep
    assert "carlecool.main --mode" in render
    imp = Path(".github/workflows/scene-import.yml").read_text()
    assert "vars.CARLECOOL_SCENE_STORE == 'github'" in imp and "FOOTAGE_TOKEN: ${{ secrets.FOOTAGE_TOKEN }}" in imp


def test_an_ended_token_is_named_and_a_coming_end_is_announced(monkeypatch):
    from datetime import datetime, timezone
    from carlecool import health
    from carlecool.scene_store_github import AccessDenied, expiry
    gh = FakeGitHub()

    def ended(req, timeout=None):
        raise gh._err(401)
    with pytest.raises(AccessDenied, match="HTTP 401"):
        GitHubReleases(REPO, "t0ken", opener=ended)

    def named(req, timeout=None):
        r = gh.open(req, timeout)
        r.headers["github-authentication-token-expiration"] = "2027-01-02 08:19:33 UTC"
        return r
    client = GitHubReleases(REPO, "t0ken", opener=named)
    assert client.expires == datetime(2027, 1, 2, 8, 19, 33, tzinfo=timezone.utc)
    assert GitHubReleases(REPO, "t0ken", opener=gh.open).expires is None        # a token without an end
    assert expiry("2027-01-02 09:19:33 +0100") == client.expires and expiry("soon") is None and expiry(None) is None
    notes = []
    monkeypatch.setattr(health, "note", lambda *a, **k: notes.append(a))
    scene_store.warn_expiry(None)
    scene_store.warn_expiry(client.expires, datetime(2026, 12, 1, tzinfo=timezone.utc))
    assert notes == []
    scene_store.warn_expiry(client.expires, datetime(2026, 12, 26, tzinfo=timezone.utc))
    assert len(notes) == 1 and "02.01.2027" in notes[0][1] and "t0ken" not in notes[0][1]


# ---- more than 1,000 files in one folder
def index_file(n, **clip):
    return f"{n:04d}.json", json.dumps({"clips": {f"scene-{n:032x}": clip or {"n": n}}}).encode()


def filled(numbers, tag="scenes-v1-index", gh=None):
    """A release as it stands today, put there without the class under test."""
    gh = gh or FakeGitHub()
    gh.next_id += 1
    gh.releases[tag] = {"id": gh.next_id, "assets": {}}
    for n in numbers:
        gh.next_id += 1
        name, data = index_file(n)
        gh.releases[tag]["assets"][name] = (gh.next_id, data)
    return gh


def fresh(gh):
    return GitHubReleases(REPO, "t0ken", opener=gh.open)


def put_index(store, n, **clip):
    name, data = index_file(n, **clip)
    store.put_object(Bucket=REPO, Key=f"{PREFIX}index/{name}", Body=data)


def sizes(gh, tag="scenes-v1-index"):
    return {t[len(tag):]: len(r["assets"]) for t, r in sorted(gh.releases.items()) if t.startswith(tag)}


def test_a_folder_grows_past_the_limit_of_one_release():
    gh = filled(range(0, 1880, 2))                                   # 940 files today, even numbers
    before = dict(gh.releases["scenes-v1-index"]["assets"])
    store = fresh(gh)
    for n in range(1, 2001, 2):                                      # 1,000 more, sorted in between
        put_index(store, n)
    assert sizes(gh) == {"": FULL, "-part2": FULL, "-part3": 1940 - 2 * FULL}
    assert before.items() <= gh.releases["scenes-v1-index"]["assets"].items()        # nothing was moved
    for reader in (store, fresh(gh)):
        clips = scene_store.catalog(reader, REPO)
        assert list(clips) == [f"scene-{n:032x}" for n in sorted([*range(0, 1880, 2), *range(1, 2001, 2)])]
    assert scene_store.read_json(fresh(gh), REPO, PREFIX + "index/1999.json")["clips"]


def test_a_file_counts_once_and_the_name_decides_whichever_part_it_is_in():
    gh = filled(range(FULL))
    put_index(fresh(gh), 5000)
    put_index(fresh(gh), 7, corrected=True)                          # the old one is in part 1, which is full
    both = {**{n: d for n, (_, d) in gh.releases["scenes-v1-index"]["assets"].items()},
            **{n: d for n, (_, d) in gh.releases["scenes-v1-index-part2"]["assets"].items()}}
    assert sum(sizes(gh).values()) == len(both) == FULL + 1
    assert scene_store.catalog(fresh(gh), REPO)[f"scene-{7:032x}"] == {"corrected": True}
    # one clip in two batches: the later NAME wins, also when it is in the earlier part
    gh.releases["scenes-v1-index"]["assets"]["9999.json"] = (1, json.dumps({"clips": {f"scene-{5000:032x}": {"n": "last"}}}).encode())
    assert scene_store.catalog(fresh(gh), REPO)[f"scene-{5000:032x}"] == {"n": "last"}


def test_further_parts_are_found_after_files_were_withdrawn_from_the_first():
    gh = filled(range(FULL))
    put_index(fresh(gh), 5000)
    for name in list(gh.releases["scenes-v1-index"]["assets"])[:600]:
        del gh.releases["scenes-v1-index"]["assets"][name]
    assert f"scene-{5000:032x}" in scene_store.catalog(fresh(gh), REPO)
    put_index(fresh(gh), 5001)                                       # the room is used again
    assert sizes(gh) == {"": FULL - 600 + 1, "-part2": 1}


def test_clip_shards_and_movement_data_get_their_own_parts(tmp_path):
    clip = tmp_path / "c.mp4"
    clip.write_bytes(b"video")
    cid = "scene-2" + "b" * 31
    gh = filled(range(FULL), "scenes-v1-clips-2")
    filled(range(3), "scenes-v1-clips-3", gh)
    filled(range(FULL), "scenes-v1-motion", gh)
    fresh(gh).upload_file(str(clip), REPO, PREFIX + "clips/" + cid + ".mp4")
    fresh(gh).put_object(Bucket=REPO, Key=PREFIX + "motion/new.json", Body=b"{}")
    assert set(gh.releases) == {"scenes-v1-clips-2", "scenes-v1-clips-2-part2", "scenes-v1-clips-3",
                                "scenes-v1-motion", "scenes-v1-motion-part2"}
    fresh(gh).download_file(REPO, PREFIX + "clips/" + cid + ".mp4", str(tmp_path / "back.mp4"))
    assert (tmp_path / "back.mp4").read_bytes() == b"video"
    keys = [o["Key"] for p in fresh(gh).get_paginator("list_objects_v2").paginate(Bucket=REPO, Prefix=PREFIX + "clips/")
            for o in p["Contents"]]
    assert PREFIX + "clips/" + cid + ".mp4" in keys and len(keys) == FULL + 4


def test_finding_the_parts_costs_one_request_for_the_whole_store():
    gh = filled(range(5))
    store = fresh(gh)
    gh.calls.clear()
    for folder in ("index", "motion", "bundle", "clips", "inbox"):
        list(store.get_paginator("list_objects_v2").paginate(Bucket=REPO, Prefix=PREFIX + folder + "/"))
    assert sum("matching-refs" in path for _, _, path, _ in gh.calls) == 1
