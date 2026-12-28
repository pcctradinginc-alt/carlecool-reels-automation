import hashlib
import io
import json
import shutil
import subprocess
from pathlib import Path

import cv2
import numpy as np
import pytest

from carlecool import library
from carlecool import scene_import as imp
from carlecool import scene_store as store
from carlecool import scene_vision as vision

JOB = {
    "url": "https://youtu.be/AbC123_4567?t=30",
    "director": "sport",
    "theme": "running",
    "download_authorized": True,
    "consent": True,
    "rights": "own-recording",
}


def test_source(monkeypatch):
    assert imp.source(JOB) == ("youtube", "https://www.youtube.com/watch?v=AbC123_4567")
    for patch in [
        {"consent": False},
        {"consent": "true"},
        {"download_authorized": False},
        {"rights": "licensed"},
        {"url": "https://youtube.com.example.org/video"},
        {"url": "https://youtube.com/playlist?list=foo"},
        {"url": "http://127.0.0.1"},
    ]:
        with pytest.raises(ValueError):
            imp.source({**JOB, **patch})
    monkeypatch.setenv("SCENE_MEDIA_HOSTS", "cdn.example.org")
    assert imp.source(dict(JOB, url="https://cdn.example.org/v.mp4"))[0] == "direct"


def test_no_public_fallback(monkeypatch):
    monkeypatch.delenv("CARLECOOL_PRIVATE_SCENES", raising=False)
    assert imp.main() == 1


# The general offline suite only ships a portable ffmpeg. The dedicated workflow
# installs all three system tools and always exercises the media tests.
media = pytest.mark.skipif(
    any(not shutil.which(tool) for tool in ("tesseract", "ffmpeg", "ffprobe")),
    reason="needs scene-import workflow media dependencies",
)


@media
def test_ocr():
    img = np.zeros((960, 540, 3), np.uint8)
    cv2.putText(
        img, "SUBTITLE", (40, 720), cv2.FONT_HERSHEY_SIMPLEX, 2, (255, 255, 255), 4
    )
    assert list(vision.text_boxes(img))


class FakeStore:
    def __init__(self):
        self.items = {}

    def upload_file(self, path, bucket, key, **kw):
        self.items[key] = Path(path).read_bytes()

    def download_file(self, bucket, key, path):
        Path(path).write_bytes(self.items[key])

    def put_object(self, **kw):
        self.items[kw["Key"]] = kw["Body"]

    def get_object(self, **kw):
        return {"Body": io.BytesIO(self.items[kw["Key"]])}

    def get_paginator(self, kind):
        return self

    def paginate(self, **kw):
        return [
            {"Contents": [{"Key": k} for k in self.items if k.startswith(kw["Prefix"])]}
        ]


@media
def test_import_and_render(tmp_path, monkeypatch):
    src = tmp_path / "fixture.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=1280x720:rate=24:duration=5",
            "-f",
            "lavfi",
            "-i",
            "color=white:size=1280x720:rate=24:duration=1",
            "-filter_complex",
            "[0:v][1:v]concat=n=2:v=1:a=0",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            str(src),
        ],
        check=True,
    )
    assert list(vision.windows(src, 6)) == [(0.1, 4.8), None]
    client = FakeStore()
    monkeypatch.setattr(
        imp, "download", lambda kind, url, path: path.write_bytes(src.read_bytes())
    )
    monkeypatch.setattr(imp.semantic, "load_clip", lambda: True)
    monkeypatch.setattr(
        vision, "classifier", lambda clip, job: lambda dna: ("sport", "running", 0.33)
    )
    monkeypatch.setattr(
        vision, "describer", lambda clip: lambda dna: {"description": "runner", "keywords": ["runner"],
                                                       "emotion": "power", "emotion_score": 0.3}
    )
    real = imp.shot_analysis.analyze
    monkeypatch.setattr(imp.shot_analysis, "analyze", lambda piece, clip: real(piece))
    stats = imp.run(JOB, client, "test")
    assert stats.get("accepted") == 1, stats
    clips = store.catalog(client, "test")
    cid, entry = next(iter(clips.items()))
    assert entry["film_offset"] == 0.1 and entry["dna"]["quality"] >= 0.35
    assert entry["catalog"]["emotion"] == "power" and entry["provenance"]["start_s"] == 0.1
    assert imp.run(JOB, client, "test")["duplicate"] == 1
    assert vision.duplicate(entry["marks"], [entry["marks"]])
    monkeypatch.setattr(store, "runtime", lambda: (client, "test", clips))
    monkeypatch.setattr(store, "local", lambda c: tmp_path / (c + ".mp4"))
    data = {"clips": {}}
    store.hydrate(data, "sport", "boxing", set(), set(), set(), 4)
    assert not data["clips"]
    store.hydrate(data, "sport", "running", set(), set(), set(), 4)
    path = library.file_for(cid)
    assert hashlib.sha256(path.read_bytes()).hexdigest() == entry["sha256"]
    assert library.to_video(data["clips"][cid]).vertical
    monkeypatch.setenv("CARLECOOL_PRIVATE_SCENES", "on")
    monkeypatch.setenv("CARLECOOL_LIBRARY", "on")
    results = library.candidates_fresh_first(
        {"clips": {}},
        director="sport",
        theme="running",
        exclude=set(),
        locked=set(),
        used_at={},
        limit=3,
    )
    assert [v.id for v in results] == [cid]
    streams = json.loads(
        subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(path)]
        )
    )["streams"]
    assert len(streams) == 1 and (streams[0]["width"], streams[0]["height"]) == (
        720,
        1280,
    )
    library.save(data, tmp_path / "public.json")
    assert cid not in (tmp_path / "public.json").read_text()
    assert cid in data["clips"]
    path.unlink()
    entry["sha256"] = "wrong"
    with pytest.raises(ValueError):
        store.hydrate({}, "sport", "running", set(), set(), set(), 4)
    assert not path.exists()


