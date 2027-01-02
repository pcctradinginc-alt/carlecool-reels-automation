import copy
import json
import subprocess
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import numpy as np
import pytest

from carlecool import blur_club, direction, directors, material, mixes, programme, scene_store, songpool, theme_gate
from carlecool.cinematic import Shot
from carlecool.video import Video

D = "diamond_visuals"
DOC = json.loads(blur_club.CONFIG.read_text(encoding="utf-8"))
SONGS = {code: c["track_id"] for code, c in DOC["chapters"].items()}
KINDS = {"ballet": ("ballet_dance", "Ballet dance – Dark studio solo on pointe"),
         "dance": ("hiphop_archive", "Hip-hop street culture – Two dancers in dust and backlight"),
         "club": ("nightlife_dj", "packed nightclub crowd dancing in flashing light"),
         "light": ("infinite_motion", "repeating pattern of colourful light trails on a curved road"),
         "step": ("step_knot", "step knot tap dance tap dancer"),
         "rope": ("athletics", "Athlete with a red cap jumping rope between tower blocks at night")}


@pytest.fixture(autouse=True)
def _no_chapter():
    blur_club.reset()
    yield
    blur_club.reset()


def entry(kind, i=0, **kw):
    theme, title = KINDS[kind]
    out = dict(theme=theme, title=title, director="dexter_navy", private_scene=True, consent=True, source="upload",
               licence="owner licensed", dna={"quality": 0.4, "luma": 0.2, "sharpness": 500.0 + i},
               source_hash=f"film-{kind}-{i}", seconds=6.0, shared_ballet=kind == "ballet",
               shared_archive_routes=[["visual_sampling", "hiphop_archive"]] if kind == "dance" else [])
    return dict(out, **kw)


# ---------------------------------------------------------------- what belongs here

def test_only_approved_private_scenes_belong_to_a_world():
    rule = theme_gate.topic_rule(D, "blur_club")
    for kind in blur_club.GROUPS:
        assert blur_club.group(entry(kind)) == kind
        assert blur_club.group(entry(kind, consent=False)) is None
        assert blur_club.group(entry(kind, private_scene=False)) is None
        assert theme_gate.topic_reason(entry(kind)["title"], "", rule) is None
    assert blur_club.group(entry("club", title="Rotating gears of a machine")) is None
    assert blur_club.group(entry("dance", title="Hip-hop street culture – Night driving")) is None
    assert blur_club.group(entry("ballet", title="Ballet dance – Urban costume and dance montage")) is None
    assert theme_gate.topic_reason("Boxer in a nightclub", "", rule)


def test_what_the_owner_excluded_stays_out():
    for title in ("DJ and dancing crowd in a dark nightclub", "hands on turntables in a club", "festival crowd dancing at night",
                  "concert stage and party crowd"):
        assert blur_club.group(entry("club", title=title)) is None, title
    for title in ("Ballet dance – parade with majorettes", "Ballet dance – night procession"):
        assert blur_club.group(entry("ballet", title=title)) is None, title
    # ballet from Creative Commons videos is not shared with this director: its author has to be named
    assert blur_club.group(entry("ballet", shared_ballet=None)) is None


def test_step_dance_only_where_it_fits_the_underground():
    assert blur_club.group(entry("step")) == "dance"
    assert blur_club.group(entry("step", dna={"luma": 0.5})) is None
    assert blur_club.group(entry("step", dna={})) is None                      # not measured: not dark
    # all step dance counts as one film: at most one scene per Reel, then a rest
    assert blur_club.film(entry("step", 1)) == blur_club.film(entry("step", 2))
    assert blur_club.film(entry("dance", 1)) != blur_club.film(entry("dance", 2))
    assert blur_club.group(entry("ballet", title="ballet dance – street dance in a crowd")) == "dance"


