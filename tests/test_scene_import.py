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
    assert list(vision.text_zones(img))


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

    def portrait(p, start, length, out):
        out.write_bytes(f"scene {start}".encode())
    monkeypatch.setattr(vision, "portrait", portrait)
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
