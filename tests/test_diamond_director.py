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
    assert ("diamond_visuals", "ballet_dance") in ROUTES
    assert ("diamond_visuals", "hiphop_archive") in archive_routes("hiphop_archive")
    assert ("diamond_visuals", "basketball_archive") in archive_routes("basketball_archive")
    assert not any(d == "the_blaze" for d, _ in ROUTES)
    for d in grace_grit.DIRECTORS:
        t = directors.get(d)["themes"]["grace_grit"]
        assert t["private_only"] and t["mix"] == {"ballet": .7, "hiphop": .3}

