"""A small zoom on the beat for shots without a movement of their own on the music (Sync V4)."""
import subprocess

import numpy as np
import pytest

from carlecool import beat_zoom as bz, direction, edit, formats, reframe, render, review, validation
from carlecool.edit_plan import Brief, EditPlan, Framing, Locked
from carlecool.cinematic import FPS, Shot
from test_sync_v4 import _song, needs_ffmpeg


# ---- where a zoom may sit
def test_the_strongest_sound_away_from_both_cuts_gets_the_zoom():
    grid = {10.1: 1.0, 10.6: .4, 11.0: .9, 11.8: 1.0}
    (p,) = bz.plan(10.0, 2.0, grid)       # 10.1 is the cut's own accent, 11.8 leaves no time to ease back
    assert p["accent_s"] == 11.0 and p["frame"] == 24
    assert p["frame"] + 1 + p["release"] <= 2 * FPS - 1


def test_the_picture_is_at_rest_at_both_ends_so_cuts_and_loop_seam_stay_as_they_were():
    for length in (1.0, 1.4, 2.0, 3.0):
        for t in np.arange(0.0, length, 0.07):
            for p in bz.plan(0.0, length, {float(t): 1.0}):
                assert bz.scale_at([p], 0) == 0 and bz.scale_at([p], round(length * FPS) - 1) == pytest.approx(0)


def test_a_short_shot_gets_none_a_long_one_at_most_two():
    beats = {k * 0.5: 1.0 for k in range(20)}
    assert bz.plan(0.0, 0.5, beats) == []
    assert len(bz.plan(0.0, 2.0, beats)) == 1
    two = bz.plan(0.0, 6.0, beats)
    assert len(two) == 2 and two[1]["accent_s"] - two[0]["accent_s"] >= bz.APART_S


def test_no_zoom_in_a_break_but_on_the_sound_that_ends_it():
    assert bz.plan(0.0, 2.0, {1.0: 1.0}, calm=[(0.5, 1.5)]) == []
    assert [p["accent_s"] for p in bz.plan(0.0, 3.0, {1.0: 1.0, 1.5: .5}, calm=[(0.5, 1.5)])] == [1.5]


def test_calm_directors_get_less():
    assert bz.amount_for("woodkid") == bz.amount_for("anthony_mandler") == .05 < bz.amount_for("sport") == .07


# ---- the filter
def test_without_a_zoom_on_the_beat_the_filter_is_the_one_from_before():
    before = ("perspective=x0='W*(0.5-0.5/(1+0.040000*(min(1,(in-1)/47)*min(1,(in-1)/47)*(3-2*min(1,(in-1)/47)))))'")
    text = reframe.axial_filter(("in", .04), 2.0, 24)
    assert text.startswith(before) and text.endswith(":eval=frame")


def _video(path, vf, seconds=3.0):
    rng = np.random.default_rng(3)
    small = rng.integers(0, 255, (24, 14), dtype=np.uint8)
    picture = path.with_suffix(".pgm")
    big = np.kron(small, np.ones((40, 40), np.uint8))
    picture.write_bytes(b"P5 560 960 255\n" + big.tobytes())
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-loop", "1", "-t", str(seconds), "-r", "24", "-i", str(picture), "-vf",
                    vf + ",format=yuv420p", "-r", "24", str(path)], check=True)
    return path


@needs_ffmpeg
@pytest.mark.parametrize("move", ["crop=540:960", "crop=440:780:x='20+n':y='20+n'", "crop=540:960,eq=brightness='0.1*sin(6*t)':eval=frame"])
def test_the_zoom_is_seen_on_its_accent_in_the_finished_file(tmp_path, move):
    pulses = bz.plan(0.0, 3.0, {0.62: .9, 2.21: 1.0}, amount=.05)
    assert len(pulses) == 2
    out = _video(tmp_path / "a.mp4", move + "," + reframe.axial_filter(None, 3.0, 24, bz.expression(pulses)))
    m = bz.measure(out, pulses)
    assert m["measured"] == 2 and max(abs(e) for e in m["errors_ms"]) <= 30, m


