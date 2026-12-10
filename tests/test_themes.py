"""One theme per Reel (owner, 26 Nov — Reel #54 mixed six worlds)."""
from carlecool import hooktext, signature, stylegate, themes
from carlecool.video import Video


def test_theme_words_are_searchable_and_in_style():
    for key, group in themes.THEMES.items():
        assert 3 <= sum(not info.get("tracks") for info in group.values()) <= 22  # 10 Dec: nature (yosemite + minimal); 9 Dec: sportsday; 8 Dec: yosemite without song binding; 6 Dec: master list themes (+ modern Hamptons, ranch, retro cowgirl); 7-8 Dec: cabin, seadream
        for name, info in group.items():
            assert len(info["words"]) >= 8 and info["lines"] and info["label"]
            for w in info["words"]:
                # 6 Dec: visual phrases are allowed when the ladder shortens them to the motif
                from carlecool.video import query_ladder
                assert len(w.split()) <= 2 or len(query_ladder(w, broad=False)[1].split()) <= 4, w
                assert stylegate.blocked_words(Video("x", "coverr", title=w)) is None, (name, w)
            for role in info["roles"]:
                assert role in signature.DEFAULT_PRIORITY, role


def test_one_theme_per_reel_with_car_and_flag():
    w = themes.words("rubin", None, "studio", "run1", 7)
    assert len(w) == 7 and "american flag" in w
    assert w[0] in ("porsche", "land rover", "range rover", "classic car")
    assert all(x in themes.THEMES["rubin"]["studio"]["words"] for x in w[2:])
    assert themes.roles("rubin", None, "studio")[:2] == ("flag", "car")
    assert "skater" not in themes.roles("lana", None, "dynasty")
    # night uses the night themes whatever the world
    assert themes.get("lana", "night", "drive") is themes.THEMES["night"]["drive"]
    assert themes.archive_films("lana", "night", "drive", 4) == 0
    assert themes.archive_films("lana", None, "dynasty", 4) == 2


def test_themes_rotate_evenly_per_style():
    hist, seen = [], []
    rotation = {name for name, info in themes.THEMES["lana"].items()
                if not info.get("tracks") and info.get("rotation") != "when_ready"
                and not info.get("merged_into") and info.get("rotation") != "off"}  # 6 Dec: new themes wait for stock; 8 Dec: merged; 10 Dec: off
    for k in range(len(rotation)):
        t = themes.choose("lana", None, hist, f"r{k}")
        seen.append(t)
        hist.append({"style": "lana", "theme": t})
    assert sorted(seen) == sorted(rotation)
    # other styles' history does not count
    assert themes.choose("rubin", None, [{"style": "lana", "theme": "studio"}] * 3, "x") in themes.THEMES["rubin"]


def test_text_line_comes_from_the_theme():
    import os
    os.environ["CARLECOOL_TEXT_HOOK"] = "always"
    try:
        lines = themes.lines("rubin", None, "coast")
        assert hooktext.choose("rubin", None, "k", lines=lines) in lines
        assert "studio" not in " ".join(lines)  # Reel #54: studio line without studio pictures
    finally:
        os.environ.pop("CARLECOOL_TEXT_HOOK", None)


def test_modern_landmarks_blocked_but_boats_stay():
    assert stylegate.blocked_words(Video("x", "coverr", title="Timelapse Vessel New York City"))
    assert stylegate.blocked_words(Video("x", "coverr", title="The Vessel sky view"))
    assert stylegate.blocked_words(Video("x", "coverr", title="Old sailing vessel at the dock")) is None


def test_night_rejects_daylight_but_keeps_neon(tmp_path):
    from PIL import Image, ImageDraw
    day = Image.new("RGB", (120, 200), (170, 190, 210))          # bright sky
    day.save(tmp_path / "day.jpg")
    night = Image.new("RGB", (120, 200), (12, 14, 28))           # dark street
    ImageDraw.Draw(night).rectangle([40, 30, 80, 60], fill=(255, 60, 160))  # neon sign
    night.save(tmp_path / "night.jpg")
    assert stylegate.too_bright_for_night(tmp_path / "day.jpg") is not None
    assert stylegate.too_bright_for_night(tmp_path / "night.jpg") is None
    assert stylegate.too_bright_for_night(tmp_path / "missing.jpg") is None