def test_rope_skipping_is_a_dancing_body_and_no_other_sport_comes_with_it():
    rule = theme_gate.topic_rule(D, "blur_club")
    for theme, title in (KINDS["rope"], ("boxing", "Boxer in a hoodie skipping rope in a dark gym"),
                         ("hiphop_archive", "Woman dancing with a green jump rope at night, hip hop footwork")):
        e = entry("dance", theme=theme, title=title)
        assert blur_club.group(e) == "dance" and blur_club.rope(e), title
        assert theme_gate.topic_reason(title, "", rule) is None, title
    night = entry("light", title="Woman with a spinning red rope at night, repeating steps")
    assert blur_club.group(night) == "light" and blur_club.rope(night)
    for theme, title in (("athletics", "Athlete doing pull-ups at sunset and jumping rope under floodlights"),
                         ("athletics", "Athlete on the last hurdle at night"), ("boxing", "Boxer leaning on the ring ropes"),
                         ("boxing", "Boxer shadowboxing in a dark gym"), ("summer_holidays", "Summer jump on a rope swing into the sea")):
        e = entry("rope", theme=theme, title=title)
        assert blur_club.group(e) is None and not blur_club.rope(e), title
    assert theme_gate.topic_reason("Athlete on the last hurdle at night", "", rule)
    # the same words open no other theme
    sport = theme_gate.topic_rule("woodkid", "ballet_dance")
    assert theme_gate.topic_reason(KINDS["rope"][1], "", sport)


@pytest.mark.parametrize("song, variant, ropes", [("00", "A", 1), ("0x", "B", 1), ("ff", "B", 2)])
def test_every_reel_is_offered_rope_skipping_and_an_overlay_a_second_one(song, variant, ropes):
    reel = blur_club.use(SONGS[song], variant)
    before, after = blur_club.counts(16, reel["shares"]), blur_club.offers(16, reel)
    assert after["rope"] == ropes and after["dance"] >= blur_club.least({})["dance"] + blur_club.RESERVE
    assert {k: v for k, v in after.items() if k not in ("dance", "rope")} == {k: v for k, v in before.items() if k != "dance"}


# ---------------------------------------------------------------- chapters

def test_the_settings_are_checked():
    assert blur_club.check(copy.deepcopy(DOC))
    assert blur_club.settings()["shares"] == {
        "start": {"ballet": 0.60, "dance": 0.20, "club": 0.15, "light": 0.05},
        "goal": {"ballet": 0.45, "dance": 0.35, "club": 0.15, "light": 0.05}}

    def broken(change):
        doc = copy.deepcopy(DOC)
        change(doc)
        with pytest.raises(ValueError, match="blur-club.json"):
            blur_club.check(doc)
    broken(lambda d: d["shares"]["start"].update(ballet=0.7))
    broken(lambda d: d.update(phase="later"))
    broken(lambda d: d["chapters"]["00"].update(track_id=SONGS["ff"]))
    broken(lambda d: d["chapters"]["00"]["shares"].update(ballet=0.4, dance=0.4))    # no longer the agreed average
    broken(lambda d: d["chapters"]["0x"].update(effects=["glitter"]))
    for bars in (8, 14, 20):                                                         # 13.6, 23.8 and 34 s: too short, no whole phrase, too long
        broken(lambda d: d["chapters"]["0x"]["variants"]["A"].update(bars=bars))    # noqa: B023
    broken(lambda d: d["chapters"]["0x"]["scenes"].update(movement="wild"))


def test_every_chapter_has_three_different_ideas():
    for code, song in SONGS.items():
        reels = [blur_club.use(song, v) for v in "ABC"]
        assert [r["form"] for r in reels] == ["cut", "effect", "long"]
        assert [bool(r["effect"]) for r in reels] == [False, True, False]
        assert len({r["start_s"] for r in reels}) >= 2
    first = {code: blur_club.use(song, "B")["effect"] for code, song in SONGS.items()}
    assert len(set(first.values())) == 3                                       # one carrying effect per chapter
    with pytest.raises(ValueError, match="EP"):
        blur_club.use("123")
    with pytest.raises(ValueError, match="variant"):
        blur_club.use(SONGS["00"], "D")


def test_variants_and_effects_take_turns_and_no_effect_is_in_every_reel():
    history, effects = [], []
    for i in range(24):
        reel = blur_club.use(SONGS["00"], "", history, str(i))
        history.append({"theme": "blur_club", "chapter": "00", "variant": reel["variant"], "carry": reel["effect"] or ""})
        effects.append(reel["effect"])
    names = [h["variant"] for h in history]
    assert all(names[i:i + 3].count(v) == 1 for i in range(0, 24, 3) for v in "ABC")
    assert effects.count("blur_to_sharp") == 4 and effects.count(None) == 16   # a trademark, not a template
    # another chapter has its own turn
    assert blur_club.use(SONGS["ff"], "", history, "1")["code"] == "ff"


