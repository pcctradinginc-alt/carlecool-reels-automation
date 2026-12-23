import hashlib
from pathlib import Path
from carlecool import camera_batch as camera, scene_store as store


def test_private_ballet_routes(monkeypatch, tmp_path):
    cid = "scene-" + "0" * 32
    entry = dict(director="sport", theme="ballet_dance", consent=True,
                 private_scene=True, shared_ballet=True, source="upload",
                 dna={"quality": .8}, sha256=hashlib.sha256(b"test").hexdigest())

    class Client:
        def download_file(self, bucket, key, filename):
            Path(filename).write_bytes(b"test")

    monkeypatch.setattr(store, "runtime", lambda: (Client(), "private", {cid: entry}))
    monkeypatch.setattr(store, "local", lambda key: tmp_path / (key + ".mp4"))

    def selected(d, t, exclude=()):
        data = {}
        store.hydrate(data, d, t, exclude, set(), set(), 1)
        return cid in data.get("clips", {})

    assert len(camera.ROUTES) == 6
    for route in camera.ROUTES:
        assert selected(*route)
        assert not selected(*route, {cid})
    assert not selected("sport", "running")
    entry["shared_ballet"] = False
    assert not selected("woodkid", "ballet_dance")
    entry["consent"] = False
    assert not selected("sport", "ballet_dance")


def test_montage_keeps_quick_inserts():
    for duration in (15.16, 29.76, 38.31, 16.81, 28.54, 31.03, 32.38, 22.23, 13.28):
        windows = list(camera.montage_windows(duration))
        assert windows[0][0] == 0
        assert abs(sum(windows[-1]) - duration) < .002
        assert all(3 <= length <= 12 for _, length in windows)


def test_curated_windows():
    cuts = [[0, 3.44], [3.48, 3.48], [13.46, 3.32]]
    assert list(camera.montage_windows(16.81, cuts)) == list(map(tuple, cuts))
    try:
        list(camera.montage_windows(16.81, [[15, 4]]))
    except ValueError:
        return
    raise AssertionError("Out-of-range cut accepted")
