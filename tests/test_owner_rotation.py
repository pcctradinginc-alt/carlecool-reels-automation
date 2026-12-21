from carlecool.scene_store import rotate_sources


def test_source_variety_respects_keep_and_lock():
    a = {"source_hash": "a", "shared_ballet": True}
    b = {"source_hash": "b", "shared_ballet": True}
    matches = [("1", a), ("stock", {}), ("2", a), ("3", b)]
    used = {"2": "2026-12-20"}
    def order(keep=(), locked=()):
        return [k for k, _ in rotate_sources(matches, used, keep, locked)]
    assert order() == ["3", "stock", "1", "2"]
    assert order({"1"})[0] == "1"
    assert order(locked={"3"})[-1] == "3"


def test_review_only_for_exact_private_original():
    from carlecool.camera_batch import CameraJob
    from carlecool.scene_import import owner_reviewed
    job = CameraJob(owner_reviewed=True, sha256="abc", consent=True,
                    rights="own-recording", theme="ballet_dance")
    assert owner_reviewed(job, "abc")
    assert not owner_reviewed(dict(job), "abc")
    assert not owner_reviewed(job, "def")
    job["consent"] = False
    assert not owner_reviewed(job, "abc")
