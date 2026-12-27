"""Style fit: per-song memory, music character, style/content gate (Reel #35 lessons)."""
from types import SimpleNamespace

from carlecool import songstyle, style, stylegate
from carlecool.look import strongest_opening
from carlecool.video import Video


def test_song_style_is_remembered_and_forgotten(tmp_path):
    path = tmp_path / "song-styles.json"
    assert songstyle.for_track("2429901348", path) is None
    songstyle.remember("2429901348", "rubin", path)
    assert songstyle.for_track("2429901348", path) == "rubin"
    songstyle.remember("2429901348", "auto", path)
    assert songstyle.for_track("2429901348", path) is None
    path.write_text('{"1": "disco", "x": "lana", "2": "lana"}')
    assert songstyle.load(path) == {"2": "lana"}


def test_owner_verdict_for_chronocyte_horizon_is_in_the_repo():
    assert songstyle.for_track("2429901348") == "rubin"


def _music(**kw):
    base = dict(bpm=123.0, mood="nightdrive", beat_energy=(0.8,) * 8, timbre_hz=2300.0,
                percussive=0.17, dynamics=1.8)
    base.update(kw)
    return SimpleNamespace(**base)


def test_music_character_decides_between_lana_and_rubin():
    # measured values of the owner's tracks
    assert style.music_style(_music(timbre_hz=1496, dynamics=3.0))[0] == "rubin"   # chronocyte horizon
    assert style.music_style(_music(bpm=152, timbre_hz=3492))[0] == "lana"         # luère froid
    assert style.music_style(_music(bpm=129, percussive=0.06, timbre_hz=2835))[0] == "rubin"  # magnetic hush
    assert style.music_style(_music(bpm=143.6, dynamics=11.6, timbre_hz=2648))[0] == "rubin"  # memory fog
    assert style.music_style(_music(bpm=136, timbre_hz=2831))[0] == "lana"         # get there
    # old features without sound character still work (tempo only)
    assert style.music_style(SimpleNamespace(bpm=123.0, mood="x", beat_energy=(0.8,)))[0] == "lana"


def test_word_gate_blocks_cartoons_modern_supercars_and_off_world_places():
    def v(title, tags=()):
        return Video("x", "coverr", title=title, tags=tuple(tags))
    for title in ("Anthropomorphic Fruit Car Chase on Rainy Coastal Road", "Rear view of a Porsche GT3",
                  "Rear view of a Porsche 911 Turbo S", "Street in Mexico City ", "'Hi there' sign",
                  "Volcano and palm trees", "Timelapse journey in Sweden"):
        assert stylegate.blocked_words(v(title)), title
    assert stylegate.blocked_words(v("Couple getting out of a Land Rover")) == "couple"  # owner 27 Nov
    for title in ("Woman getting out of a Land Rover", "Ripped USA flag", "Bar neon sign",
                  "Group of friends laughing", "Classic Porsche on a country road"):
        assert stylegate.blocked_words(v(title)) is None, title
    assert stylegate.blocked_words(v("City drive", tags=("cartoon",))) == "cartoon"
    assert not stylegate.rejected(None) and stylegate.rejected((-0.02, "a cartoon"))


def test_rank_candidates_drops_blocked_titles_even_without_a_model(tmp_path, monkeypatch):
    from carlecool import curation
    monkeypatch.setattr(curation, "download_thumbnail", lambda *a, **k: None)
    monkeypatch.setenv("CARLECOOL_SEMANTIC", "off")
    good = Video("a", "coverr", title="Friends on a rooftop")
    cartoon = Video("b", "coverr", title="Animated car with a smiley")
    out, _report = curation.rank_candidates([good, cartoon], None, tmp_path, keep=5, world="lana")
    assert [c.id for c in out] == ["a"]


def test_opening_prefers_style_fit_over_pure_motion():
    pool, motion = [0, 1, 2], [9.0, 2.0, 3.0]          # clip 0 = lively but off-style
    dims, durations = [(1920, 1080)] * 3, [12.0] * 3
    fit = {0: -0.01, 1: 0.12, 2: 0.05}
    assert strongest_opening(pool, motion, dims, durations) == 0
    assert strongest_opening(pool, motion, dims, durations, style_fit=fit) == 1


