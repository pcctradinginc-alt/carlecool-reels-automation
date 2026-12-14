"""Production readiness of 14 Dec 2026 (run 49255458811 failed with three themes)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from carlecool import curation, direction, history, main, material, production_journal, programme, theme_gate


def test_the_render_step_has_the_token_for_the_journal():
    wf = Path(".github/workflows/daily-reel.yml").read_text(encoding="utf-8")
    step = wf.split("- name: Render one Reel")[1].split("- name:")[0]
    assert "GH_TOKEN: ${{ github.token }}" in step


def test_manual_tests_lock_their_clips_only_briefly():
    now = datetime(2026, 12, 14, 12, tzinfo=timezone.utc)
    at = (now - timedelta(days=4)).isoformat()
    previews = [{"at": at, "video_ids": ["a"], "trigger": "workflow_dispatch", "run_id": 1},
                {"at": at, "video_ids": ["b"], "slot": "2026-12-10-1"}]
    assert history.locked_video_ids(previews, now=now) == {"b"}


def test_locked_clips_stay_as_reserve_behind_fresh_ones():
    src = Path("carlecool/main.py").read_text(encoding="utf-8")
    assert "candidates = fresh + oldest_first([v for v in candidates if v.id in long_memory], used_at)" in src
    assert "if len(fresh) >= 16:" not in src


def test_real_motorsport_titles_belong_to_the_theme():
    rule = theme_gate.topic_rule("dexter_navy", "motorsport")
    for title in ("Autos de la Formula 4 NG en los boxes del Gálvez", "Alain Prost, 1990 USA GP Phoenix",
                  "Michael Schumacher Benetton 1994"):
        assert theme_gate.topic_reason(title, "", rule) is None, title
    for title in ("Couple leaning against a car", "Moving boxes in the office", "Political rally"):
        assert theme_gate.topic_reason(title, "", rule), title


def test_a_titled_on_theme_clip_is_not_dropped_for_one_search_phrase(monkeypatch):
    monkeypatch.setattr(theme_gate, "TOPIC", theme_gate.topic_rule("dexter_navy", "motorsport"))
    assert curation._title_on_theme(SimpleNamespace(title="go-kart track, kart racing", query="formula racing"))
    assert not curation._title_on_theme(SimpleNamespace(title="Couple playing a board game", query="race car"))
    assert curation._theme_implied("an empty landscape without people")
    assert not curation._theme_implied("a sterile white studio product shot")


def test_the_theme_choice_only_takes_producible_themes(monkeypatch):
    names = programme.theme_candidates("dexter_navy")
    pick = programme.choose_theme("dexter_navy", [], "k", producible=[names[-1]])
    assert pick == names[-1]
    monkeypatch.setattr(material, "library_count", lambda d, t, l, data=None: 20 if t == names[1] else 0)
    monkeypatch.setattr(material, "pixabay_count", lambda d, t, l, session=None: 3)
    ok, found = material.feasible_themes("dexter_navy", names, set(), data={})
    assert ok == [names[1]] and found[names[1]]["total"] == 23
    monkeypatch.setattr(material, "library_count", lambda d, t, l, data=None: 0)
    monkeypatch.setattr(material, "pixabay_count", lambda d, t, l, session=None: {names[0]: 5}.get(t, 2))
    ok, _ = material.feasible_themes("dexter_navy", names, set(), data={})
    assert ok == [names[0]]  # none reaches the minimum: the theme with the most material


def test_quota_misses_are_deviations_not_stops():
    plan = direction.reel_plan("woodkid", None, [], "t")
    details = {"edit_plan": [{"source_index": i, "duration": 2.8} for i in range(6)],
               "shot_look": [{"slowmo": False} for _ in range(6)]}
    sel = [SimpleNamespace(source="pixabay") for _ in range(6)]
    rep = direction.compliance(plan, details, sel, [None] * 6)
    assert rep["slowmo_ok"] is False
    assert any("slowmo" in x for x in rep["quota_deviations"])
    assert not any("slowmo" in x for x in direction.hard_failures(rep))


def test_quota_drops_never_go_below_the_quality_minimum():
    src = Path("carlecool/main.py").read_text(encoding="utf-8")
    assert "quota_floor = max(keep_min, needed_distinct(planned_shots, reel_length) + 1)" in src
    assert main.needed_distinct(12, 18.0) == 5


def test_each_attempt_is_journalled_separately(monkeypatch):
    store = {"record": {"run_id": 7, "status": "RESERVED", "decisions": {}}}
    monkeypatch.setattr(production_journal, "read", lambda d: (store["record"], "sha"))
    monkeypatch.setattr(production_journal, "write", lambda d, r, s, message=None: store.update(record=r))
    production_journal.note("2026-12-14-2", 7, attempt=1, theme="motorsport", song="a")
    production_journal.note("2026-12-14-2", 7, attempt=1, outcome="failed: too few clips")
    production_journal.note("2026-12-14-2", 7, attempt=2, theme="new_york")
    dec = store["record"]["decisions"]
    assert dec["theme"] == "new_york" and "song" not in dec  # the failed attempt's song does not leak
    assert dec["attempts"]["1"] == {"theme": "motorsport", "song": "a", "outcome": "failed: too few clips"}
    assert dec["attempts"]["2"] == {"theme": "new_york"}


def test_shortage_first_shortens_the_same_theme_then_switches(monkeypatch, tmp_path):
    for k in ("CARLECOOL_THEME", "CARLECOOL_LENGTH", "CARLECOOL_THEME_PINNED", "CARLECOOL_THEME_EXCLUDE"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(main, "LAST_DIRECTOR", "dexter_navy")
    monkeypatch.setattr(main, "LAST_THEME", "motorsport")
    assert main.retry_same_theme_shorter(Exception("x"))
    import os
    assert os.environ["CARLECOOL_THEME"] == "motorsport" and os.environ["CARLECOOL_LENGTH"] == "short"
    assert not main.retry_same_theme_shorter(Exception("x"))  # once
    assert main.retry_theme_after(Exception("x"))
    assert "CARLECOOL_THEME" not in os.environ and os.environ["CARLECOOL_THEME_EXCLUDE"] == "motorsport"
    monkeypatch.chdir(tmp_path)
    (tmp_path / "output" / "thumbs").mkdir(parents=True)
    (tmp_path / "output" / "stock_00.mp4").write_bytes(b"x")
    (tmp_path / "output" / "thumbs" / "t.jpg").write_bytes(b"x")
    monkeypatch.setattr(main, "ATTEMPT", 1)
    main.reset_attempt()
    assert main.ATTEMPT == 2 and not (tmp_path / "output" / "stock_00.mp4").exists()
    assert (tmp_path / "output" / "thumbs").is_dir() and not any((tmp_path / "output" / "thumbs").iterdir())


def test_a_slot_run_dispatch_is_a_regular_slot():
    wf = Path(".github/workflows/daily-reel.yml").read_text(encoding="utf-8")
    assert "slot_run:" in wf
    assert "EVENT: ${{ inputs.slot_run == true && 'schedule' || github.event_name }}" in wf
    assert "github.event_name == 'schedule' &&" not in wf  # every regular switch also covers slot_run
    assert "[triggers]" in Path("approval-worker/wrangler.toml").read_text(encoding="utf-8")


def test_v2_reels_fetch_enough_clips_and_keep_the_signature_inserts():
    src = Path("carlecool/main.py").read_text(encoding="utf-8")
    assert "stock_limit = max(stock_limit, min(18, planned_shots + 4))" in src
    assert "not _sig_gate.TOPIC" not in src
    assert "scene_out -= set((signature_slots or {}).values())" in src
    assert "off_theme = None if i in signature_idx else _theme_gate.clip_reason(v)" in src
