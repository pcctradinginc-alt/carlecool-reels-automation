"""Audit 16 Dec: story formats — the reason to watch to the end, independent of the director."""
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from carlecool import edit, edit_sync, formats, reel_check, render, review
from carlecool.cinematic import Shot


def _board():
    # 8 shots of 1.25 s (10 s): clip 0 = the action clip (12 s long, impulse at 6.0 s)
    clips = [3, 1, 2, 4, 0, 5, 6, 3]
    return [Shot(c, 1.0, 1.25) for c in clips]


DURS = [12.0, 8.0, 8.0, 8.0, 8.0, 8.0, 8.0]


def test_format_choice_follows_the_plan_and_can_be_forced(monkeypatch):
    monkeypatch.delenv("CARLECOOL_FORMAT", raising=False)
    sport = [formats.choose(f"r{i}", sport=True)["format"] for i in range(400)]
    assert 0.3 < sport.count("unfinished_action") / 400 < 0.5
    assert set(sport) == set(formats.FORMATS)
    other = {formats.choose(f"r{i}", sport=False)["format"] for i in range(200)}
    assert other == {"impossible_loop", "perfect_sync"}  # no action payoff outside sport
    monkeypatch.setenv("CARLECOOL_FORMAT", "impossible_loop")
    assert formats.choose("r", sport=True) == {"format": "impossible_loop", "reason": "manual"}


def test_unfinished_action_opens_in_the_action_and_resolves_it_on_the_strongest_late_accent():
    board = _board()
    accents = {0.5: 0.9, 5.6: 0.6, 7.0: 1.3, 8.2: 0.7}  # strongest late accent at 7.0 s (shot 6)
    out, info = formats.unfinished_action(board, DURS, clip=0, impulse=6.0, accents=accents)
    st = formats.starts(out)
    # opening: the action clip, cut away TEASE_GAP before the impulse — unresolved
    assert out[0].source_index == 0
    assert out[0].source_offset + out[0].duration == pytest.approx(6.0 - formats.TEASE_GAP)
    r = info["resolution_slot"]
    assert r == 5 and info["accent_s"] == 7.0
    # resolution: same clip, the impulse lands exactly on the accent
    assert out[r].source_index == 0
    assert out[r].source_offset + (7.0 - st[r]) == pytest.approx(6.0)
    # the action is seen exactly twice; its former slot got another clip; no clip twice in a row
    assert [i for i, sh in enumerate(out) if sh.source_index == 0] == [0, r]
    assert all(out[i].source_index != out[i + 1].source_index for i in range(len(out) - 1))
    assert formats.tease_intact(out, info)
    assert [sh.duration for sh in out] == [sh.duration for sh in board]  # the music grid is kept


def test_unfinished_action_is_refused_when_the_material_cannot_carry_it():
    board = _board()
    assert formats.unfinished_action(board, DURS, 0, impulse=0.8, accents={7.0: 1.0}) is None  # no lead-in
    assert formats.unfinished_action(board, DURS, 0, impulse=6.0, accents={0.5: 1.0}) is None  # no late accent
    assert formats.unfinished_action(board[:4], DURS, 0, impulse=6.0, accents={3.0: 1.0}) is None  # too short
    sealed = list(board)
    out, info = formats.unfinished_action(board, DURS, 0, 6.0, {7.0: 1.0})
    sealed = [Shot(0, 5.5, out[0].duration)] + out[1:]  # a seam that moved the opening into the action
    assert not formats.tease_intact(sealed, info)


def test_impossible_loop_opens_with_the_steadiest_long_clip():
    board = _board()
    steady = np.full(60, 5.0)
    jumpy = np.r_[np.zeros(50), np.full(10, 30.0)]
    timelines = {c: jumpy for c in range(7)} | {4: steady}
    durs = list(DURS)
    out, clip = formats.loop_opener(board, durs, timelines)
    assert clip == 4 and out[0].source_index == 4
    assert sorted(sh.source_index for sh in out) == sorted(sh.source_index for sh in board)
    durs[4] = 2.0  # too short for both loop halves
    assert formats.loop_opener(board, durs, timelines)[1] != 4


