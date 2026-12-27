"""Fixes of the forensic audit of 13 Dec 2026 (F01–F16): each test fails on the old code."""
from __future__ import annotations

import ast
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pytest

from carlecool import analysis, critic, direction, director_scoring, reach, rotation, score_audit, theme_gate

BERLIN = ZoneInfo("Europe/Berlin")


def at(h, m, day=15):
    return datetime(2026, 12, day, h, m, tzinfo=BERLIN)


# ---------------------------------------------------------------- F01 day lock

def test_an_uncertain_slot_no_longer_blocks_the_rest_of_the_day():
    def journal(key):
        if key == "2026-12-15":
            raise RuntimeError("Delivery uncertain; manual reconciliation required; no duplicate send")
        return False
    slot = rotation.next_open_slot(journal, at(12, 20))
    assert slot is not None and slot.key == "2026-12-15-2"  # slot 1 skipped, slot 2 made
    out = rotation.guard_output(at(12, 20), delivered=journal)
    assert out["skip"] is False and out["key"] == "2026-12-15-2"
    assert out["uncertain"] and out["uncertain"][0].startswith("2026-12-15:")


def test_an_uncertain_slot_is_never_made_again():
    def journal(key):
        if key == "2026-12-15-3":
            raise RuntimeError("Delivery uncertain")
        return True
    out = rotation.guard_output(at(18, 0), delivered=journal)
    assert out["skip"] is True and "awaiting reconciliation" in out["reason"]
    assert [u.split(":")[0] for u in out["uncertain"]] == ["2026-12-15-3"]


def test_an_unreadable_journal_skips_only_that_slot():
    def journal(key):
        if key == "2026-12-15":
            raise ValueError("journal unreadable")
        return False
    slot = rotation.next_open_slot(journal, at(12, 20))
    assert slot.key == "2026-12-15-2" and rotation.UNCERTAIN[0].startswith("2026-12-15: ValueError")
    assert rotation.next_open_slot(lambda k: (_ for _ in ()).throw(OSError("down")), at(18, 0)) is None


def test_a_failed_slot_does_not_hold_up_the_next_one():
    tried = {"2026-12-15": 1}
    slot = rotation.next_open_slot(lambda k: False, at(12, 20), lambda k: tried.get(k, 0))
    assert slot.key == "2026-12-15-2"  # fresh slot 2 before the retry of slot 1
    tried = {"2026-12-15": 3, "2026-12-15-2": 1}
    slot = rotation.next_open_slot(lambda k: k == "2026-12-15-3", at(16, 0), lambda k: tried.get(k, 0))
    assert slot.key == "2026-12-15-2"  # exhausted slot 1 only when nothing else is open
    slot = rotation.next_open_slot(lambda k: k != "2026-12-15", at(18, 0), lambda k: 5)
    assert slot.key == "2026-12-15"  # ... but it is never given up


# ---------------------------------------------------------------- F02 / F03 critic

def test_an_unvalidated_storyboard_score_does_not_decide():
    keys = {k: 0.0 for k in score_audit.PLAN_KEYS.values()}
    boards = [dict(keys), {k: 1.0 for k in keys}]  # the second edit is better in every measured value ...
    assert critic.choose(boards, report={}) == ([0, 1], "first edit")  # ... none of them is proven
    for status in ("insufficient", "not predictive", "misleading"):
        report = {"reels": {k: {"stock": {"status": status}} for k in score_audit.PLAN_KEYS}}
        assert critic.choose(boards, report=report)[0] == [0, 1]
    # only the owner's own feedback levers bring a measured value back in
    order, why = critic.choose(boards, boost={"fresh": 1.12}, report={})
    assert order == [1, 0] and why == "owner: fresh"
    assert 'boost=brief.story.get("feedback", {}).get("boost")' in Path("carlecool/edit.py").read_text(encoding="utf-8")


