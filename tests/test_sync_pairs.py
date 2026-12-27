"""The controlled V3 / V4 pairs on real songs (scripts/sync_v4_pairs.py, .github/workflows/sync-v4-pairs.yml)."""
import importlib.util
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

spec = importlib.util.spec_from_file_location("sync_pairs", "scripts/sync_v4_pairs.py")
sp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sp)
WORKFLOW = Path(".github/workflows/sync-v4-pairs.yml")


def test_thirty_fixed_pairs_five_per_director_and_two_in_the_first_twelve():
    from carlecool import theme_gate
    pairs = sp.real_pairs(30)
    assert len(pairs) == 30 and [p["number"] for p in pairs.values()] == list(range(1, 31))
    for director in sp.REAL:
        mine = [p for p in pairs.values() if p["director"] == director]
        assert len(mine) == 5 and len({(p["theme"], p["turn"]) for p in mine}) == 5
        assert all(theme_gate.topic_rule(director, p["theme"]) for p in mine), director  # a theme of this director
    first = list(sp.real_pairs(12).items())
    assert first == list(pairs.items())[:12] and {d: sum(p["director"] == d for _, p in first) for d in sp.REAL} == dict.fromkeys(sp.REAL, 2)
    assert sp.wanted(pairs, "sport") == ["01-sport", "07-sport", "13-sport", "19-sport", "25-sport"]
    assert sp.wanted(pairs, "02-woodkid") == ["02-woodkid"] and len(sp.wanted(pairs, "")) == 30


def test_a_theme_that_comes_back_gets_other_clips():
    clips = {f"c{i:02d}": {"private_scene": True, "consent": True, "source": "upload", "director": "sport",
                           "theme": "running", "dna": {"quality": i / 40}} for i in range(24)}
    first, second = sp.permitted(clips, "sport", "running"), sp.permitted(clips, "sport", "running", 1)
    assert len(first) == len(second) == sp.POOL == len(set(second)) and len(set(first) & set(second)) == 8  # 24 clips


def test_every_pair_gets_its_own_song_and_no_title_is_printed(monkeypatch, tmp_path, capsys):
    tracks = [SimpleNamespace(id=str(i), title=f"secret {i}") for i in range(14)]

    def locate(track, target):
        if track.id == "1":
            raise FileNotFoundError
        target.write_bytes(track.id.encode())
        return target
    monkeypatch.setattr("carlecool.soundcloud.fetch_tracks", lambda s, pool=None: tracks[:10] if pool else tracks[5:])
    monkeypatch.setattr("carlecool.audio.locate_original", locate)
    monkeypatch.setattr("carlecool.songpool.load", lambda: {"mode": "playlist"})
    pairs = sp.real_pairs(12)
    sp.load_songs(tmp_path, pairs, 12)
    used = [p["song"] for p in pairs.values()]
    assert len(set(used)) == 12 and used[0] == 1 and used[1] == 14   # song 2 has no file: the next free one
    assert (tmp_path / "songs/02-woodkid.mp3").read_bytes() == b"13"
    assert "secret" not in capsys.readouterr().out


def _video(path, colour):
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c={colour}:s=64x112:r=24:d=1", "-f", "lavfi",
                    "-i", "sine=d=1", "-shortest", "-metadata", "title=on or off", "-pix_fmt", "yuv420p", str(path)], check=True)


def _gray(path):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                         capture_output=True, check=True).stdout
    return sum(raw) / len(raw)


@pytest.fixture
def compared(tmp_path):
    pairs = {n: dict(p, song=p["number"]) for n, p in sp.real_pairs(3).items()}
    (tmp_path / "pairs.json").write_text(json.dumps(pairs))
    for name in list(pairs)[:2]:      # the third pair failed: it is left out, not replaced
        _video(tmp_path / f"{name}_off/reel.mp4", "black")
        _video(tmp_path / f"{name}_on/reel.mp4", "white")
    return tmp_path, sp.blind(tmp_path)


def test_the_blind_copies_match_their_key_and_tell_nothing_themselves(compared):
    work, key = compared
    assert set(key) == {"01", "02"} and {p.name for p in (work / "blind").iterdir()} == {
        "01-A.mp4", "01-B.mp4", "02-A.mp4", "02-B.mp4", "key-01-02.json"}
    for number, k in key.items():
        for letter in "AB":
            path = work / f"blind/{number}-{letter}.mp4"
            assert (_gray(path) > 128) is (k["blind_key"][letter] == "new")
            assert b"on or off" not in path.read_bytes()
    page = sp.page(work / "blind").read_text()
    assert '["01", "02"]' in page and "blind_key" not in page and '"new"' not in page and "key-01" not in page


