"""Owner, 6 Dec: clips repeated too often — lock by calendar days, oldest use first."""
from datetime import datetime, timezone
import json
from pathlib import Path

from carlecool import history, library
from carlecool.video import Video

NOW = datetime(2026, 12, 6, 12, tzinfo=timezone.utc)
PREVIEWS = [
    {"at": "2026-11-20T10:00:00Z", "video_ids": ["old", "older"]},
    {"at": "2026-11-30T10:00:00+00:00", "video_ids": ["mid"]},
    {"at": "2026-12-05T10:00:00+00:00", "video_ids": ["new", "hf-ltx23-x", "older"]},
    {"at": "broken", "video_ids": ["nodate"]},
]


def test_lock_counts_days_not_mails():
    assert history.locked_video_ids(PREVIEWS, days=10, now=NOW) == {"mid", "new", "older"}
    assert history.locked_video_ids(PREVIEWS, days=3, now=NOW) == {"new", "older"}
    assert history.locked_video_ids(PREVIEWS, days=0, now=NOW) == set()


def test_env_override(monkeypatch):
    monkeypatch.setenv("CARLECOOL_CLIP_LOCK_DAYS", "4")
    assert history.clip_lock_days() == 4
    monkeypatch.setenv("CARLECOOL_CLIP_LOCK_DAYS", "x")
    assert history.clip_lock_days() == history.CLIP_LOCK_DAYS


def test_oldest_use_first():
    used = history.last_used(PREVIEWS)
    assert used["older"] > used["old"]  # the later mail counts
    vids = [Video(i, "coverr") for i in ("new", "unused", "mid", "old")]
    assert [v.id for v in history.oldest_first(vids, used)] == ["unused", "old", "mid", "new"]


def test_library_fills_with_oldest_locked(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "file_for", lambda cid: tmp_path / f"{cid}.mp4")
    monkeypatch.setattr(library, "enabled", lambda: True)
    monkeypatch.setenv("CARLECOOL_QUARANTINE", "off")  # fixture clips carry no licence proof
    clips = {}
    for cid in ("free", "lock_new", "lock_old", "short"):
        (tmp_path / f"{cid}.mp4").write_bytes(b"x")
        clips[cid] = {"director": "lana", "theme": "warm", "source": "coverr", "query": cid,
                      "dna": {"ref_score": 0.5, "quality": 0.5}}
    data = {"clips": clips}
    used = {"lock_new": "2026-12-05", "lock_old": "2026-11-29", "short": "2026-12-06"}
    out = library.candidates_fresh_first(data, director="lana", theme="warm", exclude={"short"},
                                         locked={"lock_new", "lock_old", "short"}, used_at=used, limit=2)
    assert [v.id for v in out] == ["free", "lock_old"]
    full = library.candidates_fresh_first(data, director="lana", theme="warm", exclude=set(),
                                          locked={"lock_new"}, used_at=used, limit=1)
    assert len(full) == 1 and full[0].id != "lock_new"


def test_main_uses_lock_for_every_source():
    src = Path("carlecool/main.py").read_text()
    assert "locked = locked_video_ids(previews)" in src
    assert src.count("| locked") >= 8 and "candidates_fresh_first" in src


def test_themes_have_wider_search_vocabulary():
    from carlecool import themes  # director words + the owner's master list (6 Dec)
    for d in ("lana", "night"):
        for name in json.loads(Path(f"directors/{d}.json").read_text())["themes"]:
            assert len(set(themes.THEMES[d][name]["words"])) >= 14, (d, name)
