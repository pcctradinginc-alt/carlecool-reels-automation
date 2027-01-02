"""The one effect that carries a BLUR CLUB Reel: where it sits in the music, and that it really shows in the picture."""
import subprocess

import numpy as np
import pytest

from carlecool import blur_club, sampling, sync_plan, vision
from carlecool.cinematic import Shot

FPS = 24
BAR = 1.7
GROUPS = {0: "ballet", 1: "ballet", 2: "club", 3: "dance", 4: "light"}


def _board(*lengths):
    return [Shot(k % 4, 0.5, d) for k, d in enumerate(lengths)]


def _carry(kind, board, turn=7.0, points=(), **more):
    return sampling.carry(kind, board, fps=FPS, turn=turn, bar=BAR, points=points, groups=GROUPS,
                          durations=[9.0] * 5, spare=range(5), **more)


# ---------------------------------------------------------------- where it sits
def test_every_variant_names_an_effect_that_exists():
    for song in ("2461963971", "2461963977", "2461963974"):
        for variant in "ABC":
            effect = blur_club.use(song, variant)["effect"]
            assert effect is None or effect in sampling.CARRYING
    blur_club.reset()


def test_the_blur_ends_exactly_on_the_drop():
    board = _board(2.6, 1.3, 1.5, 1.6, 3.0, 2.0)                               # drop at 7.0 = start of shot 5
    effects, why = _carry("blur_to_sharp", board)
    assert why == "" and sorted(effects) == [1, 2, 3]                           # two bars, from the start of a shot on
    starts = [0.0, 2.6, 3.9, 5.4]
    for i, eff in effects.items():
        assert starts[i] + eff["sharp_s"] == pytest.approx(7.0) and starts[i] + eff["from_s"] == pytest.approx(2.6)
    # one lens for all shots: the blur runs on over the cuts and only ever falls
    level = [sampling.blur_at(effects[i], k / FPS) for i in (1, 2, 3) for k in range(int(board[i].duration * FPS))]
    assert level[0] == pytest.approx(sampling.BLUR_SIGMA) and all(b <= a + 1e-6 for a, b in zip(level, level[1:]))
    assert level[-1] < 0.05 * sampling.BLUR_SIGMA
    # the drop inside a shot: sharp in the middle of it
    inside, _ = _carry("blur_to_sharp", _board(2.0, 1.9, 4.0, 3.0, 2.0))
    assert max(inside) == 2 and inside[2]["sharp_s"] == pytest.approx(3.1)


def test_no_blur_without_a_drop_or_without_room():
    assert _carry("blur_to_sharp", _board(2.0, 3.0, 3.0), turn=None)[1].startswith("no drop")
    assert _carry("blur_to_sharp", _board(2.0, 0.6, 3.0, 2.0), turn=2.6)[0] == {}
    assert _carry("blur_to_sharp", _board(2.0, 5.0, 3.0, 2.0), locked={1})[0] == {}
    assert 0 not in _carry("blur_to_sharp", _board(3.4, 3.6, 3.0, 2.0))[0]        # the first second stays readable


def test_a_movement_in_the_blur_is_named_and_one_at_the_end_of_it_counts():
    eff = _carry("blur_to_sharp", _board(2.0, 5.0, 3.0, 2.0), turn=6.4)[0][1]
    assert sampling.hidden(eff, 0.5) and not sampling.hidden(eff, 4.3) and not sampling.hidden(eff, 4.6)


def test_the_echo_waits_for_the_stroke():
    board = _board(2.0, 2.5, 2.5, 1.7, 1.7, 1.7)
    effects, _ = _carry("motion_echo", board, points=(7.4, 9.0))
    assert sorted(effects) == [3, 4]
    assert effects[3]["from_s"] == pytest.approx(0.4 + sampling.ECHO_WAIT / FPS, abs=1e-3)
    assert not sampling.hidden(effects[3], 0.4) and sampling.hidden(effects[3], 0.8)
    late, _ = _carry("motion_echo", board, points=(8.5, 10.2))                   # no room left behind the strokes of 4 and 5
    assert late == {}
    several, _ = _carry("motion_echo", _board(2.0, 2.5, 2.5, 1.7, 1.7), points=(7.3, 8.6))
    assert several[3]["from_s"] == pytest.approx(0.3 + sampling.ECHO_WAIT / FPS, abs=1e-3)  # then behind the first one
    assert _carry("motion_echo", board, turn=11.0)[0] == {}