def test_music_first_theme_choice():
    from types import SimpleNamespace
    quiet = SimpleNamespace(bpm=78, timbre_hz=1400, percussive=0.06, dynamics=3.4)
    groove = SimpleNamespace(bpm=128, timbre_hz=2900, percussive=0.5, dynamics=1.8)
    assert themes.music_classes(quiet) == {"tempo": "slow", "sound": "dark", "drive": "sparse", "space": "spacious"}
    # fresh history: the song decides
    assert themes.choose("rubin", None, [], "r", quiet) == "quiet"
    assert themes.choose("lana", None, [], "r", groove) == "sportsday"  # 9 Dec: bright groove → sports day
    assert themes.choose("lana", "night", [], "r", groove) in {"projects", "stadium"}  # 10 Dec: drive joins projects
    # rotation still wins over time: a theme never gets 2 Reels ahead of the least used
    hist = [{"style": "rubin", "theme": "quiet"}] * 2
    assert themes.choose("rubin", None, hist, "r", quiet) != "quiet"
    # missing measurements: no class, pure rotation
    assert themes.music_classes(SimpleNamespace(bpm=0, timbre_hz=0, percussive=0, dynamics=0)) == {}


def test_unified_creative_director_bible_27_nov():
    """Lana: dynasty, royals, 90s minimalism, street skate, analog music; analog gear in every Reel."""
    assert set(themes.THEMES["lana"]) == {"club", "dynasty", "royals", "minimal", "street", "studio", "hamptons", "warm", "yosemite",
                                          "summer", "california", "roadtrip", "riviera", "hollywood", "newengland",
                                          "hamptons_modern", "ranch", "cowgirl", "cabin", "seadream", "sportsday", "nature"}  # owner, 6 Dec: modern pools, retro cowgirl
    assert set(themes.THEMES["night"]) == {"drive", "projects", "stadium", "gilded", "skate", "studio",
                                           "miami", "neon", "diner", "isolation"}
    assert themes.roles("lana", None, "dynasty") == ("woman", "friends")
    assert themes.roles("lana", "night", "studio").count("gear") == 1
    from carlecool import style
    assert style.look("lana")["chroma_shift"] and style.look("lana")["dissolve_below"] >= 0.7
    # motif weights: analog music (25) comes up more often than royals (10)
    hist, seen = [], []
    for k in range(40):
        t = themes.choose("lana", None, hist, f"w{k}")
        seen.append(t)
        hist.append({"style": "lana", "theme": t})
    assert seen.count("studio") > seen.count("royals")


def test_owner_night_bible_27_nov(tmp_path, monkeypatch):
    """Night: 993 drive, Brooklyn/Harlem, stadium floodlights, old money at night; step-print renders."""
    import subprocess
    from carlecool import style
    from carlecool.analysis import AudioFeatures
    from carlecool.render import render_reel
    assert {"drive", "projects", "stadium", "gilded"} <= set(themes.THEMES["night"])
    assert any("993" in p for p in stylegate.WANTED["lana"])
    monkeypatch.setenv("REEL_WIDTH", "270")
    monkeypatch.setenv("REEL_HEIGHT", "480")
    clips = []
    for k in range(3):
        c = tmp_path / f"c{k}.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s=360x640:r=30:d=10",
                        "-pix_fmt", "yuv420p", str(c)], check=True)
        clips.append(c)
    audio = tmp_path / "a.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=220:d=12", str(audio)], check=True)
    beats = tuple(i * 0.5 for i in range(22))
    f = AudioFeatures(120.0, 1.0, 0.0, "nightdrive", 10.0, beats=beats, downbeats=beats[::4],
                      beat_energy=tuple(0.5 for _ in beats))
    d = render_reel(audio, clips, f, tmp_path / "out/r.mp4", 9.0, fit_email=False,
                    look=style.look("lana"), ref_world="night")
    assert abs(d["duration"] - 9.0) < 0.1 and d["bw_shots"] in (0, d["scenes"])


