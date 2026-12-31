"""Three proposals a day for the EP: prepared, switched off, and nothing of the running plan changes until then."""
import json
import subprocess
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
import yaml

from carlecool import blur_club, delivery_check, edit_test, production_journal, reel_watchdog, review, rotation

START = date(2027, 1, 11)
SLOT = "(github.event_name == 'schedule' || inputs.slot_run == true)"
FLOW = Path(".github/workflows/daily-reel.yml")
SONGS = {c["track_id"]: code for code, c in blur_club.settings()["chapters"].items()}


@pytest.fixture
def on(monkeypatch, tmp_path):
    def write(**plan):
        doc = json.loads(Path("data/rotation.json").read_text(encoding="utf-8"))
        doc["blur_club"] = {"from": START.isoformat(), "slots": [1, 3, 5], **plan}
        path = tmp_path / "rotation.json"
        path.write_text(json.dumps(doc))
        monkeypatch.setattr(rotation, "CONFIG", path)
    write()
    return write


def test_it_is_off_and_the_rotation_is_untouched(on, monkeypatch):
    real = Path("data/rotation.json")
    assert json.loads(real.read_text(encoding="utf-8"))["blur_club"]["from"] is None
    monkeypatch.setattr(rotation, "CONFIG", real)
    days = rotation.plan(date(2026, 12, 31), 40)
    assert len(days) == 40 * rotation.DAILY_REELS and not any(s.theme or s.song for s in days)
    assert all(s.director == rotation.director_for(s.day, s.number) for s in days)
    assert {s.director for s in days} == {*rotation.ORDER_V3, "sport"}
    # switched on for a later day: every day before it stays exactly as it was
    on()
    before = (START - date(2026, 12, 31)).days
    assert rotation.plan(date(2026, 12, 31), before) == days[:before * rotation.DAILY_REELS]


def test_three_reels_a_day_one_per_chapter_and_every_chapter_at_every_time(on):
    plan = rotation.plan(START, 9)
    assert len(plan) == 27 and {s.number for s in plan} == {1, 3, 5}
    assert {(s.director, s.theme) for s in plan} == {("diamond_visuals", "blur_club")}
    for k in range(9):
        assert {SONGS[s.song] for s in plan[3 * k:3 * k + 3]} == {"00", "0x", "ff"}
    assert set(Counter((s.number, s.song) for s in plan).values()) == {3}
    assert production_journal.slots(START.isoformat()) == [s.key for s in plan[:3]]


def test_slots_that_rest_are_neither_due_nor_overdue(on):
    late = datetime(START.year, START.month, START.day, 23, 30, tzinfo=rotation.BERLIN)
    assert [s.number for s in rotation.due_slots(late)] == [1, 3, 5]
    overdue, blocked = reel_watchdog.inspect_slots(late, lambda key: (None, None))
    assert len(overdue) == 3 and blocked == []
    with pytest.raises(ValueError, match="rests"):
        rotation.parse_key(f"{START}-4")
    assert rotation.parse_key(f"{START - timedelta(days=1)}-4").director == "sport"


def test_the_guard_hands_theme_and_song_to_the_run(on, monkeypatch, tmp_path, capsys):
    out = tmp_path / "out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    now = datetime(START.year, START.month, START.day, 12, 20, tzinfo=rotation.BERLIN)
    found = rotation.guard_output(now, lambda key: key == START.isoformat())
    monkeypatch.setattr(rotation, "guard_output", lambda: found)
    assert rotation.main(["x", "guard"]) == 0
    lines = dict(line.split("=", 1) for line in out.read_text().splitlines())
    assert lines["slot"] == "3" and lines["style"] == "diamond_visuals" and lines["theme"] == "blur_club" and lines["song"] in SONGS
    env = yaml.safe_load(FLOW.read_text(encoding="utf-8"))["jobs"]["reel"]["env"]
    for name, field in (("CARLECOOL_THEME", "theme"), ("CARLECOOL_SONG", "song")):
        assert env[name] == "${{ " + f"{SLOT} && needs.guard.outputs.{field} || !{SLOT} && inputs.{field} || ''" + " }}"
    assert env["CARLECOOL_VARIANT"] == "${{ " + f"!{SLOT} && inputs.variant || ''" + " }}"   # a regular Reel takes its turn


def test_without_the_ep_the_guard_hands_over_nothing(monkeypatch, tmp_path):
    out = tmp_path / "out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    found = rotation.guard_output(datetime(2027, 1, 5, 6, 0, tzinfo=rotation.BERLIN), lambda key: False)
    monkeypatch.setattr(rotation, "guard_output", lambda: found)
    rotation.main(["x", "guard"])
    assert "theme=\n" in out.read_text() and out.read_text().endswith("song=\n")


