import pytest


@pytest.fixture(autouse=True)
def _replaced_clips_in_tmp(tmp_path, monkeypatch):
    """Tests never write the live data/replaced-clips.json."""
    from carlecool import replaced
    monkeypatch.setattr(replaced, "PATH", tmp_path / "replaced-clips.json")
    monkeypatch.setattr(replaced, "_VECS", None)


@pytest.fixture(autouse=True)
def _footage_library_read_only(tmp_path, monkeypatch):
    """Tests may read the live catalogue but never rewrite data/footage-library.json."""
    from carlecool import library
    if library.PATH == __import__("pathlib").Path("data/footage-library.json"):
        real_save = library.save

        def save(data, path=None):
            target = path or library.PATH
            if str(target) == "data/footage-library.json":
                target = tmp_path / "footage-library.json"
            return real_save(data, target)
        monkeypatch.setattr(library, "save", save)


@pytest.fixture(autouse=True)
def _gates_reset(monkeypatch):
    """Module-level gate state (men allowed, V2 theme rule, current director) never leaks
    from one test into the next."""
    from carlecool import directors, stylegate, theme_gate
    monkeypatch.setattr(stylegate, "PEOPLE_ALL", False)
    monkeypatch.setattr(theme_gate, "TOPIC", None)
    monkeypatch.setattr(directors, "_CURRENT", directors._CURRENT)


@pytest.fixture(autouse=True)
def _regular_project(monkeypatch):
    """The live project mode never changes what other tests check (tests/test_project.py sets its own)."""
    monkeypatch.setenv("CARLECOOL_ACTIVE_PROJECT", "regular")


@pytest.fixture(autouse=True)
def _edit_test_off(monkeypatch):
    """The live one-scene test plan never changes the rotation other tests check."""
    monkeypatch.setenv("CARLECOOL_EDIT_TEST", "off")