def test_public_and_private_tickets(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    monkeypatch.delenv("REQUEST", raising=False)
    path = Path("data/scene-inbox/running.json")
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(JOB))
    (tmp_path / "added.txt").write_text(f"README.md\n{path}\n")
    client = FakeStore()
    assert imp.requests_for_run(client, "test") == [JOB]
    client.items[store.PREFIX + "inbox/private.json"] = json.dumps(JOB).encode()
    path.write_text('{"inbox":"private.json"}')
    assert imp.requests_for_run(client, "test") == [JOB]
    path.write_text('{"inbox":"../../private.json"}')
    with pytest.raises(ValueError):
        imp.requests_for_run(client, "test")
    monkeypatch.setenv("REQUEST", json.dumps(JOB))
    assert imp.requests_for_run(client, "test") == [JOB]


@media
def test_subtitles_crop_or_reject(tmp_path):
    path = tmp_path / "text.mp4"
    out = tmp_path / "out.mp4"
    for baseline, expected in [(934, None), (470, "text")]:
        frame = np.zeros((960, 540, 3), np.uint8)
        cv2.putText(
            frame,
            "SUBTITLE",
            (90, baseline),
            cv2.FONT_HERSHEY_SIMPLEX,
            2,
            (255, 255, 255),
            4,
        )
        writer = cv2.VideoWriter(
            str(path), cv2.VideoWriter_fourcc(*"mp4v"), 24, (540, 960)
        )
        for _ in range(24):
            writer.write(frame)
        writer.release()
        assert vision.portrait(path, 0, 1, out) == expected
        assert out.exists() == (expected is None)


@media
def test_text_in_a_720p_film_is_reported_as_text(tmp_path):
    path = tmp_path / "title.mp4"
    out = tmp_path / "out.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 24, (1280, 720))
    for _ in range(24):
        frame = np.zeros((720, 1280, 3), np.uint8)
        cv2.putText(frame, "TITLE", (500, 380), cv2.FONT_HERSHEY_SIMPLEX, 2, (255, 255, 255), 4)
        writer.write(frame)
    writer.release()
    assert vision.portrait(path, 0, 1, out) == "text" and not out.exists()
    small = tmp_path / "small.mp4"
    writer = cv2.VideoWriter(str(small), cv2.VideoWriter_fourcc(*"mp4v"), 24, (640, 360))
    for _ in range(24):
        writer.write(np.zeros((360, 640, 3), np.uint8))
    writer.release()
    assert vision.portrait(small, 0, 1, out) == "crop too small"


def test_classifier_routes_and_rejects_graphics():
    torch = pytest.importorskip("torch")

    class Model:
        @staticmethod
        def encode_text(batch):
            return batch

    def tokenize(prompts):
        assert "running" in prompts[0]
        return torch.eye(len(prompts))

    classify = vision.classifier((Model(), None, tokenize), JOB)
    vectors = np.eye(11)  # one route + ten rejection prompts
    assert classify({"embedding": imp.shot_analysis._b64(vectors[0])}) == (
        "sport",
        "running",
        1.0,
    )
    assert classify({"embedding": imp.shot_analysis._b64(vectors[1])}) is None