def test_reel_73_is_the_lana_reference(monkeypatch):
    """Owner's favourite (27 Nov): Hamptons theme restored exactly, its clips favoured."""
    from carlecool import decisions, performance
    from carlecool.video import Video
    info = themes.THEMES["lana"]["hamptons"]
    assert "lighthouse" in info["words"] and info["weight"] == max(t.get("weight", 1) for t in themes.THEMES["lana"].values())
    assert themes.roles("lana", None, "hamptons") == ("flag", "car", "woman", "friends")  # no forced gear, like #73
    clips, motifs = decisions.scores({"decisions": []})
    assert clips["w7ZdjFecqV"] == decisions.FAVOURITE_WEIGHT and motifs["lighthouse"] == decisions.FAVOURITE_WEIGHT
    assert decisions.adjustment(Video("w7ZdjFecqV", "coverr", query="lighthouse"), clips, motifs) > 0
    monkeypatch.setenv("CARLECOOL_THEME", "hamptons")
    assert themes.choose("lana", None, [], "r") == "hamptons"
    monkeypatch.setenv("CARLECOOL_LENGTH", "short")
    assert performance.choose_length("t", [], 30, "r")["bucket"] == "short"


def test_club_sport_theme_uses_its_own_derived_references():
    """Owner, 29 Nov: club-sport reference images — only derived values in the repo."""
    import json
    from pathlib import Path
    from carlecool.grading import reference_stats
    info = themes.THEMES["lana"]["club"]
    assert info["references"] == "clubsport" and set(info["roles"]) == {"woman", "friends"}
    doc = json.loads(Path("data/style-refs/clubsport.json").read_text(encoding="utf-8"))
    assert doc["neighbors"]["shape"] == [doc["count"], 512] and len(doc["embedding"]) == 512
    assert set(doc) <= {"version", "world", "count", "created", "note", "embedding", "neighbors", "lab_stats", "bw_share"}
    assert reference_stats("clubsport") is not None
    assert all(len(w.split()) <= 2 for w in info["words"])


def test_a_theme_without_material_gets_one_retry_with_another(monkeypatch):
    """Run 46240423202: Night 'studio' had 4 usable clips → no Reel that day."""
    from carlecool import main as m
    monkeypatch.delenv("CARLECOOL_THEME", raising=False)
    monkeypatch.delenv("CARLECOOL_THEME_EXCLUDE", raising=False)
    monkeypatch.setattr(m, "LAST_THEME", "studio")
    assert m.retry_theme_after(m.QualityTooLow("4 clips"))
    assert themes.choose("lana", "night", [], "x") != "studio"
    assert not m.retry_theme_after(m.QualityTooLow("again"))       # only once
    monkeypatch.delenv("CARLECOOL_THEME_EXCLUDE")
    monkeypatch.setenv("CARLECOOL_THEME", "studio")
    assert not m.retry_theme_after(m.QualityTooLow("forced"))      # a forced test theme fails as before


def test_theme_retry_switches_to_short_length_unless_forced(monkeypatch):
    """29 Nov: the retry kept 17 shots (11 distinct clips needed) and failed again."""
    from carlecool import main as m
    monkeypatch.delenv("CARLECOOL_THEME", raising=False)
    monkeypatch.delenv("CARLECOOL_THEME_EXCLUDE", raising=False)
    monkeypatch.delenv("CARLECOOL_LENGTH", raising=False)
    monkeypatch.setattr(m, "LAST_THEME", "studio")
    assert m.retry_theme_after(m.QualityTooLow("4 clips"))
    assert m.os.environ["CARLECOOL_LENGTH"] == "short"
    monkeypatch.delenv("CARLECOOL_THEME_EXCLUDE")
    monkeypatch.setenv("CARLECOOL_LENGTH", "long")
    assert m.retry_theme_after(m.QualityTooLow("4 clips"))
    assert m.os.environ["CARLECOOL_LENGTH"] == "long"  # a forced length is kept


def test_warm_moments_theme_free_material_women_roles():
    info = themes.THEMES["lana"]["warm"]
    assert set(info["roles"]) == {"woman", "friends"} and info["archive"] == 2
    assert all(len(w.split()) <= 2 for w in info["words"])


def test_owner_feedback_1_dec_tennis_jogging_no_obesity():
    import json
    from pathlib import Path
    lana = json.loads(Path("directors/lana.json").read_text(encoding="utf-8"))
    for t in ("dynasty", "minimal", "warm", "hamptons"):
        assert "woman tennis" in lana["themes"][t]["role_queries"]["woman"]
    assert "woman jogging" in lana["themes"]["warm"]["role_queries"]["woman"]
    assert "woman jogging" in lana["conditional_motifs"]            # still only when it fits
    for name in ("lana", "night"):
        d = json.loads(Path(f"directors/{name}.json").read_text(encoding="utf-8"))
        assert "an overweight or obese person" in d["unwanted"]

