"""Audit 13 Dec, run 49080509183: a motorsport focus Reel opened on horses, tagged #surfing
#equestrian and left out three Formula racing clips. Theme membership is now mandatory."""
from pathlib import Path
from types import SimpleNamespace

import reel_source
import pytest

from carlecool import reel_run, stylegate, theme_gate, video

RUN_TITLES_OFF = ["Horses in the mountains", "Slow-motion surfing", "Woman playing tennis with a friend",
                  "horse racing, racehorse, jockey, starting gate, race track", "dragon boat racing paddling",
                  "Dogs, horses and a cowboy", "Speeding Supercar Kicking Up Sand"]
RUN_TITLES_ON = ["Formula racing driver profile before the race", "Formula racing onboard wheel and track",
                 "Formula racing pit crew reaction at the guardrail", "karting track, go kart track, racing track",
                 "Ayrton Senna 1991 United States GP", "Racing car on track at night"]


@pytest.fixture
def motorsport(monkeypatch):
    monkeypatch.setenv("CARLECOOL_FOCUS", "motorsport mix")
    monkeypatch.setattr(stylegate, "PEOPLE_ALL", True)


@pytest.mark.parametrize("title", RUN_TITLES_OFF)
def test_focus_rejects_other_subjects_from_the_run(motorsport, title):
    assert theme_gate.reason(title, "race track") is not None


@pytest.mark.parametrize("title", RUN_TITLES_ON)
def test_focus_keeps_the_focus_sport(motorsport, title):
    assert theme_gate.reason(title) is None


def test_loose_search_query_proves_nothing_when_a_title_exists(motorsport):
    # Pixabay returned horses for "race car"; the query only counts for untitled clips
    assert theme_gate.reason("Horses in the mountains", "race car") is not None
    assert theme_gate.reason("", "race car") is None


def test_person_focus_uses_the_sport_and_its_legends(monkeypatch):
    monkeypatch.setenv("CARLECOOL_FOCUS", "Ayrton Senna")
    assert theme_gate.reason("Senna in the pit lane") is None
    assert theme_gate.reason("Michael Schumacher at Monaco") is None
    assert theme_gate.reason("boxing gym sparring") is not None


def test_sport_focus_without_family_uses_its_group(monkeypatch):
    monkeypatch.setenv("CARLECOOL_FOCUS", "skate legends")
    assert theme_gate.reason("skateboarder kickflip in the park") is None
    assert theme_gate.reason("tennis serve") is not None


def test_sports_theme_without_focus_keeps_general_rule(monkeypatch):
    monkeypatch.delenv("CARLECOOL_FOCUS", raising=False)
    monkeypatch.setattr(stylegate, "PEOPLE_ALL", True)
    assert theme_gate.reason("Horses in the mountains") is None  # equestrian is a sport
    assert theme_gate.reason("Kitchen sink and faucet") == "no sport in title"


def test_other_themes_are_untouched(monkeypatch):
    monkeypatch.delenv("CARLECOOL_FOCUS", raising=False)
    monkeypatch.setattr(stylegate, "PEOPLE_ALL", False)
    assert theme_gate.reason("Kitchen sink and faucet") is None


def test_focus_scene_check_asks_for_the_focus_sport(motorsport):
    prompts = theme_gate.scene_prompts(("a tennis match",))
    assert prompts and all("tennis" not in p for p in prompts)
    assert any("rac" in p for p in prompts)


def test_violations_name_every_off_theme_clip(motorsport):
    clips = [SimpleNamespace(id="a", title=t, query="race car") for t in RUN_TITLES_ON[:2]]
    clips.append(SimpleNamespace(id="66yIyw5v0j", title="Horses in the mountains", query="race car"))
    assert theme_gate.violations(clips) == ["66yIyw5v0j (not motorsport)"]


def test_focus_minimum_fails_instead_of_filling_up(monkeypatch):
    monkeypatch.setenv("CARLECOOL_MIN_QUALITY", "on")
    monkeypatch.setitem(video.COVERR_BLOCK, "status", None)  # whatever ran before: another message then
    with pytest.raises(reel_run.QualityTooLow, match="motorsport clips"):
        reel_run.check_quality([Path("a"), Path("b"), Path("c")], 12, {}, length=18.0, what="motorsport clips")


def test_every_selection_path_uses_the_gate():
    src = reel_source.text()
    assert "themes.sports_title_ok(" not in src  # no path keeps the weaker "any sport" rule
    assert src.count("_theme_gate.clip_reason(") >= 3  # library, stock, every selected clip
    assert "_theme_gate.violations(used_clips)" in src  # rendered sources re-checked
    assert "using theme montage" not in src


# --- 13 Dec, second pass: archive titles in other languages, critic, self-check -------------

def _focus(monkeypatch, word):
    monkeypatch.setenv("CARLECOOL_FOCUS", word)


def test_dutch_boxing_titles_of_the_failed_runs_belong_to_boxing(monkeypatch):
    _focus(monkeypatch, "boxing mix")
    for title in ("BEP VAN KLAVEREN ONTTROONT CHRISTOFORIDES - BOKSEN", "Bokswedstrijd Holland-Duitsland",
                  "Championnat de France de boxe", "Boxkampf in Berlin"):
        assert theme_gate.reason(title) is None, title
    assert theme_gate.reason("Boxes of apples on a market") == "not boxing"


def test_foreign_gym_running_and_motorsport_titles(monkeypatch):
    _focus(monkeypatch, "gym mix")
    assert theme_gate.reason("Krachtsport in Amsterdam") is None
    assert theme_gate.reason("Ronnie Coleman bodybuilding") is None
    assert theme_gate.reason("Atletiekwedstrijden van de padvinders") == "not gym"
    _focus(monkeypatch, "running jogging track")
    assert theme_gate.reason("Atletiekwedstrijden van de padvinders") is None
    _focus(monkeypatch, "motorsport mix")
    assert theme_gate.reason("Autoraces op het circuit van Zandvoort") is None
    assert theme_gate.reason("Grote Prijs voor renpaarden op de racebaan") is not None  # horses
    assert theme_gate.reason("Negende rit Den Haag Brussel") == "not motorsport"


def test_critic_cannot_score_an_off_theme_opening_well(monkeypatch):
    from types import SimpleNamespace as V
    _focus(monkeypatch, "motorsport mix")
    clips = [V(id="h", title="Horses in the mountains", query=""), V(id="f", title="Formula racing", query="")]
    details = {"used_sources": [0, 1], "edit_plan": [{"source_index": 0}, {"source_index": 1}]}
    issues = theme_gate.edit_issues(clips, details)
    assert issues[0].startswith("opening clip off theme: h")
    verdict = theme_gate.judge({"score": 0.887, "issues": []}, issues)
    assert verdict["score"] <= 0.3 and verdict["issues"] and verdict["theme_issues"] == issues
    ok = theme_gate.judge({"score": 0.887, "issues": []},
                          theme_gate.edit_issues(clips, {"used_sources": [1], "edit_plan": [{"source_index": 1}]}))
    assert ok == {"score": 0.887, "issues": []}
