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
    assert set(programme.theme_candidates(d)) == {"grace_grit", "street_sports"}
    # BLUR CLUB (owner, 23 Dec) is on demand only: the 60/40 rotation stays as it is
    assert set(directors.get(d)["themes"]) == {"grace_grit", "street_sports", "blur_club"}
    assert directors.get("visual_sampling")["themes"]["grace_grit"]["rotation"] == "on"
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


def test_combined_grammar_330():
    from carlecool import director_scoring
    d = "diamond_visuals"
    doc = directors.get(d)
    assert doc["version"] == doc["v3"]["version"] == direction.version(d) == "3.5.0"
    worlds = doc["v2"]["bildwelten"]
    assert set(worlds) == {"street_editorial", "night_haze", "mono_graphic", "contrast",
                           "urban_raw", "cover_pastel", "neon_pastel"}   # the last three only for BLUR CLUB
    allowed = {"street_sports": {"street_editorial", "night_haze", "mono_graphic"},
               "grace_grit": {"contrast", "mono_graphic"}}
    for theme, expected in allowed.items():
        assert set(doc["themes"][theme]["bildwelten"]) == expected
        history, seen = [], set()
        for i in range(12):
            world = direction.choose_bildwelt(d, theme, history, str(i))
            seen.add(world)
            history.append({"director": d, "bildwelt": world, "trigger": "schedule"})
        assert seen <= expected
        plans = [direction.reel_plan(d, theme, [], str(i)) for i in range(40)]
        assert {p["bildwelt"] for p in plans} == expected
        for plan in plans:
            mono = plan["bildwelt"] == "mono_graphic"
            assert plan["look"]["bw_share"] == (1.0 if mono else 0.0)
            assert any("colorbalance" in f for f in plan["grade"]) is not mono  # B/W is never tinted
    prompts = director_scoring.REFERENCE_PROMPTS[d]
    assert set(prompts) == set(worlds) and all(prompts.values())
    assert sum(doc["v2"]["scoring"].values()) == 100
    assert "whip_pan" not in doc["v2"]["transitions"]["allowed"]
    assert not {"collage", "recursive_zoom"} & set(doc["v3"]["editing_grammar"]["techniques"])