def test_goal_phase_moves_every_chapter_to_the_long_term_shares():
    doc = dict(copy.deepcopy(DOC), phase="goal")
    with patch.object(blur_club, "settings", return_value=doc):
        for chapter in doc["chapters"].values():
            now = blur_club.shares_of(chapter)
            assert sum(now.values()) == pytest.approx(1)
            assert now["dance"] > chapter["shares"]["dance"] and now["ballet"] < chapter["shares"]["ballet"]
        assert blur_club.shares_of(None) == doc["shares"]["goal"]


def test_song_part_lands_on_the_bar_that_was_meant():
    reel = blur_club.use(SONGS["0x"], "A")
    bar = 240 / 141
    part = blur_club.song_part(reel, 141)
    assert part["fixed_start"] == pytest.approx(47.47 - bar / 2, abs=0.01)     # the first downbeat after it is the one
    assert part["min"] < 12 * bar < part["max"] and part["max"] - part["min"] < bar
    for code, song in SONGS.items():                                          # no excerpt runs over the end of its song
        for v, chosen in DOC["chapters"][code]["variants"].items():
            blur_club.use(song, v)
            assert 20 <= blur_club.song_part(blur_club.REEL, 141)["target"] <= 30         # owner, 2 Jan: 20 to 30 seconds
            assert chosen["start_s"] + blur_club.song_part(blur_club.REEL, 140)["max"] < {"00": 124.0, "0x": 124.0, "ff": 118.0}[code]


def test_the_ep_songs_are_only_for_this_theme():
    own = blur_club.song_pool()
    assert own["playlist_url"].endswith("/sets/blur-club") and own["mode"] == "playlist"
    assert songpool.load()["playlist_url"] != own["playlist_url"]
    assert not hasattr(mixes.of("grace_grit"), "song_pool")


def test_a_chapter_sets_the_shot_lengths():
    plan = {"cut": {"avg": [1, 2], "min": 0.3, "max": 3.0, "sync": "kick"}, "look": {"slowmo": 0.5}, "bildwelt": "x"}
    assert blur_club.direct(plan) is plan                                      # no chapter: nothing changes
    blur_club.use(SONGS["ff"], "C")
    out = blur_club.direct(plan)
    assert out["cut"] == dict(DOC["long_cut"], sync="kick") and out["bildwelt"] == "x"
    assert out["look"]["slowmo_share"] == DOC["long_cut"]["slowmo"] and plan["cut"]["max"] == 3.0
    told = blur_club.story()
    assert told["max_shots"] == blur_club.LONG_SHOTS[12] and told["beat_zoom"] == "on" and told["carry"] is None
    blur_club.use(SONGS["ff"], "B")
    assert blur_club.story() == {"carry": "double_exposure", "beat_zoom": "off", "end_card": True, "loop": True, "must": True,
                                 "movement": DOC["chapters"]["ff"]["movement"]}


def test_on_demand_only_and_other_mixes_untouched():
    cfg = directors.get(D)["themes"]["blur_club"]
    assert cfg["rotation"] == "off" and cfg["private_only"] and "mix" not in cfg
    assert "blur_club" not in programme.theme_candidates(D)
    assert mixes.of("grace_grit").TARGET == 0.7 and mixes.of("street_sports") is None and mixes.of(None) is None
    both = {0: "ballet", 1: "ballet", 2: "hiphop", 3: "hiphop"}
    grit = mixes.of("grace_grit")
    assert mixes.missing(grit, both) == [] and mixes.missing(grit, both, {3}) == ["hiphop"]   # two of each, as before
    normal = direction.reel_plan(D, "street_sports", [], "x")
    if normal["bildwelt"] != "mono_graphic":
        assert normal["grade"][-1] == direction.tint_filter(normal["colour_hex"], 0.07)


# ---------------------------------------------------------------- selection