def test_quality_minimum_stops_thin_reels(monkeypatch):
    import pytest
    from carlecool import reel_run, video
    video.COVERR_BLOCK["status"] = None
    reel_run.check_quality([f"c{i}.mp4" for i in range(10)], 13, {})          # 10 ≥ 10 → ok
    with pytest.raises(reel_run.QualityTooLow, match="too few suitable clips"):
        reel_run.check_quality([f"c{i}.mp4" for i in range(7)] + ["c0.mp4"], 13, {"skater": 7})
    video.COVERR_BLOCK["status"] = 403
    with pytest.raises(reel_run.QualityTooLow, match="HTTP 403"):
        reel_run.check_quality(["a.mp4"] * 3, 13, {})
    # cinematic (29 Nov): the minimum follows the length — one clip per ~4 s, at least 5
    video.COVERR_BLOCK["status"] = None
    monkeypatch.setenv("CARLECOOL_PIPELINE", "cinematic")
    reel_run.check_quality([f"c{i}.mp4" for i in range(5)], 11, {}, length=18.0)   # Night run 46284427334: 6 for 11 shots
    with pytest.raises(reel_run.QualityTooLow):
        reel_run.check_quality([f"c{i}.mp4" for i in range(4)], 9, {}, length=18.0)
    with pytest.raises(reel_run.QualityTooLow):
        reel_run.check_quality([f"c{i}.mp4" for i in range(7)], 17, {}, length=30.0)  # 30 s needs 8
    reel_run.check_quality([f"c{i}.mp4" for i in range(8)], 17, {}, length=30.0)
    monkeypatch.setenv("CARLECOOL_MIN_QUALITY", "off")
    reel_run.check_quality(["a.mp4"], 13, {})
    video.COVERR_BLOCK["status"] = None


def test_coverr_block_is_detected_and_stops_further_requests():
    from unittest.mock import MagicMock
    import pytest
    import requests
    from carlecool import video
    video.COVERR_BLOCK["status"] = None
    resp = MagicMock(status_code=403, url="https://api.coverr.co/videos/x/stats/downloads")
    assert video.describe_error(requests.HTTPError(response=resp)) == "HTTPError 403"
    assert video.coverr_blocked() == 403
    session = MagicMock()
    with pytest.raises(RuntimeError, match="blocked earlier"):
        video._coverr_request(session, "k", "motel", 10)
    session.get.assert_not_called()
    video.COVERR_BLOCK["status"] = None
    other = MagicMock(status_code=404, url="https://cdn.example.org/x.mp4")
    assert video.describe_error(requests.HTTPError(response=other)) == "HTTPError 404"
    assert video.coverr_blocked() is None



def test_analog_gear_belongs_to_both_worlds():
    from carlecool import signature
    for world in ("lana", "rubin"):
        qs = signature.queries_for("gear", world)
        assert "turntable" in qs and all(len(q.split()) <= 2 for q in qs)
        assert any("turntable" in w for w in stylegate.WANTED[world])
    assert "gear" in signature.PRIORITY and "gear" in signature.STRICT_ROLES
    assert "turntable" in style.SEARCH_QUERIES["rubin"]  # Lana: gear comes via the gear role
    v = lambda t: Video("x", "coverr", title=t)
    assert stylegate.blocked_words(v("DJ mixing on a laptop")) == "laptop"
    assert stylegate.blocked_words(v("Kitchen mixer whisking cream"))
    assert stylegate.blocked_words(v("Vinyl record on a turntable")) is None