def test_donkey_scene_uses_its_own_search_and_roles(monkeypatch):
    monkeypatch.setenv("CARLECOOL_DIRECTORS", "lana,night")
    monkeypatch.setattr(themes, "SONG_BINDING", True)  # off since 8 Dec; the data stays usable
    assert themes.for_track("2437525059") == ("lana", "yosemite")  # via data/song-motifs.json
    assert themes.roles("lana", None, "yosemite") == ()
    info = themes.get("lana", None, "yosemite")
    assert "Yosemite" in info["prelinger_titles"]
    assert themes.for_track("0") is None


def test_ep_song_motifs_resolve_to_production_themes(monkeypatch):
    import json

    monkeypatch.setenv("CARLECOOL_DIRECTORS", "lana,night")
    plans = json.loads(themes.SONG_MOTIFS.read_text(encoding="utf-8"))
    assert all(themes.for_track(t) is None for t in plans)  # owner, 8 Dec: song binding off
    monkeypatch.setattr(themes, "SONG_BINDING", True)
    assert len(plans) == 10
    assert {plan["reference"] for plan in plans.values()} == {
        "Video Games", "Ride", "Young and Beautiful", "National Anthem",
    }
    for track_id, plan in plans.items():
        assert themes.for_track(track_id) == (plan["director"], plan["theme"])
        assert themes.song_motif(track_id) == plan
    monkeypatch.setenv("CARLECOOL_DIRECTORS", "lana")
    assert themes.song_motif("2437525056") is None


def test_merged_themes_8_dec():
    """Owner, 8 Dec: thin themes merged; the parts leave the rotation, their stock joins the parent."""
    lana, night = themes.THEMES["lana"], themes.THEMES["night"]
    # owner, 10 Dec: dynasty, royals and seadream join hamptons; yosemite + minimal become nature
    assert themes.ALIASES["lana"] == {"hamptons_modern": "hamptons", "newengland": "hamptons", "club": "hamptons",
                                      "dynasty": "hamptons", "royals": "hamptons", "seadream": "hamptons",
                                      "cowgirl": "ranch", "roadtrip": "ranch", "yosemite": "nature",
                                      "minimal": "nature", "summer": "california", "street": "california"}
    # owner, 10 Dec: Harlem / Brooklyn by Night takes Drive (with Miami and Neon); gilded is out
    assert themes.ALIASES["night"] == {"skate": "projects", "drive": "projects", "miami": "projects",
                                       "neon": "projects"}
    assert set(lana["nature"]["words"]) >= set(lana["minimal"]["words"]) | set(lana["yosemite"]["words"])
    assert "scene_reject" not in lana["nature"] and "merge" not in (lana["studio"] or {})
    assert lana["hamptons"]["weight"] == 115 and "rotation" not in lana["ranch"]
    picks = set()
    hist = []
    for k in range(120):  # weights 8 (hollywood) .. 115 (hamptons)
        t = themes.choose("lana", None, hist, f"m{k}")
        picks.add(t)
        hist.append({"style": "lana", "theme": t})
    assert picks.isdisjoint(themes.ALIASES["lana"]) and len(picks) >= 8 and "cabin" not in picks  # 9 in rotation (10 Dec: cabin out)
    # old history entries count toward the merged theme
    old = [{"style": "lana", "theme": "club"}] * 5
    assert themes.choose("lana", None, old, "x") != "hamptons"


def test_no_theme_twice_a_day_9_dec():
    """Owner, 9 Dec: three Reels a day, three different themes."""
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc).isoformat()
    seen = []
    for k in range(3):
        hist = [{"style": "lana", "theme": t, "at": now} for t in seen]
        seen.append(themes.choose("lana", None, hist, f"d{k}"))
    assert len(set(seen)) == 3
    # an old Reel of a merged part blocks its merged theme for the day
    assert themes.choose("lana", None, [{"style": "lana", "theme": "club", "at": now}], "x") != "hamptons"


