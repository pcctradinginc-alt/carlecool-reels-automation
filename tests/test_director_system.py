"""Creative Director System V2 (owner brief, 13 Dec 2026): rotation, slots, journal, theme
rule, director rules, feedback, critic audit and delivery checklist."""
import json
import random
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from carlecool import (delivery_check, direction, director_report, directors, look,
                       production_journal as journal, programme, rotation, theme_gate, verdicts)

BERLIN = ZoneInfo("Europe/Berlin")
V2 = ("dexter_navy", "woodkid", "anthony_mandler", "diamond_visuals", "sport")
ACTIVE = V2 + ("visual_sampling",)  # Creative Engine V3: sixth duo (rotation only from rotation.json v3_from)


def test_schedule_switch_preserves_existing_journal():
    day = date(2026, 12, 14)
    assert [s.director for s in rotation.slots(day)] == list(V2[:3])
    assert [s.starts.strftime("%H:%M") for s in rotation.slots(day)] == ["05:17", "12:17", "17:17"]
    assert rotation.slots(day)[-1].index + 1 == rotation.slots(day + timedelta(days=1))[0].index
    with pytest.raises(ValueError):
        rotation.parse_key("2026-12-14-4")


def test_five_daily_slots(monkeypatch):
    monkeypatch.setattr(rotation, "v3_from", lambda: None)  # the four-director plan (V3: test_creative_engine_v3)
    plan = rotation.plan(date(2026, 12, 15), 28)
    assert len(plan) == 140
    assert Counter(s.director for s in plan) == {d: 28 for d in V2}
    for i in range(28):
        slots = plan[5*i:5*i+5]
        assert [s.key for s in slots] == journal.slots(slots[0].day.isoformat())
        assert all(rotation.parse_key(s.key) == s for s in slots)
        assert slots[3].director == "sport"
        assert {s.director for s in slots} == set(V2)
        assert all(b.starts - a.starts >= timedelta(hours=3.5) for a, b in zip(slots, slots[1:]))
    for i in (0, 1, 2, 4):
        assert {s.director for s in plan[i::5]} == set(V2[:4])


def test_sport_profile():
    plan = direction.reel_plan("sport", "soccer", [], "test")
    assert plan["cut"]["sync"] == "kick"
    assert plan["transitions"]["special_per_20s"] == [0, 0]
    assert set(directors.get("sport")["themes"]) == {"american_football", "soccer", "running", "basketball", "ballet_dance", "hiphop_archive", "basketball_archive"}
    assert all(directors.get("sport")["themes"][t]["rotation"] == "off" for t in ("hiphop_archive", "basketball_archive"))
    for topic in directors.get("sport")["themes"]:
        rule = theme_gate.topic_rule("sport", topic)
        assert rule and theme_gate.topic_reason("Horses in a field", "", rule) is not None
    rule = theme_gate.topic_rule("sport", "soccer")
    assert theme_gate.topic_reason("Soccer goalkeeper", "", rule) is None
    assert theme_gate.topic_reason("American football quarterback", "soccer", rule) is not None


def test_active_directors_and_history():
    assert set(directors.active()) == set(ACTIVE) or __import__("os").getenv("CARLECOOL_DIRECTORS")
    for old in ("lana", "night"):
        doc = directors.get(old)
        assert doc and doc["active"] is False and doc.get("retired")
    assert set(direction.v2_names()) == set(ACTIVE)


def test_slot_times_follow_berlin_summer_and_winter_time():
    winter = rotation.parse_key("2027-01-10")
    summer = rotation.parse_key("2027-07-10-3")
    assert winter.starts.astimezone(timezone.utc).timetz().replace(tzinfo=None).isoformat() == "04:17:00"  # 05:17 CET
    assert summer.starts.astimezone(timezone.utc).timetz().replace(tzinfo=None).isoformat() == "10:17:00"  # 12:17 CEST
    assert [t.strftime("%H:%M") for t in rotation.SLOT_TIMES] == ["05:17", "08:47", "12:17", "17:17", "20:47"]
    # DST switch days: 28 Mar 2027 and 31 Oct 2027
    spring = datetime(2027, 3, 28, 4, 30, tzinfo=timezone.utc)   # 06:30 CEST
    autumn = datetime(2027, 10, 31, 4, 10, tzinfo=timezone.utc)  # 05:10 CET: before 05:17
    assert [s.number for s in rotation.due_slots(spring)] == [1]
    assert rotation.due_slots(autumn) == []
    assert [s.number for s in rotation.due_slots(datetime(2027, 10, 31, 16, 17, tzinfo=timezone.utc))] == [1, 2, 3, 4]