def _index(**n):
    n = {"ballet": 4, "dance": 2, "club": 2, "light": 1, **n}
    kinds = [kind for kind in blur_club.GROUPS for _ in range(n[kind])]
    return {f"scene-{k:032x}": entry(kind, k) for k, kind in enumerate(kinds)}


def test_material_check_needs_ballet_dance_and_club():
    index = _index()
    with patch.object(scene_store, "configured", return_value=True), \
            patch.object(scene_store, "runtime", return_value=(None, None, index)), patch.object(scene_store, "fetch"):
        found = material.estimate(D, "blur_club", set())
        assert found["ready"] and found["private_groups"] == {"ballet": 4, "dance": 2, "club": 2, "light": 1}
        assert not material.estimate(D, "blur_club", {f"scene-{k:032x}" for k in (4, 5)})["ready"]    # no dance left
        assert material.estimate(D, "blur_club", {f"scene-{8:032x}"})["ready"]                        # light is a guest
        data = {}
        scene_store.hydrate(data, D, "blur_club", set(), set(), set(), 12)
        assert set(data["clips"]) == set(index)
        data = {}
        scene_store.hydrate(data, "woodkid", "blur_club", set(), set(), set(), 12)
        assert not data.get("clips")


def test_scenes_are_chosen_for_their_chapter():
    calm, wild = DOC["chapters"]["00"]["scenes"], DOC["chapters"]["0x"]["scenes"]
    slow, hard, still = {"fit": "flow"}, {"fit": "hit"}, {"fit": "hold"}
    e = entry("ballet", title="Ballet dance – solo in a studio")
    assert blur_club.suits(e, slow, calm) > blur_club.suits(e, hard, calm)
    assert blur_club.suits(e, hard, wild) > blur_club.suits(e, slow, wild) > blur_club.suits(e, still, wild)
    assert blur_club.suits(dict(e, dna={"luma": 0.95}), slow, calm) < blur_club.suits(e, slow, calm)
    street = dict(e, title="Ballet dance – solo on a concrete bridge")
    assert blur_club.suits(street, slow, calm) > blur_club.suits(e, slow, calm)
    assert 0 <= blur_club.suits(dict(e, dna={}), None, calm) <= 1              # nothing measured: neutral, not refused
    entries = {f"s{i}": e for i in range(6)} | {f"b{i}": dict(e, dna={"luma": 0.95}) for i in range(6)}
    records = dict.fromkeys(entries, slow)
    assert blur_club.suited(entries, records, calm, 4) == {f"s{i}" for i in range(6)}
    assert len(blur_club.suited(entries, records, calm, 9)) == 9               # small archive: the next best fill up
    assert blur_club.suited(entries, records, None, 4) == set(entries)


def test_a_film_rests_after_it_was_shown():
    now = datetime(2026, 12, 31, tzinfo=timezone.utc)
    ago = lambda days: (now - timedelta(days=days)).isoformat()  # noqa: E731
    index = {f"{film}{n}": entry("ballet", source_hash=film) for film in "abcd" for n in (1, 2)}
    used = {"a1": ago(1), "b2": ago(3), "c1": ago(30)}
    assert blur_club.rested(index, index, used, 2, now) == {"c1", "c2", "d1", "d2"}    # the other scene of a film rests too
    # too few films: the one shown longest ago comes back first
    assert blur_club.rested(index, index, used, 3, now) == {"b1", "b2", "c1", "c2", "d1", "d2"}
    assert blur_club.rested(index, index, {}, 2, now) == set(index)


def _pool(index, limit=8, **kw):
    videos = {cid: Video(cid, "upload", path=cid) for cid in index}

    def found(scoped, **how):
        return [videos[c] for c in scoped["clips"] if c not in how["exclude"]][:how["limit"]]
    with patch.object(scene_store, "runtime", return_value=(None, None, index)), \
            patch.object(scene_store, "motion", return_value={}), \
            patch.object(scene_store, "hydrate", side_effect=lambda data, *a, **k: data.setdefault("clips", {}).update(index)), \
            patch("carlecool.library.candidates", side_effect=found), \
            patch.object(blur_club, "steady", side_effect=lambda v, smooth=True: v), \
            patch.object(blur_club, "lit", side_effect=lambda v: v):
        return blur_club.pool({}, limit, set(), set(), set(), {}, None, **kw)


