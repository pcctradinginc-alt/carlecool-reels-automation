"""Independent V3 audit (15 Dec 2026): negative controls the post-render check must catch.

Each case changes ONLY the exported audio (or the picture) after planning; the plan the renderer
would hand over stays the same. A positive control proves the check still passes a good export.
"""
import shutil
import subprocess
import wave
from pathlib import Path

import numpy as np
import pytest

from carlecool import look, validation

FFMPEG = shutil.which("ffmpeg") is not None
pytestmark = pytest.mark.skipif(not FFMPEG, reason="ffmpeg missing")

FPS = 24
SR = 48000
CUTS = [1.0, 1.5, 2.0, 2.5]              # four hard cuts, planned on the beat
GRID = [k * 0.5 for k in range(6)]       # the plan's music events (120 BPM)


def ff(*args):
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


def clicks(path: Path, times, seconds: float):
    y = np.zeros(int(SR * seconds), dtype=np.float32)
    n = int(0.03 * SR)
    burst = (np.random.RandomState(3).randn(n) * np.exp(-np.arange(n) / (0.004 * SR))).astype(np.float32)
    for t in times:
        i = int(round(t * SR))
        if 0 <= i < len(y):
            m = min(n, len(y) - i)
            y[i:i + m] += 0.25 * burst[:m]
    y += np.random.RandomState(4).randn(len(y)).astype(np.float32) * 0.001
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(SR)
        w.writeframes((np.clip(y, -1, 1) * 30000).astype(np.int16).tobytes())


def reel(tmp: Path, audio_times, audio_seconds=3.0, picture="cuts") -> Path:
    v = tmp / "v.mp4"
    if picture == "cuts":
        colours = ["red", "blue", "green", "yellow", "purple"]
        bounds = [0.0] + CUTS + [3.0]
        parts = []
        for k, c in enumerate(colours):
            p = tmp / f"p{k}.mp4"
            frames = int(round((bounds[k + 1] - bounds[k]) * FPS))
            ff("-f", "lavfi", "-i", f"testsrc2=size=90x160:rate={FPS}", "-vf",
               f"drawbox=c={c}@0.85:t=fill", "-frames:v", str(frames), "-pix_fmt", "yuv420p", str(p))
            parts.append(p)
        (tmp / "l.txt").write_text("".join(f"file '{p.name}'\n" for p in parts))
        ff("-f", "concat", "-safe", "0", "-i", str(tmp / "l.txt"), "-c", "copy", str(v))
    else:  # a uniform grey still: nothing moves
        ff("-f", "lavfi", "-i", f"color=c=gray:size=90x160:rate={FPS}:d=3", "-pix_fmt", "yuv420p", str(v))
    a = tmp / "a.wav"
    clicks(a, audio_times, audio_seconds)
    out = tmp / "reel.mp4"
    ff("-i", str(v), "-i", str(a), "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
       str(out))
    return out


def check(path, **kw):
    return validation.measure(path, fps=FPS, planned_cuts=CUTS, music_events=GRID, motion=None,
                              planned_holds=[], planned_length=3.0, loop_planned=True, loop_rendered=True,
                              loop_seam=1.0, **kw)


def test_control_in_sync_passes(tmp_path):
    m = check(reel(tmp_path, GRID))
    assert m["cuts_checked_against_audio"] == 4 and m["cut_sync_within_40ms"] == 1.0
    assert abs(m["audio_offset_vs_plan_ms"]) < 10
    assert m["loop"]["verified"] is True
    assert m["verdict"]["technical"] == "passed", m["verdict"]


def test_audio_content_shifted_201ms_is_caught(tmp_path):
    m = check(reel(tmp_path, [t + 0.201 for t in GRID]))
    assert m["cut_sync_within_80ms"] == 0.0
    assert 180 < m["audio_offset_vs_plan_ms"] < 220
    assert m["verdict"]["technical"] == "failed"
    assert any("audio offset" in v or "cuts ±80 ms" in v for v in m["verdict"]["violations"])


def test_beat_spacing_520_instead_of_500_is_caught(tmp_path):
    m = check(reel(tmp_path, [k * 0.52 for k in range(6)]))
    assert m["verdict"]["technical"] == "failed"
    assert m["loop"]["verified"] is False
    assert m["loop_audio_error_ms"] > 50  # the beat across the seam is out of phase


