from datetime import date
from carlecool import directors, direction, v3, rotation, grace_grit
from carlecool.camera_batch import ROUTES, archive_routes


def test_diamond_replaces_blaze():
    assert directors.get("the_blaze") is None
    assert "the_blaze" not in directors.active()
    assert "diamond_visuals" in directors.active()
    assert direction.validate("diamond_visuals") == []
    assert v3.validate("diamond_visuals") == []
    assert all(s.director != "the_blaze" for s in rotation.plan(date(2026, 12, 22), 90))
    assert any(s.director == "diamond_visuals" for s in rotation.plan(date(2026, 12, 22), 90))
    assert ("diamond_visuals", "grace_grit") in ROUTES
    assert ("diamond_visuals", "grace_grit") in archive_routes("hiphop_archive")
    assert ("diamond_visuals", "street_sports") in archive_routes("basketball_archive")
    assert not any(d == "the_blaze" for d, _ in ROUTES)
    for d in grace_grit.DIRECTORS:
        t = directors.get(d)["themes"]["grace_grit"]
        assert t["private_only"] and t["mix"] == {"ballet": .7, "hiphop": .3}


def test_only_two_themes_and_weighted_rotation():
    from unittest.mock import patch
    from collections import Counter
    from carlecool import programme, theme_gate
    d = "diamond_visuals"
    assert set(directors.get(d)["themes"]) == {"grace_grit", "street_sports"}
    assert directors.get("visual_sampling")["themes"]["grace_grit"]["rotation"] == "off"
    history = []
    with patch.object(programme, "_regular", side_effect=lambda rows: rows), patch("carlecool.verdicts.avoided_for", return_value=set()):
        for i in range(50):
            t = programme.choose_theme(d, history, str(i))
            history.append({"director": d, "theme": t})
        assert Counter(p["theme"] for p in history) == {"grace_grit": 30, "street_sports": 20}
        assert programme.choose_theme(d, history, "fallback", producible=["street_sports"]) == "street_sports"
    rule = theme_gate.topic_rule(d, "street_sports")
    for title in ("Basketball game on a city court", "Skateboarder performing a kickflip", "BMX trick"):
        assert not theme_gate.topic_reason(title, "", rule)
    assert theme_gate.topic_reason("Soccer football match", "", rule)


def test_private_readiness_and_existing_routes():
    from unittest.mock import patch
    from carlecool import material, scene_store
    d = "diamond_visuals"
    index = {}
    for i, t in enumerate(["ballet_dance", "ballet_dance", "hiphop_archive", "hiphop_archive", "basketball_archive"]):
        index["scene-"+str(i)*32] = dict(director="woodkid", theme=t, private_scene=True,
            consent=True, source="upload", licence="owner licensed", dna={"quality": 1},
            title={"ballet_dance": "Ballet rehearsal", "hiphop_archive": "Hip hop performance",
                   "basketball_archive": "Basketball game"}[t],
            shared_ballet=t=="ballet_dance",
            shared_archive_routes=[["visual_sampling", t]] if t!="ballet_dance" else [])
    with patch.object(scene_store, "configured", return_value=True), patch.object(scene_store, "runtime", return_value=(None,None,index)), patch.object(scene_store, "fetch"):
        assert material.grace_grit_count(d, set())["ready"]
        assert not material.grace_grit_count(d, {"scene-"+"2"*32})["ready"]
        for director, theme, expected in [(d,"grace_grit",{0,1,2,3}), ("visual_sampling","grace_grit",{0,1,2,3}), (d,"street_sports",{4})]:
            data = {}
            scene_store.hydrate(data, director, theme, set(), set(), set(), 10)
            assert {int(cid[-1]) for cid in data["clips"]} == expected
