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
    monkeypatch.setattr("carlecool.soundcloud.fetch_tracks", lambda s, session=None, pool=None: tracks[:10] if pool else tracks[5:])
    monkeypatch.setattr("carlecool.audio.locate_original", locate)
    monkeypatch.setattr("carlecool.songpool.load", lambda: {"mode": "playlist"})
    pairs = sp.real_pairs(12)
    sp.load_songs(tmp_path, pairs, 12)
    used = [p["song"] for p in pairs.values()]
    assert len(set(used)) == 12 and used[0] == 1 and used[1] == 14   # song 2 has no file: the next free one
    assert (tmp_path / "songs/02-woodkid.mp3").read_bytes() == b"13"
    assert pairs["02-woodkid"]["track"] == "13"          # the list of songs changes, the id does not
    assert "secret" not in capsys.readouterr().out
    # each job knows only its own director: a repeated song would be no independent vote, so it stops instead
    for total, name in ((12, "02-woodkid"), (30, "15-dexter_navy")):
        only = {name: dict(sp.real_pairs(30)[name])}
        monkeypatch.setattr("carlecool.audio.locate_original", locate if total == 30 else lambda t, target: 1 / 0)
        with pytest.raises(RuntimeError, match="no song of its own"):
            sp.load_songs(tmp_path, only, total)


def test_the_nine_reels_of_the_ep_each_with_their_own_song_and_scenes(monkeypatch, tmp_path):
    from carlecool import blur_club
    pairs = sp.ep_pairs()
    assert list(pairs)[:4] == ["01-00-A", "02-00-B", "03-00-C", "04-0x-A"] and len(pairs) == 9
    assert sp.wanted(pairs, "0x") == ["04-0x-A", "05-0x-B", "06-0x-C"] and sp.wanted(pairs, "05-0x-B") == ["05-0x-B"]
    config = blur_club.settings()["chapters"]
    for p in pairs.values():          # every known drop lies inside the part of the song this Reel plays, or the part has none
        reel = blur_club.use(p["track"], p["variant"])
        assert p["track"] == str(config[p["chapter"]]["track_id"]) and reel["variant"] == p["variant"]
        assert len(p["drops"]) == len(set(p["drops"]))
    blur_club.reset()
    clips = {}
    for world, theme in (("ballet", "ballet_dance"), ("dance", "hiphop"), ("club", "nightlife_dj"), ("light", "light_art")):
        for n in range(40):
            clips[f"{world}{n:02d}"] = {"id": f"{world}{n:02d}", "world": world, "theme": theme, "seconds": 9.0 if n % 2 else 4.0,
                                        "source_hash": f"{world}-film-{n % 20}", "dna": {"quality": n / 40, "luma": .2}}
    monkeypatch.setattr(blur_club, "group", lambda e: e["world"])
    a, b, c = (sp.ep_clips(clips, pairs[n], {}) for n in ("01-00-A", "02-00-B", "03-00-C"))
    assert len(a) == len(set(a)) == sum(sp.EP_WORLDS.values()) and not set(a) & set(b)     # other scenes for each variant
    assert {clips[i]["seconds"] for i in c} == {9.0}                                       # a long Reel needs long scenes
    assert len({clips[i]["source_hash"] for i in a if clips[i]["world"] == "ballet"}) == sp.EP_WORLDS["ballet"]
    assert blur_club.REEL is None
    tracks = [SimpleNamespace(id=t, title="secret") for t in (config["0x"]["track_id"], config["00"]["track_id"])]
    monkeypatch.setattr("carlecool.soundcloud.fetch_tracks", lambda s, session=None, pool=None: tracks)
    monkeypatch.setattr("carlecool.audio.locate_original", lambda t, target: target.write_bytes(str(t.id).encode()) and target)
    only = {n: pairs[n] for n in sp.wanted(pairs, "00")}
    sp.load_songs(tmp_path, only, 9)
    assert all((tmp_path / f"songs/{n}.mp3").read_text() == str(config["00"]["track_id"]) for n in only)


