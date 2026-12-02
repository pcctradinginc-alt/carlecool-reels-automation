import pytest
from carlecool.blind_evaluation import summarize


def test_blinded_votes_are_not_fabricated_and_require_independent_songs():
    assert summarize([])["status"] == "insufficient_or_inconclusive"
    votes = [{"track_id": str(i), "choice": "B", "blind_key": {"A": "old", "B": "new"}}
             for i in range(12)]
    assert summarize(votes)["status"] == "new_preferred"
    assert summarize(votes[:5])["status"] == "insufficient_or_inconclusive"
    with pytest.raises(ValueError):
        summarize(votes + votes[:1])