def test_pool_fails_closed_when_a_world_is_missing():
    for world in ("ballet", "dance", "club"):
        with pytest.raises(ValueError, match=world):
            _pool(_index(**{world: 0}))
    assert _pool(_index(light=0))
    with pytest.raises(ValueError):
        _pool(_index(), director="woodkid")


def test_one_scene_per_film_while_there_are_enough_films():
    index = _index(ballet=12, dance=4, club=4)
    for n, cid in enumerate(c for c, e in index.items() if blur_club.group(e) == "ballet"):
        index[cid]["source_hash"] = f"film-{n // 2}"                           # two scenes each of six films
    films = [index[v.id]["source_hash"] for v in _pool(index)]
    assert len(films) == len(set(films))
    for cid, e in index.items():
        if blur_club.group(e) == "ballet":
            e["source_hash"] = "one film"
    films = [index[v.id]["source_hash"] for v in _pool(index)]
    assert films.count("one film") == blur_club.MIN_CLIPS["ballet"]            # only as many as the Reel cannot do without


def test_rope_skipping_is_in_every_choice_but_never_crowds_the_dancers_out():
    ropes = {f"rope-{n}": entry("rope", 90 + n, dna={"quality": 0.4, "luma": luma, "sharpness": 500.0})
             for n, luma in enumerate([0.6] * 4 + [0.1] * 12)}
    index = _index(ballet=14, dance=9, club=6, light=3) | ropes
    for song, variant, most in (("0x", "A", 1), ("ff", "B", 2)):
        blur_club.use(SONGS[song], variant)
        picked = [v.id for v in _pool(index, 14)]
        assert len(set(picked) & set(ropes)) == most, song
        assert sum(blur_club.group(index[c]) == "dance" and c not in ropes for c in picked) >= 2
    assert not any(index[c]["dna"]["luma"] > 0.5 for c in set(picked) & set(ropes))   # the overlay needs the dark ones
    assert not set(ropes) & {v.id for v in _pool({c: e for c, e in index.items() if c not in ropes}, 14)}


def test_long_takes_come_from_long_scenes():
    index = _index(ballet=12, dance=4, club=4, light=2)
    for n, e in enumerate(index.values()):
        e["seconds"] = 9.0 if n % 2 else 5.0
    blur_club.use(SONGS["00"], "C")
    assert {index[v.id]["seconds"] for v in _pool(index)} == {9.0}


def test_counts_follow_the_chapter():
    assert blur_club.counts(14) == {"ballet": 8, "dance": 3, "club": 2, "light": 1}
    assert blur_club.counts(14, blur_club.use(SONGS["0x"], "A")["shares"])["light"] == 0
    for limit in (8, 14, 20, 24):
        assert all(n > blur_club.MIN_CLIPS[g] or g == "light" for g, n in blur_club.counts(limit).items())


def test_a_quota_never_empties_a_world():
    groups = {0: "club", 1: "club", 2: "ballet", 3: "ballet", 4: "ballet", 5: "ballet", 6: "dance", 7: "dance"}
    assert not any(blur_club.keeps_mix(i, groups, range(8), 7) for i in groups)
    assert blur_club.keeps_mix(99, groups, range(8), 7)


def test_the_scene_check_may_still_take_a_clip_after_the_quotas():
    """Run 51532035061: the quotas left two dance clips, the scene check took one, no Reel came out."""
    kinds = [g for g, n in blur_club.counts(14).items() for _ in range(n)]
    groups = dict(enumerate(kinds))
    left = set(groups)
    for i in groups:                      # every quota takes whatever it may take
        if blur_club.keeps_mix(i, groups, left, 9):
            left.discard(i)
    for g, least in blur_club.MIN_CLIPS.items():
        assert sum(groups[i] == g for i in left) - 1 >= least or g == "light"
    assert mixes.missing(blur_club, groups, set(groups) - left) == []
    assert mixes.missing(blur_club, groups, {i for i, g in groups.items() if g == "club"}) == ["club"]


# ---------------------------------------------------------------- screen time

