"""The repeat of an EP Reel: planned before the clips, one level for the whole song part, and the finished file played twice.
And the movements inside the shots: on an accent or none at all."""
import subprocess

import numpy as np
import pytest

from carlecool import edit, media, song_markers, sync_plan, validation

SR = validation.AUDIO_SR
CARE = {"beside": 0.5, "second": 0.4, "events": 0.2}


def beat_song(bpm=120.0, seconds=16.0, amp=0.5, first=0.0):
    """A kick on every beat and a hat between them, over a quiet steady tone."""
    t = np.arange(int(seconds * SR)) / SR
    y = 0.03 * np.sin(2 * np.pi * 110 * t)
    rng = np.random.default_rng(1)
    for k in range(int((seconds - first) * bpm / 30)):
        i = int((first + k * 30 / bpm) * SR)
        x = np.arange(min(int(0.12 * SR), len(y) - i)) / SR
        y[i:i + len(x)] += amp * (np.exp(-x / 0.03) * np.sin(2 * np.pi * 70 * x) if k % 2 == 0 else 0.4 * np.exp(-x / 0.006) * rng.standard_normal(len(x)))
    return y.astype(np.float32)


def film(path, sound, seconds, move, jump=0):
    """A textured picture that moves by `move(share of the film)` pixels, with this sound."""
    rng = np.random.default_rng(3)
    base = np.repeat(np.repeat(rng.integers(30, 220, (40, 24), np.uint8), 8, axis=0), 8, axis=1)
    n = round(seconds * 24)
    frames = np.array([np.roll(base, int(round(move(k / n))), axis=1) + (jump if k >= n - 1 else 0) for k in range(n)], np.uint8)
    raw = path.with_suffix(".raw")
    np.asarray(sound, np.float32).tofile(raw)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", "192x320", "-r", "24", "-i", "-",
                    "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", str(raw), "-c:v", "libx264", "-qp", "8", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "256k", str(path)], input=frames.tobytes(), check=True)
    return path


LOOP = lambda s: 40 * np.sin(2 * np.pi * s)      # noqa: E731  first frame follows the last one


def twice(path, song=None, bpm=120.0):
    return validation.played_twice(path, fps=24, period=60 / bpm, song=song)


