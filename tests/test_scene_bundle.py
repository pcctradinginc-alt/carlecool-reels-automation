"""One file instead of one request per index file: the archive read from it must be exactly the same."""

import hashlib
import io
import json
import zipfile

import pytest

from carlecool import clip_motion, scene_bundle as sb, scene_import, scene_store
from carlecool.scene_store_github import GitHubReleases, PREFIX
from tests.test_scene_store_github import REPO, FakeGitHub

FILM = "f" * 64


class GitHub(FakeGitHub):
    """The simulated API with what GitHub also lists for an asset: its SHA-256 and its date."""

    digests = True

    def open(self, req, timeout=None):
        r = super().open(req, timeout)
        if self.digests and req.get_method() == "GET" and req.full_url.split("?")[0].endswith("/assets"):
            data = {i: d for rel in self.releases.values() for i, d in rel["assets"].values()}
            items = [dict(a, digest="sha256:" + hashlib.sha256(data[a["id"]]).hexdigest(),
                          created_at=f"2026-12-27T00:00:00Z#{a['id']:06d}") for a in json.loads(r.read())]
            return self._resp(200, items)
        return r

    def reads(self):
        return sum(host == "api.github.com" for _, host, _, _ in self.calls)

    def files(self, tag):
        return self.releases.get("scenes-v1-" + tag, {"assets": {}})["assets"]


def client(gh):
    gh.calls.clear()
    return GitHubReleases(REPO, "t0ken", opener=gh.open)


def put(c, folder, name, value):
    c.put_object(Bucket=REPO, Key=f"{PREFIX}{folder}/{name}.json", Body=json.dumps(value).encode())


def cid(n):
    return f"scene-{n:032x}"


def entry(n, **more):
    return dict({"title": f"t{n}", "source_hash": FILM if n % 5 == 0 else f"{n:064x}", "sha256": f"{n:064x}",
                 "shared_ballet": n % 2 == 0, "consent": True, "vector": [n / 7, .1]}, **more)


def record(n):
    return {"v": clip_motion.VERSION, "sha256": f"{n:064x}", "n": n}


@pytest.fixture
def archive(monkeypatch):
    monkeypatch.setattr(clip_motion, "valid", lambda r, sha=None: r.get("v") == clip_motion.VERSION
                        and sha in (None, r["sha256"]))
    gh = GitHub()
    c = client(gh)
    for n in range(130):                                   # more than one page of the listing
        put(c, "index", f"b{n:03d}", {"clips": {cid(n): entry(n)}, "stats": {"n": n}})
        put(c, "motion", f"v{clip_motion.VERSION}-{n:032x}", {"clips": {cid(n): record(n)}})
    put(c, "index", "titles-1", {"clips": {}, "selection_titles": {FILM: "Name of the film"}})
    return gh


def as_before(gh):
    """The catalogue as it was read until 27 Dec: every file, in the order of its name."""
    clips, titles = {}, {}
    for _, (_, data) in sorted(gh.files("index").items()):
        batch = json.loads(data)
        clips.update({k: dict(v) for k, v in batch["clips"].items()})
        titles.update(batch.get("selection_titles", {}))
    for e in clips.values():
        if titles.get(e.get("source_hash")) and e.get("shared_ballet") and e.get("consent") is True:
            e["title"] = titles[e["source_hash"]]
    return clips


def read(gh):
    c = client(gh)
    clips = scene_store.catalog(c, REPO)
    return clips, clip_motion.load_all(c, REPO, clips), gh.reads()


def test_the_same_archive_with_a_fraction_of_the_requests(archive):
    clips, moves, before = read(archive)
    assert list(clips.items()) == list(as_before(archive).items()) and len(moves) == 130
    assert clips[cid(0)]["title"] == "Name of the film" and before > 260
    single = {f: dict(archive.files(f)) for f in ("index", "motion")}
    assert sb.refresh(client(archive), REPO).startswith("written, 261 files, 261 of them")
    assert {f: dict(archive.files(f)) for f in single} == single                      # the files themselves stay
    again, moves_again, after = read(archive)
    assert list(again.items()) == list(clips.items()) and moves_again == moves
    assert after <= 12


def test_new_changed_and_removed_files_count_at_once(archive, capsys):
    sb.refresh(client(archive), REPO)
    c = client(archive)
    put(c, "index", "b200", {"clips": {cid(200): entry(200), cid(3): entry(3, title="later batch wins")}})
    put(c, "index", "b007", {"clips": {cid(7): entry(7, title="corrected")}})
    put(c, "index", "titles-1", {"clips": {}, "selection_titles": {FILM: "New name"}})
    put(c, "motion", f"v{clip_motion.VERSION}-{200:032x}", {"clips": {cid(200): record(200)}})
    del archive.files("index")["b009.json"]                                            # withdrawn by the owner
    clips, moves, reads = read(archive)
    assert list(clips.items()) == list(as_before(archive).items())
    assert cid(9) not in clips and cid(9) not in moves and cid(200) in moves
    assert (clips[cid(3)]["title"], clips[cid(7)]["title"], clips[cid(0)]["title"]) == \
        ("later batch wins", "corrected", "New name")
    assert reads <= 16 and "3 read one by one" in capsys.readouterr().out
    assert "4 of them read one by one" in sb.refresh(client(archive), REPO)
    assert read(archive)[0] == clips and read(archive)[2] <= 12
    with zipfile.ZipFile(io.BytesIO(list(archive.files("bundle").values())[-1][1])) as z:
        assert "index/b009.json" not in z.namelist()


