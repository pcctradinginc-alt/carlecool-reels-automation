from types import SimpleNamespace

from carlecool import treatment


def features(length=32.0, bpm=120.0, phrase_energy=(0.3, 0.4, 0.9, 0.6), hook_at=0.0, downbeats=True):
    beat = 60.0 / bpm
    beats = [round(k * beat, 4) for k in range(int(length / beat))]
    phrase_len = 4 * 4 * beat
    energy = [phrase_energy[min(len(phrase_energy) - 1, int(b // phrase_len))] for b in beats]
    return SimpleNamespace(bpm=bpm, energy=0.5, beat_phase=0.0, hook_at=hook_at,
                           beats=tuple(beats), beat_energy=tuple(energy),
                           downbeats=tuple(beats[::4]) if downbeats else ())


def test_phrases_follow_the_bar_grid():
    items = treatment.phrases(features(), 32.0)
    assert [p.start for p in items] == [0.0, 8.0, 16.0, 24.0]
    assert items[-1].end == 32.0
    assert all(p.bars == 4 for p in items)
    assert items[2].lift > 0.4


def test_short_tail_joins_the_last_phrase():
    items = treatment.phrases(features(length=34.0), 34.0)
    assert items[-1].end == 34.0
    assert items[-1].bars == 5


def test_grid_without_downbeats_uses_beats():
    items = treatment.phrases(features(downbeats=False), 32.0)
    assert [p.start for p in items] == [0.0, 8.0, 16.0, 24.0]


def test_climax_is_the_biggest_lift_in_the_payoff_window():
    t = treatment.build_treatment(features(), 32.0)
    assert t["climax"]["phrase"] == 2
    assert t["climax"]["at"] == 16.0
    assert treatment.climax_at(t) == 16.0
    assert "lift" in t["climax"]["reason"]


def test_climax_is_never_the_opening():
    t = treatment.build_treatment(features(phrase_energy=(1.0, 0.2, 0.2, 0.2)), 32.0)
    assert t["climax"]["phrase"] != 0


def test_colour_arc_goes_from_lana_to_feel_good_and_afterglow():
    t = treatment.build_treatment(features(), 32.0)
    assert t["colour_arc"] == [0.0, 0.45, 1.0, 0.65]
    cool = treatment.shot_grade(t, 1.0, 2.0)
    warm = treatment.shot_grade(t, 17.0, 2.0)
    assert cool[0].startswith("colorbalance=") and "rs=-0.0300" in cool[0]
    assert "rh=0.0600" in warm[0] and warm[1] == "eq=saturation=1.100"


def test_black_and_white_shots_keep_their_grade():
    t = treatment.build_treatment(features(), 32.0)
    assert treatment.shot_grade(t, 17.0, 2.0, bw=True) == []


def test_no_treatment_means_no_extra_grade():
    assert treatment.shot_grade(None, 0.0, 2.0) == []
    assert treatment.climax_at(None) is None


def test_leitmotif_prefers_the_song_motif_brief():
    motif = {"brief": "Angel und Ufer", "gesture_words": ["fishing rod"], "reference": "#73", "preview_cue": "0:13"}
    t = treatment.build_treatment(features(), 32.0, song_motif=motif, theme_info={"words": ["lake"]})
    assert t["leitmotif"]["source"] == "song-motifs.json"
    assert t["leitmotif"]["words"] == ["fishing rod"]
    assert t["opening"]["cue"] == "0:13"
    plain = treatment.build_treatment(features(), 32.0, theme_info={"words": ["lake", "pier", "boat"],
                                                                     "lines": ["summer by the lake"]})
    assert plain["leitmotif"] == {"source": "theme", "brief": "summer by the lake", "reference": None,
                                  "words": ["lake", "pier"]}


def test_leitmotif_returns_before_the_climax_and_at_the_end():
    t = treatment.build_treatment(features(), 32.0)
    assert t["motif_returns"] == [0.0, 8.0, 24.0]


def test_phrase_alignment_measures_cuts_on_phrase_starts():
    t = treatment.build_treatment(features(), 32.0)
    assert treatment.phrase_alignment([8.0, 8.0, 8.0, 8.0], t) == 1.0
    assert treatment.phrase_alignment([5.0, 6.0, 21.0], t) == 0.0


def test_every_phrase_opens_with_a_new_picture():
    t = treatment.build_treatment(features(), 32.0)
    cut = treatment.cut_on_phrases([6.0, 4.0, 10.0, 12.0], t)
    assert abs(sum(cut) - 32.0) < 1e-6
    assert treatment.phrase_alignment(cut, t) == 1.0
    assert cut == [6.0, 2.0, 2.0, 6.0, 4.0, 4.0, 8.0]


def test_phrase_cut_never_makes_a_too_short_shot():
    t = treatment.build_treatment(features(), 32.0)
    cut = treatment.cut_on_phrases([7.5, 1.0, 23.5], t)
    assert min(cut) >= 0.9 - 1e-9
    assert treatment.cut_on_phrases([8.0, 8.0, 8.0, 8.0], t) == [8.0, 8.0, 8.0, 8.0]
    assert treatment.cut_on_phrases([4.0, 4.0], None) == [4.0, 4.0]


def test_library_search_words_come_from_matching_song_motifs(tmp_path):
    path = tmp_path / "song-motifs.json"
    path.write_text('{"1": {"director": "lana", "theme": "yosemite", "gesture_words": ["fishing rod", "lake shore"]},'
                    ' "2": {"director": "lana", "theme": "yosemite", "gesture_words": ["lake shore", "canoe"]},'
                    ' "3": {"director": "night", "theme": "drive", "gesture_words": ["neon"]},'
                    ' "4": {"director": "lana", "theme": "yosemite"}}', encoding="utf-8")
    assert treatment.motif_search_words("lana", "yosemite", path) == ["fishing rod", "lake shore", "canoe"]
    assert treatment.motif_search_words("lana", "club", path) == []
    assert treatment.motif_search_words("lana", "yosemite", tmp_path / "missing.json") == []


def test_opening_check_reports_but_never_blocks():
    motif = {"brief": "Angel und Ufer", "gesture_words": ["fishing rod", "lake shore"]}
    t = treatment.build_treatment(features(), 32.0, song_motif=motif)
    seen = {}

    def scorer(dna, clip, prompts):
        seen["prompts"] = prompts
        return [0.31]

    report = treatment.opening_report(t, 1, [None, {"embedding": "x"}], object(), scorer=scorer)
    assert report == {"checked": True, "score": 0.31, "blocking": False,
                      "prompts": ["a film still of fishing rod", "a film still of lake shore"]}
    assert seen["prompts"] == ("a film still of fishing rod", "a film still of lake shore")
    assert treatment.opening_report(t, None, [None], None, scorer=scorer) == {"checked": False, "blocking": False}
    assert treatment.opening_report(None, 0, [None], None, scorer=scorer) == {"checked": False, "blocking": False}
    unknown = treatment.opening_report(t, 0, [None], None, scorer=lambda d, c, p: [None])
    assert unknown["checked"] is False and unknown["blocking"] is False


def test_opening_prompts_fall_back_to_the_brief():
    t = treatment.build_treatment(features(), 32.0, theme_info={"lines": ["summer by the lake"]})
    assert treatment.opening_prompts(t) == ("summer by the lake",)
    assert treatment.opening_prompts(None) == ()


def test_best_motif_clip_must_stand_out():
    t = {"motif_scores": [0.20, 0.22, 0.30, 0.21]}
    assert treatment.best_motif_clip(t) == 2
    assert treatment.best_motif_clip(t, allowed={0, 1}) is None
    assert treatment.best_motif_clip({"motif_scores": [0.3, None]}) is None
    assert treatment.best_motif_clip(None) is None


def test_leitmotif_returns_as_another_moment_of_the_same_take():
    from carlecool.cinematic import Shot
    t = {"motif_scores": [0.20, 0.22, 0.30, 0.21], "motif_returns": [0.0, 4.0, 10.0]}
    shots = [Shot(s, 0.0, 2.0) for s in (2, 0, 1, 3, 0, 1)]
    out, slots = treatment.place_leitmotif(shots, t, [5.0, 5.0, 10.0, 5.0])
    assert [s.source_index for s in out] == [2, 0, 2, 3, 2, 1]
    assert [s.source_offset for s in out if s.source_index == 2] == [0.0, 8.0, 4.0]
    assert slots == [0, 2, 4]
    assert sum(s.duration for s in out) == 12.0


def test_leitmotif_keeps_locked_slots_and_the_loop_seam():
    from carlecool.cinematic import Shot
    t = {"motif_scores": [0.20, 0.22, 0.30, 0.21], "motif_returns": [0.0, 4.0, 10.0]}
    shots = [Shot(s, 0.0, 2.0) for s in (2, 0, 1, 3, 0, 1)]
    out, slots = treatment.place_leitmotif(shots, t, [5.0, 5.0, 10.0, 5.0], locked={2, 4})
    assert out == shots and slots == [0]
    unchanged, none = treatment.place_leitmotif(shots, {"motif_scores": [0.2, 0.2, 0.2, 0.2]}, [5.0] * 4)
    assert unchanged == shots and none == []


def test_feel_good_prompts_are_warm_moments_without_romance():
    import re
    text = " ".join(treatment.FEEL_GOOD_PROMPTS).lower()
    assert not re.search(r"\b(kiss\w*|romantic|romance|wedding|nude|naked)\b", text)
    assert "a family hugging at a joyful reunion" in treatment.FEEL_GOOD_PROMPTS  # owner, 4 Dec


def test_route_stage_per_clip_from_clip_scores():
    scores = [[0.30, 0.20, 0.20, 0.21], [0.20, 0.31, 0.20, 0.20], [0.20, 0.20, 0.20, 0.32]]
    assert treatment.route_stages(scores) == [0, 1, None, 2]
    assert treatment.route_stages([]) == []


def test_the_film_travels_street_dunes_harbor():
    from carlecool.cinematic import Shot
    t = {"route_stage": [2, 0, None, 1, None, None]}
    shots = [Shot(s, 0.0, 2.0) for s in (5, 0, 2, 3, 1, 4)]
    out = treatment.order_route(shots, t, [5.0] * 6)
    assert [s.source_index for s in out] == [5, 1, 2, 3, 0, 4]
    assert [s.duration for s in out] == [2.0] * 6
    assert treatment.order_route(shots, {"route_stage": [2, 0, None, 1, None, None]}, [5.0] * 6,
                                 locked={1, 3, 4}) == shots


def test_reunion_is_one_continuous_take_around_the_turning_point():
    from carlecool.cinematic import Shot
    shots = [Shot(s, 0.0, 2.0) for s in (0, 1, 2, 3, 4, 5, 0)]
    out, slot = treatment.reunion_scene(shots, 3, 6, [5.0] * 6 + [10.0])
    assert [s.source_index for s in out] == [0, 1, 6, 5, 0]
    assert slot == 2 and out[2].duration == 6.0 and out[2].source_offset == 3.5
    assert abs(sum(s.duration for s in out) - 14.0) < 1e-9
    short, slot2 = treatment.reunion_scene(shots, 3, 6, [5.0] * 6 + [3.0])
    assert slot2 == 3 and short[3] == Shot(6, 1.0, 2.0) and len(short) == 7
    kept, slot3 = treatment.reunion_scene(shots, 3, 6, [5.0] * 6 + [10.0], locked={2, 4})
    assert slot3 == 3 and [s.source_index for s in kept] == [0, 1, 2, 6, 4, 5, 0]
    same, slot4 = treatment.reunion_scene(shots, None, 6, [5.0] * 7)
    assert same == shots and slot4 is None


def test_theme_route_and_reunion_travel_with_the_treatment():
    info = {"route": [{"stage": "street", "prompts": ["a quiet street"]}], "reunion": {"lead_s": 2.0}}
    t = treatment.build_treatment(features(), 32.0, theme_info=info)
    assert t["route"] == [{"stage": "street", "prompts": ["a quiet street"]}]
    assert t["reunion"] == {"lead_s": 2.0}
    assert treatment.build_treatment(features(), 32.0)["route"] == []


def test_hamptons_homecoming_route():
    """Owner, 4 Dec (dynasty, part of hamptons since 10 Dec): homecoming route and one reunion,
    active only with the song treatment."""
    import json
    from pathlib import Path
    lana = json.loads((Path(__file__).resolve().parent.parent / "directors" / "lana.json").read_text(encoding="utf-8"))
    ham = lana["themes"]["california"]  # owner, 11 Dec: homecoming belongs to Summer Vibes
    assert [s["stage"] for s in ham["route"]] == ["street", "dunes", "harbor"]
    assert ham["reunion"]["dvids_queries"] and ham["reunion"]["smile_s"] > 0
    assert ham["family_reunions"] is True  # Good Vibes reunions are part of Summer Vibes
    assert {"shingle house", "wooden dock", "pearls"} <= set(lana["themes"]["dynasty"]["words"])
    from carlecool import themes
    plan_theme = themes.THEMES["lana"]["california"]
    assert plan_theme["route"] and plan_theme["reunion"]


def test_opt_in_only(monkeypatch):
    monkeypatch.delenv("CARLECOOL_TREATMENT", raising=False)
    assert treatment.enabled() is False
    monkeypatch.setenv("CARLECOOL_TREATMENT", "on")
    assert treatment.enabled() is True