def test_soundcloud_is_asked_for_one_token_only(monkeypatch):
    import requests
    asked = []
    monkeypatch.setattr(requests.Session, "post", lambda self, *a, **k: asked.append(a) or SimpleNamespace(ok=True))
    session = sp._one_token()
    assert session.post("x") is session.post("x") and len(asked) == 1


def test_both_halves_differ_only_in_the_switch_and_run_with_the_edit_settings_of_production(monkeypatch, tmp_path):
    (tmp_path / "pairs.json").write_text(json.dumps(sp.real_pairs(1)))
    seen = {}

    def run(cmd, **kw):
        if "child" in cmd:
            seen[kw["env"]["CARLECOOL_SYNC_V4"]] = {k: v for k, v in kw["env"].items() if k not in ("CARLECOOL_SYNC_V4", "NUMBA_CACHE_DIR")}
            return SimpleNamespace(returncode=1, stdout="", stderr="")
        return SimpleNamespace(returncode=0)
    monkeypatch.setenv("CARLECOOL_LEARNING", "on")
    monkeypatch.setenv("FOOTAGE_TOKEN", "x")
    monkeypatch.setattr(sp.subprocess, "run", run)
    (tmp_path / "songs").mkdir()
    (tmp_path / "songs/01-sport.mp3").write_bytes(b"x")
    for mode in ("off", "on"):
        assert "FAILED" in sp.render((tmp_path, "01-sport", mode, tmp_path / "songs"))
    assert set(seen) == {"off", "on"} and seen["off"] == seen["on"]
    assert not {"CARLECOOL_LEARNING", "FOOTAGE_TOKEN"} & set(seen["on"])
    daily = yaml.safe_load(Path(".github/workflows/daily-reel.yml").read_text(encoding="utf-8"))["jobs"]["reel"]["env"]
    scheduled, value = daily["CARLECOOL_PIPELINE"].split("||")[:2]
    assert "github.event_name == 'schedule'" in scheduled and f"&& '{seen['on']['CARLECOOL_PIPELINE']}'" in value
    # a production that failed ends the step red, also when the others came through
    monkeypatch.setattr(sp, "render", lambda job: f"{job[1]} {job[2]}: " + ("FAILED (exit 1)" if job[2] == "on" else "ok"))
    monkeypatch.setattr("sys.argv", ["x", "render", str(tmp_path)])
    with pytest.raises(SystemExit):
        sp.main()


def test_both_halves_of_a_pair_get_the_same_draw(monkeypatch, tmp_path):
    import secrets
    from carlecool import clip_motion, main, quality_gate, scene_store
    (tmp_path / "pool.json").write_text(json.dumps({"clips": {}, "records": {}, "chosen": {"01-sport": [], "02-woodkid": []}}))
    for module, name in ((secrets, "token_hex"), (clip_motion, "register"), (quality_gate, "inspect_reel"), (quality_gate, "refuse"),
                         (scene_store, "runtime"), (scene_store, "motion")):
        monkeypatch.setattr(module, name, getattr(module, name))    # child() replaces them: put back afterwards
    draws = []
    monkeypatch.setattr(main, "process", lambda publish: draws.append((publish, secrets.token_hex(8))))
    for name, mode in (("01-sport", "off"), ("01-sport", "on"), ("02-woodkid", "on")):
        monkeypatch.setenv("CARLECOOL_SYNC_V4", mode)
        sp.child(tmp_path, name)
    assert draws[0] == draws[1] and draws[0][0] is False and draws[0][1] != draws[2][1]


def test_other_ears_hear_the_beat_and_say_what_chance_would_reach(tmp_path):
    clicks = "aevalsrc='if(lt(mod(t,0.5),0.02),sin(2*PI*1500*t),0)':d=6"      # a click at 0, 0.5, 1.0 …
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", clicks, str(tmp_path / "a.wav")], check=True)
    on = sp.ears(tmp_path / "a.wav", [1.0, 2.5, 4.0], 6.0, 11)
    off = sp.ears(tmp_path / "a.wav", [1.25, 2.75, 4.25], 6.0, 11)
    assert set(on) == {"flux", "percussive", "energy"}
    for ear in on:
        assert on[ear][0] == 3 and off[ear][0] == 0 and .2 < on[ear][1] < .4, ear      # 160 of 500 ms
    assert sp.ears(tmp_path / "a.wav", [1.0], 6.0, 0)["flux"] == [0, 0.0]


