"""No repeated pictures: within a Reel (storyboard + near-duplicates) and across Reels."""
from collections import Counter
import random
import subprocess

import pytest

from carlecool import dedupe, look
from carlecool.cinematic import Shot, build_storyboard
from carlecool.direction import choose_ending


@pytest.mark.parametrize("shots,clips", [(17, 17), (17, 15), (13, 15), (15, 11)])
def test_no_clip_repeats_while_another_is_unused(shots, clips):
    for seed in range(30):
        board = build_storyboard([1.6] * shots, [8.0] * clips, seed=str(seed))
        uses = Counter(s.source_index for s in board[:-1])  # last shot = loop seam (same clip)
        if len(uses) < clips:
            assert max(uses.values()) == 1
        else:
            assert max(uses.values()) <= -(-(shots - 1) // clips)
        assert all(a.source_index != b.source_index for a, b in zip(board, board[1:]))


def _board(*clips):
    return [Shot(k, 1.0, 2.0) for k in clips]


def _clips(board):
    return [s.source_index for s in board]


def _doubled(board):
    return [i for i, (a, b) in enumerate(zip(board, board[1:])) if a.source_index == b.source_index]


# The last slot holds the opening clip (for the loop). The chosen ending changes places with it.
@pytest.mark.parametrize("best,why", [(1, "next to the opening"), (4, "second to last, before the loop seal")])
def test_the_ending_never_puts_the_opening_clip_next_to_itself(best, why):
    board, fit = _board(0, 1, 2, 3, 4, 0), {k: .5 for k in range(5)} | {best: .9, 3: .7}
    out, ending = choose_ending(board, fit, [9.0] * 5, {0})
    assert ending == 3 and _clips(out) == [0, 1, 2, 0, 4, 3], why           # the next best ending instead
    assert [s.duration for s in out] == [s.duration for s in board]
    sealed, ok = look.seal_loop(out, [9.0] * 5)
    assert ok and not _doubled(sealed)


def test_a_clip_inside_the_reel_is_not_doubled_by_the_ending_either():
    # run 52585204439: few clips, the opening clip is seen once more in the middle
    board = _board(0, 1, 2, 0, 3, 1, 2, 0)
    out, ending = choose_ending(board, {1: .2, 2: .9, 3: .8, 0: .1}, [9.0] * 4, {0})
    assert ending == 1 and _clips(out) == [0, 1, 2, 0, 3, 0, 2, 1]         # the only place the opening clip may go to


def test_without_a_possible_ending_the_edit_stays_as_it_is():
    board = _board(0, 1, 2, 0)
    assert choose_ending(board, {1: .9, 2: .8}, [9.0] * 3, {0}) == (board, None)
    # the ending that is there already is better than every one that may move
    board = _board(0, 1, 2, 3, 4, 0)
    assert choose_ending(board, {0: .8, 1: .9, 2: .5, 3: .4}, [9.0] * 5, {0}) == (board, 0)


def test_a_clip_that_is_too_short_for_the_other_slot_does_not_stop_the_search():
    board = [*_board(0, 1, 2), Shot(3, 0.0, 4.0), *_board(4, 0)]
    out, ending = choose_ending(board, {3: .9, 2: .7}, [3.0, 9.0, 9.0, 9.0, 9.0], {0})    # clip 0 cannot fill 4 s
    assert ending == 2 and _clips(out) == [0, 1, 0, 3, 4, 2]


def test_an_edit_that_already_repeats_a_clip_still_gets_its_ending():
    board = _board(0, 1, 1, 2, 3, 4, 0)
    out, ending = choose_ending(board, {2: .9}, [9.0] * 5, {0})
    assert ending == 2 and _doubled(out) == _doubled(board) == [1]


def test_no_clip_stands_next_to_itself_in_any_finished_order():
    rng, changed = random.Random(7), 0
    for seed in range(1500):
        clips = rng.randint(4, 12)
        lengths = [rng.uniform(4, 14) for _ in range(clips)]
        board = build_storyboard([rng.uniform(.9, 3.5) for _ in range(rng.randint(5, 12))], lengths, seed=str(seed))
        if _doubled(board):
            continue
        locked = {0, rng.randrange(1, len(board) - 1)}
        out, ending = choose_ending(board, {k: rng.random() for k in range(clips)}, lengths, locked)
        sealed, _ = look.seal_loop(out, lengths)
        assert not _doubled(out) and not _doubled(sealed), (seed, _clips(board), _clips(out), _clips(sealed))
        assert all(out[i] == board[i] for i in locked) and (ending is None or _clips(out)[-1] == ending)
        changed += out != board
    assert changed > 700                                   # the ending is still chosen, not simply switched off


def _clip(path, src):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", src, "-t", "3",
                    "-pix_fmt", "yuv420p", str(path)], check=True)
    return path


def test_same_picture_with_a_different_id_is_detected(tmp_path):
    a = _clip(tmp_path / "a.mp4", "testsrc2=s=320x568:r=24")
    regraded = tmp_path / "b.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(a), "-vf", "eq=saturation=0.6:brightness=0.03",
                    str(regraded)], check=True)
    other = _clip(tmp_path / "c.mp4", "mandelbrot=s=320x568:r=24")
    lib = dedupe.Library()
    lib.clip = None  # hash path only (no model in unit tests)
    twin, sig = lib.duplicate_of(a)
    assert twin is None
    lib.add("A", sig)
    assert lib.duplicate_of(regraded)[0] == "A"
    assert lib.duplicate_of(other)[0] is None


def test_unreadable_clip_is_never_called_a_duplicate(tmp_path):
    bad = tmp_path / "x.mp4"
    bad.write_bytes(b"not a video")
    assert dedupe.signature(bad) is None
    assert not dedupe.same_picture(None, dedupe.Signature([0, 0, 0]))



def test_strongest_clip_opens_and_can_close_the_loop():
    from carlecool.look import strongest_opening
    pool = [0, 1, 2, 3]                      # cover-ranking order
    motion = [1.0, 9.0, 8.0, 0.5]
    dims = [(1920, 1080), (3840, 2160), (1280, 720), (1080, 1920)]
    durations = [12.0, 15.0, 9.0, 20.0]
    assert strongest_opening(pool, motion, dims, durations) == 1   # lively + sharp
    durations[1] = 3.0                                              # too short to seal the loop
    assert strongest_opening(pool, motion, dims, durations) == 0   # best cover match, still lively
    assert strongest_opening([], motion, dims, durations) is None


def test_at_most_two_clips_per_motif_and_opening_must_fit_the_style():
    from carlecool.reel_footage import MAX_PER_MOTIF, motif_of
    from carlecool.video import Video
    from carlecool.look import strongest_opening
    assert MAX_PER_MOTIF == 2
    assert motif_of(Video("a", "coverr", query="Sailboat ")) == "sailboat"
    assert motif_of(Video("b", "owned", query="x")) == ""
    # Reel #46: a lively, sharp speedboat (index 0) with the worst style fit must not open
    pool, motion = [0, 1, 2, 3, 4, 5], [0.9, 0.3, 0.3, 0.2, 0.2, 0.1]
    dims, durations = [(1080, 1920)] * 6, [10.0] * 6
    fit = {0: -0.05, 1: 0.30, 2: 0.25, 3: 0.10, 4: 0.05, 5: 0.0}
    assert strongest_opening(pool, motion, dims, durations, style_fit=fit) in (1, 2)