def test_the_answer_is_counted_against_the_key(compared):
    work, key = compared
    new = {n: next(v for v, side in k["blind_key"].items() if side == "new") for n, k in key.items()}
    out = sp.votes(work / "blind", f"01{new['01']} 02=")
    assert (out["new_wins"], out["old_wins"], out["ties"]) == (1, 0, 1)
    assert out["status"] == "insufficient_or_inconclusive" and out["not_answered"] == []
    assert sp.votes(work / "blind", f"01{new['01']}")["not_answered"] == ["02"]
    for wrong in ("03A", "01C"):
        with pytest.raises(ValueError):
            sp.votes(work / "blind", wrong)


def _row(planned, errors, cut=1.0, drift=0.0):
    side = {"cut_80": cut, "cut_median_ms": 10.0, "cut_coverage": 0.9, "planned": planned, "planned_measured": len(errors),
            "planned_errors_ms": errors, "drift_ms": drift, "audio_offset_ms": 0.0, "visible": 5, "visible_80": 2,
            "drop_error_ms": [], "shots": 6, "excerpt_start": 0, "duration": 17, "violations": [], "unmeasured": [],
            "impulses": {"offered": 9, "planned": planned, "dropped": {"loop": 1}, "measured": len(errors),
                         "not_measurable": planned - len(errors), "unused": 3, "unused_on_accent": 1}}
    return {"theme": "x", "off": side, "on": side, "clips": {"off": 5, "on": 5, "shared": 5}}


def test_what_was_not_measured_is_never_counted_as_reached(tmp_path):
    (tmp_path / "report-a.json").write_text(json.dumps({"pairs": {"01-sport": _row(4, [10.0, 20.0])}}))
    (tmp_path / "report-b.json").write_text(json.dumps({"pairs": {"02-woodkid": _row(0, [], cut=None, drift=None)}}))
    on = sp.join(tmp_path)["on"]
    assert on["reels"] == 2 and on["planned"] == 4 and on["measured"] == 2 and on["coverage"] == 0.5
    assert on["reached"] == {"cuts": 1, "cut_coverage": 2, "movements": 0, "drift": 1}  # 2 of 4 planned: not 80 %
    assert on["without_movement"] == 1 and on["drift_unmeasured"] == 1 and on["dropped"] == 2
    assert on["impulses"]["not_measurable"] == 2 and on["impulses"]["unused"] == 6


def test_both_versions_are_measured_by_the_same_ear():
    src = Path("scripts/sync_v4_pairs.py").read_text(encoding="utf-8")
    assert "accents = validation.band_accents(" in src and "audible=accents, dense=True" in src
    assert 'v.get("cut_sync' not in src and 'v.get("cut_measurement' not in src and "validation.transients(" not in src


def test_the_workflow_starts_by_hand_and_keeps_every_video_private():
    text = WORKFLOW.read_text(encoding="utf-8")
    flow = yaml.safe_load(text)
    assert set(flow[True]) == {"workflow_dispatch"} and flow["permissions"] == {"contents": "read"}
    assert "carlecool.main --mode" not in text and "approve" not in text and "REVIEW_EMAIL" not in text
    steps = [s for j in flow["jobs"].values() for s in j["steps"]]
    for step in steps:
        if "upload-artifact" in (step.get("uses") or ""):
            assert step["with"]["path"].endswith(".json")   # numbers only
    render = next(s for s in steps if " render " in (s.get("run") or ""))
    assert "env" not in render
    prepare = flow["jobs"]["prepare"]["steps"][0]["run"]
    assert prepare.index(".private") < prepare.index("release create")


def test_a_pair_that_was_not_produced_is_named_and_never_counted(tmp_path, capsys):
    """Run 52088601513 lost 6 of 12 pairs and still ended green, with a table that did not say so."""
    (tmp_path / "pool.json").write_text(json.dumps({"records": {}, "chosen": {}, "clips": {}}))
    (tmp_path / "pairs.json").write_text(json.dumps({"01-sport": {"director": "sport", "theme": "running"}}))
    result = sp.report(tmp_path, known=False)
    assert result["missing"] == {"01-sport": ["off", "on"]} and result["pairs"] == {} and result["on"]["reels"] == 0
    assert "01-sport: NOT PRODUCED (off, on)" in capsys.readouterr().out
    assert WORKFLOW.read_text().count("if: ${{ !cancelled() }}") == 4      # a lost pair makes the job red, the others are still measured
