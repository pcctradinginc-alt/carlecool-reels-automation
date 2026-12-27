"""P0 / P1 measures of 13 Dec 2026 (after the audit fixes)."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from carlecool import (critic, direction, director_report, director_scoring, emotion_calibration, programme,
                       run_class, storytelling)


# ---------------------------------------------------------------- 3 coverage
def _plan(name="diamond_visuals"):
    return direction.reel_plan(name, None, [], "t")


def _details(n, d=2.4):
    return {"edit_plan": [{"source_index": i, "duration": d} for i in range(n)],
            "shot_look": [{"slowmo": False} for _ in range(n)]}


def test_a_share_measured_on_a_fraction_is_not_100_percent():
    sel = [SimpleNamespace(source="pexels") for _ in range(8)]
    people = {0: True, 1: True}  # 2 of 8 clips measured, both with people
    rep = direction.compliance(_plan(), _details(8), sel, [None] * 8, people=people)
    assert rep["people_share"] == 1.0 and rep["people_coverage"] == 0.25
    assert rep["people_share_bounds"] == [0.25, 1.0]
    assert rep["people_ok"] is None  # not decided on a quarter of the Reel


def test_bounds_decide_when_they_agree():
    sel = [SimpleNamespace(source="pexels") for _ in range(8)]
    people = {i: True for i in range(7)}  # 7 of 8 measured, all people: at least 87.5 %
    rep = direction.compliance(_plan(), _details(8), sel, [None] * 8, people=people)
    assert rep["people_ok"] is True
    people = {i: False for i in range(3)}  # 3 of 8 without people: at most 62.5 % < 80 %
    rep = direction.compliance(_plan(), _details(8), sel, [None] * 8, people=people)
    assert rep["people_ok"] is False


def test_the_mail_shows_the_coverage():
    src = Path("carlecool/review.py").read_text(encoding="utf-8")
    assert "gemessen" in src and "_coverage" in src


# ---------------------------------------------------------------- 4 calibration
def test_emotion_threshold_is_calibrated_on_real_clips():
    doc = emotion_calibration._load()
    m = doc["moment"]
    assert m["n_positive"] >= emotion_calibration.MIN_PER_CLASS and m["used"] is True
    assert m["fpr"] <= emotion_calibration.MAX_FPR
    assert emotion_calibration.threshold("moment") == m["threshold"]


def test_calibration_falls_back_without_separation():
    rows = [(0.1, 1)] * 20 + [(0.1, 0)] * 20
    assert emotion_calibration.evaluate(rows)["used"] is False
    assert emotion_calibration.label("Two friends hugging at the airport") == 1
    assert emotion_calibration.label("Aerial view of a highway") == 0
    assert emotion_calibration.label("Something") is None


# ---------------------------------------------------------------- 5 identity
def test_every_director_has_binding_identity_checks():
    for name in direction.v2_names():
        assert _plan(name)["identity_checks"], name


def test_a_missed_identity_feature_is_a_reported_deviation():
    sel = [SimpleNamespace(source="pexels") for _ in range(8)]
    rep = direction.compliance(_plan("diamond_visuals"), _details(8), sel, [None] * 8,
                               people={i: False for i in range(8)})
    assert any("people in the picture" in x for x in rep["identity_failed"])
    assert direction.hard_failures(rep) == []  # owner, 14 Dec: reported, never a stop
    assert any(x.startswith("director identity missed") for x in direction.deviations(rep))


# ---------------------------------------------------------------- 7 / 14 run classes
def test_historical_runs_are_classified_by_their_real_trigger():
    hist = run_class._historical()
    assert hist and set(hist.values()) <= set(run_class.EVENT_CLASS)
    sched = next(k for k, v in hist.items() if v == "schedule")
    manual = next(k for k, v in hist.items() if v == "workflow_dispatch")
    assert run_class.classify({"run_id": int(sched)}) == "regular"
    assert run_class.classify({"run_id": int(manual)}) == "manual"
    assert run_class.classify({"slot": "2026-12-15-2"}) == "regular"
    assert run_class.classify({"run_id": 1, "trigger": "push"}) == "test"


def test_a_manual_test_does_not_shift_the_regular_rotation(monkeypatch):
    previews = [{"director": "woodkid", "bildwelt": "noir_water", "trigger": "workflow_dispatch", "run_id": 1}] * 3
    monkeypatch.setenv("CARLECOOL_REGULAR", "1")
    assert direction._history(previews, "woodkid", "bildwelt") == {}
    monkeypatch.delenv("CARLECOOL_REGULAR")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    assert direction._history(previews, "woodkid", "bildwelt") == {"noir_water": 3}


def test_the_report_no_longer_counts_every_old_reel_as_a_test():
    rep = director_report.report()["directors"]
    assert sum(r["regular"] for r in rep.values()) > 0
    for r in rep.values():
        assert r["regular"] + r["manual_tests"] + r["one_off_tests"] + r["unclassified"] == r["deliveries"]


# ---------------------------------------------------------------- 8 narrative / 9 authenticity
def test_scene_functions_change_the_storyboard_score():
    dna = [{"motion": 30.0, "shot_size": "wide"}, {"motion": 4.0, "shot_size": "close"}]
    Shot = SimpleNamespace
    calm_on_climax = [Shot(source_index=1, duration=1.0), Shot(source_index=0, duration=1.0)]
    fast_on_climax = [Shot(source_index=0, duration=1.0), Shot(source_index=1, duration=1.0)]
    funcs = ["climax", "atmosphere"]
    a = critic.plan_score(fast_on_climax, dna, functions=funcs)["functions"]
    b = critic.plan_score(calm_on_climax, dna, functions=funcs)["functions"]
    assert a > b + 0.3
    assert critic.plan_score(fast_on_climax, dna, functions=["climax"])["functions"] is None  # not measurable


def test_authenticity_is_judged_on_the_picture_more_than_the_provider():
    plan = _plan("anthony_mandler")
    stock = SimpleNamespace(source="pixabay", height=1080)
    archive = SimpleNamespace(source="prelinger", height=480)
    candid = director_scoring.features(stock, {"moment": 0.03}, plan, authenticity_score=0.95)["authenticity"]
    staged = director_scoring.features(archive, {"moment": -0.08}, plan, authenticity_score=0.1)["authenticity"]
    assert candid > staged


# ---------------------------------------------------------------- 10 frames
def test_an_edge_frame_that_contradicts_the_scene_takes_the_clip_out(monkeypatch):
    def fake(dna, clip, prompts):
        pos = prompts == ("scene",)
        out = []
        for d in dna:
            e = (d or {}).get("embedding")
            out.append(None if e is None else (0.30 if pos else (0.40 if e == "office" else 0.20)))
        return out
    monkeypatch.setattr(storytelling, "emotion_scores", fake)
    dna = [{"embedding": "ok", "edge_in": {"embedding": "ok"}, "edge_out": {"embedding": "office"}},
           {"embedding": "ok", "edge_in": {"embedding": "ok"}, "edge_out": {"embedding": "ok"}}]
    assert storytelling.scene_outliers(dna, object(), ("scene",), ("off",)) == set()
    assert storytelling.scene_outliers(dna, object(), ("scene",), ("off",), frames=True) == {0}


# ---------------------------------------------------------------- 11 motion / 12 song / 13 feedback
def test_motion_peaks_are_synced_for_every_v2_director():
    assert "v2_sync" in Path("carlecool/edit_sync.py").read_text(encoding="utf-8")
    assert "motion_peaks_on_beat" in Path("carlecool/render.py").read_text(encoding="utf-8")


def test_a_fitting_song_beats_a_slightly_less_used_misfit(monkeypatch):
    tracks = [SimpleNamespace(id="fit"), SimpleNamespace(id="misfit")]
    previews = [{"track_id": "fit", "director": "woodkid", "kind": "daily", "slot": "x", "at": "2026-12-01T10:00:00+00:00"}]
    fits = {"fit": 0.95, "misfit": 0.2}
    monkeypatch.setattr(programme, "measured_classes", lambda p: {k: {"k": k} for k in fits})
    monkeypatch.setattr(programme, "song_fit", lambda d, t, c: fits[c["k"]])
    ranked = programme.rank_songs(tracks, "woodkid", None, previews + [{"track_id": "other", "kind": "daily",
                                  "slot": "y", "at": "2026-12-02T10:00:00+00:00"}], "k", verdict_rows=[])
    assert ranked[0][0].id == "fit"  # used once before, but the misfit (< 0.3) comes last


@pytest.mark.parametrize("pf,lower", [(1.21, True), (0.79, False)])
def test_pace_feedback_moves_the_target_inside_the_range(pf, lower):
    cut = {"avg": [2.0, 3.0], "min": 0.7, "max": 5.0}
    out = direction.paced(cut, pf)["avg"]
    assert 2.0 <= out[0] <= out[1] <= 3.0
    assert (out[0] > 2.0) if lower else (out[1] < 3.0)


def test_every_feedback_parameter_has_an_effect_in_the_code():
    from carlecool import verdicts
    rows = [{"director": "woodkid", "theme": "x", "reasons": [r]} for r in
            ("too_many_effects", "wrong_colour", "no_story", "weak_ending", "too_fast", "picture_and_sound",
             "coherence", "weak_opening")]
    fb = verdicts.feedback("x", "woodkid", rows)
    consumers = {"boost": "carlecool/edit.py", "sync": "carlecool/edit.py", "pace_factor": "carlecool/edit.py",
                 "effects_cut": "carlecool/direction.py", "tint_factor": "carlecool/direction.py",
                 "story": "carlecool/main.py", "weak_ending": "carlecool/main.py"}
    for key in fb:
        if key == "signals":
            continue  # a count for the report
        assert key in consumers, f"feedback {key} has no consumer"
        assert f'"{key}"' in Path(consumers[key]).read_text(encoding="utf-8"), key
    plan = direction.reel_plan("woodkid", None, [], "t", feedback=fb)
    assert {"story", "weak_ending", "pace_factor"} <= set(plan["feedback"])


# ---------------------------------------------------------------- 15 critic validation
def test_calibration_counts_each_reel_once():
    from carlecool import score_audit
    favourite = {"issue": 1, "decision": "published", "critic": 0.9}
    assert score_audit.judge_reels([(0.9, 1)] * 3 + [(0.2, 0)] * 3)["n_good"] == 3
    out = score_audit.audit({"decisions": [favourite]}, {"verdicts": []})["reels"]["critic"]["stock"]
    assert out["n_good"] == 1
    src = Path("carlecool/score_audit.py").read_text(encoding="utf-8")
    assert "* w)" not in src


# ---------------------------------------------------------------- 16 real pool
def test_the_comparison_can_run_on_the_real_library_pool():
    src = Path("scripts/director_comparison.py").read_text(encoding="utf-8")
    assert "--pool" in src and "def real_pool" in src
    wf = Path(".github/workflows/director-comparison.yml").read_text(encoding="utf-8")
    assert "workflow_dispatch" in wf and "secrets." not in wf and "--pool footage-cache" in wf


def test_identity_misses_are_journalled_and_offline_renders_stay_undeliverable():
    src = Path("carlecool/main.py").read_text(encoding="utf-8")
    assert 'journal_note(rule_deviations=direction_report["rule_deviations"])' in src
    assert "Offline or non-production render cannot be delivered" in Path("carlecool/review.py").read_text(encoding="utf-8")


def test_archive_clips_survive_the_look_alike_cut():
    src = Path("carlecool/main.py").read_text(encoding="utf-8")
    assert "_dir_arch.is_archive(v)" in src
    assert direction.is_archive(SimpleNamespace(source="owned", archival=True))
    assert direction.is_archive(SimpleNamespace(source="prelinger"))
    assert not direction.is_archive(SimpleNamespace(source="pixabay"))


def test_the_payoff_hold_never_exceeds_the_directors_maximum():
    out, i = storytelling.hold_payoff([2.0, 3.5, 3.5, 3.0, 2.0], 1, hold=5.0, cap=5.0)
    assert max(out[1:-1]) <= 5.0 and out[i] == 3.5
    out, i = storytelling.hold_payoff([2.0, 2.0, 2.5, 3.0, 2.0], 1, hold=4.5, cap=5.0)
    assert out[i] == 4.5


def test_the_music_entry_cut_keeps_shot_two_within_the_directors_maximum():
    from carlecool.reach import music_entry_cut
    out = music_entry_cut([3.0, 3.5, 3.0, 3.0], kicks=[0.9, 1.6], downbeats=[], max_len=5.0)
    assert out[1] <= 5.0 and abs(sum(out) - 12.5) < 1e-6
    assert music_entry_cut([3.0, 3.5, 3.0], kicks=[0.9], downbeats=[], max_len=5.0) == [3.0, 3.5, 3.0]
    assert music_entry_cut([3.0, 3.5, 3.0], kicks=[0.9], downbeats=[])[0] < 1.0  # no director: unchanged rule


def test_slow_motion_goes_to_shots_whose_source_has_the_frames_first():
    from carlecool import look
    feats = SimpleNamespace(hook_at=0.0, beats=[], beat_energy=[])
    look_cfg = {"slowmo": 1.6, "slowmo_share": [0.35, 0.55]}
    starts, durs = [0, 2, 4, 6, 8, 10], [2.0] * 6
    slowable = [False, False, False, True, True, False]
    plan = look.plan_look(look_cfg, feats, starts, durs, slowable=slowable)
    slowed = [k for k, p in enumerate(plan) if p["slowmo"] > 1.0]
    assert {3, 4} <= set(slowed)
    assert look.slowmo_factor(1.6, 25.0, 24) == 1.0 and look.slowmo_factor(1.6, 50.0, 24) == 1.6


def test_woodkid_selection_steers_towards_high_frame_rate_clips():
    src = Path("carlecool/main.py").read_text(encoding="utf-8")
    assert "want_slow and slow_ok.get(i)" in src and "slow-motion capable" in src
