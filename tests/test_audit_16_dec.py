"""Audit 16 Dec: Twin Peaks lettering + early signature, loop on the detected grid, one impulse
time with camera-compensated motion and full-frame-rate refinement, length windows, song-part
properties, per-platform hook learning."""
import shutil
import subprocess
import wave
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from carlecool import analysis, hooktext, look, performance, reel_check, render

FFMPEG = shutil.which("ffmpeg") is not None


def _green_share(path):
    px = np.asarray(Image.open(path).convert("RGBA"), dtype=np.int32)
    ink = px[..., 3] > 200
    green = ink & (px[..., 1] > px[..., 0] + 40) & (px[..., 1] > px[..., 2] + 40)
    return green.sum() / max(1, ink.sum())


@pytest.mark.skipif(not Path(hooktext._ASSETS / "texgyreadventor-regular.otf").is_file(), reason="font missing")
def test_sports_text_and_signature_use_the_green_twin_peaks_lettering(tmp_path):
    sport = hooktext.make_png("silence, then the serve", 540, 960, tmp_path / "s.png", sport=True)
    calm = hooktext.make_png("for the quiet hours", 540, 960, tmp_path / "c.png")
    sig = hooktext.make_signature_png("carl e cool", "sleepwell", 540, 960, tmp_path / "sig.png")
    assert _green_share(sport) > 0.6 and _green_share(calm) > 0.6 and _green_share(sig) > 0.6
    alpha = np.asarray(Image.open(sig))[..., 3]
    rows = np.flatnonzero(alpha.max(axis=1) > 100)
    assert rows.min() >= 960 * hooktext.SAFE_TOP and rows.max() < 960 * 0.2  # discreet, under the top bar
    assert hooktext.SIGNATURE_UNTIL <= 2.0


def test_render_puts_the_signature_into_the_first_two_seconds():
    src = Path(render.__file__).read_text()
    assert "hooktext.make_signature_png(brief.title_card[0], brief.title_card[1]" in src
    assert "start < hooktext.SIGNATURE_UNTIL" in src and '"signature": layers.signature is not None' in src


def test_loop_length_comes_from_the_detected_beats_not_the_tempo():
    beats = np.arange(0, 60, 0.5) + 0.011  # exact 120 BPM grid as detected
    # tempo estimated at 117.5 BPM → 8 bars = 16.34 s; the detected grid says 16.000 s
    est = 8 * 4 * 60 / 117.5
    assert analysis.grid_length(beats, beats[8], 8, est, 60) == pytest.approx(16.0, abs=1e-6)
    assert analysis.grid_length(beats, 3.3, 8, est, 60) == est  # start not on a beat
    assert analysis.grid_length(beats, beats[100], 8, est, 60) == est  # grid runs out


def _click(path, bpm, seconds=50, sr=22050):
    y = np.zeros(sr * seconds)
    beat = 60 / bpm
    for k in range(int(seconds / beat)):
        t, n = int(k * beat * sr), int(0.05 * sr)
        y[t:t + n] += np.sin(2 * np.pi * (60 if k % 4 == 0 else 180) * np.arange(n) / sr) \
            * np.exp(-np.arange(n) / (0.01 * sr)) * (1.0 if k % 4 == 0 else .5)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(sr)
        w.writeframes((np.clip(y, -1, 1) * 30000).astype(np.int16).tobytes())


@pytest.mark.skipif(not FFMPEG, reason="ffmpeg missing")
def test_each_length_window_gets_its_own_whole_bar_length_and_the_loop_closes(tmp_path):
    pytest.importorskip("librosa")
    wav = tmp_path / "c.wav"
    _click(wav, 120)
    got = {}
    for name, (lo, hi, _) in performance.LENGTHS.items():
        f = analysis.analyze_audio(str(wav), (lo + hi) / 2, window=(lo, hi))
        got[name] = f.reel_length
        assert lo - 1e-6 <= f.reel_length <= hi + 1e-6
        bars = round(f.reel_length / 2.0)
        assert abs(f.reel_length - bars * 2.0) < 0.05  # ends on the real "one" (≤ 50 ms)
    assert len(set(got.values())) == 3


def test_one_impulse_time_for_every_sync_method():
    from carlecool.cinematic import Shot
    from carlecool.sport_edit import align_action
    tl = np.ones(60)
    tl[30] = 9.0
    t = look.impulse_time(30)
    assert t == pytest.approx(30.5 / look.TIMELINE_FPS)
    a = look.align_motion([Shot(0, 0, 2), Shot(1, 0, 2), Shot(0, 2, 2)], [3.0], {1: tl}, [10, 10], {0, 2})[1]
    b, _ = align_action(Shot(1, a.source_offset, 2.0), 2.0, 3.0, [3.0], list(tl), 10)
    assert a.source_offset == pytest.approx(b.source_offset, abs=1e-3)  # same impulse, same frame