# ---------------------------------------------------------------- the finished file played twice
def test_whole_bars_and_one_movement_repeat_cleanly(tmp_path):
    y = beat_song()
    seen = twice(film(tmp_path / "a.mp4", y[4 * SR:12 * SR], 8.0, LOOP), song=y[4 * SR - SR // 2:4 * SR + SR // 2])
    assert seen["problems"] == [] and seen["unmeasured"] == [] and seen["bars"] == 4.0


@pytest.mark.parametrize("seconds, move, word", [
    (7.8, LOOP, "beat"),                    # the second round starts beside the beat
    (8.0, lambda s: 60 * s, "cut"),         # the last frame is somewhere else than the first one
])
def test_faults_at_the_repeat_are_named(tmp_path, seconds, move, word):
    sound = beat_song()[4 * SR:int((4 + seconds) * SR)]
    seen = twice(film(tmp_path / "b.mp4", sound, seconds, move))
    assert any(p.startswith(word) for p in seen["problems"]), seen


def test_light_that_jumps_at_the_repeat_is_named(tmp_path):
    y = beat_song()[4 * SR:12 * SR]
    dark = film(tmp_path / "d.mp4", y, 8.0, LOOP)
    lit = tmp_path / "e.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(dark), "-vf", "eq=brightness='0.25*t/8':eval=frame", "-c:a", "copy", str(lit)], check=True)
    assert any("light" in p for p in twice(lit)["problems"]) and not any("light" in p for p in twice(dark)["problems"])


def test_the_level_may_step_less_than_the_song_but_not_more(tmp_path):
    y = beat_song()
    part = y[4 * SR:12 * SR].copy()
    around = y[4 * SR - SR // 2:4 * SR + SR // 2].copy()
    path = film(tmp_path / "f.mp4", part, 8.0, LOOP)
    assert twice(path, song=around)["level_jump_db"] == pytest.approx(0, abs=1.0)
    around[:SR // 2] *= 0.1                             # in the song the part starts 20 dB louder than what comes before
    assert twice(path, song=around)["level_jump_db"] == 0.0
    part[-SR:] *= 0.1                                   # the Reel ends 20 dB lower than it starts, the song does not
    seen = twice(film(tmp_path / "g.mp4", part, 8.0, LOOP), song=y[4 * SR - SR // 2:4 * SR + SR // 2])
    assert any(p.startswith("level") for p in seen["problems"])


# ---------------------------------------------------------------- one level, no limiter
@pytest.mark.parametrize("amp", [0.05, 0.9])
def test_one_gain_for_the_whole_part_and_never_over_the_limit(tmp_path, amp):
    song = tmp_path / "s.wav"
    (tmp_path / "s.raw").write_bytes(beat_song(amp=amp, first=0.1).tobytes())
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", str(tmp_path / "s.raw"),
                    "-ar", "48000", str(song)], check=True)
    out = tmp_path / "part.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=s=16x16:d=1", "-i", str(song), "-filter_complex",
                    media.loop_audio_graph(song, 4.0, 8.0), "-map", "[a]", "-c:a", "pcm_f32le", str(out)], check=True)
    peak = validation.audio_stats(out)["true_peak_dbfs"]
    assert peak <= media.TRUE_PEAK
    got, plain = validation.decode_audio(out), validation.decode_audio(song)[4 * SR:12 * SR]
    ratio = [float(np.sqrt((got[k * SR:(k + 1) * SR] ** 2).mean() / (plain[k * SR:(k + 1) * SR] ** 2).mean())) for k in range(1, 7)]
    assert max(ratio) / min(ratio) < 1.03               # loud and quiet seconds keep their distance


def test_the_exact_tempo_comes_from_all_accents():
    beats = [(0.31 + k * 60 / 140.6 + (0.004 if k % 3 else -0.004), 9.0) for k in range(200)]
    tempo, first, _ = song_markers.steady_grid(beats, 141)
    assert tempo == pytest.approx(140.6, abs=0.02) and abs((first - 0.31 + 0.2) % (60 / tempo) - 0.2) < 0.006
    rng = np.random.default_rng(4)
    assert song_markers.steady_grid([(t, 9.0) for t in np.sort(rng.uniform(0, 90, 200))], 141) is None


# ---------------------------------------------------------------- the loop is planned before the clips
BEATS = [round(k * 60 / 140, 4) for k in range(33)]


def test_first_and_last_shot_fit_the_longest_clips():
    before = [3.43, 3.43, 3.43, 3.42]
    assert edit.loop_cuts(before, 9.0, BEATS, 1.5, 6.0) == before                # they fit already
    after = edit.loop_cuts(before, 5.2, BEATS, 1.5, 6.0)
    assert after[0] + after[-1] <= 5.2 and sum(after) == pytest.approx(sum(before)) and min(after) >= 1.5
    edges = np.cumsum(after)[:-1]
    assert all(min(abs(e - b) for b in BEATS) < 0.03 for e in edges)             # their cuts stand on accents
    assert edit.loop_cuts(before, 1.0, BEATS, 1.5, 6.0) == before                # impossible: unchanged


def test_a_protected_first_cut_may_move_into_the_middle():
    """The third Reel of 31 December: its first cut belonged to the song and kept the first shot too long for every clip."""
    before = [6.88, 3.41, 3.42]
    after = edit.loop_cuts(before, 8.86, BEATS, 2.0, 8.5, protected=[6.88])
    edges = np.cumsum(after)
    assert after[0] + after[-1] <= 8.86 and any(abs(e - 6.88) < 1e-3 for e in edges) and len(after) == 4
    assert min(after) >= 2.0 and sum(after) == pytest.approx(sum(before))


# ---------------------------------------------------------------- movements inside the shots
def test_a_calm_stretch_beats_movements_beside_the_music():
    record = {"impulses": [{"t": 1.0, "strength": 0.6}, {"t": 5.0, "strength": 0.6}], "cuts": []}
    grid = {10.5: 1.0, 11.0: 1.0, 11.5: 1.0}
    got = sync_plan.quiet(0, 10.0, 2.0, 8.0, record, grid, care=CARE, heard=list(grid), current=0.3)
    stroke = 10.0 + 1.0 - got["offset"]                                                # out of sight now, or on an accent
    assert got["beside"] == 0 and (stroke < 10.0 or min(abs(stroke - a) for a in grid) <= sync_plan.ON_ACCENT_S)
    still = sync_plan.quiet(0, 10.0, 2.0, 8.0, dict(record, impulses=[]), grid, care=CARE, heard=list(grid), current=0.3)
    assert still["offset"] == 0.3                                                      # nothing to gain: it stays
    landing = [{"t": 3.2, "kind": "land", "strength": 0.9}]
    on = sync_plan.quiet(0, 10.0, 2.0, 8.0, dict(record, impulses=[]), grid, care=CARE, heard=list(grid), current=0.3, happens=landing)
    assert on["event"]["kind"] == "land" and min(abs(10.0 + 3.2 - on["offset"] - a) for a in grid) <= sync_plan.EVENT_NEAR_S
    again = sync_plan.quiet(0, 10.0, 2.0, 8.0, record, grid, care=CARE, heard=list(grid), current=0.3, apart=[got["offset"]])
    assert abs(again["offset"] - got["offset"]) >= 0.15                                # another stretch than the one rendered before
    assert sync_plan.quiet(0, 10.0, 9.0, 8.0, record, grid, care=CARE) is None


def test_a_clip_without_a_calm_place_leaves_the_shot():
    """In a break of the song too: a stroke that shows while nothing is heard is beside the music."""
    from carlecool.cinematic import Shot
    board = [Shot(0, 0.0, 2.0), Shot(1, 0.0, 2.0), Shot(2, 0.0, 2.0), Shot(3, 0.0, 2.0), Shot(4, 0.0, 2.0)]
    restless = {"impulses": [{"t": t, "strength": 0.6, "lead": 0.5} for t in (0.4, 0.9, 1.4, 1.9)], "cuts": [], "fits": {"flow": 0.5}}
    records = {k: dict(restless, impulses=restless["impulses"] if k in (1, 2, 3) else []) for k in range(8)}
    how = dict(fixed={0, 4}, spare=[5, 6, 7], groups=["dance"] * 8, calm=[(0.0, 10.0)], care=CARE, heard=[])
    got = sync_plan.plan(board, {}, records, [2.2] * 8, **how)
    assert {s.source_index for s in got["board"]} == {0, 4, 5, 6, 7} and len(got["report"]["exchanged"]) == 3
    assert all(got["report"]["quiet"][i]["beside"] == 0 for i in (2, 3, 4))
    other = sync_plan.plan(board, {}, records, [2.2] * 8, **dict(how, groups=["dance"] * 5 + ["club"] * 3))
    assert [s.source_index for s in other["board"]] == [0, 1, 2, 3, 4]           # never a clip of another world
    before = sync_plan.plan(board, {}, records, [2.2] * 8, **dict(how, care=None, heard=()))
    assert [s.source_index for s in before["board"]] == [0, 1, 2, 3, 4]          # all other directors: as before


def test_the_finished_shot_is_looked_at_again(tmp_path):
    def stroke(at):
        """Still, then one quick stroke."""
        return lambda s: 90 / (1 + np.exp(-(s * 4 - at) * 30))
    part = film(tmp_path / "p.mp4", np.zeros(4 * SR, np.float32), 4.0, stroke(2.0))
    on, beside = sync_plan.movements(part, 10.0, 4.0, [12.0])
    assert (on, beside) == (1, 0)
    assert sync_plan.movements(part, 10.0, 4.0, [13.0]) == (0, 1) == sync_plan.movements(part, 10.0, 4.0, [])