def test_seam_ratio_tells_a_continuous_seam_from_a_jump():
    rng = np.random.RandomState(0)
    base = rng.rand(120, 400) * 200
    flow = [base[:, i * 2:i * 2 + 96] for i in range(8)]  # a steady pan through one scene
    assert formats.seam_ratio(flow) < 2
    cut = flow[:4] + [np.full((120, 96), 30.0) + rng.rand(120, 96) * 5 + i for i in range(4)]
    assert formats.seam_ratio(cut) > 3


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg missing")
def test_the_finished_reel_seam_is_measured(tmp_path):
    rng = np.random.RandomState(1)
    coarse = Image.fromarray((rng.rand(21, 38) * 200).astype(np.uint8))
    base = np.asarray(coarse.resize((600, 336), Image.BICUBIC))  # smooth scenery, compresses cleanly
    d = tmp_path / "f"
    d.mkdir()
    for i in range(40):  # one continuous pan
        Image.fromarray(base[:, i * 3:i * 3 + 192]).save(d / f"{i:03d}.png")
    clip = tmp_path / "loop.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-framerate", str(render.FPS), "-i", str(d / "%03d.png"),
                    "-pix_fmt", "yuv420p", str(clip)], check=True)
    seam = reel_check.measure_loop_seam(clip)
    assert seam is not None and seam > 2  # end (frame 39) → start (frame 0) is a big jump in this pan


def test_render_applies_the_formats_and_main_records_them():
    esrc = Path(edit.__file__).read_text()
    assert "apply_format(\n                brief.story_format, plan.shots" in esrc
    assert "formats.tease_intact(plan.shots, plan.format)" in esrc
    assert "gain=formats.SYNC_GAIN if brief.story_format == \"perfect_sync\"" in Path(edit_sync.__file__).read_text()
    from carlecool import main
    msrc = Path(main.__file__).read_text()
    assert '"format": (details.get("story_format") or {}).get("format")' in msrc
    assert "story_format=over.pop(\"story_format\", (format_choice or {}).get(\"format\"))" in msrc


def test_apply_format_unfinished_action_moves_payoff_and_sync_point():
    from carlecool.analysis import AudioFeatures
    feats = AudioFeatures(bpm=96, energy=.5, excerpt_start=0, mood="x", seconds=60,
                          beats=tuple(i * 0.625 for i in range(16)),
                          beat_energy=tuple([0.4] * 11 + [1.0] + [0.4] * 4),
                          downbeats=tuple(i * 2.5 for i in range(4)))
    board = _board()
    payoff = {"slot": 4, "clip": 0, "motion_accent_s": 5.2}
    # payoff shot 4 starts at 5.0 s with offset 1.0 → impulse at 1.2 s of the source: no lead-in
    out, info, points = edit.apply_format("unfinished_action", board, dict(payoff), feats, [None] * 7,
                                             DURS, {}, set(), [5.5])
    assert info["applied"] is False and out == board
    board[4] = Shot(0, 5.5, 1.25)  # impulse now at 6.0 s of the clip
    p = dict(payoff, motion_accent_s=5.5)
    out, info, points = edit.apply_format("unfinished_action", board, p, feats, [None] * 7, DURS, {}, set(), [5.5])
    assert info["applied"] and p["slot"] == info["resolution_slot"] and points[-1] == info["accent_s"]
    assert info["accent_s"] == pytest.approx(6.875)  # the strongest beat (energy 1.0) in the second half


def test_the_mail_names_the_format():
    meta = {"story_format": {"format": "unfinished_action", "applied": True, "resolution_slot": 5, "accent_s": 7.0}}
    assert review.format_row(meta) == [("FORMAT", "Unfinished Action – Einstieg in der Aktion, "
                                                  "Auflösung in Einstellung 6 bei 7.0 s")]
    meta = {"story_format": {"format": "impossible_loop", "applied": True}, "loop_seam": 1.3}
    assert "Naht 1.3×" in review.format_row(meta)[0][1]
    meta = {"story_format": {"format": "impossible_loop", "applied": False, "why_not": "kein Clip"}}
    assert "nicht umsetzbar (kein Clip)" in review.format_row(meta)[0][1]
    assert review.format_row({}) == []