def test_shares_are_guides_and_the_fixed_floor_stays_hard():
    groups = {0: "ballet", 1: "dance", 2: "club", 3: "light"}
    shots = lambda *lengths: [Shot(i, 0.0, d) for i, d in enumerate(lengths) if d]  # noqa: E731
    good = blur_club.ratio(shots(6, 2, 1.5, 0.5), groups)
    assert good["ok"] and good["far_off"] == [] and good["ballet_share"] == 0.6
    free = blur_club.ratio(shots(3, 4, 3, 0), groups)                         # far from 60/20/15/5, still this EP
    assert free["ok"] and free["far_off"] == ["ballet", "dance"]
    assert not blur_club.ratio(shots(3, 1, 6, 0), groups)["ok"]                # a club film with a little ballet
    assert not blur_club.ratio([*shots(6, 2, 1, 0), Shot(9, 0.0, 0.5)], groups)["ok"]   # one foreign clip is one too many
    assert not blur_club.ratio([], groups)["ok"]
    blur_club.use(SONGS["0x"], "A")
    assert blur_club.ratio(shots(4.5, 3.5, 2, 0), groups)["far_off"] == []


def test_balance_only_corrects_a_world_that_is_far_off():
    groups = {**{i: "club" for i in range(5)}, **{i: "ballet" for i in range(5, 15)}, **{i: "dance" for i in range(15, 19)}}
    durations = [6.0] * 19
    lengths = [1.0, 0.8, 1.2, 1.0, 1.6, 0.9, 1.1, 1.0, 1.0, 1.0]
    board = [Shot(i, 0.0, d) for i, d in enumerate(lengths)]                   # 5.6 of 10.6 s club
    out = blur_club.balance(board, durations, groups, range(19), {0, 4, 9})
    assert blur_club.ratio(out, groups)["ok"] and blur_club.ratio(out, groups)["far_off"] == []
    assert blur_club.ratio(board, groups)["far_off"]
    assert [s.duration for s in out] == lengths
    assert [out[k] for k in (0, 4, 9)] == [board[k] for k in (0, 4, 9)]
    near = [Shot(i, 0.0, 1.0) for i in (5, 6, 7, 8, 9, 15, 16, 17, 0, 1)]      # 50 / 30 / 20: close enough, left alone
    assert blur_club.balance(near, durations, groups, range(19)) == near
    blur_club.use(SONGS["00"], "C")
    takes = [Shot(5, 0.0, 5.0), Shot(0, 0.0, 5.0)]                             # two long takes are chosen for their picture
    assert blur_club.balance(takes, durations, groups, range(19)) == takes
    assert blur_club.balance([Shot(5, 0.0, 5.0), Shot(99, 0.0, 5.0)], [6.0] * 100, groups, range(19))[1].source_index != 99


def test_a_long_reel_opens_and_ends_on_dancing_bodies():
    from carlecool.cinematic import Shot
    blur_club.use(SONGS["00"], "C")
    groups = {0: "ballet", 1: "ballet", 2: "dance", 3: "club", 4: "light", 5: "ballet"}
    lengths, scores = [9.0, 9.0, 9.0, 9.0, 9.0, 4.0], [0.6, 1.0, None, None, None, 0.9]
    board = [Shot(4, 0.0, 3.4), Shot(1, 0.0, 3.6), Shot(4, 3.4, 6.4)]
    out, clip = blur_club.stage(board, lengths, groups, range(6), None, scores)
    assert [groups[s.source_index] for s in out] == ["ballet", "dance", "ballet"] and clip is None
    assert out[-1].source_index == 1 and len({s.source_index for s in out}) == 3
    assert [s.duration for s in out] == [3.4, 3.6, 6.4]                        # the cuts stay on the music
    assert blur_club.stage(out, lengths, groups, range(6), None, scores)[0] == out
    fits = [Shot(2, 1.0, 3.4), Shot(3, 2.0, 3.6), Shot(1, 0.5, 6.4)]           # a board that fits is left alone
    assert blur_club.stage(fits, lengths, groups, range(6), None, scores)[0] == fits
    details = {"edit_plan": [{"source_index": s.source_index, "duration": s.duration} for s in out], "payoff": {}}
    assert blur_club.signature(details, groups, [])["payoff"] == "ballet"