@needs_ffmpeg
def test_together_with_a_slow_push_it_is_still_seen(tmp_path):
    pulses = bz.plan(0.0, 3.0, {1.5: 1.0})
    out = _video(tmp_path / "a.mp4", "crop=540:960," + reframe.axial_filter(("in", .04), 3.0, 24, bz.expression(pulses)))
    assert bz.measure(out, pulses)["within_80ms"] == 1


@needs_ffmpeg
def test_a_zoom_that_was_not_rendered_is_planned_but_never_counted(tmp_path):
    pulses = bz.plan(0.0, 3.0, {1.5: 1.0})
    for move in ("crop=540:960", "crop=440:780:x='10+3*n/2':y='20+n'", "crop=540:960," + reframe.axial_filter(("in", .06), 3.0, 24)):
        m = bz.measure(_video(tmp_path / "a.mp4", move), pulses)
        assert m["planned"] == 1 and m["measured"] == 0 and m["median_abs_ms"] is None, move


@needs_ffmpeg
def test_in_a_shaking_picture_nothing_is_claimed(tmp_path):
    """Changes of size all the time, as from a camera carried in a fight: no jump can be told apart."""
    pulses = bz.plan(0.0, 3.0, {1.5: 1.0}, amount=.05)
    shake = reframe.axial_filter(None, 3.0, 24, "0.06*(1+sin(2.1*in))/2")
    assert bz.measure(_video(tmp_path / "a.mp4", "crop=540:960," + shake), pulses)["measured"] == 0


# ---- whole Reel
def _still_reel(tmp_path, monkeypatch, mode, **wishes):
    """Five clips in which nothing moves by itself."""
    for k, v in {"CARLECOOL_SYNC_V4": mode, "REEL_WIDTH": "270", "REEL_HEIGHT": "480", "CARLECOOL_TEXT_AVOID": "off"}.items():
        monkeypatch.setenv(k, v)
    clips = []
    for i in range(5):
        (tmp_path / str(i)).mkdir(exist_ok=True)
        clips.append(_video(tmp_path / str(i) / "c.mp4", f"crop=540:960,hue=h={60 * i},noise=alls=6:allf=t", 5.0))
    audio, f = _song(tmp_path)
    out = tmp_path / wishes.get("beat_zoom", mode) / "r.mp4"
    return out, render.render_reel(audio, clips, f, out, 10.0, fit_email=False, dna=[{}] * 5, v3_director="sport",
                                   look={"cut_rules": {"min": 1.0, "avg": [1.8, 2.2], "max": 2.2, "sync": "downbeat"}}, **wishes)


@needs_ffmpeg
def test_a_reel_without_any_movement_moves_on_the_beat_and_is_not_counted_as_clip_movement(tmp_path, monkeypatch):
    _, d = _still_reel(tmp_path, monkeypatch, "on")
    z = d["beat_zoom"]
    assert z["planned"] >= 3 and z["measured"] == z["planned"] == z["within_80ms"] and z["median_abs_ms"] <= 42
    assert d["sync_points"] == []
    facts = validation.sync_facts(d)
    assert facts["beat_zoom"]["measured"] == z["measured"]
    assert facts["motion_planned"] == 0 and facts["motion_within_80ms"] is None     # the strict check sees no movement
    text = dict(review.v3_rows({"v3": d["v3"], "beat_zoom": z}))["SYNC"]
    assert f"{z['within_80ms']} von {z['planned']} im Video nachgemessen" in text


@needs_ffmpeg
def test_switched_off_there_is_no_zoom(tmp_path, monkeypatch):
    _, d = _still_reel(tmp_path, monkeypatch, "off")
    assert d["beat_zoom"] is None and "beat_zoom" not in validation.sync_facts(d)
    assert "Zoom" not in dict(review.v3_rows({"v3": d["v3"]}))["SYNC"]