def test_the_critic_audit_counts_each_reel_once():
    rows = [{"issue": i, "decision": d, "critic": c} for i, (d, c) in enumerate(
        [("published", 0.8), ("discarded", 0.2), ("published", None), ("revision", 0.9)], 1)]
    seen = score_audit.audit({"decisions": rows}, {"verdicts": []})["reels"]["critic"]["stock"]
    assert (seen["n_good"], seen["n_bad"]) == (1, 1)  # no copies for favourites or a second platform


def test_the_visual_critic_score_decides_nothing():
    """It may be printed and stored; no branch of the pipeline may compare it."""
    tree = ast.parse(Path("carlecool/main.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            text = ast.unparse(node)
            assert "verdict['score']" not in text and 'critic"]' not in text and "critic']" not in text, text


# ---------------------------------------------------------------- F05 / F06 theme rule

def _rule(director, theme):
    rule = theme_gate.topic_rule(director, theme)
    assert rule, (director, theme)
    return rule


def _query_theme():
    for name in ("dexter_navy", "woodkid", "anthony_mandler", "diamond_visuals"):
        from carlecool import directors
        for theme, info in ((directors.get(name) or {}).get("themes") or {}).items():
            if info.get("require") == "title_or_query":
                return name, theme, _rule(name, theme)
    pytest.skip("no title_or_query theme configured")


def test_an_empty_title_never_passes_by_its_query():
    name, theme, rule = _query_theme()
    topic = rule["topics"][0]
    query = rule["terms"][topic][0]
    assert theme_gate.topic_reason("", query, rule) is not None
    assert theme_gate.topic_reason("Video 12345", query, rule) is not None


def test_a_query_only_office_clip_is_rejected():
    name, theme, rule = _query_theme()
    query = rule["terms"][rule["topics"][0]][0]
    why = theme_gate.topic_reason("Business people in an office meeting", query, rule)
    assert why and "contradicts" in why


def test_a_query_only_clip_needs_the_strict_picture_check():
    name, theme, rule = _query_theme()
    query = rule["terms"][rule["topics"][0]][0]
    assert theme_gate.query_only("Two people walking at golden hour", query, rule)
    assert not theme_gate.query_only("", "", rule)
    src = Path("carlecool/main.py").read_text(encoding="utf-8")
    assert "_theme_gate.query_only(" in src and "strict_scene |=" in src


def test_recent_footage_is_out_of_a_vintage_theme():
    rule = _rule("anthony_mandler", "vintage_motorsport")
    assert rule["era"] == "vintage"
    assert theme_gate.topic_reason("Modern Formula 1 race 2024 drone shot", "", rule)
    assert theme_gate.topic_reason("Formula 1 race in 2019", "", rule)
    assert theme_gate.topic_reason("1960s Grand Prix race at Monaco", "", rule) is None


def test_celebrity_footage_is_not_a_theme():
    rule = _rule("dexter_navy", "skate_bmx")
    assert theme_gate.topic_reason("Famous actor skateboarding at a premiere", "", rule)
    assert theme_gate.topic_reason("Skateboarder grinding a rail at night", "", rule) is None


def test_every_theme_search_word_still_passes_its_own_rule():
    from carlecool import directors
    for name in ("dexter_navy", "woodkid", "anthony_mandler", "diamond_visuals"):
        for theme, info in ((directors.get(name) or {}).get("themes") or {}).items():
            rule = theme_gate.topic_rule(name, theme)
            for word in info.get("words") or ():
                assert theme_gate.topic_reason(word, "", rule) is None, (name, theme, word)


# ---------------------------------------------------------------- F04 / F11 special transitions

def _look(director):
    return direction.reel_plan(director, None, [], "t")["look"]


def test_dexter_gets_at_least_his_minimum_of_special_transitions():
    look = _look("dexter_navy")
    assert look["special_per_20s"][0] == 2 and "whip_pan" in look["transitions"]
    n = 14
    durations = [1.5] * n  # 21 s → at least 3 specials (2 per 20 s, rounded up)
    starts = [i * 1.5 for i in range(n)]
    shot_look = [{"dissolve_in": 0.0, "punch_in": False, "leak": False} for _ in range(n)]
    fx = [{"zoom": None, "flash": 0.0} for _ in range(n)]
    counts = direction.cap_specials(shot_look, fx, starts, durations, look, 0.0,
                                    snares=[4.5, 7.5], kicks=[3.0], whip_ok={2})
    assert sum(counts.values()) >= 3
    assert shot_look[3]["whip_in"] is True       # outgoing shot 2 pans sideways → whip pan
    assert fx[5]["flash"] > 0                     # snare at 7.5 s
    assert fx[0]["flash"] == 0 and fx[-1]["flash"] == 0  # never the opening / loop seam


def test_the_maximum_still_wins_over_the_minimum():
    look = dict(_look("dexter_navy"), special_per_20s=[2, 2])
    n = 6
    shot_look = [{"dissolve_in": 0.0, "punch_in": True, "leak": False} for _ in range(n)]
    fx = [{"zoom": None, "flash": 0.3} for _ in range(n)]
    counts = direction.cap_specials(shot_look, fx, [i * 1.5 for i in range(n)], [1.5] * n, look)
    assert sum(counts.values()) == 0  # 9 s → floor(2 × 9 / 20) = 0 allowed


def test_feedback_never_pushes_below_the_profile_minimum():
    plan = direction.reel_plan("dexter_navy", None, [], "t", feedback={"effects_cut": 3})
    lo, hi = plan["look"]["special_per_20s"]
    assert lo == 2 and hi >= lo


def test_whip_pans_only_continue_a_horizontal_camera_move():
    assert direction.whip_candidate({"camera_motion": 2.0, "camera_direction": 175.0})
    assert direction.whip_candidate({"camera_motion": 2.0, "camera_direction": -10.0})
    assert not direction.whip_candidate({"camera_motion": 2.0, "camera_direction": 90.0})
    assert not direction.whip_candidate({"camera_motion": 0.3, "camera_direction": 0.0})
    assert not direction.whip_candidate(None)
    chain = ",".join(reach.whip_filter(1080, 1920))
    assert "avgblur" in chain and "crop=1080:1920" in chain and "eval=frame" in chain


def test_only_dexter_may_whip_pan():
    for name in ("woodkid", "anthony_mandler", "diamond_visuals"):
        assert "whip_pan" not in _look(name)["transitions"]


# ---------------------------------------------------------------- snare / hi-hat

def _band_noise(n, sr, lo, hi, rng):
    spec = np.fft.rfft(rng.standard_normal(n))
    f = np.fft.rfftfreq(n, 1 / sr)
    spec[(f < lo) | (f > hi)] = 0
    return np.fft.irfft(spec, n)


def test_snares_and_hihats_are_told_apart_from_kicks():
    sr, beat = 22050, 0.5
    y = np.zeros(int(8 * sr), dtype=np.float32)
    rng = np.random.default_rng(1)
    t = np.arange(int(0.25 * sr)) / sr

    def add(at_s, sig):
        i = int(at_s * sr)
        y[i:i + len(sig)] += sig[:len(y) - i]
    kick = np.sin(2 * np.pi * 55 * t) * np.exp(-t / 0.08)
    snare = (0.6 * np.sin(2 * np.pi * 200 * t) + 1.2 * _band_noise(len(t), sr, 2000, 6000, rng) * 3) * np.exp(-t / 0.06)
    hat = _band_noise(len(t), sr, 7000, 11000, rng) * 2 * np.exp(-t / 0.015)
    kicks, snares, hats = [], [], []
    for k in range(16):
        at_s = 0.1 + k * beat
        (kicks if k % 2 == 0 else snares).append(at_s)
        add(at_s, kick if k % 2 == 0 else snare)
        add(at_s + beat / 2, hat)
        hats.append(at_s + beat / 2)
    found_s, found_h = analysis.percussion_hits(y, sr)

    def hits(found, truth):
        return sum(1 for x in truth if any(abs(x - f) < 0.025 for f in found))
    assert hits(found_s, snares) >= 7
    assert hits(found_h, hats) >= 14
    assert not any(abs(f - k) < 0.03 for f in found_s for k in kicks)


def test_dexter_cuts_on_snares_too():
    src = Path("carlecool/edit.py").read_text(encoding="utf-8")
    assert 'getattr(features, "snares", ())' in src
    assert analysis.AudioFeatures(bpm=120, energy=0.5, excerpt_start=0, mood="x", seconds=1).snares == ()


# ---------------------------------------------------------------- F07 / F15 / F16 CLIP probes

def test_probe_scores_are_a_contrast_against_stock(monkeypatch):
    from carlecool import storytelling
    calls = []

    def fake(dna, clip, prompts):
        calls.append(prompts)
        return [0.30, 0.25, None] if prompts != director_scoring.GENERIC_PROMPTS else [0.25, 0.30, 0.2]
    monkeypatch.setattr(storytelling, "emotion_scores", fake)
    out = director_scoring.probe_scores([{}, {}, {}], object(), director_scoring.EMOTION_PROBES["diamond_visuals"])
    assert out[0] > 0.5 > out[1] and out[2] is None
    assert director_scoring.probe_scores([{}], None, ("x",)) == [None]


def test_every_director_has_emotion_and_reference_probes():
    from carlecool import directors
    for name in ("dexter_navy", "woodkid", "anthony_mandler", "diamond_visuals"):
        assert director_scoring.EMOTION_PROBES[name]
        for world in (directors.get(name) or {})["v2"]["bildwelten"]:
            assert director_scoring.reference_prompts(name, world), (name, world)


def test_the_probes_reach_the_clip_choice():
    src = Path("carlecool/main.py").read_text(encoding="utf-8")
    assert "emotion_score=emo_probe[i]" in src
    assert "reference_fit" in src and "REF_WEIGHT" in src


def test_owner_stills_become_a_reference_profile(tmp_path):
    from PIL import Image
    import importlib.util
    spec = importlib.util.spec_from_file_location("build_style_refs", "scripts/build_style_refs.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    images = [Image.new("RGB", (32, 32), (200, 40, 40)), Image.new("RGB", (32, 32), (128, 128, 128))]
    stats, palette = mod.colour_stats(images)
    assert len(stats["mean"]) == 3 and stats["mean"][1] > 10  # red → positive a*
    assert palette["bw_share"] == 0.5
    lab = mod.srgb_to_lab(np.array([[255, 255, 255]]))
    assert abs(lab[0, 0] - 100) < 0.5


# ---------------------------------------------------------------- F09 scoring matters

def test_the_director_score_changes_the_clip_order():
    """Mutation M18 of the audit: a constant director score went unnoticed."""
    plan = direction.reel_plan("woodkid", None, [], "t")
    weights = plan["scoring"]
    sharp = {"sharpness": 900, "noise": 0.5, "blockiness": 0.1, "contrast": 0.7, "subject_x": 0.5, "subject_y": 0.5,
             "moment": 0.03, "lab": [60, 5, 5], "motion": 0.2}
    soft = {"sharpness": 20, "noise": 6, "blockiness": 0.9, "contrast": 0.2, "subject_x": 0.05, "subject_y": 0.9,
            "moment": -0.08, "lab": [20, 0, 0], "motion": 0.9}

    class V:
        source, title, query, id = "pexels", "Elegant dancer in slow motion", "dancer", "a"
    a = director_scoring.score(weights, director_scoring.features(V, sharp, plan, topic_strength=1.0, uses=0))
    b = director_scoring.score(weights, director_scoring.features(V, soft, plan, topic_strength=0.0, uses=5))
    assert a["score"] > b["score"] + 0.1