def test_running_tests_rest_and_go_on_afterwards(on, monkeypatch):
    monkeypatch.setattr(edit_test, "config", lambda: {"from": "2026-12-22", "target": 9, "slots": [2, 5], "director": "anthony_mandler",
                                                      "theme": "california_skate"})
    monkeypatch.setattr(edit_test, "published", lambda day: {"one_scene": 0, "montage": 0})
    monkeypatch.setattr(edit_test, "open_takes", lambda *a: [{"id": "x"}])
    before = START - timedelta(days=1)
    assert edit_test.active(before) and edit_test.assignment(f"{before}-5")
    assert not edit_test.active(START) and edit_test.assignment(f"{START}-5") is None


def test_a_broken_plan_stops_and_never_makes_other_reels(on):
    on(slots=[1, 3])
    with pytest.raises(ValueError, match="one slot of the day per chapter"):
        rotation.slots(START)
    on(slots=[1, 3, 9])
    with pytest.raises(ValueError):
        rotation.slots(START)
    on(**{"from": "soon"})
    with pytest.raises(ValueError):
        rotation.slots(START)


def test_delivery_check_knows_the_director_of_the_slot(on):
    assert rotation.parse_key(START.isoformat()).director == "diamond_visuals"
    assert "rotation.parse_key(slot).director" in Path(delivery_check.__file__).read_text(encoding="utf-8")


# ---------------------------------------------------------------- code that is not on main yet
def test_another_branch_can_only_send_private_test_mails(tmp_path):
    flow = yaml.safe_load(FLOW.read_text(encoding="utf-8"))
    guard, reel = flow["jobs"]["guard"], flow["jobs"]["reel"]
    stop = guard["steps"][0]
    assert stop["if"] == ("${{ github.ref != 'refs/heads/main' && (inputs.mode != 'dry-run' || inputs.hook_experiment == true "
                          "|| inputs.slot_run == true) }}")
    assert subprocess.run(["bash", "-c", stop["run"]], capture_output=True).returncode == 1
    assert reel["needs"] == "guard" and guard["steps"][1]["with"]["ref"] == "main"
    # a regular Reel always runs the code of main; a trial runs its branch with the history of main
    assert reel["steps"][0]["with"]["ref"] == "${{ " + f"{SLOT} && 'main' || github.ref" + " }}"
    names = [s.get("name", "") for s in reel["steps"]]
    history = next(k for k, n in enumerate(names) if n.startswith("Trial from another branch"))
    assert reel["steps"][history]["if"] == "${{ github.ref != 'refs/heads/main' }}"
    assert history < next(k for k, n in enumerate(names) if n.startswith("Render one Reel"))
    assert all(name in reel["steps"][history]["run"] for name in ("preview-history", "state", "?ref=main"))
    mail = next(s for s in reel["steps"] if s.get("name") == "Deliver private approval email")
    assert "inputs.mode == 'review'" in mail["if"]


# ---------------------------------------------------------------- the mail says which Reel of the EP it is
def test_the_mail_names_chapter_variant_and_effect(monkeypatch):
    monkeypatch.setattr(review, "lineup", lambda m: "DIAMOND | BLUR CLUB")
    base = {"song_label": "Song", "reel_facts": {"director": "diamond_visuals", "production": "test",
                                                 "ep": {"chapter": "0x", "variant": "B"}},
            "chapter": {"code": "0x", "variant": "B", "name": "SYSTEM OVERLOAD", "form": "effect", "effect": "motion_echo",
                        "colour": "neon_pastel", "effect_shown": [True]},
            "blur_club_mix": {"ballet_share": .55, "dance_share": .25, "club_share": .2, "light_share": 0.0}}
    assert "BLUR CLUB [0x] B" in review.mail_subject(base) and review.mail_subject(base).endswith("TEST")
    rows = dict(review.chapter_row(base))
    assert rows["KAPITEL"] == "[0x] SYSTEM OVERLOAD · Variante B: Bewegungsecho hinter dem Akzent ✓ · Neon-Pastell"
    assert rows["BILDANTEILE"] == "Ballett 55 % · Tanz 25 % · Club 20 %"
    for shown, say in (([False], "✗ nicht im Bild"), ([], "nicht umsetzbar"), ([None], "n. messbar")):
        assert say in dict(review.chapter_row(dict(base, chapter=dict(base["chapter"], effect_shown=shown))))["KAPITEL"]
    plain = dict(base["chapter"], variant="C", form="long", effect=None, effect_shown=[])
    assert "Variante C: lange Einstellungen" in dict(review.chapter_row(dict(base, chapter=plain)))["KAPITEL"]
    assert review.chapter_row({}) == []
