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
        assert cfg["rotation"] == ("on" if director == "diamond_visuals" else "off")
        assert cfg["private_only"] is True
    cfg = directors.get("visual_sampling")["themes"]["grace_grit"]
    assert cfg["rotation"] == "off" and cfg["mix"] == {"ballet": .7, "hiphop": .3}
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
