"""Owner, 10 Dec quality plan: repetition, critic calibration per part, phrase cuts."""
import base64

import numpy as np

from carlecool import calibration, coherence, critic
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
    good = [{"issue": i, "decision": "published", "plan": {"fresh": 0.9, "coherence": 0.4}} for i in range(15)]
    bad = [{"issue": 100 + i, "decision": "discarded", "plan": {"fresh": 0.5, "coherence": 0.6}} for i in range(10)]
    out = calibration.plan_calibration({"decisions": good + bad}, {"verdicts": []})
    assert out["fresh"]["status"] == "predictive" and out["fresh"]["multiplier"] > 1
    assert out["coherence"]["status"] == "inverted" and out["coherence"]["multiplier"] < 1
    assert out["quality"]["status"] == "insufficient"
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