def test_guard_late_and_recovery_runs_fill_only_open_due_slots():
    day = rotation.epoch() + timedelta(days=5)
    at = lambda h, m=0: datetime(day.year, day.month, day.day, h, m, tzinfo=BERLIN)
    delivered = set()
    assert rotation.guard_output(at(5, 16), delivered.__contains__)["skip"] is True
    first = rotation.guard_output(at(6, 41), delivered.__contains__)        # GitHub ran 41 min late
    assert first["key"] == day.isoformat() and first["director"] == rotation.director_for(day, 1)
    # 12:17 run while slot 1 failed: slot 1 first (its own director), slot 2 next
    assert rotation.guard_output(at(12, 20), delivered.__contains__)["slot"] == 1
    delivered.add(day.isoformat())
    assert rotation.guard_output(at(13, 47), delivered.__contains__)["slot"] == 2
    delivered.update(f"{day}-{n}" for n in range(2, 6))
    out = rotation.guard_output(at(22, 17), delivered.__contains__)
    assert out["skip"] and "all 5 due slots delivered" in out["reason"]
    # never a slot of the next day, never a sixth slot
    assert rotation.guard_output(at(23, 59), delivered.__contains__)["skip"]


def test_nothing_is_due_before_the_rotation_starts():
    eve = rotation.epoch() - timedelta(days=1)
    late = datetime(eve.year, eve.month, eve.day, 22, 17, tzinfo=BERLIN)
    assert rotation.due_slots(late) == []
    out = rotation.guard_output(late, lambda key: False)
    assert out["skip"] and "rotation starts" in out["reason"]
    first = rotation.epoch()
    assert rotation.guard_output(datetime(first.year, first.month, first.day, 5, 17, tzinfo=BERLIN),
                                 lambda key: False)["director"] == "dexter_navy"


def test_rotation_ignores_repository_overrides(monkeypatch):
    monkeypatch.setenv("REPO_CARLECOOL_DIRECTORS", "lana")
    monkeypatch.setenv("REPO_CARLECOOL_STYLE", "night")
    assert rotation.ignored_overrides() == ["CARLECOOL_DIRECTORS", "CARLECOOL_STYLE"]


# ------------------------------------------------------------------ journal (fake GitHub contents API)

class FakeContents:
    """In-memory contents API with sha compare-and-swap like GitHub (409 on a stale sha)."""

    def __init__(self):
        self.files, self.n = {}, 0

    def read(self, key):
        doc = self.files.get(key)
        return (json.loads(json.dumps(doc[0])), doc[1]) if doc else (None, None)

    def write(self, key, record, sha, message=None):
        current = self.files.get(key)
        if (current and current[1] != sha) or (not current and sha):
            raise RuntimeError("409 conflict")
        self.n += 1
        self.files[key] = (json.loads(json.dumps(record)), f"sha{self.n}")


@pytest.fixture
def store(monkeypatch):
    fake = FakeContents()
    monkeypatch.setattr(journal, "read", fake.read)
    monkeypatch.setattr(journal, "write", fake.write)
    monkeypatch.setattr(journal, "sent_exists", lambda record: record.get("in_sent", False))
    return fake


def test_reserve_keeps_the_director_through_failures_and_refuses_another(store):
    key = "2026-12-15-2"
    director = rotation.parse_key(key).director
    rec = journal.reserve(key, director, 101, slot=2)
    assert rec["status"] == "RESERVED" and rec["attempts"] == 1
    assert journal.fail(key, 101, "render failed")
    with pytest.raises(RuntimeError, match="belongs to"):
        journal.reserve(key, "woodkid" if director != "woodkid" else "diamond_visuals", 102)
    again = journal.reserve(key, director, 102, slot=2)
    assert again["attempts"] == 2 and again["director"] == director and again["run_id"] == 102
    assert not journal.fail(key, 101, "late failure of the old run")  # not the owner any more
    assert not journal.check(key)  # open slot: the guard may retry it


