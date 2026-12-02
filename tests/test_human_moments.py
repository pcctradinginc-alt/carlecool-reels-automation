from carlecool import human_moments as hm, dvids

def test_family_exception_narrow():
    allow = ("soldier", "military")
    title = "Soldier welcomes daughter at homecoming"
    assert not dvids.title_ok(title, allow=allow)
    assert dvids.title_ok(title, allow=allow, family_reunion=True)
    assert not dvids.title_ok("School homecoming dance", allow=allow, family_reunion=True)
    assert not dvids.title_ok("Soldier combat homecoming", allow=allow, family_reunion=True)

def test_temporal_window_rejects_isolated_peak():
    assert hm.event_window(20, lambda t: 0.9 if 9 < t < 10 else -0.1)[0] is None
    assert hm.event_window(9, lambda t: .2)[0] == 0
    assert hm.event_window(8, lambda t: .2)[0] is None

def test_private_storage(monkeypatch):
    monkeypatch.delenv("MASTER_S3_BUCKET", raising=False)
    assert not hm.private_master_ready()
    monkeypatch.setenv("MASTER_S3_BUCKET", "private")
    monkeypatch.setenv("CARLECOOL_MASTER_STORE", "actions-cache")
    assert not hm.private_master_ready()
    monkeypatch.delenv("CARLECOOL_MASTER_STORE")
    assert hm.private_master_ready()

def test_payoff_respects_locked_signature_slot():
    from carlecool.storytelling import place_payoff
    from carlecool.cinematic import Shot
    board = [Shot(i, 0, 1.5) for i in range(5)]
    out, picked = place_payoff(board, 2, [.1, .2, .15, .5, .2], [9.] * 5, {0, 2, 4})
    assert picked is None and out == board

def test_family_clip_uses_standard_dvids_caption_check():
    import pytest
    from carlecool.approve import validate_footage_rights
    approval = {"footage_sources": [{"provider": "dvids", "id": "dvids-family-42"}],
                "caption": "DVIDS does not imply or constitute DoW endorsement"}
    validate_footage_rights(approval)
    with pytest.raises(RuntimeError, match="DVIDS credit"):
        validate_footage_rights(dict(approval, caption="DVIDS"))


def test_emotional_report_excludes_unknown_history():
    from carlecool.performance import _model_for
    rows = [{"relative": 1.5, "facts": {"payoff": {"clip": 0, "score": .3}}},
            {"relative": 1., "facts": {"payoff": None}},
            {"relative": .5, "facts": {}}]
    groups = _model_for(rows)["report"]["emotional_payoff"]
    assert groups["present"]["n"] == groups["absent"]["n"] == 1
    assert not groups["present"]["enough"]