def test_reel_39_offbrief_clips_are_blocked_and_people_are_not_judged():
    v = lambda t, q="": Video("x", "coverr", title=t, query=q)
    for title in ("Video calling near the Christmas tree",
                  "Women with Christmas gift bags", "Construction workers in the city",
                  "Man pours glasses of champagne"):
        assert stylegate.blocked_words(v(title)), title
    # other flags are kept out of the US-flag motif only
    for title in ("Throwing a pride flag", "Running with a pride flag ", "Gay couple wrapped in a pride flag"):
        assert stylegate.flag_mismatch(v(title))
    assert stylegate.flag_mismatch(v("US Flag near the Chrysler Building")) is None
    assert stylegate.flag_mismatch(v("American flag waving at sunset")) is None
    assert stylegate.flag_mismatch(v("Philippines flag")) == "not a US flag"  # Reel #44
    assert stylegate.flag_mismatch(v("Woman laughing in the car")) is None
    assert stylegate.blocked_words(v("Taking selfies at night"))
    # owner 27 Nov: no romantic couples of ANY kind — the word "couple", never who is in it
    assert stylegate.blocked_words(v("Gay couple representing LGBT community")) == "couple"
    assert stylegate.blocked_words(v("Two women representing LGBT community")) is None
    assert stylegate.blocked_words(v("Friends meeting at a cafe")) is None
    assert stylegate.blocked_words(v("Summer holiday road trip")) is None


def test_wikimedia_credit_shows_a_name_not_a_link():
    from carlecool import wikimedia
    assert wikimedia.artist_name("https://www.youtube.com/user/93galas") == "93galas"
    assert wikimedia.artist_name("Jane Doe https://example.org/jane") == "Jane Doe"
    assert wikimedia.credit_line({"license": "CC BY 3.0", "artist": "https://www.youtube.com/user/93galas"}) \
        == "93galas / Wikimedia Commons (CC BY 3.0)"


def test_lana_reference_profile_is_stored_without_images():
    import json
    from pathlib import Path
    doc = json.loads(Path("data/style-refs/lana.json").read_text())
    # 54 reference images + 16 frames of the owner's top reference reel (8 Dec)
    assert doc["count"] == 70 == doc["neighbors"]["shape"][0] and len(doc["embedding"]) == 512
    assert doc["top_reference"]["rows"] == [54, 70]
    assert doc["palette_target"]["shadow_a"] > 3           # softly rose shadows
    assert not list(Path("data/style-refs").glob("*.jpg")) and not list(Path("data/style-refs").glob("*.png"))
    assert stylegate.load_reference("lana") is not None and stylegate.load_reference("nope") is None
    grade = " ".join(style.grade_filters("lana"))
    assert "vignette" not in grade and "saturation=1.28" in grade


def test_black_and_white_is_a_whole_reel_never_mixed():
    """Owner 27 Nov: "entweder schwarzweiß oder farbe" — all shots B/W or none."""
    from carlecool import look
    from carlecool.analysis import AudioFeatures
    beats = tuple(i * 0.5 for i in range(40))
    f = AudioFeatures(120.0, 1.0, 0.0, "cinematic", 20.0, beats=beats,
                      beat_energy=tuple(0.2 + 0.02 * (i % 9) for i in range(40)), hook_at=8.0)
    starts, durs = [0, 2, 4, 6, 8, 10, 12, 14], [2.0] * 8
    counts = {"bw": 0, "colour": 0}
    for seed in range(200):
        plan = look.plan_look(style.look("rubin"), f, starts, durs, seed=str(seed))
        n_bw = sum(p["bw"] for p in plan)
        assert n_bw in (0, len(plan))
        counts["bw" if n_bw else "colour"] += 1
        if n_bw:
            assert all(p["bw_contrast"] > 1.1 and not p["leak"] for p in plan)
    assert 0.15 < counts["bw"] / 200 < 0.35   # rubin share 0.25


def test_rubin_reference_profile_and_look():
    import json
    from pathlib import Path
    doc = json.loads(Path("data/style-refs/rubin.json").read_text())
    assert doc["count"] == 36 and len(doc["embedding"]) == 512
    grade = " ".join(style.grade_filters("rubin"))
    assert "vignette" not in grade and "saturation=0.6" in grade       # muted, deep blacks
    assert style.look("rubin")["bw_share"] == 0.25 and style.look("rubin")["bw_contrast"] > 1.1
    assert "mixing console" in style.SEARCH_QUERIES["rubin"]
    from carlecool import signature
    assert signature.queries_for("gear", "rubin")[0] == "mixing console"


