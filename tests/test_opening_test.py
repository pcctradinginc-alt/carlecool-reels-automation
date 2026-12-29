"""Opening test (owner, 23 Dec): today's opening against the strongest picture at once."""
import json
import subprocess

import pytest

from carlecool import history, opening, opening_test, performance


@pytest.fixture
def live(monkeypatch, tmp_path):
    for k in ("CARLECOOL_HOOK", "CARLECOOL_EXPERIMENT", "CARLECOOL_FORMAT", "REVISE_COMMAND", "CARLECOOL_OPENING_TEST"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(opening_test, "STATE", tmp_path / "state.json")
    return monkeypatch


def test_the_arms_are_balanced_within_every_director(live):
    previews = []
    for n in range(40):
        d = ("woodkid", "sport", "dexter_navy")[n % 3 if n < 30 else 0]
        previews.append({"director": d, "opening_arm": opening_test.assign(previews, d, str(n))})
    for d in ("woodkid", "sport", "dexter_navy"):
        arms = [p["opening_arm"] for p in previews if p["director"] == d]
        assert abs(arms.count("usual") - arms.count("peak")) <= 1
    assert {opening_test.assign([], "sport", str(n)) for n in range(20)} == set(opening_test.ARMS)


def test_it_ends_by_itself_and_never_overrides_a_manual_choice(live):
    target = json.loads(opening_test.CONFIG.read_text())["target"]
    rows = [{"reel_facts": {"opening_arm": a}} for a in opening_test.ARMS for _ in range(target)]
    opening_test.STATE.write_text(json.dumps({"published": rows[:-1]}))
    assert opening_test.assign([], "sport", "1")
    opening_test.STATE.write_text(json.dumps({"published": rows}))
    assert opening_test.assign([], "sport", "1") is None
    opening_test.STATE.write_text("{}")
    assert opening_test.assign([], None, "1") is None
    for key, value in (("CARLECOOL_HOOK", "emotion"), ("REVISE_COMMAND", "/revise replace 1"),
                       ("CARLECOOL_OPENING_TEST", "off")):
        live.setenv(key, value)
        assert opening_test.assign([], "sport", "1") is None
        live.delenv(key)


def post(arm, watch_s, views=210):
    return {"facts": {"opening_arm": arm}, "checkpoints": {"d2": {"age_hours": 50, "valid": True, "platforms": {
        "tiktok": {"views": views, "igReelsAvgWatchTime": watch_s * 1000, "videoDurationSeconds": 12}}}}}


def test_report_waits_for_the_planned_number_and_leaves_out_unshown_posts():
    def data(n, gain):
        posts = {f"u{i}": post("usual", 1.7 + 0.02 * i) for i in range(n)}
        posts |= {f"p{i}": post("peak", 1.7 + gain + 0.02 * i) for i in range(n)}
        return {"posts": posts | {"low": post("peak", 9.0, views=4)}}
    early = opening_test.report(data(8, 1.0))
    assert early["result"] == "running" and early["arms"]["peak"] == {
        "n": 8, "left_out": 1, "median_watch_s": 2.77, "median_views": 210}
    assert opening_test.report(data(20, 1.0))["result"] == "peak"
    assert opening_test.report(data(20, -0.8))["result"] == "usual"
    assert opening_test.report(data(20, 0.0))["result"] == "no_difference"
    assert opening_test.report({"posts": {}}) == {}
    model = performance.build_model(data(20, 1.0))
    assert "Anfangs-Test: bisheriger Einstieg 20 Posts" in performance.summary(model)
    assert "stärkstes Bild hält länger" in performance.summary(model)


def test_a_peak_reel_counts_only_when_it_opens_on_the_planned_moment():
    plan = [{"source_index": 2, "source_offset": 3.1, "duration": 1.5}]
    good = {"opening_peak": {"clip": 2, "offset": 3.0, "chosen": True}, "edit_plan": plan}
    assert opening_test.realised("peak", good) and opening_test.realised("usual", {})
    for change in ({"clip": 1}, {"offset": 1.0}, {"chosen": False}):
        assert not opening_test.realised("peak", dict(good, opening_peak=dict(good["opening_peak"], **change)))
    assert not opening_test.realised("peak", {"edit_plan": plan}) and not opening_test.realised(None, good)


def test_the_strongest_moment_is_found_and_opens_the_finished_reel(tmp_path, monkeypatch):
    from carlecool import look, style
    from carlecool.analysis import AudioFeatures
    from carlecool.render import render_reel
    monkeypatch.setenv("REEL_WIDTH", "270")
    monkeypatch.setenv("REEL_HEIGHT", "480")
    monkeypatch.setenv("CARLECOOL_PIPELINE", "cinematic")

    def ff(*args):
        subprocess.run(["ffmpeg", "-v", "error", "-y", *args], check=True)
    clips = []
    for k in range(5):
        c = tmp_path / f"c{k}.mp4"
        # clip 2, the most emotional one, is a flat dark picture until second 6
        calm = ",drawbox=c=0x181818:t=fill:enable='lt(t,6)'" if k == 2 else ""
        ff("-f", "lavfi", "-i", f"testsrc2=s=360x640:r=30:d=10,hue=h={k * 60}{calm}", "-pix_fmt", "yuv420p", str(c))
        clips.append(c)
    best = opening.strongest_moment(clips[2], 10.0, 1.5, lead_s=2.0, timeline=look.motion_timeline(clips[2]))
    assert best["offset"] >= 5.9 and opening.strongest_moment(clips[2], 3.0, 1.5, lead_s=2.0) is None
    audio = tmp_path / "a.wav"
    ff("-f", "lavfi", "-i", "sine=f=220:d=14", str(audio))
    beats = tuple(i * 0.5 for i in range(26))
    f = AudioFeatures(120.0, 1.0, 0.0, "cinematic", 12.0, beats=beats, downbeats=beats[::4],
                      beat_energy=tuple(0.5 for _ in beats), kicks=(1.5,))
    out = {}
    for strategy in ("music", "peak"):
        out[strategy] = render_reel(audio, clips, f, tmp_path / strategy / "r.mp4", 12.0, fit_email=False,
                                    look=style.look("lana"), opening_pool=set(range(5)), hook_strategy=strategy,
                                    emotion=[0.20, 0.21, 0.33, 0.19, 0.20])
    peak = out["peak"]
    assert peak["edit_plan"][0]["source_index"] == 2 and peak["edit_plan"][0]["source_offset"] >= 5.9
    assert opening_test.realised("peak", peak) and peak["loop_sealed"]
    assert out["music"]["opening_peak"] is None
    assert peak["first_shot_s"] == out["music"]["first_shot_s"]        # only the picture differs
    assert abs(peak["duration"] - 12.0) < 0.1


def test_only_moments_without_a_cut_before_them_are_measured(monkeypatch):
    """The loop seam shows the footage right before the opening: a cut in there would be seen."""
    asked = []
    monkeypatch.setattr(opening, "candidate_score", lambda v, at, tl=None: asked.append(at) or {"score": at, "motion": 0.0, "black": at > 7.9})
    best = opening.strongest_moment("clip", 10.0, 1.5, lead_s=2.0, allow=lambda at: at >= 5.06)
    assert min(asked) >= 5.06 and len(asked) == 16 and 7.5 < best["offset"] <= 7.9 and best["measured"] == 16
    assert opening.strongest_moment("clip", 10.0, 1.5, allow=lambda at: False) is None


def test_nothing_moves_the_opening_of_the_test_afterwards(monkeypatch):
    """Sync V4 plans the first and the last shot last of all; in a peak Reel the first one is the test itself."""
    from types import SimpleNamespace as Some
    from carlecool import clip_windows, edit
    from carlecool.cinematic import Shot
    monkeypatch.setattr(clip_windows, "_samples", lambda *a: ())
    monkeypatch.setattr(opening, "strongest_moment", lambda *a, lead_s=0.0, **k: {"offset": 4.0, "score": 0.9, "motion": 1.0, "measured": 9} if lead_s == 2.0 else None)
    steps, shots = [], [Shot(1, 0.5, 1.0), Shot(0, 0.0, 1.0), Shot(2, 0.0, 1.0), Shot(1, 0.0, 2.0)]
    sync = Some(records={}, points=[], report={"on": 1}, timeline=lambda k: None, recheck=lambda stage, board: steps.append(stage),
                slots=lambda board: set(), second_pass=lambda board, stay: board, repair_windows=lambda board, kept, sealed: board,
                ends=lambda board, free, sealed: steps.append("ends") or board)
    for strategy, first, done in (("peak", 4.0, ["opening", "loop seam"]), ("music", 2.0, ["loop seam", "ends"])):
        steps.clear()
        brief = Some(hook_strategy=strategy, has_dna=False, story_format=None, story={}, hook_base=None, reserved=set(), videos=["a", "b", "c"])
        plan = edit.EditPlan(120, shots=list(shots), opening=1)
        edit._story(brief, Some(durations=[9.0] * 3), plan, sync)
        edit._last_movements(brief, plan, sync)
        assert plan.shots[0].source_offset == first and plan.loop_sealed and steps == done
        assert bool(plan.facts.get("opening_peak")) == (strategy == "peak")


def test_the_arm_is_remembered_for_balancing(monkeypatch):
    import base64
    from carlecool import review
    saved = {}

    def request(method, path, **kw):
        if method == "GET":
            body = base64.b64encode(b'{"version": 1, "previews": []}').decode()
            return {"content": body, "encoding": "base64", "sha": "s", "size": 30}
        saved.update(json.loads(base64.b64decode(kw["json_body"]["content"])))
        return {}
    monkeypatch.setattr(review, "github_request", request)
    history.record_preview_delivery(
        {"track_id": "1", "video_ids": ["a"], "sha256": "0" * 64,
         "reel_facts": {"director": "sport", "opening_arm": "peak"}},
        run_id=1, kind="daily", token="t", repo="o/r")
    assert saved["previews"][-1]["opening_arm"] == "peak" and saved["previews"][-1]["director"] == "sport"