def _frames_with(subject_at, n=24, h=84, w=48, pan=0, light=0.0):
    out = []
    rng = np.random.RandomState(1)
    base = rng.rand(h + 40, w + 80) * 120 + 60
    for i in range(n):
        x = 10 + pan * i
        f = base[20:20 + h, x:x + w].copy() + light * i
        if i >= subject_at:
            f[30:50, 15:30] = 250  # the subject appears / lands
        out.append(f)
    return np.array(out, dtype=np.float32)


def test_residual_motion_ignores_pans_and_light_but_finds_the_subject():
    pan = look.residual_motion(_frames_with(99, pan=2))
    light = look.residual_motion(_frames_with(99, light=3.0))
    subject = look.residual_motion(_frames_with(12, pan=2))
    assert int(np.argmax(subject)) == 11
    assert subject.max() > 3 * max(pan.max(), light.max())


@pytest.mark.skipif(not FFMPEG, reason="ffmpeg missing")
def test_refine_impulse_finds_the_exact_frame_and_the_render_check_measures_it(tmp_path):
    fps = 25
    frames = tmp_path / "f"
    frames.mkdir()
    rng = np.random.RandomState(3)
    bg = (rng.rand(168, 96) * 80 + 40).astype(np.uint8)
    for i in range(50):  # the subject appears at frame 31 → impulse 30.5 / 25 = 1.22 s
        f = bg.copy()
        if i >= 31:
            f[60:110, 30:70] = 250
        Image.fromarray(f).save(frames / f"{i:03d}.png")
    clip = tmp_path / "c.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-framerate", str(fps), "-i", str(frames / "%03d.png"),
                    "-pix_fmt", "yuv420p", str(clip)], check=True)
    found = look.refine_impulse(clip, 1.1)
    assert found == pytest.approx(30.5 / fps, abs=0.5 / fps)
    check = reel_check.measure_sync(clip, [1.24], fps, cuts=[0.4, 1.9])
    assert check["points"] == 1 and check["within_one_frame"] == 1 and check["median_abs_ms"] <= 40
    assert reel_check.measure_sync(clip, [], fps) is None


@pytest.mark.skipif(not FFMPEG, reason="ffmpeg missing")
def test_song_part_properties_prefer_the_recurring_section(tmp_path):
    librosa = pytest.importorskip("librosa")
    sr, beat = 22050, 0.6

    def tone(freqs, d):
        t = np.arange(int(d * sr)) / sr
        return sum(0.12 * np.sin(2 * np.pi * f * t) for f in freqs)
    A = [(261.6, 329.6, 392.0), (220.0, 261.6, 329.6), (174.6, 220.0, 261.6), (196.0, 246.9, 293.7)]
    B = [(293.7, 370.0, 440.0), (329.6, 415.3, 493.9), (246.9, 311.1, 370.0), (277.2, 349.2, 415.3)]
    form = "AABBAABAA"
    y = np.zeros(int(len(form) * 16 * beat * sr) + sr)
    k = 0
    for sec in form:
        for chord in (A if sec == "A" else B):
            t0 = int(k * 4 * beat * sr)
            seg = tone(chord, 4 * beat)
            y[t0:t0 + len(seg)] += seg
            for b in range(4):
                tb, n = int((k * 4 + b) * beat * sr), int(.06 * sr)
                y[tb:tb + n] += np.sin(2 * np.pi * 55 * np.arange(n) / sr) * np.exp(-np.arange(n) / (.012 * sr))
            k += 1
    oe = librosa.onset.onset_strength(y=y, sr=sr, hop_length=512, aggregate=np.median)
    _, bf = librosa.beat.beat_track(onset_envelope=oe, sr=sr, hop_length=512, start_bpm=120, tightness=100, trim=False)
    prof = analysis.beat_profile(y, sr, bf, oe)
    a_part, b_part = analysis.part_scores(prof, 0, 16), analysis.part_scores(prof, 32, 16)
    assert set(a_part) == set(analysis.PART_FEATURES)
    assert all(0.0 <= v <= 1.0 for v in a_part.values())
    assert a_part["recognisable"] > b_part["recognisable"]
    assert a_part["rhythm"] > 0.5


def test_main_records_the_song_part_properties_per_reel():
    from carlecool import main
    src = Path(main.__file__).read_text()
    assert '"song_part": dict(getattr(features, "part_scores", ()) or ())' in src
    assert "window=(length_choice[\"min\"], length_choice[\"max\"])" in src


def test_the_mail_shows_the_measured_motion_sync():
    from carlecool import review
    meta = {"final_quality": {"errors": [], "warnings": [], "distinct_sources": 5, "shots": 9},
            "motion_sync": {"points": 3, "within_one_frame": 2, "median_abs_ms": 31}}
    assert "Bewegung auf Beat: 2/3 exakt (Median 31 ms)" in review._quality_short(meta)