def test_dancing_bodies_fill_at_least_half_of_every_form():
    from carlecool.cinematic import Shot
    groups = {0: "ballet", 1: "club", 2: "light", 3: "ballet"}
    for variant in "ABC":
        blur_club.use(SONGS["00"], variant)
        board = [Shot(0, 0.0, 3.0), Shot(1, 0.0, 4.0), Shot(2, 0.0, 3.0)]
        assert not blur_club.ratio(board, groups)["ok"]
        assert blur_club.ratio(blur_club.balance(board, [9.0] * 4, groups, range(4), {0}), groups)["ok"]


# ---------------------------------------------------------------- opening and payoff

def test_a_dancer_opens_and_a_sharp_dancing_scene_is_the_payoff():
    groups = {0: "club", 1: "light", 2: "ballet", 3: "ballet", 4: "ballet", 5: "dance"}
    dna = [{"sharpness": s} for s in (4000, 3000, 700, 2000, 1200, 2500)]
    assert blur_club.openers(groups, dna) == {2, 3, 4, 5}
    assert blur_club.openers(groups, dna, {5}) == {2, 3, 4}
    best = blur_club.payoffs(groups, dna)
    assert set(best) == {3, 4} and best[3] > best[4]
    dna[4]["motion"], dna[3]["motion"] = 40.0, 3.0   # both sharp: the turn wins over the held pose
    best = blur_club.payoffs(groups, dna)
    assert best[4] > best[3]
    blur_club.use(SONGS["0x"], "A")                                            # SYSTEM OVERLOAD: street dance may carry it
    assert set(blur_club.payoffs(groups, dna)) == {3, 5}
    edit = {"edit_plan": [{"source_index": 2}, {"source_index": 0}, {"source_index": 5}], "payoff": {"clip": 5}}
    assert blur_club.signature(edit, groups, dna) == {
        "code": "0x", "variant": "A", "name": "SYSTEM OVERLOAD", "form": "cut", "effect": None, "colour": "urban_raw",
        "opening": "ballet", "payoff": "dance", "clips": 3, "ending": "plain", "effect_shown": []}


def test_stage_sets_the_payoff_and_removes_a_doubled_clip():
    groups = {**{i: "club" for i in range(4)}, 4: "ballet", 5: "ballet", 6: "dance", 7: "dance"}
    board = [Shot(i, 0.0, 1.0) for i in (0, 0, 6, 2, 1, 7, 0)]
    scores = [None] * 4 + [0.5, 1.0, None, None]
    out, clip = blur_club.stage(board, [5.0] * 8, groups, range(8), 3, scores)
    assert clip == 5 and out[3].source_index == 5 and out[1].source_index == 2  # 2 became free
    assert out[0] == board[0] and out[-1] == board[-1] and [s.duration for s in out] == [1.0] * 7
    again, clip = blur_club.stage(out, [5.0] * 8, groups, range(8), 3, scores)
    assert again == out and clip == 5
    assert blur_club.stage(board, [5.0] * 8, groups, range(8), None, scores)[1] is None


def test_profile_is_valid():
    assert direction.validate(D) == []
    json.dumps(directors.get(D))


# ---------------------------------------------------------------- strobe and black

def _write(path, levels, fps=24):
    frames = b"".join(np.full((160, 90), v, np.uint8).tobytes() for v in levels)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", "90x160", "-r", str(fps),
                    "-i", "-", "-pix_fmt", "yuv420p", "-c:v", "libx264", "-crf", "10", str(path)],
                   input=frames, check=True)
    return Video("scene-x", "upload", path=str(path))


def test_strobe_is_measured_and_smoothed(tmp_path):
    calm = _write(tmp_path / "calm.mp4", [40 + (i % 48) for i in range(96)])
    assert blur_club.flashes_per_second(calm.path) == 0 and blur_club.steady(calm) is calm
    two = _write(tmp_path / "two.mp4", [230 if i % 12 < 3 else 20 for i in range(96)])
    assert blur_club.flashes_per_second(two.path) == 2
    strobe = _write(tmp_path / "strobe.mp4", [230 if i % 3 == 0 else 20 for i in range(96)])
    assert blur_club.flashes_per_second(strobe.path) >= 7
    safe = blur_club.steady(strobe)
    assert safe.id == strobe.id and safe.path != strobe.path
    assert blur_club.flashes_per_second(safe.path) <= blur_club.SCENE_FLASHES < blur_club.MAX_FLASHES
    assert blur_club.steady(strobe, smooth=False) is None  # ballet stays sharp: another scene instead