@needs_ffmpeg
def test_in_the_opening_test_the_first_shot_has_no_zoom_and_a_comparison_has_none_at_all(tmp_path, monkeypatch):
    """The opening test compares openings and the one-scene test cuts: the zoom must not decide either of them."""
    _, d = _still_reel(tmp_path, monkeypatch, "on", beat_zoom="after_opening")
    shots = {z["shot"] for z in d["beat_zoom"]["shots"]}
    assert len(shots) >= 2 and 1 not in shots
    assert _still_reel(tmp_path, monkeypatch, "on", beat_zoom="off")[1]["beat_zoom"] is None


# ---- decided in the edit, not in the renderer
class _Sync:
    """What the edit knows about the movements when it comes to the zooms."""
    song_events, report = (), {"synced": [2]}

    def slots(self, board):
        return {1}

    def accents(self, board):
        return {k * 0.5: 1.0 for k in range(20)}


def _planned(tmp_path, how="on", sync=None, director="sport"):
    brief = Brief.of(tmp_path / "a.wav", ["0", "1", "2", "3"], None, tmp_path / "r.mp4", 8.0, v3_director=director, beat_zoom=how)
    plan = EditPlan(brief.frames, shots=[Shot(i, 0.0, 2.0) for i in range(4)], effects={2: {"kind": "stutter"}})
    plan.beat = edit._beat_zooms(brief, plan, sync or _Sync())
    return brief, plan


def test_a_shot_with_a_movement_or_an_effect_gets_no_zoom(tmp_path):
    assert set(_planned(tmp_path)[1].beat) == {0, 3}
    assert set(_planned(tmp_path, "after_opening")[1].beat) == {3} and _planned(tmp_path, "off")[1].beat == {}
    assert _planned(tmp_path, director="woodkid")[1].beat[0][0]["amount"] == .05
    without_v4 = _Sync()
    without_v4.report = None
    assert _planned(tmp_path, sync=without_v4)[1].beat == {}
    with pytest.raises(ValueError):
        _planned(tmp_path, "sometimes")


def test_after_the_hand_over_the_zooms_are_fixed_too(tmp_path):
    brief, plan = _planned(tmp_path)
    plan.tempo, plan.framing = [(1.0, False)] * 4, [Framing()] * 4
    plan.look, plan.moves = [{"dissolve_in": 0.0} for _ in range(4)], [{} for _ in range(4)]
    plan.hand_over(brief, [9.0] * 4)
    with pytest.raises(Locked):
        plan.beat = {}
    with pytest.raises(TypeError):
        plan.beat[0][0]["amount"] = 0.5


# ---- later exchanges of clips leave a planned movement alone
def test_of_two_nearly_equal_endings_the_one_without_a_movement_on_the_music_is_taken():
    board = [Shot(i, 0.0, 2.0) for i in range(5)]
    fit = {1: .80, 2: .78, 4: .30}
    assert direction.choose_ending(board, fit, [9.0] * 5, {0})[1] == 1                    # unchanged without V4
    assert direction.choose_ending(board, fit, [9.0] * 5, {0}, {1})[1] == 2
    assert direction.choose_ending(board, {1: .95, 2: .5}, [9.0] * 5, {0}, {1})[1] == 1   # a clearly better ending wins


def test_the_loop_opens_with_a_steady_clip_whose_shot_has_no_movement_on_the_music():
    board = [Shot(i, 0.0, 2.0) for i in range(5)]
    steady, nearly, jumpy = np.full(60, 5.0), np.r_[np.full(59, 5.0), 6.0], np.r_[np.zeros(50), np.full(10, 30.0)]
    lines = {0: jumpy, 1: steady, 2: nearly, 3: jumpy, 4: jumpy}

    def opened(*synced):
        return edit.apply_format("impossible_loop", board, {}, None, [None] * 5, [9.0] * 5, lines, set(), [],
                                 synced=set(synced))[1]["clip"]
    assert opened() == 1
    assert opened(1) == 2
    lines[2] = np.r_[np.full(30, 4.0), np.full(30, 6.0)]     # clearly less steady: the seam matters more
    assert opened(1) == 1
    assert formats.loop_opener(board, [9.0] * 5, lines)[1] == 1