def test_one_mail_per_slot_even_with_duplicate_and_parallel_triggers(store):
    key = "2026-12-16"
    director = rotation.parse_key(key).director
    journal.reserve(key, director, 201)
    assert journal.begin(key, 201, "<a@carlecool.invalid>", "f" * 64)
    journal.complete(key, 201)
    assert journal.check(key) is True
    with pytest.raises(RuntimeError, match="already delivered"):
        journal.reserve(key, director, 202)               # duplicate trigger after delivery
    assert journal.begin(key, 203, "<b@carlecool.invalid>", "e" * 64) is False
    # parallel: two runs read the same version, only the first write wins
    record, sha = store.read("2026-12-16-2")
    store.write("2026-12-16-2", {"status": "RESERVED", "run_id": 1}, sha)
    with pytest.raises(RuntimeError, match="409"):
        store.write("2026-12-16-2", {"status": "RESERVED", "run_id": 2}, sha)


def test_uncertain_mail_is_reconciled_never_resent(store):
    key = "2026-12-17-3"
    journal.reserve(key, rotation.parse_key(key).director, 301)
    journal.begin(key, 301, "<c@carlecool.invalid>", "d" * 64)
    with pytest.raises(RuntimeError, match="Delivery uncertain"):
        journal.check(key)                                # SENDING, not in Gmail Sent: stop
    rec, sha = store.read(key)
    store.write(key, dict(rec, in_sent=True), sha)
    assert journal.check(key) is True                     # found in Sent: delivered, no resend


def workflow_times():
    import yaml
    on = yaml.safe_load(Path(".github/workflows/daily-reel.yml").read_text(encoding="utf-8"))[True]
    return sorted((int(c["cron"].split()[1]), int(c["cron"].split()[0])) for c in on["schedule"])


def test_28_day_simulation_with_late_failed_and_duplicate_runs(store):
    rng = random.Random(4)
    crons = workflow_times()
    delivered_by_day = Counter()
    directors_made = Counter()
    run = 1000
    for d in range(28):
        day = rotation.FIVE_FROM + timedelta(days=d)
        events = sorted(crons + [rng.choice(crons)])     # one duplicate trigger per day
        for h, m in events:
            delay = rng.choice([0, 0, 3, 25, 70])         # GitHub schedule delay in minutes
            now = datetime(day.year, day.month, day.day, h, m, tzinfo=BERLIN) + timedelta(minutes=delay)
            if now.date() != day:
                continue
            out = rotation.guard_output(now, journal.check)
            if out["skip"]:
                continue
            run += 1
            journal.reserve(out["key"], out["director"], run, slot=out["slot"])
            if rng.random() < 0.15:                       # render / mail failure
                journal.fail(out["key"], run, "simulated failure")
                continue
            assert journal.begin(out["key"], run, f"<m{run}@carlecool.invalid>", "a" * 64)
            journal.complete(out["key"], run)
            delivered_by_day[day] += 1
            directors_made[out["director"]] += 1
            assert out["director"] == rotation.parse_key(out["key"]).director
    assert max(delivered_by_day.values()) <= 5
    # every delivered slot is in the journal exactly once with the rotation's director
    for key, (rec, _sha) in store.files.items():
        if rec["status"] == "EMAIL_SENT":
            assert rec["director"] == rotation.parse_key(key).director
    assert sum(directors_made.values()) == sum(delivered_by_day.values())
    assert sum(delivered_by_day.values()) >= 130   # recovery runs fill almost every failed slot


def test_workflow_crons_are_the_rotation_slot_times():
    import yaml
    on = yaml.safe_load(Path(".github/workflows/daily-reel.yml").read_text(encoding="utf-8"))[True]
    crons = {c["cron"] for c in on["schedule"]}
    for t in rotation.SLOT_TIMES:
        assert f"{t.minute} {t.hour} * * *" in crons
    # every other schedule is a recovery run: before the first slot of the day it finds nothing to do
    first, day = rotation.SLOT_TIMES[0], rotation.FIVE_FROM + timedelta(days=3)
    early = [(h, m) for h, m in workflow_times() if (h, m) < (first.hour, first.minute)]
    assert early and len(crons) == 10
    for h, m in early:
        now = datetime(day.year, day.month, day.day, h, m, tzinfo=BERLIN)
        assert rotation.guard_output(now, lambda key: False)["skip"], (h, m)


# How late GitHub starts a timed run, by the planned hour (median of 18-31 December 2026, all workflows)
LATE = {0.6: 3.8, 5.2: 7.4, 6.8: 7.0, 8.8: 7.4, 10.5: 7.3, 12.3: 6.5, 13.8: 6.5, 15.2: 5.7, 17.3: 5.1, 18.8: 4.5, 20.8: 4.0, 23.2: 4.1}