def test_classifier_rejects_audience_bows_interviews_and_credits():
    torch = pytest.importorskip("torch")
    seen = []

    class Model:
        @staticmethod
        def encode_text(batch):
            return batch

    def tokenize(prompts):
        seen.extend(prompts)
        return torch.eye(len(prompts))

    classify = vision.classifier((Model(), None, tokenize), JOB)
    for i, prompt in enumerate(seen[1:], 1):  # every negative prompt wins -> scene rejected
        assert classify({"embedding": imp.shot_analysis._b64(np.eye(len(seen))[i])}) is None, prompt
    assert any("audience" in p for p in seen) and any("bowing" in p for p in seen)


def test_only_the_most_relevant_scenes_are_kept(tmp_path, monkeypatch):
    """Owner, 19 Dec: a long film yields only its best scenes; still pictures never count."""
    monkeypatch.setenv("SCENE_MAX_PER_SOURCE", "3")
    src = tmp_path / "source.media"
    src.write_bytes(b"film")
    monkeypatch.setattr(imp.owner_footage, "probe", lambda p: {"width": 1920, "height": 1080, "fps": 25, "duration": 600})
    windows = [(float(i * 10), 8.0) for i in range(12)]
    monkeypatch.setattr(vision, "windows", lambda p, d: iter(windows))

    def portrait(p, start, length, out, avoid=()):
        out.write_bytes(f"scene {start}".encode())
    monkeypatch.setattr(vision, "portrait", portrait)
    monkeypatch.setattr(vision, "watermarks", lambda p, d: [])
    monkeypatch.setattr(vision, "fingerprints", lambda p: [p.read_bytes().hex()[:16]] * 3)
    monkeypatch.setattr(vision, "duplicate", lambda sig, known: False)
    monkeypatch.setattr(imp.quarantine, "file_issue", lambda p: None)
    monkeypatch.setattr(imp.quarantine, "rights_issue", lambda v: None)
    monkeypatch.setattr(imp.stylegate, "blocked_words", lambda v: [])

    def dna(piece, clip=None):
        start = float(piece.read_bytes().split()[1])
        i = int(start // 10)
        return {"quality": 0.6, "duration": 8.0, "motion": 0.2 if i in (10, 11) else 5.0, "embedding": "x",
                "relevance": i}
    monkeypatch.setattr(imp.shot_analysis, "analyze", dna)
    # scene i has relevance 0.20 + i/100; scenes 10 and 11 would rank best but are still pictures
    predict = lambda d: ("sport", "running", round(0.20 + d["relevance"] / 100, 4))
    published, entries = [], []
    job = dict(JOB, attribution="MN Dance Company")

    def publish(cid, entry, piece):
        published.append(entry["match"])
        entries.append(entry)
    describe = lambda d: {"description": "Close-up of a solo dancer", "keywords": ["solo dancer"],
                          "emotion": "longing", "emotion_score": 0.3}
    stats = imp.analyze(src, job, tmp_path, {}, object(), predict, publish, describe)
    first = entries[0]
    assert first["catalog"]["emotion"] == "longing"
    assert first["provenance"]["source_url"] == JOB["url"] and first["provenance"]["attribution"] == "MN Dance Company"
    assert first["provenance"]["end_s"] - first["provenance"]["start_s"] == 8.0
    assert sorted(published, reverse=True) == [0.29, 0.28, 0.27]      # the three most relevant moving scenes
    assert stats["accepted"] == 3 and stats["still"] == 2 and stats["below_rank"] == 7
    assert stats["relevant_candidates"] == 10
    assert not list(tmp_path.glob("scene-*.mp4"))                        # no leftovers on disk


@pytest.mark.parametrize("fps, ok", [(15, False), (15.98, False), (16, True), (18, True), (20, True),
                                     (24, True), (120, True), (121, False)])
def test_source_frame_rate_limits(tmp_path, monkeypatch, fps, ok):
    """Owner, 22 Dec: early films at 16-20 fps are accepted."""
    src = tmp_path / "source.media"
    src.write_bytes(b"film")
    monkeypatch.setattr(imp.owner_footage, "probe",
                        lambda p: {"width": 1440, "height": 1080, "fps": fps, "duration": 60})
    monkeypatch.setattr(vision, "windows", lambda p, d: iter([None]))
    monkeypatch.setattr(vision, "watermarks", lambda p, d: [])
    run = lambda: imp.analyze(src, dict(JOB), tmp_path, {}, object(), None, None)
    if ok:
        assert run()["short"] == 1
    else:
        with pytest.raises(ValueError, match="frame rate"):
            run()


@media
def test_an_18_fps_film_is_cut_at_its_own_speed(tmp_path):
    src, out = tmp_path / "film.mp4", tmp_path / "cut.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    "gradients=size=1440x1080:rate=18:duration=5", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    str(src)], check=True)
    assert vision.portrait(src, 0.5, 4.0, out) is None
    info = imp.owner_footage.probe(out)
    assert info["fps"] == 18 and abs(info["duration"] - 4.0) < 0.15


def test_download_problem_is_a_fixed_category_without_urls():
    assert imp.download_problem("ERROR: [youtube] x: Sign in to confirm you're not a bot. https://x") == "bot_check"
    assert imp.download_problem("ERROR: Video unavailable") == "unavailable"
    assert imp.download_problem("weird https://secret.example/sig=1") == "other"


def test_staged_source_must_be_the_requested_video():
    url = "https://www.youtube.com/watch?v=1CzKq-mvSDs"
    assert imp.staged_name({}, "youtube", url) is None
    assert imp.staged_name({"stored": "source-1CzKq-mvSDs.mp4"}, "youtube", url) == "source-1CzKq-mvSDs.mp4"
    for bad in ("source-QhF6OIDhKbg.mp4", "../source-1CzKq-mvSDs.mp4", "source-1CzKq-mvSDs.exe"):
        with pytest.raises(ValueError):
            imp.staged_name({"stored": bad}, "youtube", url)
    with pytest.raises(ValueError):
        imp.staged_name({"stored": "source-1CzKq-mvSDs.mp4"}, "direct", "https://cdn.example.org/v.mp4")


def test_commons_and_direct(monkeypatch, tmp_path):
    page = "https://commons.wikimedia.org/wiki/File:Running%20test.webm"
    media_url = "https://upload.wikimedia.org/wikipedia/commons/a/a1/Running_test.webm"
    assert imp.source(dict(JOB, url=page + "?uselang=de")) == ("commons", page)
    assert imp.source(dict(JOB, url=media_url)) == ("direct", media_url)
    info = {"url": media_url, "size": 20, "mime": "video/webm",
            "extmetadata": {"LicenseShortName": {"value": "CC BY 4.0"}}}

    class Reply:
        status_code = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def json(self):
            return {"query": {"pages": [{"imageinfo": [info]}]}}

    def api(url, **kw):
        assert url == "https://commons.wikimedia.org/w/api.php"
        assert not kw["allow_redirects"] and kw["params"]["titles"] == "File:Running test.webm"
        return Reply()

    monkeypatch.setattr(imp.requests, "get", api)
    assert imp.scene_commons.resolve(page, 25) == (media_url, {"LicenseShortName": "CC BY 4.0"})
    with pytest.raises(ValueError):
        imp.scene_commons.resolve(page, 10)
    info["url"] = "https://untrusted.invalid/video.webm"
    with pytest.raises(ValueError):
        imp.scene_commons.resolve(page, 25)
    for url in ["file:///tmp/film.mp4", page.replace("File:", "File:A%7CFile:"),
                media_url.replace("/a/a1/", "/%2e%2e/"), page.replace(".webm", ".png")]:
        with pytest.raises(ValueError):
            imp.source(dict(JOB, url=url))
    monkeypatch.setenv("SCENE_MEDIA_HOSTS", "cdn.example.org")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    monkeypatch.delenv("REQUEST", raising=False)
    ticket = Path("data/scene-inbox/job.json")
    ticket.parent.mkdir(parents=True)
    (tmp_path / "added.txt").write_text(str(ticket))
    direct = dict(JOB, url="https://cdn.example.org/video.mp4", public_url=True)
    for job in [direct, dict(JOB, url=page)]:
        ticket.write_text(json.dumps(job))
        assert imp.requests_for_run(None, "") == [job]
    for job in [dict(direct, public_url=False), dict(direct, url=direct["url"] + "?secret=s")]:
        ticket.write_text(json.dumps(job))
        with pytest.raises(ValueError):
            imp.requests_for_run(None, "")


@media
def test_local_file_and_commons_round_trip(tmp_path, monkeypatch):
    from carlecool.scene_store_github import GitHubReleases
    from test_scene_store_github import make

    src = tmp_path / "private name.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    "testsrc2=size=1280x720:rate=24:duration=5", "-c:v", "libx264",
                    "-preset", "ultrafast", str(src)], check=True)
    original = src.read_bytes()
    monkeypatch.setattr(imp.semantic, "load_clip", lambda: True)
    monkeypatch.setattr(vision, "classifier", lambda *_: lambda dna: ("sport", "running", 0.33))
    monkeypatch.setattr(vision, "describer", lambda _: lambda dna: {"description": "runner"})
    real = imp.shot_analysis.analyze
    monkeypatch.setattr(imp.shot_analysis, "analyze", lambda piece, clip: real(piece))
    job = {k: v for k, v in JOB.items() if k != "url"}
    monkeypatch.setattr(imp, "download", lambda *_: pytest.fail("local download"))
    gh, client = make()
    with pytest.raises(ValueError):
        imp.run(dict(job, consent=False), client, "test", local_file=src)
    assert imp.run(job, client, "test", local_file=src)["accepted"] == 1
    assert src.read_bytes() == original
    fresh = GitHubReleases(client.repo, "t0ken", opener=gh.open)
    clips = store.catalog(fresh, "test")
    assert len(clips) == 1 and src.name not in json.dumps(clips)
    entry = next(iter(clips.values()))
    assert entry["provenance"]["source_url"] == "urn:carlecool:local"
    monkeypatch.setattr(store, "runtime", lambda: (fresh, "test", clips))
    monkeypatch.setattr(store, "local", lambda cid: tmp_path / (cid + ".mp4"))
    data = {"clips": {}}
    store.hydrate(data, "sport", "running", set(), set(), set(), 4)
    assert set(data["clips"]) == set(clips)
    page = "https://commons.wikimedia.org/wiki/File:Run.mp4"
    monkeypatch.setattr(imp.scene_commons, "resolve", lambda *_: ("resolved", {}))

    def download(kind, url, dest):
        assert (kind, url) == ("direct", "resolved")
        dest.write_bytes(original)

    monkeypatch.setattr(imp, "download", download)
    assert imp.run(dict(job, url=page), fresh, "test")["duplicate"] == 1


