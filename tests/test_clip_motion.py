"""Sync V4 phase 3: movement records of the clips, their private store and the shown window."""
import hashlib
import importlib.util
import json
import subprocess
from pathlib import Path

import numpy as np
import pytest

from carlecool import clip_motion as cm, clip_windows as cw, reel_footage, scene_store, sync_v4
from carlecool.cinematic import Shot
from carlecool.scene_store_github import PREFIX
from test_scene_store_github import REPO, make
from test_sync_v4 import needs_ffmpeg

W, H = cm.SIZE
spec = importlib.util.spec_from_file_location("motion_backfill", Path("scripts/motion_backfill.py"))
backfill = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backfill)


def texture(seed, w=W, h=H, cell=8):
    rng = np.random.RandomState(seed)
    small = rng.rand(h // cell + 2, w // cell + 2).astype(np.float32) * 170 + 40
    import cv2
    return cv2.GaussianBlur(cv2.resize(small, (w, h), interpolation=cv2.INTER_CUBIC), (0, 0), 2)


def scene(fps=30, seconds=6.0, swings=(), pan=0.0, noise=0.0, cuts=(), flash=(), glide=0.0, seed=1):
    """A body (textured) on a textured background. A swing moves it by 40 px within 0.3 s with the
    highest speed exactly at its time; pan moves the camera, glide the body evenly."""
    import cv2
    rng = np.random.RandomState(seed)
    t = np.arange(int(seconds * fps)) / fps
    big, body = texture(seed, W * 4, H), texture(seed + 9, 34, 60, 6)
    frames = []
    for k, now in enumerate(t):
        n = sum(now >= c for c in cuts)
        back = big if not n else texture(seed + 20 + n, W * 4, H)
        x = 6 + glide * now
        for j, s in enumerate(swings):
            u = np.clip((now - s) / 0.3 + .5, 0, 1)
            x += (40 if j % 2 == 0 else -40) * (3 * u * u - 2 * u ** 3)
        f = cv2.warpAffine(back, np.float32([[1, 0, -pan * now], [0, 1, 0]]), (W, H), borderMode=cv2.BORDER_REFLECT)
        layer = cv2.warpAffine(body, np.float32([[1, 0, x], [0, 1, 50]]), (W, H), borderValue=-1)
        f = np.where(layer >= 0, layer, f) + rng.randn(H, W) * noise
        if any(abs(now - s) < .04 for s in flash):
            f = f * .4 + 150
        frames.append(np.clip(f, 0, 255))
    return np.array(frames, np.uint8), t


# ---- what counts as a movement
@pytest.mark.parametrize("fps", [24, 25, 30, 60])
def test_every_clear_movement_is_found_at_its_moment(fps):
    r = cm.analyse(*scene(fps, swings=(1.0, 2.6, 4.5), noise=2))
    assert len(r["impulses"]) == 3 and r["fit"] == "hit" and r["cuts"] == []
    assert max(abs(i["t"] - s) for i, s in zip(r["impulses"], (1.0, 2.6, 4.5))) <= .02
    assert all(0 < i["strength"] <= 1 and .4 <= i["confidence"] <= 1 for i in r["impulses"])


@pytest.mark.parametrize("name,kw,fit", [
    ("still", {}, "hold"), ("still with grain", {"noise": 3}, "hold"), ("camera pan", {"pan": 25}, "hold"),
    ("even glide", {"glide": 9}, None), ("flash", {"flash": (2.0, 3.1)}, None), ("cut", {"cuts": (2.0, 4.0)}, None)])
def test_nothing_is_invented(name, kw, fit):
    r = cm.analyse(*scene(30, **kw))
    assert r["impulses"] == [], (name, r)
    assert fit is None or r["fit"] == fit, (name, r)


def test_cuts_are_found_and_are_no_movement():
    r = cm.analyse(*scene(30, cuts=(2.0, 4.0), swings=(3.0,)))
    assert [round(c, 1) for c in r["cuts"]] == [2.0, 4.0]
    assert [round(i["t"], 1) for i in r["impulses"]] == [3.0]


def test_repeated_frames_lower_the_real_frame_rate_and_the_slow_motion_reserve():
    f, _ = scene(30, swings=(1.0, 2.6), noise=1)
    doubled, t = np.repeat(f, 2, axis=0), np.arange(len(f) * 2) / 60
    r = cm.analyse(doubled, t)
    assert r["fps"] == pytest.approx(60, abs=.1) and r["real_fps"] == pytest.approx(30, abs=1) and r["slowmo"] < 1.35
    assert [i["t"] for i in r["impulses"]] == pytest.approx([1.0, 2.6], abs=.03)
    assert cm.analyse(*scene(60, swings=(1.0,), noise=1))["slowmo"] == pytest.approx(2.5, abs=.05)


def test_calm_stretches():
    r = cm.analyse(*scene(30, swings=(4.5,), noise=1))
    assert r["calm"] and r["calm"][0][0] < .2 and 3.8 < r["calm"][0][1] < 4.5


# ---- private store
def entry(data, theme="t"):
    return {"private_scene": True, "consent": True, "theme": theme, "sha256": hashlib.sha256(data).hexdigest(),
            "director": "sport", "source": "upload", "dna": {"quality": .5}}


def record(sha, **kw):
    return {"v": cm.VERSION, "sha256": sha, "fit": "hit", "impulses": [], "cuts": [], "calm": [], "slowmo": 1.0, **kw}


def archive(n=5):
    gh, client = make()
    clips = {}
    for i in range(n):
        cid, data = f"scene-{i:x}" + "0" * 31, b"clip%d" % i
        clips[cid] = entry(data, f"t{i % 2}")
        client.put_object(Bucket=REPO, Key=f"{PREFIX}clips/{cid}.mp4", Body=data)
    client.put_object(Bucket=REPO, Key=PREFIX + "index/a.json", Body=json.dumps({"clips": clips}))
    return gh, client, clips


def test_records_live_apart_from_the_index_and_only_count_for_the_same_bytes():
    gh, client, clips = archive()
    a, b = list(clips)[:2]
    index = dict(gh.releases["scenes-v1-index"]["assets"])
    key = cm.put_batch(client, REPO, {a: record(clips[a]["sha256"]), b: record("0" * 64)})
    assert key == cm.put_batch(client, REPO, {a: record(clips[a]["sha256"]), b: record("0" * 64)})
    assert "scenes-v1-motion" in gh.releases and len(gh.releases["scenes-v1-motion"]["assets"]) == 1
    assert gh.releases["scenes-v1-index"]["assets"] == index
    assert set(cm.load_all(client, REPO, clips)) == {a}
    with pytest.raises(ValueError):
        cm.put_batch(client, REPO, {"../x": record("0" * 64)})
    with pytest.raises(ValueError):
        client.locate(PREFIX + "other/x.json")


def test_backfill_dry_run_writes_nothing_and_a_second_run_goes_on(monkeypatch, capsys):
    gh, client, clips = archive()
    monkeypatch.setattr(scene_store, "store", lambda: (client, REPO))
    monkeypatch.setattr(cm, "measure", lambda p: record(cm.file_sha(p)))
    assert backfill.main(["--limit", "3"]) == 0 and "scenes-v1-motion" not in gh.releases
    before = {t: dict(r["assets"]) for t, r in gh.releases.items()}
    assert backfill.main(["--limit", "3", "--apply", "--workers", "1"]) == 0
    assert len(cm.load_all(client, REPO, clips)) == 3
    assert backfill.main(["--limit", "0", "--apply", "--workers", "1"]) == 0
    assert len(cm.load_all(client, REPO, clips)) == 5
    assert all(gh.releases[t]["assets"] == a for t, a in before.items())      # clips and index untouched
    out = capsys.readouterr().out
    assert "0 missing" not in out and backfill.main(["--limit", "0", "--apply"]) == 0
    assert not any(c in out for c in clips)                                    # no clip ids in the log


def test_backfill_goes_round_the_themes_and_leaves_out_what_is_not_approved():
    clips = {f"scene-{i:032x}": entry(b"%d" % i, f"t{i % 3}") for i in range(9)}
    clips["scene-" + "f" * 32] = dict(entry(b"x"), consent=False)
    order = backfill.missing(clips, {})
    assert len(order) == 9 and {clips[c]["theme"] for c in order[:3]} == {"t0", "t1", "t2"}
    assert backfill.missing(clips, {c: 1 for c in order[:8]}) == order[8:]


def test_one_unreadable_clip_does_not_stop_the_backfill(monkeypatch, capsys):
    gh, client, clips = archive(3)
    bad = list(clips)[0]
    clips[bad]["sha256"] = "1" * 64
    monkeypatch.setattr(scene_store, "store", lambda: (client, REPO))
    monkeypatch.setattr(scene_store, "catalog", lambda *a: clips)
    monkeypatch.setattr(cm, "measure", lambda p: record(cm.file_sha(p)))
    assert backfill.main(["--limit", "0", "--apply", "--workers", "1"]) == 0
    assert len(cm.load_all(client, REPO, clips)) == 2 and '"failed": {"ValueError": 1}' in capsys.readouterr().out


# ---- which part of the clip is shown
def test_the_window_keeps_clear_of_cuts_and_the_best_window_is_only_a_bonus():
    r = {"cuts": [3.0, 7.0]}
    assert cw.choose(2.0, 12, 2.5, r) >= 3.0
    assert not cw.crossing(cw.choose(2.0, 12, 2.5, r), 2.0, r["cuts"])
    assert cw.choose(2.0, 12, 0.0, r, best=(8.0, 3.0)) >= 7.9
    assert not cw.crossing(cw.choose(2.0, 12, 0.0, r, best=(6.0, 2.0)), 2.0, r["cuts"])   # the bonus never buys a cut
    assert cw.choose(5.0, 6.0, 0.4, {"cuts": [3.0]}) == pytest.approx(.4)                # no clean window: stay


def test_poor_stretches_and_footage_already_shown_come_last():
    s = [(k / 2, 100.0 if k > 8 else 5.0, .3) for k in range(24)]
    assert cw.poor(0, 2, s) == "blurred" and cw.poor(6, 2, s) is None
    assert cw.poor(0, 2, [(k / 2, 5.0, .001) for k in range(9)]) == "black"
    assert cw.poor(cw.choose(2, 12, 0, {}, s), 2, s) is None
    assert cw.choose(2, 12, 0, {}, taken=[(0, 4)]) >= 3.9


def test_the_two_halves_of_the_loop_seam_move_together(monkeypatch):
    monkeypatch.setattr(cw, "_samples", lambda *a: ())
    board = [Shot(0, 3.0, 1.0), Shot(1, 0, 2.0), Shot(0, 1.5, 1.5)]
    report = {}
    out = cw.repair(board, ["a", "b"], [12, 8], {0: {"cuts": [2.0]}}, set(), True, report)
    assert out[0].source_offset == pytest.approx(out[2].source_offset + 1.5)
    assert not cw.crossing(out[2].source_offset, 2.5, [2.0]) and report["across_a_cut"] == []
    fixed = cw.repair(board, ["a", "b"], [12, 8], {0: {"cuts": [2.0]}}, {0}, True, report)
    assert fixed == board and report["across_a_cut"] == [3]


@pytest.mark.parametrize("switch,whole", [("on", True), ("off", False)])
def test_private_clips_stay_whole_only_with_v4(tmp_path, monkeypatch, switch, whole):
    from types import SimpleNamespace
    from carlecool import shot_analysis
    monkeypatch.setenv("CARLECOOL_SYNC_V4", switch)
    monkeypatch.setenv("CARLECOOL_SEMANTIC", "off")
    monkeypatch.setattr(shot_analysis, "cached_analyze", lambda *a, **k: {"duration": 12, "best_start": 2, "best_length": 8})
    monkeypatch.setattr(shot_analysis, "cut_to_window", lambda p, dna, dest: dest)
    videos = [SimpleNamespace(id="scene-" + "a" * 32, source="upload", homecoming=False),
              SimpleNamespace(id="coverr-1", source="coverr", homecoming=False)]
    paths = [tmp_path / "a.mp4", tmp_path / "b.mp4"]
    reel_footage.analyse_shots(videos, paths, tmp_path, None)
    assert (paths[0] == tmp_path / "a.mp4") is whole and paths[1] != tmp_path / "b.mp4"


@needs_ffmpeg
def test_measured_from_a_file_and_shown_without_the_cut(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from carlecool import render
    paths = []
    for i in range(6):
        f, _ = scene(30, 9, swings=(1.6, 6.5), cuts=(4.4,), seed=i + 1)
        p = tmp_path / f"{i}.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{W}x{H}", "-r", "30",
                        "-i", "-", "-vf", "scale=270:480", "-pix_fmt", "yuv420p", "-crf", "14", str(p)], input=f.tobytes(), check=True)
        paths.append(p)
    r = cm.for_file(paths[0])
    assert cm.valid(r, cm.file_sha(paths[0])) and r["cuts"] == pytest.approx([4.4], abs=.05)
    assert [i["t"] for i in r["impulses"]] == pytest.approx([1.6, 6.5], abs=.03)
    for k, v in {"CARLECOOL_SYNC_V4": "on", "REEL_WIDTH": "270", "REEL_HEIGHT": "480", "CARLECOOL_TEXT_AVOID": "off"}.items():
        monkeypatch.setenv(k, v)
    from test_sync_v4 import _song
    audio, features = _song(tmp_path)
    d = render.render_reel(audio, paths, features, tmp_path / "o/r.mp4", 10.0, fit_email=False,
                           look={"cut_rules": {"avg": [2.0, 2.0], "min": .5, "max": 3.5, "sync": "kick"}},
                           dna=[{}] * 6, v3_director="dexter_navy")
    assert d["clip_windows"]["across_a_cut"] == []
    for shot in d["edit_plan"]:
        assert not cw.crossing(shot["source_offset"], shot["duration"], [4.4])


def test_two_frames_of_another_scene_at_the_start_of_a_shot_are_a_cut():
    from carlecool import clip_windows as cw
    assert cw.crossing(0.0, 2.0, [0.05]) == [0.05] and cw.crossing(1.0, 2.0, [2.95]) == [2.95]
    assert not cw.crossing(0.06, 2.0, [0.05]) and not cw.crossing(1.0, 2.0, [3.0])
    assert cw.choose(2.0, 6.0, 0.0, {"cuts": [0.05]}) >= 0.05


def test_a_very_dark_stretch_of_a_brighter_clip_is_no_scene_but_a_dark_clip_is():
    from carlecool import clip_windows as cw
    bright = [(k / 4, 10.0, 0.06 if k < 8 else 0.25) for k in range(26)]
    assert cw.poor(0.2, 0.9, bright) == "black" and cw.poor(3.0, 0.9, bright) is None
    assert cw.poor(0.2, 0.9, [(k / 4, 10.0, 0.06) for k in range(26)]) is None
