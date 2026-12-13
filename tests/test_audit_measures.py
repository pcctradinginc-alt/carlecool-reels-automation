"""Audit, 13 Dec: placeholder zeros and copied variant facts must not mislead the learning."""
import inspect

from carlecool import main, performance


def test_instagram_completion_zero_is_missing_not_zero():
    m = {"views": 100, "completionRate": 0, "likes": 5}
    assert "completion" not in performance.components(m, "instagram")
    assert performance.components(m, "tiktok")["completion"] == 0
    assert performance.components(dict(m, completionRate=40), "instagram")["completion"] == 0.4


def test_trend_variant_reports_its_own_payoff():
    src = inspect.getsource(main.edit_facts)
    assert '"payoff": details.get("payoff")' in src
    assert "edit_facts(details, selected" in inspect.getsource(main.write_trend_variant)