@pytest.mark.parametrize("shift", [-1.0, 0.0, 1.0])
def test_every_slot_is_served_soon_although_github_is_hours_late(shift):
    import numpy as np
    planned = [h + m / 60 for h, m in workflow_times()]
    hours = sorted(LATE)
    late = np.interp(planned, hours, [LATE[h] for h in hours], period=24) + shift
    starts = sorted(x - 24 * k for x in np.array(planned) + late for k in (0, 1))
    for slot in rotation.SLOT_TIMES:
        at = slot.hour + slot.minute / 60
        after = [x for x in starts if at <= x < 24]
        assert after and after[0] - at <= 3.5, (slot, after[:1])          # the first slot waited 7 hours before
    morning = rotation.SLOT_TIMES[0].hour + rotation.SLOT_TIMES[0].minute / 60
    assert min(x for x in starts if x >= morning) - morning <= 2.5


def test_workflow_has_no_push_trigger_and_no_publication():
    import yaml
    text = Path(".github/workflows/daily-reel.yml").read_text(encoding="utf-8")
    on = yaml.safe_load(text)[True]
    assert "push" not in on
    assert "carlecool.approve" not in text and "/publish" not in text


# ------------------------------------------------------------------ profiles and rules

def test_all_five_profiles_validate_and_differ():
    for name in V2:
        assert direction.validate(name) == [], name
        weights = direction.profile(name)["scoring"]
        assert sum(weights.values()) == 100
    cuts = {n: tuple(direction.profile(n)["cut"]["avg"]) for n in V2}
    assert len(set(cuts.values())) == 5
    assert cuts["dexter_navy"][1] <= cuts["anthony_mandler"][0] < cuts["woodkid"][0]
    noir = direction.profile("woodkid")["bildwelten"]["noir_water"]["bw"]
    assert noir == [1, 1]


@pytest.mark.parametrize("name", V2)
def test_shape_cuts_respects_min_max_and_average(name):
    cut = direction.profile(name)["cut"]
    rng = random.Random(name)
    intervals = [rng.choice([0.25, 0.5, 0.5, 1.0, 1.0, 2.0, 4.0, 6.0]) for _ in range(30)]
    hits = [i * 0.5 for i in range(200)]
    out = direction.shape_cuts(intervals, cut, hits)
    assert abs(sum(out) - sum(intervals)) < 1e-3
    assert min(out) >= cut["min"] - 1 / 24 and max(out) <= cut["max"] + 1 / 24
    avg = sum(out) / len(out)
    assert cut["avg"][0] - 0.2 <= avg <= cut["avg"][1] + 0.2


def test_look_reaches_slowmo_and_black_and_white_shares():
    feats = SimpleNamespace(hook_at=0.0, energy_curve=None)
    durs = [2.0] * 10
    starts = [2.0 * i for i in range(10)]
    lk = {"slowmo": 1.5, "slowmo_share": [0.3, 0.5], "bw_share_range": [0.1, 0.3]}
    plan = look.plan_look(lk, feats, starts, durs, seed="s", mono=[None] * 10)
    slow = sum(d for d, p in zip(durs, plan) if p["slowmo"] > 1) / 20
    bw = sum(d for d, p in zip(durs, plan) if p["bw"]) / 20
    assert 0.3 <= slow <= 0.5 and 0.1 <= bw <= 0.3
    assert plan[0]["slowmo"] == 1.0 and plan[-1]["slowmo"] == 1.0  # loop seam untouched
    # a black-and-white source counts: no extra B/W shot needed
    plan = look.plan_look(dict(lk, bw_share_range=[0.0, 0.1]), feats, starts, durs, seed="s",
                          mono=[None, True] + [None] * 8)
    assert not any(p["bw"] for p in plan)


def test_special_transitions_are_capped_and_disallowed_kinds_removed():
    shot_look = [{"dissolve_in": 0.3, "punch_in": True, "leak": True} for _ in range(10)]
    fx = [{"flash": 0.2, "zoom": ("push", 0.05)} for _ in range(10)]
    durs = [2.0] * 10
    counts = direction.cap_specials(shot_look, fx, [2.0 * i for i in range(10)], durs,
                                    {"transitions": ["hard_cut", "dissolve"], "special_per_20s": [0, 2]})
    assert counts == {"dissolve": 2}
    assert not any(lk["punch_in"] or lk["leak"] for lk in shot_look) and not any(f["flash"] for f in fx)
    assert all(f["zoom"] for f in fx)  # slow camera drift is no transition