def test_persistent_logo_is_found_and_transient_text_is_not():
    logo = (0.86, 0.03, 0.97, 0.09)
    samples = [[logo] for _ in range(14)] + [[], [(0.1, 0.8, 0.9, 0.9)]]  # one subtitle, once
    zones = vision.persistent_boxes(samples)
    assert len(zones) == 1 and zones[0][0] < 0.86 and zones[0][2] > 0.97
    assert vision.persistent_boxes([[logo]] * 2 + [[]] * 14) == []


def test_only_text_that_stays_in_place_counts_as_overlay():
    sub = (0.2, 0.8, 0.8, 0.88)
    jitter = (0.21, 0.79, 0.8, 0.885)
    assert vision.still_text([[sub], [jitter], [sub]])              # subtitle held
    assert not vision.still_text([[sub], [], [sub]])                # misread, twice
    number = [[(0.1 + k * 0.08, 0.3, 0.16 + k * 0.08, 0.36)] for k in range(4)]
    assert not vision.still_text(number)                            # moving jersey
    assert not vision.still_text([[sub], [sub]])                    # too few samples
    assert vision.still_text([[], [sub], [sub]], run=2)             # end of a scene


@media
def test_moving_text_keeps_the_scene(tmp_path):
    path = tmp_path / "jersey.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 24, (540, 960))
    for i in range(48):
        frame = np.zeros((960, 540, 3), np.uint8)
        cv2.putText(frame, "No 24", (20 + i * 9, 300 + (i % 2) * 260), cv2.FONT_HERSHEY_SIMPLEX, 2, (255, 255, 255), 4)
        writer.write(frame)
    writer.release()
    out = tmp_path / "out.mp4"
    assert vision.portrait(path, 0, 2, out) is None and out.exists()


