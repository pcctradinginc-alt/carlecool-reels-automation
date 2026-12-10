import pytest


@pytest.fixture(autouse=True)
def _replaced_clips_in_tmp(tmp_path, monkeypatch):
    """Tests never write the live data/replaced-clips.json."""
    from carlecool import replaced
    monkeypatch.setattr(replaced, "PATH", tmp_path / "replaced-clips.json")
    monkeypatch.setattr(replaced, "_VECS", None)