# ------------------------------------------------------------------ theme rule (regression run 49080509183)

@pytest.mark.parametrize("director,theme", [("dexter_navy", "motorsport"), ("woodkid", "motorsport"),
                                            ("anthony_mandler", "vintage_motorsport")])
def test_horses_never_enter_a_motorsport_reel(director, theme):
    rule = theme_gate.topic_rule(director, theme)
    assert theme_gate.topic_reason("Horses in the mountains", "motorsport", rule)
    assert theme_gate.topic_reason("Horse racing on a race track", "", rule)
    assert theme_gate.topic_reason("Equestrian show jumping", "formula 1", rule)
    assert theme_gate.topic_reason("Political rally in Washington", "", rule)
    assert theme_gate.topic_reason("Formula racing car on the track", "", rule) is None
    assert theme_gate.topic_reason("Pit crew changes tyres at the pit stop", "", rule) is None
    theme_gate.use_topic(director, theme)
    try:
        assert theme_gate.hashtag_conflicts(["#carlecool", "#equestrian", "#formula1"]) == ["#equestrian"]
    finally:
        theme_gate.use_topic(None, None)


def test_library_candidates_for_v2_apply_the_theme_rule(monkeypatch, tmp_path):
    from carlecool import library, quarantine
    monkeypatch.setattr(library, "CACHE", tmp_path)
    monkeypatch.setattr(quarantine, "enabled", lambda: False)  # placeholder files, not real MP4s
    clips = {}
    for cid, title, shelf in (("h1", "Horses in the mountains", "lana"), ("m1", "Race car at the grand prix", "night"),
                              ("m2", "Pit stop of a racing team", "lana")):
        (tmp_path / f"{cid}.mp4").write_bytes(b"x")
        clips[cid] = {"director": shelf, "theme": "x", "title": title, "query": "motorsport", "source": "coverr",
                      "licence": "Coverr", "licence_url": "https://coverr.co/license", "page_url": "https://coverr.co/v",
                      "dna": {"quality": 0.8, "motion": 0.5}}
    diag = {}
    got = library.candidates({"clips": clips}, director="dexter_navy", theme="motorsport", exclude=set(),
                             limit=10, diagnostics=diag)
    ids = {v.id for v in got}
    assert diag.get("off_theme") == 1, diag
    assert "h1" not in ids and {"m1", "m2"} <= ids  # V1 shelves are readable, horses are not
    assert "director_fit" in clips["m1"] and "dexter_navy" in clips["m1"]["director_fit"]


# ------------------------------------------------------------------ programme and feedback

def test_theme_never_repeats_directly_and_song_never_repeats_directly():
    prev = [{"kind": "daily", "director": "woodkid", "theme": "boxing", "track_id": "1",
             "at": "2026-12-14T05:00:00+00:00"}]
    for k in range(20):
        assert programme.choose_theme("woodkid", prev, f"r{k}", verdict_rows=[]) != "boxing"
    tracks = [SimpleNamespace(id=i) for i in ("1", "2", "3")]
    ranked = programme.rank_songs(tracks, "woodkid", "ocean", prev, "r", verdict_rows=[],
                                  now=datetime(2026, 12, 14, 12, tzinfo=timezone.utc))
    assert ranked[0][0].id != "1" and ranked[-1][0].id == "1"


def test_music_fit_unknown_is_not_zero():
    assert programme.music_fit({"tempo": "slow"}, {}) is None
    assert programme.music_fit({"tempo": "slow"}, {"tempo": "slow"}) == 1.0
    assert programme.song_fit("woodkid", "ocean", None) is None


def test_feedback_is_separated_per_director_and_targeted():
    rows = [{"issue": i, "verdict": "rejected", "director": "woodkid", "theme": "ocean",
             "reasons": ["too_many_effects", "wrong_colour"]} for i in range(3)]
    rows += [{"issue": 9, "verdict": "rejected", "director": "dexter_navy", "theme": "tokyo",
              "reasons": ["director_song"], "track_id": "77"}]
    wk = verdicts.feedback("ocean", "woodkid", rows=rows)
    dx = verdicts.feedback("tokyo", "dexter_navy", rows=rows)
    assert wk["effects_cut"] == 3 and wk["tint_factor"] == 0.4
    assert dx["effects_cut"] == 0 and dx["tint_factor"] == 1.0 and not dx["boost"]
    assert verdicts.avoided_for("dexter_navy", "song", rows) == {"77"}
    assert verdicts.avoided_for("woodkid", "song", rows) == set()
    plan = direction.reel_plan("dexter_navy", "tokyo", [], "r", feedback={"effects_cut": 1})
    base = direction.reel_plan("dexter_navy", "tokyo", [], "r")
    assert plan["look"]["special_per_20s"][1] == base["look"]["special_per_20s"][1] - 1