def test_crop_is_placed_beside_a_corner_logo():
    w, h = 1920, 1080
    cw, ch = 606, 1080                       # full-height 9:16 crop
    logo = [(0.86, 0.02, 0.98, 0.10)]
    (y, free), *_ = vision.placements(w, h, cw, ch, logo)
    x = vision.nearest(w - cw, free)         # subject at the right edge
    assert x + cw <= 0.86 * w                # crop ends left of the logo
    assert vision.nearest(100, free) == 100  # elsewhere nothing changes
    zoomed = vision.placements(w, h, 388, 690, [(0.0, 0.0, 1.0, 0.10)])  # logo bar on top
    assert zoomed and zoomed[0][0] >= 0.10 * h  # a lower crop avoids it


@media
def test_logo_film_keeps_scenes(tmp_path):
    src = tmp_path / "logo.mp4"
    writer = cv2.VideoWriter(str(src), cv2.VideoWriter_fourcc(*"mp4v"), 24, (1280, 720))
    for i in range(24 * 6):
        frame = np.full((720, 1280, 3), 40, np.uint8)
        cv2.circle(frame, (300 + i * 3, 380), 90, (200, 180, 160), -1)  # moving subject
        cv2.putText(frame, "VEIKKO TV", (1040, 50), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (255, 255, 255), 3)
        writer.write(frame)
    writer.release()
    logos = vision.watermarks(src, 6)
    assert logos and logos[0][0] > 0.7
    out = tmp_path / "out.mp4"
    assert vision.portrait(src, 0.5, 4, out, avoid=logos) is None and out.exists()