def test_audio_400ms_short_fails_av_end_and_loop(tmp_path):
    m = check(reel(tmp_path, GRID, audio_seconds=2.6))
    assert m["av_end_offset_ms"] < -350
    assert m["loop"]["verified"] is False and m["loop_audio_error_ms"] != 0
    assert m["verdict"]["technical"] == "failed"


def test_no_reference_means_unverified_not_passed(tmp_path):
    m = check(reel(tmp_path, []))  # silence: no audible events at all
    assert m["cuts_checked_against_audio"] == 0
    assert m["verdict"]["technical"] in ("unverified", "failed")
    assert "cuts against audio" in " ".join(m["verdict"]["unmeasured"])


def test_still_grey_picture_has_no_impulse(tmp_path):
    p = reel(tmp_path, GRID, picture="grey")
    for t in (0.6, 1.4, 2.2):
        assert look.refine_impulse(p, t) is None


def _frames_video(tmp: Path, frames: np.ndarray, name: str) -> Path:
    raw = tmp / f"{name}.gray"
    raw.write_bytes(frames.astype(np.uint8).tobytes())
    n, h, w = frames.shape
    out = tmp / f"{name}.mp4"
    ff("-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{w}x{h}", "-r", str(FPS), "-i", str(raw),
       "-c:v", "libx264", "-qp", "0", "-pix_fmt", "yuv444p", str(out))
    return out


def _texture(h, w, seed=0):
    rng = np.random.RandomState(seed)
    return (rng.rand(h // 8 + 2, w // 8 + 2) * 200 + 30).repeat(8, 0).repeat(8, 1)


def test_known_object_jump_is_found_at_its_frame(tmp_path):
    h, w, n = 160, 96, 48
    bg = _texture(h, w)[:h, :w]
    frames = np.repeat(bg[None], n, axis=0).copy()
    for i in range(n):
        x = 10 if i < 20 else 60              # the object jumps between frame 19 and 20
        frames[i, 70:100, x:x + 24] = 250
    p = _frames_video(tmp_path, frames, "jump")
    found = look.refine_impulse(p, 0.8)
    assert found is not None and abs(found - 19.5 / FPS) <= 0.5 / FPS + 1e-3


def test_steady_pan_and_a_flash_are_not_impulses(tmp_path):
    h, w, n = 160, 96, 48
    big = _texture(h, w + n * 2, seed=1)
    pan = np.stack([big[:h, 2 * i:2 * i + w] for i in range(n)])
    assert look.refine_impulse(_frames_video(tmp_path, pan, "pan"), 1.0) is None
    still = np.repeat(_texture(h, w, seed=2)[:h, :w][None], n, axis=0).copy()
    still[24] = np.clip(still[24] * 1.8, 0, 255)  # one bright frame
    assert look.refine_impulse(_frames_video(tmp_path, still, "flash"), 1.0) is None


def song_and_reel(tmp_path, late_s=0.0):
    """A song whose loud accents sit 90 ms after the planned beats, and a Reel playing it `late_s` too late."""
    path = reel(tmp_path, [t + 0.09 + late_s for t in GRID])
    clicks(tmp_path / "song.wav", [t + 0.09 for t in GRID], 3.0)
    return path, validation.decode_audio(tmp_path / "song.wav")


def test_correct_sound_is_not_called_late_because_the_accents_are(tmp_path):
    path, song = song_and_reel(tmp_path)
    old, new = check(path), check(path, song=song)
    assert old["audio_offset_vs_plan_ms"] > 80 and old["audio_offset_method"] == "accents"   # the false correction
    assert abs(new["audio_offset_vs_plan_ms"]) < 5 and new["audio_offset_method"] == "song"
    assert not any("audio offset" in v for v in new["verdict"]["violations"])
    assert old["cut_sync_within_80ms"] == new["cut_sync_within_80ms"]      # the cut check stays as strict


def test_really_shifted_sound_is_still_caught_against_the_song(tmp_path):
    path, song = song_and_reel(tmp_path, late_s=0.12)
    m = check(path, song=song)
    assert 110 < m["audio_offset_vs_plan_ms"] < 130
    assert any("audio offset" in v for v in m["verdict"]["violations"])


def test_sound_that_does_not_match_the_song_keeps_the_estimate(tmp_path):
    path, _ = song_and_reel(tmp_path)
    m = check(path, song=np.random.default_rng(5).standard_normal(3 * validation.AUDIO_SR).astype(np.float32))
    assert m["audio_offset_method"] == "accents" and m["audio_offset_vs_plan_ms"] > 80
