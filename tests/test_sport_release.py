"""Sport-specific prompts and accent sequencing without stock or network access."""
from carlecool import coherence, direction
from carlecool.cinematic import Shot


def test_sport_prompts():
    assert not direction.validate("sport")
    for theme, token in (("soccer", "goalkeeper"), ("basketball", "hardwood"),
                         ("running", "sprinter"), ("american_football", "ball carrier")):
        plan = direction.reel_plan("sport", theme, [], "test")
        assert plan["look"]["sport_release"]
        assert token in " ".join(plan["wanted"])
        assert "hardwood" not in " ".join(plan["wanted"]) or theme == "basketball"


def test_release_requires_scale_change_and_motion():
    detail = {"shot_size": "detail", "motion": 1}
    wide = {"shot_size": "wide", "motion": 9}
    assert coherence._sport_release(detail, wide) > 0
    for other in (None, {}, {"shot_size": "wide"}, dict(wide, motion=1),
                  dict(wide, shot_size="close"), dict(wide, shot_size=None)):
        assert not coherence._sport_release(detail, other)
    assert not coherence._sport_release(wide, detail)


def test_release_on_accent_keeps_bookends_and_timing():
    board = [Shot(i, 0, 1 + i / 10) for i in range(4)]
    dna = [None, {"shot_size": "wide", "motion": 9},
           {"shot_size": "close", "motion": 1}, None]

    def order(accents, **options):
        out, _ = coherence.sequence(board, [0, 2, 1, 0], dna, [4] * 4, {0, 3},
                                    accents=accents, **options)
        assert [s.duration for s in out] == [s.duration for s in board]
        return [s.source_index for s in out]

    assert order({2}) == order(set(), sport_release=True) == [0, 1, 2, 3]
    assert order({2}, sport_release=True) == [0, 2, 1, 3]


def test_training_world_is_consistent_for_an_entire_reel():
    for theme in ("running", "basketball"):
        plans = [direction.reel_plan("sport", theme, [], str(i)) for i in range(20)]
        assert {p["bildwelt"] for p in plans} == {"impact", "monochrome"}
        for plan in plans:
            assert plan["look"]["sport_release"]
            if plan["bildwelt"] == "monochrome":
                assert plan["look"]["bw_share"] == 1
                assert plan["look"]["bw_share_range"] is None
                assert not plan["grade"]
            else:
                assert plan["look"]["bw_share_range"] == [0, 0.12]
    for theme in ("soccer", "american_football"):
        assert direction.reel_plan("sport", theme, [], "test")["bildwelt"] == "impact"