def damage(gh, how):
    name, (i, data) = list(gh.files("bundle").items())[-1]
    if how == "cut off":
        gh.files("bundle")[name] = (i, data[:-200])
        return
    del gh.files("bundle")[name]
    files = sb.unpack(data)
    if how == "no zip":
        data = b"not a zip"
    elif how == "foreign file":
        data = sb.pack(files | {"../evil.json": b"{}"})
    elif how == "wrong copy":
        data = sb.pack(files | {"index/b005.json": json.dumps({"clips": {cid(5): {"consent": True}}}).encode()})
    elif how == "half":
        data = sb.pack({k: v for k, v in files.items() if k < "index/b065"})
    gh.files("bundle")[f"catalogue-{hashlib.sha256(data).hexdigest()}.zip"] = (i, data)


@pytest.mark.parametrize("how", ["cut off", "no zip", "foreign file", "wrong copy", "half"])
def test_a_bad_bundle_never_changes_the_archive(archive, how):
    want = read(archive)[:2]
    sb.refresh(client(archive), REPO)
    damage(archive, how)
    got = read(archive)
    assert got[:2] == want and list(got[0]) == list(want[0])
    sb.refresh(client(archive), REPO)                                                  # the next import repairs it
    assert read(archive)[:2] == want and read(archive)[2] <= 12


def test_without_a_listed_checksum_every_file_is_read(archive):
    want = read(archive)[:2]
    sb.refresh(client(archive), REPO)
    archive.digests = False                                                            # as an S3 store
    got = read(archive)
    assert got[:2] == want and got[2] > 260
    assert not any("bundle" in path for _, _, path, _ in archive.calls)


def test_refresh_writes_only_what_is_new_and_keeps_three(archive):
    names = []
    for n in range(300, 305):
        c = client(archive)
        put(c, "index", f"b{n}", {"clips": {cid(n): entry(n)}})
        sb.refresh(client(archive), REPO)
        names.append(set(archive.files("bundle")))
    assert [len(n) for n in names] == [1, 2, 3, 3, 3] and names[2] - names[3] == names[0]
    archive.calls.clear()
    assert sb.refresh(client(archive), REPO) == "up to date, 266 files"
    assert {m for m, *_ in archive.calls} == {"GET"}


def test_back_to_an_earlier_state_makes_that_bundle_the_newest(archive):
    sb.refresh(client(archive), REPO)
    c = client(archive)
    put(c, "index", "b500", {"clips": {cid(500): entry(500)}})
    sb.refresh(client(archive), REPO)
    del archive.files("index")["b500.json"]
    sb.refresh(client(archive), REPO)
    assert len(archive.files("bundle")) == 2 and sb.refresh(client(archive), REPO).startswith("up to date")
    assert read(archive)[2] <= 12


def test_the_bundle_covers_every_part_of_a_folder(archive, monkeypatch):
    from carlecool import scene_store_github
    monkeypatch.setattr(scene_store_github, "FULL", 131)          # index (131 files) and motion (130) are full
    c = client(archive)
    for n in range(600, 640):
        put(c, "index", f"a{n}", {"clips": {cid(n): entry(n)}})
        put(c, "motion", f"v{clip_motion.VERSION}-{n:032x}", {"clips": {cid(n): record(n)}})
    assert len(archive.files("index-part2")) == 40 and len(archive.files("motion-part2")) == 39
    want = read(archive)
    assert len(want[0]) == len(want[1]) == 170
    assert sb.refresh(client(archive), REPO).startswith("written, 341 files")
    got = read(archive)
    assert got[:2] == want[:2] and list(got[0]) == list(want[0]) and got[2] <= 16
    assert archive.files("index-part2") and sb.refresh(client(archive), REPO) == "up to date, 341 files"


def test_a_failed_write_leaves_the_old_bundle(archive, monkeypatch):
    sb.refresh(client(archive), REPO)
    old = dict(archive.files("bundle"))
    c = client(archive)
    put(c, "index", "b400", {"clips": {cid(400): entry(400)}})
    monkeypatch.setattr(GitHubReleases, "_upload", lambda *a: (_ for _ in ()).throw(RuntimeError("down")))
    with pytest.raises(RuntimeError):
        sb.refresh(client(archive), REPO)
    assert archive.files("bundle") == old and cid(400) in read(archive)[0]


@pytest.mark.parametrize("key", ["index/b001.json", "motion/v3-x.json", "inbox/a.mov", "clips/" + cid(1) + ".mp4"])
def test_only_a_bundle_can_be_deleted(archive, key):
    with pytest.raises(PermissionError):
        client(archive).delete_object(Bucket=REPO, Key=PREFIX + key)
    assert all(m != "DELETE" for m, *_ in archive.calls)


def test_the_import_renews_the_bundle_and_never_fails_because_of_it(archive, monkeypatch, capsys):
    monkeypatch.setattr(scene_store, "configured", lambda: True)
    monkeypatch.setattr(scene_store, "store", lambda: (client(archive), REPO))
    monkeypatch.setattr(scene_import, "requests_for_run", lambda *a: [{"x": 1}])
    monkeypatch.setattr(scene_import, "run", lambda *a: {"accepted": 1})
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    assert scene_import.main() == 0 and len(archive.files("bundle")) == 1
    monkeypatch.setattr(sb, "refresh", lambda *a: (_ for _ in ()).throw(RuntimeError("https://signed.example/secret")))
    assert scene_import.main() == 0
    out = capsys.readouterr().out
    assert "not renewed" in out and "secret" not in out and "b001" not in out


def test_command_line_counts_without_writing(archive, monkeypatch, capsys):
    monkeypatch.setattr(scene_store, "configured", lambda: True)
    monkeypatch.setattr(scene_store, "store", lambda: (client(archive), REPO))
    assert sb.main([]) == 0 and not archive.files("bundle")
    assert "261 not yet" in capsys.readouterr().out
    assert sb.main(["--apply"]) == 0 and len(archive.files("bundle")) == 1