def test_a_double_exposure_prefers_the_calm_shot_and_a_light():
    board = _board(2.0, 3.0, 2.2, 2.5, 2.0)
    effects, _ = _carry("double_exposure", board, points=(3.0,), luma={4: 0.1})
    assert list(effects) == [3] and effects[3]["partner"] == 4                   # ballet has the stroke, the dance shot is calm
    assert effects[3]["length_s"] == 2.5 and effects[3]["partner_offset"] == pytest.approx(3.25)
    only, _ = _carry("double_exposure", _board(2.0, 3.0, 2.0), points=(3.4,))
    assert list(only) == [1] and sampling.hidden(only[1], 1.4) and not sampling.hidden(only[1], 0.2)
    assert _carry("double_exposure", _board(2.0, 1.0, 2.0))[1].startswith("no shot long enough")


def test_rope_skipping_is_the_first_choice_for_the_second_picture():
    """Owner, 2 Jan: rope skipping through a dance. It counts as dance too, so the same world is no reason against it."""
    board = _board(2.0, 3.0, 2.2, 2.5, 2.0)
    groups = dict(GROUPS) | {5: "dance"}

    def second(points=(), ropes=(5,), durations=(9.0,) * 6):
        effects, why = sampling.carry("double_exposure", board, fps=FPS, turn=7.0, bar=BAR, points=points, groups=groups,
                                      durations=durations, spare=range(6), ropes=ropes)
        return {i: e["partner"] for i, e in effects.items()}, why or next(iter(effects.values()))["reason"]
    assert second() == ({1: 5}, "rope skipping shines through ballet from 2.00 s on")
    assert second(points=(3.0,))[0] == {3: 5}                                    # through a dance as well
    assert second(ropes=())[0] == {1: 4}                                         # none there: a light as before
    assert second(durations=(9.0,) * 5 + (2.0,))[0] == {1: 4}                    # too short for the shot
    assert second(ropes=(1, 5))[0] == {3: 5}                                     # never a rope in a rope
    assert second(ropes=(5, 4), durations=(9.0,) * 6)[0] == {1: 4}               # two of them: the one in the dark with lights


def test_the_plan_uses_the_carrying_effect_alone(monkeypatch):
    from types import SimpleNamespace

    from carlecool import edit
    board = _board(2.6, 1.3, 1.5, 1.6, 3.0, 2.0)
    features = SimpleNamespace(hook_at=0.0, downbeats=tuple(k * BAR for k in range(8)))
    plan = SimpleNamespace(shots=board, starts=[0.0, 2.6, 3.9, 5.4, 7.0, 10.0], effects={}, facts={}, twist={})
    gone = []
    sync = SimpleNamespace(points=[2.8, 6.9], song_events=[{"type": "drop", "time_s": 7.0, "confidence": 0.9}],
                           release=lambda points, why: gone.extend(points))
    brief = SimpleNamespace(story={"carry": "blur_to_sharp", "mix_groups": GROUPS}, features=features, length=12.0, dna=None,
                            reserved=(), v3={"x": 1}, techniques=("freeze", "stutter"))
    clips = SimpleNamespace(durations=[9.0] * 5, base=[0, 1, 2, 3, 4])
    edit._effects(brief, clips, plan, sync)
    assert {e["kind"] for e in plan.effects.values()} == {"blur_to_sharp"} and gone == [2.8]
    brief.story["carry"], plan.effects = None, {}
    edit._effects(brief, clips, plan, sync)
    assert plan.effects == {} and plan.facts["effects_skipped"] == {}


# ---------------------------------------------------------------- that it shows
@pytest.fixture(scope="module")
def clips(tmp_path_factory):
    """Two synthetic scenes with detail: boxes that move with a clear stroke at 0.8 s, and lights in the dark."""
    folder, rng = tmp_path_factory.mktemp("carry"), np.random.default_rng(3)
    wall = np.repeat(np.repeat(rng.integers(60, 120, (48, 27), dtype=np.uint8), 8, 0), 8, 1)
    body = np.repeat(np.repeat(rng.integers(150, 250, (12, 6), dtype=np.uint8), 10, 0), 10, 1)
    out = {}
    for name in ("dance", "light"):
        frames = []
        for k in range(60):
            t = k / FPS
            if name == "dance":
                f = wall.copy()
                x = int(20 + 25 * t + 70 / (1 + np.exp(-(t - 0.8) * 22)))
                f[120:240, x:x + 60] = body
            else:
                f = np.full((384, 216), 8, np.uint8)
                for n in range(9):
                    y, x = 30 + 38 * n, 20 + (n * 47) % 150
                    f[y:y + 14, x:x + 26] = 230
            frames.append(f)
        path = folder / f"{name}.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", "216x384", "-r", str(FPS),
                        "-i", "-", "-c:v", "libx264", "-qp", "4", "-pix_fmt", "yuv420p", str(path)],
                       input=np.stack(frames).tobytes(), check=True)
        out[name] = path
    return out


