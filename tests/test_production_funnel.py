"""Audit 13 Dec: one production funnel per Reel, from the catalogue to the owner's verdict."""
import json

import reel_source
from carlecool import decisions, funnel, library, reel_delivery


def test_production_stages_are_saved_with_the_run(tmp_path, monkeypatch):
    monkeypatch.setattr(funnel, "PATH", tmp_path / "source-funnel.json")
    monkeypatch.setenv("GITHUB_RUN_ID", "4711")
    funnel.reset()
    funnel.META["force"] = True
    funnel.note("coverr", "raw_hits", 5)
    funnel.production(catalogued=1017, reachable=242, on_theme=12, downloaded=14, accepted=9)
    funnel.production(rendered=7, screen_time={"a": 3.4, "b": 1.7}, skipped=None)
    funnel.save("reel")
    run = json.loads(funnel.PATH.read_text())["runs"][-1]
    assert run["production"]["catalogued"] == 1017 and run["production"]["rendered"] == 7
    assert "skipped" not in run["production"]
    monkeypatch.setattr(decisions, "load", lambda *a, **k: {"decisions": [{"run_id": 4711, "decision": "discarded"}]})
    report = funnel.production_report()
    assert "1017" in report and "5.1" in report and "discarded" in report
    funnel.reset()
    assert funnel.production_record() == {}


def test_decisions_keep_run_id_and_production_funnel():
    from carlecool.review import encode_issue_data
    payload = {"run_id": 9, "sha256": "a" * 64, "footage_sources": [{"id": "x"}],
               "reel_facts": {"production_funnel": {"rendered": 1, "screen_time": {"x": 18.0}}}}
    issue = {"number": 3, "state": "closed", "body": "x\n" + encode_issue_data(payload)}
    row = decisions.collect([issue], {3}, lambda n: [])["decisions"][0]
    assert row["run_id"] == 9 and row["production"]["screen_time"] == {"x": 18.0}


def test_library_reserve_explains_more_used_than_eligible(monkeypatch):
    from types import SimpleNamespace
    fresh = [SimpleNamespace(id=f"f{i}") for i in range(3)]
    reserve = [SimpleNamespace(id=f"r{i}") for i in range(5)]
    calls = iter([fresh, reserve])
    monkeypatch.setattr(library, "candidates", lambda *a, **k: next(calls))
    monkeypatch.setattr("carlecool.history.oldest_first", lambda items, used_at: items)
    diag = {}
    got = library.candidates_fresh_first({}, director="lana", theme="t", exclude=set(), locked={"z"},
                                         used_at={}, limit=4, diagnostics=diag)
    assert len(got) == 4 and diag["reserve_locked"] == 1


def test_main_records_every_stage():
    src = reel_source.text()
    for stage in ("catalogued=", "reachable=", "on_theme=", "downloaded=", "accepted=", "rendered=", "screen_time("):
        assert stage in src
    assert "production_funnel=funnel.production_record()" in src


def test_variants_get_their_own_rendered_count_and_screen_time():
    from types import SimpleNamespace
    clips = [SimpleNamespace(id="a"), SimpleNamespace(id="b")]
    details = {"used_sources": [1], "edit_plan": [{"source_index": 1, "duration": 2.5},
                                                  {"source_index": 1, "duration": 1.0}]}
    out = reel_delivery.variant_funnel({"catalogued": 9, "rendered": 2, "screen_time": {"a": 9.0}}, details, clips)
    assert out == {"catalogued": 9, "rendered": 1, "screen_time": {"b": 3.5}}
    assert reel_delivery.variant_funnel(None, details, clips) is None
