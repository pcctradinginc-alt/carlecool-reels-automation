from datetime import date
import json
from carlecool import human_moments as hm, dvids

def test_clearance_fails_closed(tmp_path):
    p = tmp_path / "manifest.json"
    assert hm.clearance("dvids-family-42", path=p) is None
    row = dict(commercial_music_promotion=True, all_identifiable_people_cleared=True,
               guardian_permission_verified=True, no_endorsement_or_insignia=True,
               reviewed_documentary_segment=True, clearance_ref="private-release-42",
               expires="2027-01-01", start_s=12.0)
    p.write_text(json.dumps({"version": 1, "assets": {"dvids-family-42": row}}))
    assert hm.clearance("dvids-family-42", today=date(2026,12,1), path=p)
    assert hm.clearance("dvids-family-42", today=date(2027,1,2), path=p) is None
    row["guardian_permission_verified"] = False
    p.write_text(json.dumps({"version": 1, "assets": {"dvids-family-42": row}}))
    assert hm.clearance("dvids-family-42", today=date(2026,12,1), path=p) is None

def test_family_exception_narrow():
    allow = ("soldier", "military")
    title = "Soldier welcomes daughter at homecoming"
    assert not dvids.title_ok(title, allow=allow)
    assert dvids.title_ok(title, allow=allow, cleared_family=True)
    assert not dvids.title_ok("School homecoming dance", allow=allow, cleared_family=True)
    assert not dvids.title_ok("Soldier combat homecoming", allow=allow, cleared_family=True)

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

def test_missing_family_clearance_blocks_publish(monkeypatch, tmp_path):
    import pytest
    from carlecool.approve import validate_footage_rights
    monkeypatch.setattr(hm, "PATH", tmp_path / "missing.json")
    with pytest.raises(RuntimeError, match="clearance"):
        validate_footage_rights({"footage_sources": [{"provider": "dvids", "id": "dvids-family-42"}],
                                 "caption": "DVIDS does not imply or constitute DoW endorsement"})

def test_emotional_report_excludes_unknown_history():
    from carlecool.performance import _model_for
    rows = [{"relative": 1.5, "facts": {"payoff": {"clip": 0, "score": .3}}},
            {"relative": 1., "facts": {"payoff": None}},
            {"relative": .5, "facts": {}}]
    groups = _model_for(rows)["report"]["emotional_payoff"]
    assert groups["present"]["n"] == groups["absent"]["n"] == 1
    assert not groups["present"]["enough"]