def test_tags_do_not_exclude_harmless_clips_or_people():
    v = lambda t, tags=(): Video("x", "coverr", title=t, tags=tuple(tags))
    assert stylegate.blocked_words(v("Skate park by the beach", ["santa monica", "beach"])) is None
    assert stylegate.blocked_words(v("Hands on a Land Rover steering wheel", ["jungle", "car"])) is None
    assert stylegate.blocked_words(v("Best friends walking to class", ["laptop", "school"])) is None
    assert stylegate.blocked_words(v("Couple kissing during golden hour", ["valentine"])) == "couple"  # Reel #62
    assert stylegate.blocked_words(v("Woman during golden hour", ["valentine"])) is None
    assert stylegate.flag_mismatch(v("A gay couple holding hands", ["pride", "lgbt"])) is None
    assert stylegate.flag_mismatch(v("Running with a pride flag")) == "pride flag"
    assert stylegate.blocked_words(v("City drive", ["cartoon"])) == "cartoon"   # synthetic looks still via tags



def test_studio_fashion_portraits_are_blocked():
    v = lambda t: Video("x", "coverr", title=t)
    for title in ("Chic Studio Fashion Portrait with Unique Backdrop", "Model posing in a photoshoot",
                  "Stylish Duo: Fashion Meets Colorful Backdrop"):
        assert stylegate.blocked_words(v(title)), title
    assert stylegate.blocked_words(v("Woman walking on a sunny street")) is None
    assert any("photo studio" in u for u in stylegate.UNWANTED)



def test_cars_follow_the_owners_car_references():
    from carlecool import signature
    assert stylegate.load_reference("car") is not None
    assert style.search_ladders(["range rover"])["range rover"] == ("land rover",)
    assert not any("suv" in n for n in signature.PROMPTS["car"][1])   # modern Range Rover allowed
    assert signature.queries_for("car", "rubin")[:2] == ("land rover", "range rover")



def test_car_profiles_cover_rovers_and_porsche_993():
    refs = stylegate.load_references("car")
    assert len(refs) == 3 and all(len(r) == 512 for r in refs)
    assert stylegate.load_reference("car") is not None and stylegate.load_references("nope") == []
    assert len(stylegate.load_references("lana")) == 1



def test_singer_911_and_owner_people_style():
    from carlecool import signature
    assert "classic porsche" in signature.queries_for("car", "lana")
    assert "woman rain boots" in signature.queries_for("woman", "lana")
    assert "women walking beach" in signature.queries_for("friends", "lana")
    assert any("wellington" in w for w in stylegate.WANTED["lana"])
    assert any("waxed field jacket" in p for p in signature.PROMPTS["woman"][0])



def test_people_profile_is_style_only_and_stored_without_images():
    import json
    from pathlib import Path
    doc = json.loads(Path("data/style-refs/people.json").read_text())
    assert doc["count"] == 13 and len(doc["embedding"]) == 512 and "RANKING by style only" in doc["note"]
    assert len(stylegate.load_references("people")) == 1



def test_night_profile_and_look():
    assert stylegate.load_reference("night") is not None
    grade = " ".join(style.grade_filters("lana", "night"))
    assert "vignette" not in grade and "saturation=1.2" in grade
    q = style.search_queries({"style": "lana", "variant": "night"}, run_key="x")
    assert "american flag" in q and len(q) == style.SEARCH_LANES
    assert any("blue hour" in w for w in stylegate.WANTED["lana"]) and any("blue hour" in w for w in stylegate.WANTED["rubin"])


