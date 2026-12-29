"""One-scene test end to end (carlecool/edit_test.py): both arms of a pair run through the real
production as regular slots, with synthetic audio, stock and a synthetic private take.
No network, no mail, no post."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from offline_smoke import ffmpeg, write_moving_body  # noqa: E402

PAIR = "2026-12-23"
TAKE = {"id": "scene-" + "a" * 32, "start": 0.5, "end": 7.5, "fps": 30}


def child():
    """One production run with a fake private store that holds the one take."""
    from carlecool import edit_test, main, scene_store
    source = Path("assets/take.mp4")
    entry = {"id": TAKE["id"], "source": "upload", "title": "california skate skateboarding skateboarder",
             "query": "california skate", "page_url": "urn:carlecool:private:" + TAKE["id"],
             "licence": "Licensed by the owner (synthetic)", "licence_url": "urn:carlecool:private:" + TAKE["id"],
             "width": 270, "height": 480, "private_scene": True, "consent": True, "director": "anthony_mandler",
             "theme": "california_skate", "seconds": 8, "dna": {"duration": 8, "quality": 0.5},
             "sha256": hashlib.sha256(source.read_bytes()).hexdigest(), "source_hash": "b" * 64}

    class Store:
        def download_file(self, bucket, key, target):
            shutil.copy(source, target)
    scene_store.runtime = lambda: (Store(), "synthetic", {TAKE["id"]: entry})
    plan = dict(json.loads(edit_test.CONFIG.read_text(encoding="utf-8")), takes=[TAKE], **{"from": PAIR})
    Path("edit-test.json").write_text(json.dumps(plan))
    edit_test.CONFIG, edit_test.STATE, edit_test.HISTORY = (
        Path("edit-test.json"), Path("data/state.json"), Path("data/preview-history.json"))
    main.process(False)


def run(root, slot, **extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GITHUB_", "GH_"))}
    env.update(CARLECOOL_OFFLINE_SMOKE="1", CARLECOOL_WIKIMEDIA="off", CARLECOOL_PEERTUBE="off",
               CARLECOOL_OPENVERSE="off", CARLECOOL_ARCHIVES="off", CARLECOOL_SEMANTIC="off",
               CARLECOOL_MIN_QUALITY="off", CARLECOOL_MATERIAL_CHECK="off", REEL_WIDTH="270", REEL_HEIGHT="480",
               CARLECOOL_PIPELINE="cinematic", CARLECOOL_TREND_VARIANT="off", CARLECOOL_STYLE="anthony_mandler",
               CARLECOOL_REGULAR="1", CARLECOOL_SLOT=slot, CARLECOOL_PRIVATE_SCENES="on", COVERR_API_KEY="",
               SOUNDCLOUD_CLIENT_ID="", SOUNDCLOUD_CLIENT_SECRET="", PUBLISH_ENABLED="false",
               PYTHONPATH=str(ROOT), PYTHONDONTWRITEBYTECODE="1")
    env.update(extra)
    shutil.rmtree(root / "output", ignore_errors=True)
    subprocess.run([sys.executable, str(Path(__file__).resolve()), "--child"], cwd=root, env=env, check=True)
    return json.loads((root / "output/reel_metadata.json").read_text())


def prepare(root):
    """Synthetic songs, stock and an empty history in `root`; returns the history file."""
    for folder in ("assets/audio", "assets/stock", "data"):
        (root / folder).mkdir(parents=True)
    for number in ("1000", "1001"):
        ffmpeg("-f", "lavfi", "-i", "aevalsrc='(0.25+0.75*gte(t,12))*(0.8*sin(2*PI*55*t)*exp(-25*mod(t,0.5))"
               "+0.15*sin(2*PI*330*t))':s=44100:d=32", "-c:a", "libmp3lame", str(root / f"assets/audio/{number}.mp3"))
    ffmpeg("-f", "lavfi", "-i", "testsrc2=size=270x480:rate=30", "-t", "8", "-pix_fmt", "yuv420p", str(root / "assets/take.mp4"))
    write_moving_body(root / "assets/stock/one.mp4")
    ffmpeg("-f", "lavfi", "-i", "testsrc=size=270x480:rate=24", "-t", "8", "-pix_fmt", "yuv420p", str(root / "assets/stock/two.mp4"))
    (root / "assets/stock/manifest.json").write_text(json.dumps({"clips": [
        {"id": n, "file": n + ".mp4", "title": f"Skateboarder skateboarding {n}", "license_confirmed": True,
         "commercial_social_allowed": True} for n in ("one", "two")]}))
    (root / "data/tracks.json").write_text(json.dumps([
        {"id": n, "title": f"TEST AUDIO {n}", "permalink_url": "https://soundcloud.com/carlecool",
         "created_at": "2026-11-15T00:00:00Z", "genre": "Electronic"} for n in ("1000", "1001")]))
    (root / "data/state.json").write_text(json.dumps({"published": [], "pending": None}))
    history = root / "data/preview-history.json"
    history.write_text(json.dumps({"version": 1, "previews": []}))
    return history


def main():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        history = prepare(root)
        done = {}
        for slot in (PAIR + "-2", PAIR + "-3"):
            meta = run(root, slot)
            facts = meta["reel_facts"]
            done[facts["edit_arm"]] = meta
            assert facts["edit_pair"] == PAIR and facts["experiment"] == "edit", facts
            assert facts["theme"] == "california_skate" and meta["final_quality"]["errors"] == []
            from carlecool.review import review_html, review_plain_text
            assert "Ein-Szenen-Test" in review_plain_text("", meta) + review_html("", meta)
            # what history.py keeps after the mail: the second Reel must find its partner's song
            history.write_text(json.dumps({"version": 1, "previews": [
                {"at": PAIR + "T08:00:00+00:00", "kind": "daily", "run_id": 1, "sha256": meta["sha256"],
                 "track_id": meta["track_id"], "video_ids": [], "edit_arm": facts["edit_arm"],
                 "edit_pair": facts["edit_pair"]}]}))
        one, montage = done["one_scene"], done["montage"]
        assert one["track_id"] == montage["track_id"]
        assert one["reel_facts"]["hashtag_arm"] == montage["reel_facts"]["hashtag_arm"]
        assert len(one["edit_plan"]) == 1 and one["cut_times"] == [] and 7.9 <= one["duration"] <= 12.1
        assert one["reel_facts"]["edit_take"] == TAKE["id"] and montage["reel_facts"]["edit_take"] is None
        assert [s["id"] for s in one["footage_sources"] if s["used"]] == [TAKE["id"]]
        assert len(montage["edit_plan"]) > 1
        print(f"PASS: one-scene test, one take {one['duration']:.2f} s against a montage of {len(montage['edit_plan'])} shots")


if __name__ == "__main__":
    child() if "--child" in sys.argv else main()