def test_sports_themes_allow_men_9_dec(monkeypatch):
    """Owner, 9 Dec: the women-only rule is lifted for sports."""
    from carlecool import stylegate
    from carlecool.video import Video
    assert themes.THEMES["night"]["stadium"]["people"] == "all" == themes.THEMES["lana"]["sportsday"]["people"]
    assert "people" not in themes.THEMES["lana"]["hamptons"]
    clip = Video("x", "coverr", title="Man shooting a basketball")
    monkeypatch.setattr(stylegate, "PEOPLE_ALL", False)
    assert stylegate.blocked_words(clip) == "man"
    monkeypatch.setattr(stylegate, "PEOPLE_ALL", True)
    assert stylegate.blocked_words(clip) is None
    assert stylegate.blocked_words(Video("y", "coverr", title="Couple kissing")) is not None  # other rules stay
    assert "nfl" not in " ".join(themes.THEMES["night"]["stadium"]["words"])  # no brand names


def test_sports_priority_words_in_every_run_9_dec():
    pri = set(themes.THEMES["night"]["stadium"]["priority_words"])
    assert len(pri) == 15 and "scoreboard animation" not in pri  # style rule: no animations
    for k in range(5):
        got = themes.words("lana", "night", "stadium", f"run{k}", 7, theme_only=True)
        assert len(got) == 7 and len(pri & set(got)) == 2


def test_sports_one_search_per_sport_10_dec():
    from carlecool import themes
    assert themes.sport_of("fans cheering slow motion") == "fans"  # "cheering" is no ring
    assert themes.sport_of("tournament bracket") not in themes.SPORTS  # "bracket" is no racket
    for key in ("2026-12-10", "q", "z9", "a1"):
        for style, theme in (("lana", "sportsday"), ("night", "stadium")):
            ws = themes.words(style, None, theme, key, 7, True)
            fams = [themes.sport_of(w) for w in ws[2:] if themes.sport_of(w) in themes.SPORTS]
            assert len(fams) == len(set(fams)), ws


def test_strict_archive_scene_check_10_dec(monkeypatch):
    from carlecool import storytelling
    scores = {"pos": [0.30, 0.21, None], "neg": [0.31, 0.22, 0.2]}
    monkeypatch.setattr(storytelling, "emotion_scores", lambda dna, clip, prompts: scores[prompts])
    assert storytelling.scene_outliers([1, 2, 3], None, "pos", "neg") == set()
    assert storytelling.scene_outliers([1, 2, 3], None, "pos", "neg", strict={1, 2}) == {1, 2}


def test_lineup_10_dec():
    """Owner, 10 Dec: cabin, gilded, studio and diner leave the rotation; warm is called Good Vibes;
    Night = Sport / Stadium by Night and Harlem / Brooklyn by Night (with Drive), half each."""
    lana, night = themes.THEMES["lana"], themes.THEMES["night"]
    assert lana["cabin"]["rotation"] == "off" and lana["warm"]["label"].startswith("Good Vibes")
    assert lana["sportsday"]["label"].startswith("Sport (")
    for name in ("gilded", "isolation", "studio", "diner"):
        assert night[name]["rotation"] == "off"
    assert night["projects"]["label"].startswith("Harlem / Brooklyn by Night")
    assert night["stadium"]["label"].startswith("Sport / Stadium by Night")
    assert night["projects"]["weight"] == night["stadium"]["weight"] == 70
    picks, hist = set(), []
    for k in range(30):
        t = themes.choose("lana", "night", hist, f"n{k}")
        picks.add(t)
        hist.append({"style": "night", "theme": t})
    assert picks == {"projects", "stadium"}
    assert set(themes.THEMES["lana_goodvibes"]) == set(lana)
    assert themes.ALIASES["lana_goodvibes"] == themes.ALIASES["lana"]


def test_theme_skip_keeps_sport_out(monkeypatch):
    """Owner, 10 Dec: the second Lana Reel and LANA GOODVIBES never pick the sport theme."""
    monkeypatch.setenv("CARLECOOL_THEME_SKIP", "sportsday")
    monkeypatch.delenv("CARLECOOL_THEME", raising=False)
    hist = []
    for k in range(40):
        t = themes.choose("lana", None, hist, f"s{k}")
        assert t not in ("sportsday", "cabin")
        hist.append({"style": "lana", "theme": t})


def test_sport_title_gate_10_dec():
    from carlecool import themes
    assert themes.is_sport_title("Woman Shadowboxing in Neon Gym")
    assert themes.is_sport_title("European Championships rowing on the Amstel")
    assert not themes.is_sport_title("Family in Bakersfield w/ sister Joanne")
    assert not themes.is_sport_title("Young Woman Crossing Street at Evening Crosswalk")
    assert not themes.is_sport_title("Ballroom dancing")