def test_reference_neighbors_are_stored_and_used():
    import torch
    for world in ("lana", "rubin", "night"):
        nb = stylegate.load_neighbors(world)
        assert nb is not None and nb.shape[1] == 512 and nb.shape[0] >= 30
        # a reference image itself scores far above the floor
        assert stylegate.neighbor_score(nb[0], nb) > 0.6
    assert 0.2 <= stylegate.REF_FLOOR <= 0.3
    assert stylegate.is_car_query("land rover") and stylegate.is_car_query("classic car")
    assert not stylegate.is_car_query("wooden boat")


def test_reel_47_surreal_staging_is_blocked():
    from carlecool.video import Video
    for title in ("Whimsical Picnic in Pastel Paradise", "Magical Picnic with Floating Tennis Balls"):
        assert stylegate.blocked_words(Video("x", "coverr", title=title)), title
    assert stylegate.blocked_words(Video("x", "coverr", title="Family picnic on a lawn")) is None


def test_styles_rotate_evenly(monkeypatch):
    from carlecool import style
    monkeypatch.setenv("CARLECOOL_DIRECTORS", "lana,night")  # the V1 pair (manual tests only)
    hist = [{"style": "lana"}] * 5 + [{"style": "rubin"}] * 3 + [{"style": "night"}] * 2
    assert style.rotate_style(hist, "r1") == "night"
    assert style.rotate_style(hist + [{"style": "night"}] * 3, "r1") in ("lana", "night")
    assert "rubin" not in style.ROTATION  # owner 27 Nov: Rubin retired
    # revisions don't count, unknown entries don't count
    assert style.rotate_style([{"style": "lana", "kind": "revision"}, {"kind": "daily"}], "x") in ("lana", "night")
    # three Reels in a row from an empty history use every style once
    seen, h = [], []
    for k in range(2):
        s = style.rotate_style(h, f"k{k}"); seen.append(s); h.append({"style": s})
    assert sorted(seen) == ["lana", "night"]


def test_history_records_the_style_for_rotation():
    from unittest.mock import MagicMock
    import base64, json
    from carlecool import history
    meta = {"track_id": "1", "sha256": "a" * 64, "video_ids": [],
            "reel_facts": {"style": "lana", "variant": "night"}}
    session = MagicMock()
    doc = base64.b64encode(json.dumps({"version": 1, "previews": []}).encode()).decode()
    get = MagicMock(status_code=200, content=b"1"); get.json.return_value = {"content": doc, "sha": "s"}
    put = MagicMock(status_code=200, content=b"1"); put.json.return_value = {}
    session.request.side_effect = [get, put]
    history.record_preview_delivery(meta, run_id=5, token="t", repo="o/r", session=session)
    body = session.request.call_args.kwargs["json"]
    entry = json.loads(base64.b64decode(body["content"]))["previews"][-1]
    assert entry["style"] == "night"


def test_homogeneous_look_parts():
    from carlecool import grading, look
    from carlecool.render import halation_filter
    # colour target per style from the owner's reference images
    for world in ("lana", "rubin", "night"):
        mean, std = grading.reference_stats(world)
        assert mean.shape == (3,) and std.shape == (3,) and 15 < mean[0] < 70
    assert grading.reference_stats(None) is None
    # halation is blended in RGB (a YUV screen blend tinted everything magenta)
    f = halation_filter(3)
    assert "format=gbrp[hh3]" in f and "blend=all_mode=screen" in f
    # B/W: the whole Reel or nothing (owner 27 Nov)
    lana = dict(style.LOOKS["lana"])
    for seed in ("x", "y", "z", "w"):
        plan = look.plan_look(lana, None, [i * 1.5 for i in range(12)], [1.5] * 12, seed=seed)
        assert sum(p["bw"] for p in plan) in (0, 12)


def test_reel_48_offbrief_titles_are_blocked():
    from carlecool.video import Video
    for title in ("Piccadilly Circus",
                  "A guy picking up trash at the beach ", "Man yawning whilst driving"):
        assert stylegate.blocked_words(Video("x", "coverr", title=title)), title
    for title in ("Range rover on the road", "Blurred car lights ", "Moving car on an empty road"):
        assert stylegate.blocked_words(Video("x", "coverr", title=title)) is None, title