def test_licensed_archive_is_reviewed_only_for_exact_private_bytes():
    from carlecool.camera_batch import CameraJob, archive_routes, licensed_archive
    from carlecool.scene_import import owner_reviewed
    job = CameraJob({"theme": "hiphop_archive", "director": "dexter_navy",
                     "rights": "licensed", "owner_reviewed": True,
                     "download_authorized": True, "consent": True, "sha256": "a" * 64})
    assert licensed_archive(job)
    assert owner_reviewed(job, "a" * 64)
    assert not owner_reviewed(job, "b" * 64)
    assert not owner_reviewed(dict(job), "a" * 64)
    job["consent"] = False
    assert not licensed_archive(job)
    assert len({d for d, t in archive_routes("basketball_archive")}) == 6
    assert ("sport", "basketball") in archive_routes("basketball_archive")


def test_licensed_dance_needs_the_same_evidence_and_exact_bytes(monkeypatch):
    from carlecool import camera_batch as batch
    from carlecool.scene_import import owner_reviewed
    good = {"theme": "ballet_dance", "director": "woodkid", "rights": "licensed",
            "licence": "Permission of the creator", "licence_url": "https://example.org/permission",
            "owner_reviewed": True, "download_authorized": True, "consent": True, "sha256": "a" * 64}
    assert batch.licensed_archive(batch.CameraJob(good)) and owner_reviewed(batch.CameraJob(good), "a" * 64)
    assert not batch.licensed_archive(good)                                   # never from public input
    assert not owner_reviewed(batch.CameraJob(good), "b" * 64)
    monkeypatch.setattr(batch, "restore", lambda *_: pytest.fail("must stop before the file"))
    for change in ({"licence_url": ""}, {"licence": ""}, {"consent": False}, {"download_authorized": False},
                   {"owner_reviewed": False}, {"theme": "classic_tennis"}):
        with pytest.raises(ValueError):
            batch.import_camera(batch.CameraJob(dict(good, **change)), None, "test")


def test_licensed_theme_scenes_reach_only_their_named_directors(monkeypatch):
    from carlecool import camera_batch as batch, directors, grace_grit
    for theme, routes in batch.THEME_ROUTES.items():
        assert batch.archive_routes(theme) == sorted(routes)
        for director, target in routes:
            assert directors.get(director)["themes"][target].get("rotation") != "off"
    cid = "scene-" + "c" * 32
    entry = dict(private_scene=True, consent=True, source="upload", director="anthony_mandler",
                 theme="friendship", title="Friends on a rooftop", source_hash="s", sha256="x",
                 dna={"quality": 0.8}, shared_archive_routes=[list(r) for r in batch.archive_routes("friendship")])
    assert grace_grit.group(entry) is None
    monkeypatch.setattr(store, "runtime", lambda: (None, "test", {cid: entry}))
    monkeypatch.setattr(store, "fetch", lambda *_: None)

    def offered(director, theme):
        data = {}
        store.hydrate(data, director, theme, set(), set(), set(), 4)
        return cid in data.get("clips", {})
    assert offered("anthony_mandler", "friendship") and offered("dexter_navy", "rooftop_friends")
    assert not offered("woodkid", "ballet_dance") and not offered("dexter_navy", "new_york")
    assert not offered("diamond_visuals", "grace_grit") and not offered("diamond_visuals", "street_sports")


