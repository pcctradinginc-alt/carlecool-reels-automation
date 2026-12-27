"""Owner, 10 Dec quality plan: repetition, critic calibration per part, phrase cuts."""
import base64

import numpy as np

from carlecool import coherence, critic, score_audit
from carlecool.cinematic import plan_cuts_from_beats


def _dna(vec):
    v = np.array(vec, dtype=np.float16)
    return {"embedding": base64.b64encode(v.tobytes()).decode(), "quality": 0.6}


def test_same_motif_is_repetition_only_in_sequence():
    a, b = _dna([1, 0, 0, 0]), _dna([1, 0.05, 0, 0])
    ea, eb = coherence._emb(a), coherence._emb(b)
    plain = coherence.transition(a, b, ea, eb)["semantic"]
    seq = coherence.transition(a, b, ea, eb, repeat_penalty=True)["semantic"]
    assert plain == 1.0 and seq < 0.5


def test_plan_calibration_per_part():
    rows = [{"issue": i, "decision": "published" if i % 2 else "discarded",
             "plan": {"fresh": 0.9 if i % 2 else 0.5, "coherence": 0.4 if i % 2 else 0.6}} for i in range(1, 81)]
    out = score_audit.audit({"decisions": rows}, {"verdicts": []})["reels"]
    assert out["fresh"]["stock"]["status"] == "validated"
    assert out["coherence"]["stock"]["status"] == "misleading"
    assert out["quality"]["stock"]["status"] == "insufficient"
    few = score_audit.audit({"decisions": rows[:25]}, {"verdicts": []})["reels"]
    assert few["fresh"]["stock"]["status"] == "insufficient"
    assert "fresh" in critic.PLAN_WEIGHTS


def test_cuts_turn_with_the_phrase():
    beats = [i * 0.5 for i in range(80)]  # 120 BPM, bars of 2 s, phrases of 8 s
    downs = [i * 2.0 for i in range(20)]
    out = plan_cuts_from_beats(30.0, beats, downs, [0.2] * len(beats), pace="slow")
    t, cuts = 0.0, []
    for d in out[:-1]:
        t += d
        cuts.append(round(t + 1 / 24, 2))
    for phrase in (8.0, 16.0, 24.0):
        assert any(abs(c - phrase) < 0.05 for c in cuts), (phrase, cuts)


def test_archive_bonus_keeps_a_borderline_archive_clip():
    base = [_dna([1, 0.3 * k, 0, 0]) for k in range(5)]
    odd = _dna([0.2, 0.2, 1, 0])
    dna = base + [odd]
    assert 5 in coherence.outliers(dna, set(), keep_min=3)
    assert 5 not in coherence.outliers(dna, set(), keep_min=3, bonus={5: 1.0})


def test_cuts_follow_detected_turning_points():
    beats = [i * 0.5 for i in range(80)]
    downs = [i * 2.0 for i in range(20)]
    out = plan_cuts_from_beats(30.0, beats, downs, [0.2] * len(beats), pace="slow", turns=(10.1, 21.9))
    t, cuts = 0.0, []
    for d in out[:-1]:
        t += d
        cuts.append(round(t + 1 / 24, 2))
    assert any(abs(c - 10.0) < 0.05 for c in cuts) and any(abs(c - 22.0) < 0.05 for c in cuts), cuts


def test_published_is_not_automatically_good(tmp_path, monkeypatch):
    decisions = {"decisions": [{"issue": 1, "decision": "published"}, {"issue": 2, "decision": "published"},
                               {"issue": 3, "decision": "revision"}]}
    verdicts = {"verdicts": [{"issue": 2, "verdict": "rejected"}]}
    rows = {d["issue"]: (lab, w) for d, lab, w in score_audit.labelled(decisions, verdicts)}
    assert rows[1] == (1, 1) and rows[2] == (0, 1) and 3 not in rows


def test_rejection_gives_the_previous_reel_no_bonus():
    # audit, 13 Dec: a reject reason (sync, footage, song part) is no "the last one was better"
    decisions = {"decisions": [{"issue": 1, "decision": "published"}, {"issue": 2, "decision": "published"}]}
    legacy = {"verdicts": [{"issue": 2, "verdict": "worse_than_previous", "previous": 1}]}
    rows = {d["issue"]: (lab, w) for d, lab, w in score_audit.labelled(decisions, legacy)}
    assert rows[1] == (1, 1) and rows[2] == (0, 1)


def test_window_prefers_the_moment():
    from carlecool import shot_analysis as sa
    stats = [{"sharp": 1.0, "motion": 4.0, "luma": 0.45} for _ in range(6)]
    plain = sa.frame_scores(stats, [0.3] * 6)
    moment = sa.frame_scores(stats, [0.3] * 6, [0.0, 0.0, 0.0, 0.05, 0.05, 0.0])
    assert plain[3] == plain[0] and moment[3] > moment[0]


def test_reject_reasons_in_mail_and_learning(monkeypatch):
    from carlecool import approval_links, decisions
    monkeypatch.setenv("APPROVAL_REASON_LINKS", "on")
    links = approval_links.approval_links("https://github.com/o/r/issues/5", {"sha256": "a" * 64}, 7,
                                          base_url="https://w.example.dev", secret="s" * 40)
    assert {"discard-sync", "discard-footage", "discard-theme", "discard-other"} <= set(links)
    monkeypatch.setattr("carlecool.verdicts.load", lambda *a, **k: {"verdicts": [
        {"issue": 1, "reason": "picture_and_sound"}, {"issue": 2, "reason": "footage_or_theme"}]})
    monkeypatch.setattr(decisions, "_favourites", lambda: [])
    clips, _ = decisions.scores({"decisions": [{"issue": 1, "decision": "discarded", "video_ids": ["a"]},
                                               {"issue": 2, "decision": "discarded", "video_ids": ["b"]}]})
    assert clips.get("a", 0) == 0 and clips["b"] == -2


def test_both_platforms_count_more_than_tiktok_only():
    from carlecool import decisions
    t = {1: "tiktok", 2: "both", 3: "instagram"}
    assert decisions.strength(2, t) > decisions.strength(1, t) and decisions.strength(3, t) == 1