def test_a_finished_file_is_measured_with_every_instrument(tmp_path):
    """The real modules on a small film: a cut on every click, one of them 0.25 s late."""
    cuts, colours = [1.0, 2.0, 3.25, 4.0, 5.0], ["red", "blue", "white", "black", "green", "gray"]
    parts = [b - a for a, b in zip([0, *cuts], [*cuts, 6.0])]
    inputs = [x for c, d in zip(colours, parts) for x in ("-f", "lavfi", "-t", str(d), "-i", f"color=c={c}:s=108x192:r=24")]
    subprocess.run(["ffmpeg", "-v", "error", "-y", *inputs, "-f", "lavfi", "-i",
                    "aevalsrc='if(lt(mod(t,0.5),0.02),sin(2*PI*1500*t),0)':d=6:s=44100", "-filter_complex",
                    "".join(f"[{i}:v]" for i in range(6)) + "concat=n=6:v=1[v]", "-map", "[v]", "-map", "6:a",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", str(tmp_path / "reel.mp4")], check=True)
    (tmp_path / "meta.json").write_text(json.dumps({
        "v3": {"validation": {"audio_drift_ms": 0.0, "audio_offset_vs_plan_ms": 0.0}}, "cut_times": cuts, "duration": 6.0,
        "sync_points": [1.5], "edit_plan": [{"source_index": 0}], "video_ids": ["a"], "coherence": .5}))
    out = sp.measure(tmp_path, [], {})
    assert out["cuts"] == 5 and out["cut_80"] == .8 and out["cut_coverage"] == 1.0
    assert {e: hits for e, (hits, _) in out["ears"].items()} == {"flux": 4, "percussive": 4, "energy": 4}
    assert out["planned"] == 1 and out["planned_measured"] == 0 and out["v3_eye"] == [0, 0]      # plain colours do not move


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


def test_the_letters_are_drawn_for_every_pair(monkeypatch, compared):
    work, _ = compared
    drawn = iter([1, 0])
    monkeypatch.setattr("secrets.randbelow", lambda n: next(drawn))
    assert [k["blind_key"]["A"] for k in sp.blind(work).values()] == ["old", "new"]


def test_the_answer_is_counted_against_the_key(compared):
    work, key = compared
    new = {n: next(v for v, side in k["blind_key"].items() if side == "new") for n, k in key.items()}
    out = sp.votes(work / "blind", f"01{new['01']} 02=")
    assert (out["new_wins"], out["old_wins"], out["ties"]) == (1, 0, 1)
    assert out["status"] == "insufficient_or_inconclusive" and out["not_answered"] == []
    assert sp.votes(work / "blind", f"01{new['01']}")["not_answered"] == ["02"]
    for wrong in ("03A", "01C", "01A 01B"):
        with pytest.raises(ValueError):
            sp.votes(work / "blind", wrong)


def _row(planned, errors, cut=1.0, drift=0.0):
    side = {"cut_80": cut, "cut_median_ms": 10.0, "cut_coverage": 0.9, "planned": planned, "planned_measured": len(errors),
            "planned_errors_ms": errors, "drift_ms": drift, "audio_offset_ms": 0.0, "visible": 5, "visible_80": 2, "chance": .4,
            "cuts": 5, "ears": {"flux": [3, .4]}, "v3_eye": [1, 1],
            "drop_error_ms": [], "shots": 6, "excerpt_start": 0, "duration": 17, "violations": [], "unmeasured": [],
            "impulses": {"offered": 9, "planned": planned, "dropped": {"loop": 1}, "measured": len(errors),
                         "not_measurable": planned - len(errors), "unused": 3, "unused_on_accent": 1}}
    return {"theme": "x", "off": side, "on": side, "clips": {"off": 5, "on": 5, "shared": 5}}


def test_what_was_not_measured_is_never_counted_as_reached(tmp_path):
    (tmp_path / "report-a.json").write_text(json.dumps({"pairs": {"01-sport": _row(4, [10.0, 20.0])}}))
    (tmp_path / "report-b.json").write_text(json.dumps({"pairs": {"02-woodkid": _row(0, [], cut=None, drift=None)}}))
    on = sp.join(tmp_path)["on"]
    assert on["reels"] == 2 and on["planned"] == 4 and on["measured"] == 2 and on["coverage"] == 0.5
    assert on["reached"] == {"cuts": 1, "cut_coverage": 2, "movements": 0, "drift": 1, "all": 0}  # 2 of 4 planned: not 80 %
    assert on["ears"] == {"flux": [6, 4.0]} and on["cuts"] == 10 and on["v3_eye"] == [2, 2] and on["visible_chance"] == .4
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
    assert "carlecool.main --mode" not in text and "approve" not in text
    # a mail only when it is asked for, from its own job, to the owner only; a comparison itself sends none
    assert "REVIEW_EMAIL" not in json.dumps({n: j for n, j in flow["jobs"].items() if n != "mail"})
    assert flow["jobs"]["mail"]["if"] == "${{ inputs.mail != '' }}" and flow["jobs"]["prepare"]["if"] == "${{ inputs.mail == '' }}"
    steps = [s for j in flow["jobs"].values() for s in j["steps"]]
    for step in steps:
        if "upload-artifact" in (step.get("uses") or ""):
            assert step["with"]["path"].endswith(".json")   # numbers only
    artifacts = {s["with"]["path"] for s in steps if "upload-artifact" in (s.get("uses") or "")}
    assert artifacts == {"report-${{ matrix.director }}.json", "parts/report.json"}      # never the key, never a log
    render = next(s for s in steps if " render " in (s.get("run") or ""))
    assert "env" not in render
    # access only for the steps that need it, never for the whole workflow or a job
    assert "secrets." not in json.dumps([flow["env"], *[{k: v for k, v in j.items() if k != "steps"} for j in flow["jobs"].values()]])
    assert [s["name"].split(" (")[0] for s in steps if "secrets." in json.dumps(s)] == [
        "Files of the comparison to send", "One private mail per Reel, to the owner only",
        "Private place for the videos", "Files of the earlier comparison", "Private clips and own songs",
        "Videos as A and B, key and logs into the private repository"]
    assert flow["env"]["FOOTAGE_REPO"] == "${{ vars.FOOTAGE_REPO }}"
    release = [line for s in steps for line in (s.get("run") or "").splitlines() if "gh release" in line]
    assert len(release) == 4 and all('-R "$FOOTAGE_REPO"' in line for line in release)
    reads = [line for line in release if "release download" in line]
    assert len(reads) == 2 and all('-D "$RUNNER_TEMP/' in line for line in reads)        # outside the checkout, never an artifact
    prepare = flow["jobs"]["prepare"]["steps"][0]["run"]
    assert prepare.index(".private") < prepare.index("release create")


def test_a_pair_that_was_not_produced_is_named_and_never_counted(tmp_path, capsys):
    """Run 52088601513 lost 6 of 12 pairs and still ended green, with a table that did not say so."""
    (tmp_path / "pool.json").write_text(json.dumps({"records": {}, "chosen": {}, "clips": {}}))
    (tmp_path / "pairs.json").write_text(json.dumps({"01-sport": {"director": "sport", "theme": "running"}}))
    result = sp.report(tmp_path, known=False)
    assert result["missing"] == {"01-sport": ["off", "on"]} and result["pairs"] == {} and result["on"]["reels"] == 0
    assert "01-sport: NOT PRODUCED (off, on)" in capsys.readouterr().out
    assert WORKFLOW.read_text().count("if: ${{ !cancelled()") == 5      # a lost pair makes the job red, the others are still measured


def test_a_job_that_died_without_a_report_is_named_too(monkeypatch, tmp_path):
    (tmp_path / "report-a.json").write_text(json.dumps({"pairs": {"01-sport": _row(4, [10.0])}, "missing": {"07-sport": ["on"]}}))
    missing = sp.join(tmp_path, 8)["missing"]
    assert missing["07-sport"] == ["on"] and missing["02-woodkid"] == ["off", "on"] and len(missing) == 7 and "01-sport" not in missing
    assert "09-dexter_navy" not in missing and list(sp.join(tmp_path, 8, 8)["missing"]) == ["07-sport", "08-woodkid"]
    monkeypatch.setattr("sys.argv", ["x", "join", str(tmp_path), "--real", "8"])
    with pytest.raises(SystemExit):
        sp.main()
    text = WORKFLOW.read_text()      # the report knows the plan of the jobs, for both sets of pairs
    assert "join parts $WHICH" in text and 'fetch "$RUNNER_TEMP/pairs" $WHICH' in text
    assert "&& '--ep' || format('--real {0} --first {1}', inputs.pairs || '12', inputs.first || '1')" in text
    monkeypatch.setattr("sys.argv", ["x", "join", str(tmp_path), "--ep"])
    with pytest.raises(SystemExit):
        sp.main()
    assert set(sp.ep_pairs()) <= set(json.loads((tmp_path / "report.json").read_text())["missing"])


def test_an_earlier_comparison_comes_back_with_its_own_clips_and_its_v4_half_as_the_old_look(monkeypatch, tmp_path):
    from carlecool import scene_store
    old, work = tmp_path / "again", tmp_path / "work"
    logs = old / "logs"
    (logs / "01-00-A_on").mkdir(parents=True)
    (logs / "01-00-A_on/meta.json").write_text('{"half": "v4"}')
    (logs / "01-00-A_on/log.txt").write_text("log")
    (logs / "pool.json").write_text(json.dumps({"chosen": {"01-00-A": ["b", "a"], "02-00-B": ["c"]}}))
    (old / "key-01-02.json").write_text(json.dumps({"01": {"pair": "01-00-A", "song": "1", "blind_key": {"A": "new", "B": "old"}}}))
    (old / "01-A.mp4").write_bytes(b"v4")
    (old / "01-B.mp4").write_bytes(b"v3")
    clips = {c: {"consent": True, "sha256": __import__("hashlib").sha256(c.encode()).hexdigest()} for c in "abc"}

    class Store:
        def download_file(self, bucket, key, target):
            Path(target).write_bytes(Path(key).stem.encode())
    monkeypatch.setattr(sp, "load_songs", lambda work, pairs, total: None)
    monkeypatch.setattr(scene_store, "runtime", lambda: (Store(), "b", clips))
    monkeypatch.setattr(scene_store, "motion", lambda: {})
    sp.fetch(work, only="01-00-A", ep=True, again=old)
    assert json.loads((work / "pool.json").read_text())["chosen"] == {"01-00-A": ["b", "a"]}      # no other clip, same order
    assert (work / "01-00-A_off/reel.mp4").read_bytes() == b"v4" and "v4" in (work / "01-00-A_off/meta.json").read_text()
    clips["a"]["consent"] = False                       # taken back since then
    with pytest.raises(SystemExit, match="no longer released"):
        sp.fetch(work, only="01-00-A", ep=True, again=old)
    with pytest.raises(SystemExit, match="02-00-B: not in the earlier comparison"):
        sp.fetch(work, only="02-00-B", ep=True, again=old)


def test_the_same_cut_means_the_same_clips_moments_and_times():
    def meta(offset=1.0, cut=2.0, ids=("x", "y")):
        return {"video_ids": list(ids), "cut_times": [cut], "edit_plan": [
            {"source_index": 0, "source_offset": offset, "duration": 2.0}, {"source_index": 1, "source_offset": 0.5, "duration": 1.0}]}
    assert sp.same_cut(meta(), meta(1.001)) and not sp.same_cut(meta(), meta(1.2))
    assert not sp.same_cut(meta(), meta(cut=2.2)) and not sp.same_cut(meta(), meta(ids=("x", "z")))


def test_an_earlier_comparison_is_named_by_its_number_and_only_for_the_ep():
    text = WORKFLOW.read_text()
    assert "AGAIN: ${{ inputs.set == 'blur_club' && inputs.again || '' }}" in text
    assert '[[ -z "$AGAIN" || "$AGAIN" =~ ^[0-9]{1,5}$ ]]' in text and "${AGAIN:+--modes on}" in text
    assert yaml.safe_load(text)[True]["workflow_dispatch"]["inputs"]["again"]["default"] == ""


def _finished(folder):
    """A finished comparison as its release has it: videos under letters, the key, the logs."""
    cut = {"video_ids": ["x"], "cut_times": [1.0], "edit_plan": [{"source_index": 0, "source_offset": 0.0, "duration": 1.0}] * 2,
           "must_haves": [{"item": "loop", "ok": True}, {"item": "text", "ok": False}]}
    (folder / "key-05.json").write_text(json.dumps({"05": {"pair": "05-0x-B", "song": "1", "blind_key": {"A": "new", "B": "old"}}}))
    for letter, colour, half in (("A", "pink", "on"), ("B", "gray", "off")):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color={colour}:s=216x384:d=2:r=24", "-pix_fmt", "yuv420p",
                        str(folder / f"05-{letter}.mp4")], check=True)
        (folder / f"logs/05-0x-B_{half}").mkdir(parents=True)
        (folder / f"logs/05-0x-B_{half}/meta.json").write_text(json.dumps(cut))


