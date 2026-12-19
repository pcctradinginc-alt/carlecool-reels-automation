"""Production readiness of 14 Dec 2026 (run 49255458811 failed with three themes)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from carlecool import curation, direction, history, main, material, production_journal, programme, theme_gate


def test_the_render_step_has_the_token_for_the_journal():
    wf = Path(".github/workflows/daily-reel.yml").read_text(encoding="utf-8")
    step = wf.split("- name: Render one Reel")[1].split("- name:")[0]
    assert "GH_TOKEN: ${{ github.token }}" in step


def test_manual_tests_lock_their_clips_for_ten_days_too():
    # owner, 19 Dec: every used clip is locked for 10 days, test productions included
    now = datetime(2026, 12, 14, 12, tzinfo=timezone.utc)
    at = (now - timedelta(days=4)).isoformat()
    old = (now - timedelta(days=11)).isoformat()
    previews = [{"at": at, "video_ids": ["a"], "trigger": "workflow_dispatch", "run_id": 1},
                {"at": at, "video_ids": ["b"], "slot": "2026-12-10-1"},
                {"at": old, "video_ids": ["c"], "trigger": "workflow_dispatch", "run_id": 2}]
    assert history.locked_video_ids(previews, now=now) == {"a", "b"}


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


def test_success_rate_per_director_and_theme():
    from carlecool import kpi
    recs = [{"director": "woodkid", "status": "EMAIL_SENT",
             "decisions": {"attempt": 2, "attempts": {"1": {"theme": "ocean", "outcome": "failed: x"},
                                                     "2": {"theme": "athletics"}}}},
            {"director": "woodkid", "status": "FAILED", "decisions": {"attempt": 1, "attempts": {"1": {"theme": "ocean"}}}},
            {"director": "the_blaze", "status": "EMAIL_SENT", "decisions": {"theme": "summer_gathering"}}]
    out = kpi.success(recs)
    assert out["directors"]["woodkid"] == {"slots": 2, "delivered": 1, "failed_or_open": 1, "success_rate": 0.5}
    assert out["themes"]["woodkid/ocean"] == {"attempts": 2, "delivered": 0, "success_rate": 0.0}
    assert out["themes"]["woodkid/athletics"]["success_rate"] == 1.0
    assert out["themes"]["the_blaze/summer_gathering"]["delivered"] == 1
    assert out["success_rate"] == round(2 / 3, 3)


# ---------------------------------------------------------------- owner uploads (14 Dec)
def _upload(**kw):
    item = {"file": "night-skate-01.mp4", "title": "Night skateboarding kickflip", "director": "dexter_navy",
            "theme": "skate_bmx", "rights": "own-recording", "consent": True}
    item.update(kw)
    return item


def test_owner_upload_entries_keep_rights_and_theme_binding():
    from carlecool import owner_footage as of
    assert of.problems(_upload()) == []
    assert any("consent" in p for p in of.problems(_upload(consent=False)))
    assert any("rights" in p for p in of.problems(_upload(rights="found-online")))
    assert any("licensed" in p for p in of.problems(_upload(rights="licensed")))
    assert of.problems(_upload(rights="licensed", licence="Artgrid personal", licence_url="https://artgrid.io/license")) == []
    assert any("theme" in p for p in of.problems(_upload(title="A sunny afternoon")))
    assert any("theme:" in p for p in of.problems(_upload(theme="ocean")))
    assert any("director" in p for p in of.problems(_upload(director="lana")))
    assert any("file" in p for p in of.problems(_upload(file="my clip.mp4")))


def test_owner_upload_technical_minimum_and_pieces():
    from carlecool import owner_footage as of
    assert of.technical_issue({"width": 1080, "height": 1920, "fps": 30.0, "duration": 20}) is None
    assert "resolution" in of.technical_issue({"width": 480, "height": 854, "fps": 30.0, "duration": 20})
    assert "fps" in of.technical_issue({"width": 1080, "height": 1920, "fps": 15.0, "duration": 20})
    assert "only" in of.technical_issue({"width": 1080, "height": 1920, "fps": 30.0, "duration": 4})
    assert of.starts(8.0, 4) == [0.5]
    pieces = of.starts(60.0, 4)
    assert len(pieces) == 4 and pieces[0] == 0.0 and pieces[-1] <= 60.0 - of.SEGMENT


def test_owner_upload_passes_licence_gates(monkeypatch):
    from carlecool import approve, owner_footage as of, quarantine
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.delenv("OWNER_FOOTAGE_REPO", raising=False)
    v = of.video_for(_upload(), "up-x-0", Path("x.mp4"), {"width": 1080, "height": 1920, "fps": 30.0})
    assert v.source == "upload" and v.vertical
    assert quarantine.rights_issue(v) is None
    assert "upload" in approve.REQUIRED_CREDITS
    assert v.page_url == "https://github.com/o/r/releases/tag/owner-footage"


def test_owner_uploads_catalogue_real_pieces(tmp_path, monkeypatch):
    import shutil, subprocess
    if not shutil.which("ffmpeg"):
        import pytest
        pytest.skip("ffmpeg missing")
    from carlecool import library, owner_footage as of
    src = tmp_path / "dl" / "night-skate-01.mp4"
    src.parent.mkdir()
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=720x1280:rate=30", "-t", "16",
                    "-pix_fmt", "yuv420p", str(src)], check=True)
    monkeypatch.setattr(of, "PATH", tmp_path / "owner.json")
    (tmp_path / "owner.json").write_text(json.dumps({"items": [_upload(segments=2), _upload(file="b.mp4")]}))
    saved = {}
    monkeypatch.setattr(library, "load", lambda: {"clips": {}})
    monkeypatch.setattr(library, "save", lambda d: saved.update(d))
    monkeypatch.setattr(library, "CACHE", tmp_path / "cache")
    monkeypatch.setattr("carlecool.semantic.semantic_enabled", lambda: False)
    monkeypatch.setattr("carlecool.shot_analysis.analyze", lambda p, **k: {"quality": 0.8, "duration": 7.0})
    rep = of.build_owner(out_dir=tmp_path / "out", downloads=src.parent, fetch=False)
    assert rep["added"] == 2 and rep["per_theme"] == {"dexter_navy/skate_bmx": 2}
    assert "b.mp4" in rep["refused"]
    entry = saved["clips"]["up-night-skate-01-1"]
    assert entry["source"] == "upload" and entry["upload_file"] == "night-skate-01.mp4" and entry["keep"]
    assert (tmp_path / "cache" / "up-night-skate-01-0.mp4").is_file()


def test_owner_uploads_accept_the_sport_director():
    from carlecool import owner_footage as of
    ok = _upload(director="sport", theme="basketball", title="Basketball dunk at night court",
                 rights="licensed", licence="Pexels License", licence_url="https://www.pexels.com/license/")
    assert of.problems(ok) == []
    assert any("theme" in p for p in of.problems(dict(ok, title="Sprinter out of the blocks")))
    assert any("theme:" in p for p in of.problems(dict(ok, theme="skate_bmx")))


def test_signature_inserts_pass_every_theme_check():
    """Run 49381722613: the final theme gate rejected the US flag and the Range Rover."""
    from carlecool import delivery_check
    theme_gate.use_topic("woodkid", "athletics")
    try:
        flag = SimpleNamespace(id="iYPyDjkeQV", title="American flag waving", query="american flag")
        runner = SimpleNamespace(id="r1", title="Athlete running on track", query="athletics")
        assert theme_gate.violations([flag, runner])  # unmarked: off theme
        main.theme_gate_mark("iYPyDjkeQV")
        assert theme_gate.violations([flag, runner]) == []
        assert theme_gate.clip_reason(SimpleNamespace(id="x", title="American flag", query="")) is not None
        theme_gate.use_topic("woodkid", "athletics")  # a new attempt starts without marks
        assert theme_gate.violations([flag])
    finally:
        theme_gate.use_topic(None, None)
    src = Path("carlecool/delivery_check.py").read_text(encoding="utf-8")
    assert 'if s.get("signature"):' in src
    assert "signature=str(v.id) in theme_gate_ids()" in Path("carlecool/main.py").read_text(encoding="utf-8")


def test_sport_sprint_clips_tagged_athletics_belong_to_running():
    """Run 49419450035: 'running' found 0 Pixabay clips — sprint clips tagged 'athlete, track'
    were treated as the forbidden topic athletics. A sprint on a track IS this theme."""
    from carlecool import theme_gate
    rule = theme_gate.topic_rule("sport", "running")
    assert "athletics" in rule["topics"] and "athletics" not in rule["forbid"]
    assert theme_gate.topic_reason("man, runner, sport, athlete, track, stadium", "sprinter", rule) is None
    assert theme_gate.topic_reason("hurdles, athlete", "sprint", rule) is None
    assert theme_gate.topic_reason("soccer, player", "sprint", rule)  # other sports stay out


def test_material_probe_searches_up_to_three_phrases(monkeypatch):
    from carlecool import material, pixabay
    asked = []
    monkeypatch.setenv("PIXABAY_API_KEY", "k")
    monkeypatch.setattr(pixabay, "_search", lambda key, q, s: asked.append(q) or [])
    assert material.pixabay_count("sport", "american_football", set(), session=object()) == 0
    assert asked == ["american football", "quarterback", "touchdown"]
