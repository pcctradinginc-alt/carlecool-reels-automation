"""The one switch CARLECOOL_ACTIVE_PROJECT: exclusive in every way to a Reel, and nothing of the resting world changes."""
import json
import re
from datetime import date, datetime
from pathlib import Path

import pytest
import yaml

from carlecool import (approve, creative, edit_test, history, main, opening_test, production_journal, programme, project,
                       publish_notice, quality_learning, reel_run, reel_watchdog, replaced, review, revise, rotation, run_class,
                       style, verdicts)

SONGS = list(project.songs())
OURS = {"track_id": SONGS[0], "reel_facts": {"theme": "blur_club", "director": "diamond_visuals", "ep": {"variant": "B"}}}
OTHER = {"track_id": "1", "reel_facts": {"theme": "boxing", "director": "woodkid"}}
FLOWS = sorted(Path(".github/workflows").glob("*.yml"))
DAY = date(2027, 1, 11)


@pytest.fixture
def mode(monkeypatch):
    for key in ("CARLECOOL_STYLE", "CARLECOOL_THEME", "CARLECOOL_SONG", "CARLECOOL_DIRECTORS", "CARLECOOL_PIPELINE",
                "CARLECOOL_THEME_EXCLUDE", "CARLECOOL_THEME_PINNED", "CARLECOOL_VARIANT", *project.FOREIGN):
        monkeypatch.setenv(key, "")
    return lambda value: monkeypatch.setenv(project.VARIABLE, value)