def test_the_sheet_shows_the_cover_and_both_versions_the_new_one_below(tmp_path):
    import numpy as np
    from PIL import Image
    _finished(tmp_path)
    page = np.asarray(Image.open(sp.sheet(tmp_path, "05-0x-B"))).astype(int)
    before, after = page[230, 730], page[230 + 418, 730]
    assert abs(before - 128).max() < 8 and after[0] > 240 and after[1] < 210          # grey above, pink below
    assert page[200:500, 100:500].std() > 10                                          # the cover on the left
    with pytest.raises(SystemExit, match="06-0x-C"):
        sp.sheet(tmp_path, "05-0x-B,06-0x-C")


def test_the_mail_goes_to_the_owner_only_with_the_new_version_and_no_way_to_publish(monkeypatch, tmp_path):
    import smtplib
    _finished(tmp_path)
    sent = []

    class Server:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def login(self, *a): pass

        def send_message(self, msg):
            sent.append(msg)
            return {}
    monkeypatch.setattr(smtplib, "SMTP_SSL", Server)
    for key in ("GMAIL_ADDRESS", "GMAIL_APP_PASSWORD", "REVIEW_EMAIL"):
        monkeypatch.delenv(key, raising=False)
    with pytest.raises(SystemExit, match="not set up"):
        sp.mail(tmp_path, "05-0x-B")
    monkeypatch.setenv("GMAIL_ADDRESS", "a@example.org"), monkeypatch.setenv("GMAIL_APP_PASSWORD", "x"), monkeypatch.setenv("REVIEW_EMAIL", "owner@example.org")
    assert sp.mail(tmp_path, "05-0x-B") == 1 and sent[0]["To"] == "owner@example.org" and not sent[0]["Cc"] and not sent[0]["Bcc"]
    files = [p for p in sent[0].walk() if p.get_filename()]
    assert [p.get_filename() for p in files] == ["BLUR-CLUB-0x-B.mp4"] and files[0].get_content() == (tmp_path / "05-A.mp4").read_bytes()
    text = sent[0].get_body(("plain",)).get_content()
    assert "keine Schrift NICHT erfüllt" in text and "Loop erfüllt" in text and "http" not in text      # misses are said, no link