def test_every_rotating_theme_can_take_an_owner_delivery():
    """A new delivery must not need a code change: each rotating theme of an active director
    is reached by the archive, either directly or through one of the collections."""
    from carlecool import camera_batch as batch, directors
    reached = {route for theme in batch.LICENSED_THEMES - {"ballet_dance"}
               for route in batch.archive_routes(theme)} | set(batch.ROUTES)
    # new recordings of tennis, skating and streetball go to skate_bmx, tennis and the basketball
    # collection instead; visual_sampling/grace_grit draws on the ballet and hip-hop collections itself
    missing = {(name, theme) for name in batch.ARCHIVE_DIRECTORS
               for theme, spec in directors.get(name)["themes"].items()
               if spec.get("rotation") != "off" and (name, theme) not in reached}
    assert missing <= {("anthony_mandler", "classic_tennis"), ("anthony_mandler", "california_skate"),
                       ("dexter_navy", "streetball"), ("visual_sampling", "grace_grit")}


def test_a_party_without_a_dj_is_no_music_machine():
    from carlecool.camera_batch import archive_routes
    assert archive_routes("nightlife_dj") == [("dexter_navy", "nightlife_dj")]
    assert archive_routes("music_machines") == [("dexter_navy", "nightlife_dj"),
                                                ("visual_sampling", "music_machines")]


def test_an_app_button_is_left_out_by_zooming(tmp_path):
    from carlecool import camera_batch as batch, scene_vision
    src, out = tmp_path / "s.mp4", tmp_path / "o.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    "color=c=gray:s=1000x1590:r=30:d=3,drawbox=y=1500:w=500:h=90:c=red:t=fill",
                    "-pix_fmt", "yuv420p", str(src)], check=True)
    zones = batch.overlay_zones({"avoid": [[0, 0.88, 1, 1]]})
    assert scene_vision.portrait(src, 0, 3, out, avoid=zones, allow_text=True) is None
    ok, frame = scene_vision.cv2.VideoCapture(str(out)).read()
    assert ok and frame.shape[:2] == (1280, 720)
    assert int(frame[..., 2].max()) - int(frame[..., 0].min()) < 40          # no red left
    assert batch.overlay_zones({}) == []
    for bad in ([[0, 0.5, 1]], [[0, 0.9, 1, 0.8]], [[0, 0, 1, 2]], [["0", 0, 1, 1]]):
        with pytest.raises(ValueError):
            batch.overlay_zones({"avoid": bad})


@pytest.mark.parametrize("title, kept", [("Paris at night, sports ground below the Eiffel Tower", True),
                                         ("Paris at night with a christmas tree", False)])
def test_a_reviewed_clip_is_checked_by_its_own_title(tmp_path, monkeypatch, title, kept):
    from carlecool.camera_batch import CameraJob
    src = tmp_path / "source.media"
    src.write_bytes(b"film")
    job = CameraJob(theme="london_paris", director="dexter_navy", rights="licensed", licence="Permission",
                    licence_url="https://example.org/p", owner_reviewed=True, download_authorized=True,
                    consent=True, sha256=hashlib.sha256(b"film").hexdigest(), title=title, id="X",
                    windows=[[0, 5]])
    monkeypatch.setattr(imp.owner_footage, "probe", lambda p: {"width": 1000, "height": 1634, "fps": 60, "duration": 9})
    monkeypatch.setattr(vision, "portrait", lambda p, s, n, out, **kw: out.write_bytes(b"cut") and None)
    monkeypatch.setattr(vision, "fingerprints", lambda p: ["0"] * 3)
    monkeypatch.setattr(vision, "duplicate", lambda sig, known: False)
    monkeypatch.setattr(imp.quarantine, "file_issue", lambda p: None)
    monkeypatch.setattr(imp.shot_analysis, "analyze", lambda p, clip=None: {"quality": 0.5, "duration": 5.0})
    entries = []
    stats = imp.analyze(src, job, tmp_path, {}, object(), lambda d: None, lambda c, e, p: entries.append(e))
    assert len(entries) == int(kept) and stats.get("policy", 0) == int(not kept)
    assert not kept or entries[0]["title"] == title