# ---------------------------------------------------------------- the switch itself
def test_a_missing_or_misspelt_value_never_means_regular(monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    for value in ("", "blurclub", "on", "all"):
        monkeypatch.setenv(project.VARIABLE, value)
        for ask in (project.mode, project.start, lambda: project.require(OURS), lambda: rotation.slots(DAY),
                    lambda: project.comparison(True)):
            with pytest.raises(project.ProjectLocked):
                ask()
    monkeypatch.setenv(project.VARIABLE, " Blur_Club ")
    assert project.mode() == project.EP


def test_every_workflow_passes_the_switch():
    for path in FLOWS:
        env = yaml.safe_load(path.read_text(encoding="utf-8")).get("env") or {}
        want = "regular" if path.name == "test.yml" else "${{ vars.CARLECOOL_ACTIVE_PROJECT }}"
        assert env.get(project.VARIABLE) == want, path.name
        assert path.read_text(encoding="utf-8").count(project.VARIABLE + ":") == 1, path.name    # never set anywhere else
    daily = yaml.safe_load(Path(".github/workflows/daily-reel.yml").read_text(encoding="utf-8"))["jobs"]["reel"]["steps"]
    runs = [s.get("run", "") for s in daily]
    first = runs.index("python -m carlecool.project")
    assert first < next(i for i, r in enumerate(runs) if "pip install" in r)
    # the watchdog and the guard run without the packages of the render and with few files
    dog = yaml.safe_load(Path(".github/workflows/reel-watchdog.yml").read_text(encoding="utf-8"))
    assert "data/blur-club.json" in dog["jobs"]["check"]["steps"][0]["with"]["sparse-checkout"]


def test_there_is_only_one_way_to_a_reel():
    """main.process is the only production; whoever adds another one has to pass the switch, too."""
    source = Path(main.__file__).read_text(encoding="utf-8")
    body = source[source.index("def process("):source.index("def main(")]
    assert body.index("project.start()") < body.index("_choose_song(run)") < body.index("project.require(") < body.index("_search_stock(run)")
    for path in Path("carlecool").glob("*.py"):
        if path.name not in ("main.py", "reel_delivery.py"):
            assert "_render(run)" not in path.read_text(encoding="utf-8"), path.name
    mail = Path(review.__file__).read_text(encoding="utf-8")
    for name in ("def send_review_email(", "def create_review("):
        text = mail[mail.index(name):]
        assert "project.require(metadata)" in text[:text.index("\ndef ", 5)], name


# ---------------------------------------------------------------- manual runs, retries, fallbacks
@pytest.mark.parametrize("env", [{}, {"CARLECOOL_STYLE": "auto"}, {"CARLECOOL_STYLE": "diamond_visuals", "CARLECOOL_THEME": "blur_club"},
                                 {"CARLECOOL_DIRECTORS": "woodkid,sport", "CARLECOOL_PIPELINE": "classic", "CARLECOOL_THEME_EXCLUDE": "blur_club"}])
def test_an_ep_run_is_fixed_to_director_and_theme(mode, monkeypatch, env):
    mode("blur_club")
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    project.start()
    import os
    assert (os.environ["CARLECOOL_STYLE"], os.environ["CARLECOOL_THEME"], os.environ["CARLECOOL_PIPELINE"]) == ("diamond_visuals", "blur_club", "cinematic")
    assert not any(k in os.environ for k in ("CARLECOOL_DIRECTORS", "CARLECOOL_THEME_EXCLUDE", "CARLECOOL_THEME_PINNED"))
    # too little material: no other theme, no other director, no shorter version with other rules
    monkeypatch.setattr(reel_run, "LAST_THEME", "blur_club")
    monkeypatch.setattr(reel_run, "LAST_DIRECTOR", "diamond_visuals")
    short = RuntimeError("too little")
    assert not (main.retry_same_theme_shorter(short) or main.retry_theme_after(short) or main.retry_director_after(short))


@pytest.mark.parametrize("key,value", [("CARLECOOL_STYLE", "woodkid"), ("CARLECOOL_STYLE", "sport"), ("CARLECOOL_THEME", "grace_grit"),
                                       ("CARLECOOL_THEME", "warm:dvids"), ("CARLECOOL_HOOK_BATCH_SIZE", "4"), ("CARLECOOL_EDIT_ARM", "one_scene"),
                                       ("CARLECOOL_HOOK", "peak")])
def test_anything_else_is_refused_while_the_ep_is_active(mode, monkeypatch, key, value):
    mode("blur_club")
    monkeypatch.setenv(key, value)
    with pytest.raises(project.ProjectLocked, match="only BLUR CLUB"):
        main.process(False)
    mode("regular")
    project.start()     # allowed as always
    import os
    assert os.environ[key] == value


def test_paused_makes_nothing(mode):
    mode("paused")
    for ask in (lambda: main.process(False), lambda: project.require(OURS), lambda: project.require(OTHER),
                lambda: project.comparison(True), lambda: rotation.parse_key(DAY.isoformat())):
        with pytest.raises(project.ProjectLocked):
            ask()


def test_a_wrong_song_stops_before_any_picture_is_fetched(mode, monkeypatch):
    mode("blur_club")
    class Track:
        id = "1"
    monkeypatch.setattr(main, "_choose_song", lambda run: run.keep({"track": Track, "theme_v2": "blur_club"}, "track", "theme_v2"))
    monkeypatch.setattr(main, "_choose_style_and_theme", lambda run: pytest.fail("went on with a song of another project"))
    with pytest.raises(project.ProjectLocked):
        main.process(False)


def test_who_belongs_to_the_ep(mode):
    mode("blur_club")
    assert len(SONGS) == 3 and all(project.locked(s, "blur_club") == "" for s in SONGS)
    for track, theme in ((SONGS[0], "ballet_dance"), ("1", "blur_club"), (None, None), ("1", "boxing")):
        assert "BLUR CLUB" in project.locked(track, theme)
    with pytest.raises(project.ProjectLocked):
        project.comparison(False)
    project.comparison(True)
    mode("regular")
    assert project.locked("1", "boxing") == project.locked(SONGS[0], "blur_club") == ""


# ---------------------------------------------------------------- plan of the day, recovery
def test_the_watchdog_only_misses_what_the_project_wants(mode):
    late = datetime(2027, 1, 11, 23, 30, tzinfo=rotation.BERLIN)
    seen = {}
    for name, count in (("regular", 5), ("blur_club", 3), ("paused", 0)):
        mode(name)
        overdue, blocked = reel_watchdog.inspect_slots(late, lambda key: (None, None))
        seen[name] = rotation.slots(DAY)
        assert len(overdue) == len(seen[name]) == count and blocked == []
        assert rotation.guard_output(late, lambda key: False)["skip"] is (count == 0)
    assert "paused" in rotation.guard_output(late, lambda key: False)["reason"]
    assert {s.song for s in seen["blur_club"]} == set(SONGS)
    mode("regular")     # back again: exactly the plan it would have had anyway
    assert rotation.slots(DAY) == seen["regular"]


def test_a_slot_that_failed_for_another_project_starts_afresh(mode, monkeypatch):
    old = {"status": "FAILED", "director": "woodkid", "attempts": 3, "run_id": 1, "decisions": {"theme": "boxing"}, "events": []}
    store = {}
    monkeypatch.setattr(production_journal, "read", lambda key: (json.loads(json.dumps(old)), "sha"))
    monkeypatch.setattr(production_journal, "write", lambda key, record, sha, message=None: store.update(record))
    mode("regular")
    with pytest.raises(RuntimeError, match="belongs to woodkid"):
        production_journal.reserve(DAY.isoformat(), "diamond_visuals", 2, slot=1)
    late = datetime(2027, 1, 11, 6, 0, tzinfo=rotation.BERLIN)
    assert reel_watchdog.inspect_slots(late, production_journal.read) == ([], ["2027-01-11"])      # three attempts: blocked
    mode("blur_club")
    assert reel_watchdog.inspect_slots(late, production_journal.read) == (["2027-01-11"], [])      # nothing tried yet
    assert production_journal.attempts(DAY.isoformat()) == 0
    record = production_journal.reserve(DAY.isoformat(), "diamond_visuals", 2, slot=1)
    assert record["attempts"] == 1 and record["project"] == "blur_club" and "decisions" not in record
    assert store["events"][-1]["decisions"] == {"theme": "boxing"} and store["events"][-1]["director"] == "woodkid"
    old.update(status="EMAIL_SENT")
    with pytest.raises(RuntimeError, match="already delivered"):
        production_journal.reserve(DAY.isoformat(), "diamond_visuals", 3, slot=1)


# ---------------------------------------------------------------- mail, revision, publication
def test_no_mail_and_no_approval_for_another_project(mode, monkeypatch):
    mode("blur_club")
    monkeypatch.setattr(review, "github_request", lambda *a, **k: pytest.fail("an approval was created"))
    monkeypatch.setattr(review.smtplib, "SMTP_SSL", lambda *a, **k: pytest.fail("a mail was sent"))
    with pytest.raises(project.ProjectLocked):
        review.create_review(dict(OTHER, sha256="0" * 64), run_id=1, token="t", repo="a/b")
    with pytest.raises(project.ProjectLocked):
        review.send_review_email("", dict(OTHER), None)


def test_a_revision_of_another_project_changes_nothing(mode, monkeypatch):
    calls = []
    issue = {"state": "open", "labels": [{"name": "carlecool-review"}], "body": ""}
    monkeypatch.setattr(revise, "require_owner", lambda: None)
    monkeypatch.setattr(revise, "github_request", lambda method, path, **k: calls.append((method, path, k)) or issue)
    monkeypatch.setattr(revise, "decode_issue_data", lambda body: dict(OTHER))
    monkeypatch.setattr(revise, "process", lambda **k: pytest.fail("a Reel was made"))
    for name in ("blur_club", "paused"):
        mode(name)
        calls.clear()
        with pytest.raises(project.ProjectLocked):
            revise.revise(7, "/revise slower_cuts")
        assert [(m, p) for m, p, _ in calls] == [("GET", "issues/7"), ("POST", "issues/7/comments")]    # the label stays
        assert "Keine Überarbeitung" in calls[1][2]["json_body"]["body"]


def test_a_revision_of_an_ep_reel_stays_the_same_variant(mode):
    import os
    for name in ("blur_club", "regular"):
        mode(name)
        os.environ["CARLECOOL_THEME"] = os.environ["CARLECOOL_VARIANT"] = ""
        revise.keep_to_project(OURS, 7)
        assert (os.environ["CARLECOOL_STYLE"], os.environ["CARLECOOL_THEME"], os.environ["CARLECOOL_VARIANT"]) == ("diamond_visuals", "blur_club", "B")


def test_open_approvals_of_another_project_are_never_published(mode, monkeypatch, tmp_path, capsys):
    video = tmp_path / "a.mp4"
    video.write_bytes(b"x")
    data = dict(OTHER, run_id=5, sha256="0" * 64, video_ids=[], caption="")
    issue = {"state": "open", "labels": [{"name": "carlecool-review"}], "body": ""}
    monkeypatch.setattr(approve, "decode_issue_data", lambda body: data)
    monkeypatch.setattr(approve, "github_request", lambda *a, **k: issue)
    monkeypatch.setattr("sys.argv", ["approve", "--issue", "7", "--inspect"])
    for name in ("blur_club", "paused"):
        mode(name)
        with pytest.raises(project.ProjectLocked):
            approve.verify_artifact(issue, data, video, run_id=5)       # --validate and publish
        with pytest.raises(project.ProjectLocked):
            approve.main()                                             # --inspect: before the video is fetched
    assert capsys.readouterr().out == ""
    mode("regular")
    approve.main()
    assert capsys.readouterr().out.strip() == "5"
    with pytest.raises(ValueError, match="SHA-256"):     # every older check is still there
        approve.verify_artifact(issue, data, video, run_id=5)


def test_the_owner_is_told_why(mode, monkeypatch):
    mode("blur_club")
    monkeypatch.setattr(publish_notice, "github_request", lambda *a, **k: {"body": ""})
    monkeypatch.setattr(publish_notice, "decode_issue_data", lambda body: OTHER)
    why = publish_notice._resting(7)
    subject, body = publish_notice.describe({}, 7, "tiktok", {"source": "failure"}, False, why)
    assert "Projektmodus" in subject and "BLUR CLUB" in body and "nichts hochgeladen" in body
    assert "Projektmodus" not in publish_notice.describe({}, 7, "tiktok", {"source": "failure"})[0]


def test_every_mail_names_mode_and_plan(mode, monkeypatch):
    now = datetime(2027, 1, 11, 6, 0, tzinfo=rotation.BERLIN)
    monkeypatch.setattr(rotation, "now_berlin", lambda *a: now)
    mode("blur_club")
    rows = dict(review.facts_rows({"reel_facts": {"slot": "2027-01-11"}}))
    assert rows["PROJEKTMODUS"] == "BLUR CLUB exklusiv – alles andere ist pausiert"
    assert re.fullmatch(r"3 Vorschläge am Tag, einer je Song: 05:17 \[..\] · 12:17 \[..\] · 20:47 \[..\] · dieses Reel: Slot 2027-01-11",
                        rows["PRODUKTIONSPLAN"])
    mode("regular")
    rows = dict(review.facts_rows({}))
    assert rows["PROJEKTMODUS"].startswith("Regulär") and "5 Reels am Tag: 05:17" in rows["PRODUKTIONSPLAN"] and "manueller Test" in rows["PRODUKTIONSPLAN"]


# ---------------------------------------------------------------- the resting world stays as it was
def test_running_tests_rest(mode, monkeypatch):
    monkeypatch.setattr(opening_test, "_read", lambda path: {"on": True, "target": 20})
    monkeypatch.setattr(edit_test, "config", lambda: {"from": "2026-12-22", "target": 9, "slots": [2, 5], "director": "anthony_mandler", "theme": "x"})
    monkeypatch.setattr(edit_test, "published", lambda day: {"one_scene": 0, "montage": 0})
    monkeypatch.setattr(edit_test, "open_takes", lambda *a: [{"id": "x"}])
    monkeypatch.delenv("CARLECOOL_OPENING_TEST", raising=False)
    for name, running in (("blur_club", False), ("paused", False), ("regular", True)):
        mode(name)
        assert opening_test.active() is running and edit_test.active(DAY) is running


def test_ep_reels_are_no_turn_of_the_regular_rotation(mode, monkeypatch):
    monkeypatch.setenv("CARLECOOL_REGULAR", "1")
    before = [{"kind": "daily", "slot": f"2026-12-{d}", "director": "diamond_visuals", "style": "diamond_visuals", "theme": t,
               "track_id": str(d), "hook_strategy": "music"} for d, t in ((28, "grace_grit"), (29, "street_sports"), (30, "grace_grit"))]
    ep = [dict(before[0], slot=f"2027-01-{d}", theme="blur_club", track_id=SONGS[d % 3], project="blur_club") for d in range(10, 40)]
    mode("regular")
    assert run_class.selection_history(before + ep) == before
    for run in ("a", "b", "c", "d"):
        assert programme.choose_theme("diamond_visuals", before + ep, run, verdict_rows=[]) == programme.choose_theme("diamond_visuals", before, run, verdict_rows=[])
        assert style.rotate_style(before + ep, run) == style.rotate_style(before, run)
    mode("blur_club")
    assert len(run_class.selection_history(before + ep)) == 33     # the EP sees its own Reels and varies


def test_a_long_ep_phase_never_pushes_the_history_out():
    old = [{"run_id": i} for i in range(history.HISTORY_LIMIT)]
    ep = [{"run_id": 10_000 + i, "project": "blur_club"} for i in range(history.HISTORY_LIMIT + 50)]
    kept = history.newest(old[:300] + ep + old[300:])
    assert [e for e in kept if "project" not in e] == old and [e for e in kept if "project" in e] == ep[50:]
    assert history.newest(old + [{"run_id": 1}])[0] == old[1]


def test_the_ep_learns_in_files_of_its_own(mode, monkeypatch, tmp_path):
    for module, name in ((creative, "PROFILE_PATH"), (quality_learning, "PATH"), (replaced, "PATH")):
        monkeypatch.setattr(module, name, tmp_path / f"{module.__name__.split('.')[-1]}.json")
    creative.PROFILE_PATH.write_text(json.dumps(creative.default_profile()))
    replaced.PATH.write_text(json.dumps({"version": 1, "clips": [{"id": "a"}], "kept": []}))
    regular = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    mode("blur_club")
    assert replaced.load()["clips"] == [{"id": "a"}] and creative.load_profile()     # starts from what is known
    replaced.file_now().write_text(json.dumps({"version": 1, "clips": [{"id": "a"}, {"id": "ep"}], "kept": []}))
    assert replaced.file_now().name == "replaced.blur_club.json" and len(replaced.load()["clips"]) == 2
    mode("regular")
    assert replaced.load()["clips"] == [{"id": "a"}] and replaced.file_now() == replaced.PATH
    assert {n: (tmp_path / n).read_bytes() for n in regular} == regular
    text = Path(revise.__file__).read_text(encoding="utf-8")
    assert "PROFILE_PATH.write_text" not in text and "LEARN_PATH.write_text" not in text


def test_verdicts_on_the_ep_do_not_hide_older_ones():
    row = {"director": "diamond_visuals", "theme": "street_sports", "track_id": "9", "reasons": ["director_theme"]}
    rows = [row] + [dict(row, theme="blur_club", reasons=["opening"]) for _ in range(40)]
    assert verdicts.avoided_for("diamond_visuals", "theme", rows) == verdicts.avoided_for("diamond_visuals", "theme", [row]) != set()
