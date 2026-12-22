from carlecool import grace_grit, directors, theme_gate
from carlecool.cinematic import Shot


def test_grace_grit_private_category_and_manual_theme():
    ballet = {"private_scene": True, "consent": True, "shared_ballet": True,
              "theme": "ballet_dance"}
    hiphop = {"private_scene": True, "consent": True, "theme": "hiphop_archive",
              "shared_archive_routes": [["visual_sampling", "hiphop_archive"]]}
    assert grace_grit.group(ballet) == "ballet"
    assert grace_grit.group(hiphop) == "hiphop"
    assert grace_grit.group(dict(hiphop, consent=False)) is None
    assert grace_grit.group(dict(hiphop, theme="basketball_archive")) is None
    assert grace_grit.group(dict(ballet, private_scene=False)) is None
    for director in grace_grit.DIRECTORS:
        cfg = directors.get(director)["themes"]["grace_grit"]
        assert cfg["mix"] == {"ballet": .7, "hiphop": .3}
        assert cfg["rotation"] == "on"
        assert cfg["private_only"] is True
    cfg = directors.get("visual_sampling")["themes"]["grace_grit"]
    assert cfg["rotation"] == "on" and cfg["mix"] == {"ballet": .7, "hiphop": .3}
    rule = theme_gate.topic_rule("visual_sampling", "grace_grit")
    assert theme_gate.topic_reason("Ballet dance – Pointe rehearsal", "", rule) is None
    assert theme_gate.topic_reason("Hip-hop street culture – Rap performance", "", rule) is None
    assert theme_gate.topic_reason("Basketball game", "", rule)


def test_balance_preserves_cut_grid_and_uses_both_worlds():
    board = [Shot(i, 0., 1.) for i in range(10)]
    durations = [3.] * 16
    groups = {i: ("ballet" if i < 10 else "hiphop") for i in range(16)}
    mixed = grace_grit.balance(board, durations, groups, list(range(16)), {0, 9})
    assert [s.duration for s in mixed] == [s.duration for s in board]
    assert mixed[0] == board[0] and mixed[-1] == board[-1]
    result = grace_grit.ratio(mixed, groups)
    assert result["ok"] and result["ballet_share"] == .7 and result["hiphop_share"] == .3
    assert len({s.source_index for s in mixed}) == len(mixed)
    assert not grace_grit.ratio(board, groups)["ok"]
    assert not grace_grit.ratio([{"source_index": 99, "duration": 1}], groups)["ok"]


def test_balance_never_uses_short_or_excluded_clips():
    board = [Shot(i, 0., 2.) for i in range(5)]
    groups = {0:"ballet", 1:"ballet", 2:"ballet", 3:"ballet", 4:"ballet", 5:"hiphop", 6:"hiphop"}
    mixed = grace_grit.balance(board, [3,3,3,3,3,1,3], groups, [0,1,2,3,4,5])
    assert mixed == board  # only eligible hip-hop source is too short


def test_quota_never_empties_a_world():
    groups = {i: ("ballet" if i < 10 else "hiphop") for i in range(14)}
    left = list(range(14))
    for i in [0, 1, 2, 10, 3, 4, 5, 6, 11, 12, 13]:  # order in which the director wants to drop
        if len(left) > 7 and grace_grit.keeps_mix(i, groups, left, 7):
            left.remove(i)
    assert sum(groups[i] == "ballet" for i in left) == 5 and sum(groups[i] == "hiphop" for i in left) == 2
    assert grace_grit.keeps_mix(99, groups, left, 7)  # clips outside both worlds are not protected


def test_rebalance_after_the_loop_swap_reuses_an_unseen_stretch():
    # run 51162360283: three clips per world left, a hip-hop clip opens and closes the loop
    lengths = [1.54, 0.83, 0.8, 1.58, 1.63, 1.58, 1.04]
    order = [5, 0, 4, 1, 3, 2, 5]
    board = [Shot(c, 1.0 if k == 0 else 0.0, d) for k, (c, d) in enumerate(zip(order, lengths))]
    groups = {i: ("ballet" if i < 3 else "hiphop") for i in range(6)}
    durations = [6.0] * 6
    assert not grace_grit.ratio(board, groups)["ok"]
    assert not grace_grit.ratio(grace_grit.balance(board, durations, groups, range(6), {0, 3, 6}), groups)["ok"]
    out = grace_grit.balance(board, durations, groups, range(6), {0, 3, 6}, reuse=True)
    assert grace_grit.ratio(out, groups)["ok"]
    assert [s.duration for s in out] == lengths
    assert all(out[k] == board[k] for k in (0, 3, 6))
    assert all(a.source_index != b.source_index for a, b in zip(out, out[1:]))
    for i, a in enumerate(out):
        assert 0 <= a.source_offset and a.source_offset + a.duration <= durations[a.source_index] + 1e-6
        for b in out[i + 1:]:
            if a != b and a.source_index == b.source_index and {a, b} != {out[0], out[6]}:
                assert a.source_offset + a.duration <= b.source_offset + 1e-6 or b.source_offset + b.duration <= a.source_offset + 1e-6
