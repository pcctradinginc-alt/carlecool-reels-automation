"""Owner, 6 Dec: Reels built around one small scene — few long shots, one anchor figure."""
from carlecool import storytelling, themes
from carlecool.cinematic import Shot, merge_to_count


def test_scene_config_from_theme():
    cfg = storytelling.config({"storytelling": themes.get("lana", None, "hamptons")["storytelling"]})
    assert cfg["max_shots"] == 6 and cfg["anchor"] is True
    assert storytelling.config({})["max_shots"] == 0


def test_fifteen_seconds_become_six_shots():
    cuts = [1.2] + [1.1] * 12
    merged = merge_to_count(cuts, 6, max_len=5.0)
    assert len(merged) == 6 and abs(sum(merged) - sum(cuts)) < 1e-6 and merged[0] == 1.2


def test_anchor_returns_at_a_later_moment():
    board = [Shot(0, 0.0, 2.5), Shot(1, 0.0, 2.5), Shot(2, 0.0, 2.5), Shot(3, 0.0, 3.0), Shot(4, 0.0, 2.5),
             Shot(0, 2.5, 2.0)]
    out, slot = storytelling.anchor_moment(board, [20.0, 8, 8, 8, 8], {0, 5}, payoff_slot=4, payoff_clip=4)
    assert slot == 3 and out[3].source_index == 0 and out[3].source_offset >= 9.0
    assert all(a.source_index != b.source_index for a, b in zip(out, out[1:]))
    # too short for a different moment: unchanged
    same, none = storytelling.anchor_moment(board, [6.0, 8, 8, 8, 8], {0, 5}, payoff_slot=4, payoff_clip=4)
    assert none is None and same == board


def test_anchor_needs_a_figure():
    board = [Shot(0, 0.0, 2.5), Shot(1, 0.0, 2.5), Shot(2, 0.0, 2.5), Shot(3, 0.0, 3.0), Shot(4, 0.0, 2.5),
             Shot(0, 2.5, 2.0)]
    durations = [20.0, 8, 8, 8, 8]
    _, slot = storytelling.anchor_moment(board, durations, {0, 5}, 4, 4, emotion=[0.10, 0.22, 0.23, 0.24, 0.25])
    assert slot is None  # a landscape opener does not return as the "figure"
    _, slot = storytelling.anchor_moment(board, durations, {0, 5}, 4, 4, emotion=[0.26, 0.22, 0.23, 0.24, 0.25])
    assert slot == 3


def test_new_filter_gaps_from_the_hamptons_run():
    from carlecool import nara
    from carlecool.archives import PRELINGER_EXCLUDE, _blocked
    from carlecool.stylegate import blocked_words
    from carlecool.video import Video
    assert nara._blocked_title("OFF-DUTY RECREATION")
    assert nara._blocked_title("Photo Op Week 1-7 October 1990 Tape #3")
    assert _blocked("clark family home movies tommy and r.b. wrestle at the beach", PRELINGER_EXCLUDE)
    assert blocked_words(Video("x", "coverr", title="Holding hands and running"))