def test_the_finished_reel_is_checked_too(tmp_path):
    calm = _write(tmp_path / "calm.mp4", [40 + (i % 48) for i in range(96)])
    strobe = _write(tmp_path / "strobe.mp4", [230 if i % 3 == 0 else 20 for i in range(96)])
    assert blur_club.flashing(calm.path) is None and blur_club.flashing(strobe.path) >= 7


def test_black_stretches_are_cut_off(tmp_path):
    whole = _write(tmp_path / "whole.mp4", [60] * 72)
    assert blur_club.lit(whole) is whole
    part = _write(tmp_path / "part.mp4", [4] * 24 + [70] * 72 + [4] * 24)
    out = blur_club.lit(part)
    assert out.path != part.path and out.duration == pytest.approx(3.0, abs=0.05)
    assert blur_club.lit(out) is out
    assert blur_club.lit(_write(tmp_path / "black.mp4", [4] * 48 + [70] * 24)) is None


# ---------------------------------------------------------------- the line at the start
def test_the_green_of_the_title_arrives_in_the_video(tmp_path):
    """Owner, 31 Dec: the title in the signature green, same font. Measured after encoding, where thin strokes lose colour."""
    from PIL import Image

    from carlecool import hooktext
    size, green = (1080, 1920), np.array([0x7E, 0xD9, 0x57])
    lead = blur_club.zones("0x", "neon_pastel")["sign"]
    png = hooktext.make_signature_png("carl e cool", "blur club [0x]", *size, tmp_path / "title.png", lead)
    usual = hooktext.make_signature_png("carl e cool", "blur club [0x]", *size, tmp_path / "usual.png")
    solid = np.array(Image.open(png))
    solid = (solid[..., 3] > 250) & (np.abs(solid[..., :3].astype(int) - green).max(-1) < 6)      # the middle of the strokes
    assert solid.sum() > 800
    for behind in ("0x26242f", "0xd8cfd6"):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color={behind}:s=1080x1920:r=24:d=0.25", "-i", str(png),
                        "-filter_complex", "overlay=0:0,format=yuv420p", "-c:v", "libx264", "-preset", "veryfast", "-b:v", "8M",
                        str(tmp_path / "a.mp4")], check=True)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(tmp_path / "a.mp4"), "-frames:v", "1", str(tmp_path / "a.png")], check=True)
        seen = np.median(np.array(Image.open(tmp_path / "a.png").convert("RGB"))[solid], axis=0)
        assert np.abs(seen - green).max() < 16, seen                                              # it was 42 away before
    # the same place and nearly the same width as every other Reel
    a, b = (Image.open(p).getchannel("A").point(lambda v: 255 * (v > 200)).getbbox() for p in (png, usual))
    assert max(abs(x - y) for x, y in zip(a, b)) <= 4


def test_the_signature_line_has_the_green_of_the_cover_and_stays_readable(tmp_path):
    from PIL import Image

    from carlecool import hooktext
    lead = blur_club.zones("0x", "neon_pastel")["sign"]
    assert lead == "#7ed957" == blur_club.zones("ff", "cover_pastel")["sign"]
    own = Image.open(hooktext.make_signature_png("carl e cool", "blur club [0x]", 540, 960, tmp_path / "a.png", lead))
    usual = Image.open(hooktext.make_signature_png("carl e cool", "blur club [0x]", 540, 960, tmp_path / "b.png"))

    def ink(image):          # the brightest solid pixel of the line
        return max((p for p in image.getdata() if p[3] > 200), key=lambda p: sum(p[:3]))
    assert max(abs(a - b) for a, b in zip(ink(own), (126, 217, 87))) < 12 and ink(usual)[:3] != ink(own)[:3]
    window = Image.new("RGBA", own.size, (200, 220, 170, 255))                 # a bright window in the colour of the chapter
    seen = Image.alpha_composite(window, own).convert("L")
    box = own.getbbox()
    values = list(seen.crop(box).getdata())
    assert max(values) - min(values) > 110