def test_all_new_rejection_reasons_exist_in_the_worker():
    worker = Path("approval-worker/src/index.js").read_text(encoding="utf-8")
    for code in ("dsong", "dtheme", "lowemotion", "lowdynamics", "artificial", "effects", "variety",
                 "nostory", "imagery", "colour", "ending", "climax"):
        assert code in verdicts.REASONS and f"  {code}: \"" in worker
    assert verdicts.parse_rejection("/reject dsong effects colour") == ["director_song", "too_many_effects",
                                                                        "wrong_colour"]


# ------------------------------------------------------------------ critic audit and report

def test_score_audit_auc_and_permission():
    from carlecool import score_audit
    assert score_audit.auc([1, 2, 3], [0, 0.5]) == 1.0
    assert score_audit.auc([1, 1], [1, 1]) == 0.5
    assert score_audit.auc([], [1]) is None
    for status, allowed in (("not predictive", False), ("insufficient", False), ("misleading", False), ("validated", True)):
        report = {"at": datetime.now(BERLIN).isoformat(), "reels": {"storyboard": {"stock": {"status": status}}}}
        assert score_audit.decides("reels", "storyboard", "stock", report) is allowed
        assert not score_audit.decides("reels", "storyboard", "private", report)  # proven for stock only
    assert not score_audit.decides("reels", "storyboard", "stock", {})


def test_director_report_keeps_missing_values_null():
    k = director_report.platform_kpis([{"metrics": {"tiktok": {"views": 100, "shares": 2}}}])
    assert k["tiktok"]["median_views"] == 100 and k["tiktok"]["shares_per_1000_views"] == 20
    assert k["tiktok"]["median_completion"] is None
    assert k["instagram"] == {"posts": 0, "median_views": None, "median_completion": None,
                              "median_avg_watch_ms": None, "shares_per_1000_views": None,
                              "saves_per_1000_views": None}


# ------------------------------------------------------------------ pre-delivery checklist

def _delivery_meta(tmp_path, *, director, theme, titles, slot):
    video = tmp_path / "reel.mp4"
    video.write_bytes(b"master")
    import hashlib
    return {"output": str(video), "sha256": hashlib.sha256(b"master").hexdigest(), "resolution": "1080x1920",
            "final_quality": {"errors": []},
            "footage_sources": [{"id": str(i), "title": t, "motif": "", "used": True} for i, t in enumerate(titles)],
            "caption_variant": {"hashtags": ["#carlecool"]},
            "reel_facts": {"director": director, "director_version": direction.version(director), "theme": theme,
                           "slot": slot, "direction": {"compliance": {"min_ok": True, "max_ok": True,
                                                                      "special_ok": True}}}}


def test_checklist_blocks_wrong_director_off_theme_clips_and_foreign_slots(tmp_path, monkeypatch):
    monkeypatch.setattr("carlecool.approve.validate_footage_rights", lambda md: None)
    key = rotation.epoch().isoformat()                       # dexter_navy
    meta = _delivery_meta(tmp_path, director="dexter_navy", theme="motorsport",
                          titles=["Race car at night", "Pit stop crew"], slot=key)
    rec = {"status": "RESERVED", "run_id": 7, "director": "dexter_navy"}
    ok = delivery_check.checklist(meta, slot=key, run_id=7, journal_record=rec)
    assert delivery_check.hard_failures(ok) == []
    bad = _delivery_meta(tmp_path, director="woodkid", theme="motorsport",
                         titles=["Horses in the mountains"], slot=key)
    fails = " ".join(delivery_check.hard_failures(
        delivery_check.checklist(bad, slot=key, run_id=7, journal_record=rec)))
    assert "director" in fails and "topic" in fails and "slot" in fails
    stale = delivery_check.checklist(meta, slot=key, run_id=8, journal_record=rec)
    assert any(f.startswith("slot") for f in delivery_check.hard_failures(stale))