def _render(source, chain, target, seconds=2.4):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(source), "-t", str(seconds), "-vf", ",".join([f"fps={FPS}", *chain]),
                    "-c:v", "libx264", "-qp", "0", "-pix_fmt", "yuv420p", str(target)], check=True)
    return target


def test_out_of_the_blur_on_screen(clips, tmp_path):
    eff = {"kind": "blur_to_sharp", "sigma": 26.0, "from_s": 0.0, "sharp_s": 1.8}
    part = _render(clips["dance"], sampling.lens(eff, FPS, 58, 216), tmp_path / "a.mp4")
    out = sampling.verify_part(eff, part, clips["dance"], 0.0, 56, FPS)
    assert out["verified"] is True and out["sharpness_in_blur"] < 0.5 < 0.9 < out["sharpness_at_end"]
    plain = _render(clips["dance"], [], tmp_path / "b.mp4")
    assert sampling.verify_part(eff, plain, clips["dance"], 0.0, 56, FPS)["verified"] is False


def test_the_echo_shows_and_the_stroke_stays_on_its_accent(clips, tmp_path):
    eff = _carry("motion_echo", [Shot(0, 0, 1.0), Shot(0, 0, 2.4), Shot(1, 0, 1.0)], turn=1.0, points=(1.8,))[0][1]
    part = _render(clips["dance"], sampling.filters(eff, FPS, 58, 216, 384), tmp_path / "a.mp4")
    a, b = (vision.frames(p, 0.0, 56, FPS, 216, 384) for p in (part, clips["dance"]))
    change = [float(np.abs(x.astype(int) - y.astype(int)).mean()) for x, y in zip(a, b)]
    start = round(eff["from_s"] * FPS)
    assert max(change[:start]) < 0.5 and max(change[start + 6:start + 16]) > 1.0
    assert sync_plan.measure(part, [0.8], [0.0, 2.4])["within_one_frame"] == 1
    whole = {"kind": "motion_echo", "lag": 3, "weights": [9, 4, 3, 2], "from_s": 0.0, "swell_s": 0.33}
    full = _render(clips["dance"], sampling.filters(whole, FPS, 58, 216, 384), tmp_path / "b.mp4")
    assert sampling.verify_part(whole, full, clips["dance"], 0.0, 56, FPS)["verified"] is True
    plain = _render(clips["dance"], [], tmp_path / "c.mp4")
    assert sampling.verify_part(whole, plain, clips["dance"], 0.0, 56, FPS)["verified"] is False


def test_the_second_picture_shines_through_and_goes_again(clips, tmp_path):
    eff = {"kind": "double_exposure", "partner": 1, "partner_offset": 0.0, "opacity": sampling.DOUBLE_OPACITY, "length_s": 2.3}
    extra, prep, join = sampling.second_exposure(eff, clips["light"], FPS, 216, 384, [])
    part = tmp_path / "a.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(clips["dance"]), *extra, "-filter_complex",
                    f"[0:v]fps={FPS},setsar=1,format=gbrp[a];[1:v]{prep}[b];[a][b]{join}", "-t", "2.3",
                    "-c:v", "libx264", "-qp", "0", "-pix_fmt", "yuv420p", str(part)], check=True)
    out = sampling.verify_part(eff, part, clips["dance"], 0.0, 54, FPS, clips["light"])
    assert out["verified"] is True
    a, b = (vision.frames(p, 0.0, 54, FPS, 216, 384) for p in (part, clips["dance"]))
    change = [float(np.abs(x.astype(int) - y.astype(int)).mean()) for x, y in zip(a, b)]
    assert change[0] < 3 and change[27] > 4 and change[-1] < 3                    # comes and goes, no jump at the cuts
    plain = _render(clips["dance"], [], tmp_path / "b.mp4")
    assert sampling.verify_part(eff, plain, clips["dance"], 0.0, 54, FPS, clips["light"])["verified"] is False
