from collections import Counter
from unittest.mock import patch
from carlecool import directors, programme, direction, v3


def test_six_profiles_partition_sixteen_worlds():
    expected = {"dexter_navy": 3, "woodkid": 3, "anthony_mandler": 3,
                "diamond_visuals": 2, "sport": 2, "visual_sampling": 3}
    assert {d: len(directors.theme_groups(d)) for d in expected} == expected
    for d, n in expected.items():
        assert direction.validate(d) == [], d
        assert v3.validate(d) == [], d
        motifs = [t for group in directors.theme_groups(d).values() for t in group["motifs"]]
        assert Counter(motifs) == Counter(programme.theme_candidates(d))
        assert "×" in directors.get(d)["label"]


def test_world_rotation_keeps_leaf_id_and_balances_groups():
    with patch.object(programme, "_regular", side_effect=lambda rows: rows), patch("carlecool.verdicts.avoided_for", return_value=set()):
        for d in ["dexter_navy", "woodkid", "anthony_mandler", "sport", "visual_sampling"]:
            history = []
            groups = directors.theme_groups(d)
            for i in range(len(groups) * 12):
                t = programme.choose_theme(d, history, str(i))
                assert t in directors.get(d)["themes"]
                history.append({"director": d, "theme": t})
            counts = Counter(directors.theme_group(d, p["theme"])["id"] for p in history)
            assert counts == {key: 12 for key in groups}, (d, counts)
            for key, group in groups.items():
                t = programme.choose_theme(d, history, "manual", requested_group=key)
                assert t in group["motifs"]
            leaf = programme.theme_candidates(d)[-1]
            assert programme.choose_theme(d, history, "fallback", producible=[leaf]) == leaf


def test_previous_motif_ids_and_private_mix_preserved():
    assert directors.theme_group("woodkid", "ballet_dance")["id"] == "ballet_elegance"
    assert directors.get("woodkid")["themes"]["ballet_dance"]["weight"] == 3
    for d in ("diamond_visuals", "visual_sampling"):
        assert directors.get(d)["themes"]["grace_grit"]["rotation"] == "on"
        assert directors.get(d)["themes"]["grace_grit"]["private_only"]
        assert directors.get(d)["themes"]["grace_grit"]["mix"] == {"ballet": .7, "hiphop": .3}
    assert directors.get("diamond_visuals")["themes"]["grace_grit"]["weight"] == 3
    assert directors.get("diamond_visuals")["themes"]["street_sports"]["weight"] == 2
