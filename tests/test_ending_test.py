"""The EP with and without its cover at the end (owner, 1 Jan: every song in turn, judged when the promotion is over)."""
import json

import pytest
from PIL import Image

from carlecool import blur_club, ending_test, history, performance, render, review, revise, social_ui

SONGS = {code: c["track_id"] for code, c in blur_club.settings()["chapters"].items()}


@pytest.fixture(autouse=True)
def fresh(monkeypatch, tmp_path):
    monkeypatch.delenv("CARLECOOL_ENDING", raising=False)
    monkeypatch.delenv("CARLECOOL_FOOTAGE", raising=False)
    monkeypatch.setattr(ending_test, "DECISIONS", tmp_path / "decisions.json")
    monkeypatch.setattr(ending_test, "VERDICTS", tmp_path / "verdicts.json")
    yield
    blur_club.reset()


def reel(code, run=0, kind="daily", **more):
    return {"theme": "blur_club", "kind": kind, "chapter": code, "run_id": run, "track_id": SONGS[code], "variant": "A", **more}


def made(code, past, n):
    """The next n Reels of a song, each one made with what came before it in mind."""
    out = []
    for k in range(n):
        ending = blur_club.use(SONGS[code], "", past)["ending"]
        assert blur_club.story()["end_card"] is (ending == "cover")
        past.append(reel(code, 1000 + len(past), ending=ending))
        out.append(ending)
    return out


def test_every_song_takes_its_own_turns():
    past = [reel("0x", 1), reel("ff", 2)]                       # the Reels before the test ended without the cover
    assert made("0x", past, 4) == ["cover", "plain", "cover", "plain"]
    assert made("ff", past, 3) == ["cover", "plain", "cover"]   # what the other song did does not matter
    assert made("00", past, 2) == ["cover", "plain"]


def test_private_tests_do_not_use_up_a_turn():
    past = [reel("0x", 1), reel("0x", 2, "test", ending="cover"), reel("0x", 3, "revision", ending="cover")]
    assert made("0x", past, 1) == ["cover"]


def test_a_rejected_reel_gives_its_turn_back():
    past = [reel("0x", 1), reel("0x", 2, ending="cover", slot="2027-01-02-3")]
    assert ending_test.assign(past, "0x") == "plain"
    ending_test.DECISIONS.write_text(json.dumps({"decisions": [{"run_id": 2, "decision": "discarded"}, {"run_id": 1, "decision": "published"}]}))
    assert ending_test.assign(past, "0x") == "cover"
    ending_test.DECISIONS.unlink()                              # the list of decisions is made once a day, a rejection is known at once
    row = {"verdict": "rejected", "slot": "2027-01-02-3", "track_id": SONGS["0x"]}
    ending_test.VERDICTS.write_text(json.dumps({"verdicts": [row]}))
    assert ending_test.assign(past, "0x") == "cover"
    ending_test.VERDICTS.write_text(json.dumps({"verdicts": [dict(row, track_id="1")]}))
    assert ending_test.assign(past, "0x") == "plain"            # another song of that slot
    # a rejection that comes late: the next Reels even it out again
    past += [reel("0x", 3, ending="plain"), reel("0x", 4, ending="cover")]
    ending_test.VERDICTS.write_text(json.dumps({"verdicts": [row]}))
    assert made("0x", past, 2) == ["cover", "plain"]


def test_it_can_be_switched_off_in_one_place(monkeypatch):
    past = [reel("0x", 1)]
    assert [ending_test.assign(past, "0x", m) for m in ("never", "always")] == ["plain", "cover"]
    with pytest.raises(ValueError, match="end_cover"):
        blur_club.check(dict(blur_club.settings(), end_cover="sometimes"))
    assert blur_club.settings()["end_cover"] == "alternate"


def test_a_revision_keeps_the_ending_of_its_reel(monkeypatch):
    monkeypatch.setattr(revise.os, "environ", dict(revise.os.environ))
    from carlecool import project
    monkeypatch.setattr(project, "locked", lambda *a: "")
    for ep, ending in ({"variant": "A", "ending": "cover"}, "cover"), ({"variant": "A"}, "plain"):
        revise.keep_to_project({"track_id": SONGS["0x"], "reel_facts": {"theme": "blur_club", "ep": ep}}, 1)
        for past in ([reel("0x", 1)], [reel("0x", 1), reel("0x", 2, ending="cover")]):
            assert ending_test.assign(past, "0x") == ending


def test_what_the_finished_reel_shows_is_what_counts():
    assert ending_test.realised({"cover_endcard": True, "title_card": True}) == "cover"
    assert ending_test.realised({"cover_endcard": False, "title_card": True}) == "title"
    assert ending_test.realised({}) == "plain"
    past = [reel("0x", 1), reel("0x", 2, ending="title")]       # the artwork was missing: the cover is still due
    assert ending_test.assign(past, "0x") == "cover"
    blur_club.use(SONGS["0x"], "", [])
    told = blur_club.signature({"cover_endcard": True}, {}, [])
    assert told["ending"] == "cover"
    rows = dict(review.chapter_row({"chapter": told}))
    assert rows["ENDE"].startswith("mit Cover") and "ENDE" not in dict(review.chapter_row({"chapter": dict(told, ending=None)}))


def card(tmp_path):
    from carlecool.titlecard import make_cover_card
    Image.new("RGB", (600, 600), (200, 120, 180)).save(tmp_path / "cover.png")
    return make_cover_card(tmp_path / "cover.png", "carl e cool", "blur club [ff]", 1080, 1920, tmp_path / "cover_card.png")


def test_the_check_of_the_picture_knows_the_cover_and_nothing_around_it(tmp_path):
    layers = render.Layers([], 1.0, 1.0, 0, card=card(tmp_path), card_start=11.0, card_until=13.6)
    (box, until, since), = layers.own_text()
    assert (until, since) == (13.6, 11.0)
    assert .1 < box[0] < .16 and .84 < box[2] < .9 and .17 < box[1] < .22 and .62 < box[3] < .75       # not the dark over the whole picture


def test_lettering_on_the_cover_is_not_taken_for_text_in_the_film(tmp_path, monkeypatch):
    import cv2
    import numpy as np
    from carlecool import scene_vision
    path, rng = tmp_path / "reel.mp4", np.random.default_rng(4)
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 24, (270, 480))
    for _ in range(96):
        out.write(cv2.resize(rng.integers(0, 255, (16, 9, 3), np.uint8), (270, 480), interpolation=cv2.INTER_NEAREST))
    out.release()
    line = {"at": ("BLUR CLUB", (.3, .5, .7, .53))}
    monkeypatch.setattr(scene_vision, "words", lambda frame, width=540, block=False: iter([line["at"]]))
    own = ((.14, .19, .86, .7), 4.0, 2.0)
    assert social_ui.finished(path, [2.0])["found"][0]["what"] == "text"
    seen = social_ui.finished(path, [2.0], [own])
    assert [f["shot"] for f in seen["found"]] == [1]            # the same words before the cover comes are text in the film
    line["at"] = ("BLUR CLUB", (.3, .8, .7, .83))
    assert [f["shot"] for f in social_ui.finished(path, [2.0], [own])["found"]] == [1, 2]       # ... and so are words beside it


def test_the_cover_comes_last_and_leaves_the_film_as_it_is(tmp_path):
    """The edit is checked on the film alone; the card lies over the finished shot, from its second to just before the end."""
    import subprocess
    from types import SimpleNamespace
    import cv2
    import numpy as np
    part = tmp_path / "clip_001.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=1080x1920:rate=24:duration=4", *render.LOSSLESS,
                    "-pix_fmt", "yuv420p", str(part)], check=True)

    def frames():
        cap, out = cv2.VideoCapture(str(part)), []
        while (got := cap.read())[0]:
            out.append(cv2.resize(got[1], (108, 192), interpolation=cv2.INTER_AREA).astype(int))
        return np.array(out)
    film, plan = frames(), SimpleNamespace(starts=[0.0, 4.0], shots=[SimpleNamespace(duration=4.0)] * 2, tail=lambda i: 0.0)
    brief, layers = SimpleNamespace(length=8.0), render.Layers([], 1.0, 1.0, 0, card=card(tmp_path), card_start=5.4, card_until=8.0)
    assert render._with_card(brief, plan, layers, 0, part) == part and np.array_equal(frames(), film)      # a shot before it
    assert render._with_card(brief, plan, layers, 1, part) == part
    shown = frames()
    moved = np.abs(shown - film).mean(axis=(1, 2, 3))
    assert len(shown) == len(film) == 96 and not list(tmp_path.glob("bare_*"))
    assert moved[:33].max() < 1 and moved[45:84].min() > 20 and moved[-1] < 2         # the last picture meets the first again


def test_a_movement_under_the_cover_is_not_measured(monkeypatch):
    from types import SimpleNamespace
    from carlecool import reel_check
    asked = []
    monkeypatch.setattr(reel_check.sync_plan, "measure", lambda path, points, cuts: asked.append(points))
    monkeypatch.setattr(reel_check.beat_zoom, "measure", lambda *a: None)
    monkeypatch.setattr(reel_check, "measure_loop_seam", lambda path: None)
    plan = SimpleNamespace(points=[7.6, 9.3, 12.7], starts=[0.0], cut_times=[], beat={}, format=None)
    for since in (None, 11.0):
        reel_check.check(SimpleNamespace(v3=None), plan, SimpleNamespace(sync=SimpleNamespace(report={"x": 1})), SimpleNamespace(art={}), "x.mp4", None, since)
    assert asked == [[7.6, 9.3, 12.7], [7.6, 9.3]]


def post(code, ending, watch, views=200, **more):
    return {"facts": {"ep": {"chapter": code, **({"ending": ending} if ending else {})}}, "checkpoints": {"d2": {"valid": True, "platforms": {
        "tiktok": {"views": views, "igReelsAvgWatchTime": watch * 1000, "videoDurationSeconds": 13.6, "completionRate": 0.02, "likes": 2, **more}}}}}


def test_the_evaluation_compares_inside_every_song():
    # [0x] is watched twice as long as [ff], and it has more posts with the cover: no effect of the cover
    rows = [post("0x", "cover", 4.0 + k / 100) for k in range(9)] + [post("0x", "plain", 4.0 + k / 100) for k in range(4)] \
        + [post("ff", "cover", 2.0 + k / 100) for k in range(4)] + [post("ff", None, 2.0 + k / 100) for k in range(9)]
    found = ending_test.report({"posts": dict(enumerate(rows))})
    assert found["arms"]["cover"]["median_watch_s"] - found["arms"]["plain"]["median_watch_s"] > 1.5
    assert abs(found["difference_s"]) < 0.05 and found["result"] == "no_difference"
    assert found["songs"] == {"0x": {"cover": 9, "plain": 4}, "ff": {"cover": 4, "plain": 9}}
    assert "13 Posts" in ending_test.summary(found) and "kein klarer Unterschied" in ending_test.summary(found)


def test_no_result_is_named_early_and_hardly_shown_posts_do_not_count():
    rows = [post("0x", a, 4.0 if a == "cover" else 1.0) for a in ending_test.ARMS for _ in range(6)]
    early = ending_test.report({"posts": dict(enumerate(rows + [post("0x", "cover", 9.0, views=20), post("0x", "title", 9.0)]))})
    assert early["result"] == "running" and early["left_out"] == 1 and early["arms"]["cover"]["n"] == 6
    late = ending_test.report({"posts": dict(enumerate(rows * 2))})
    assert late["result"] == "cover" and late["difference_s"] == 3.0
    assert ending_test.report({"posts": {"1": {"facts": {"theme": "running"}, "checkpoints": {}}}}) == {}


def test_the_ending_reaches_the_memory_and_the_report():
    model = performance.build_model({"posts": {str(k): post("0x", a, 2.0) for k, a in enumerate(ending_test.ARMS)}})
    assert model["ending_test"]["arms"]["plain"]["n"] == 1
    import inspect
    assert '"ending"' in inspect.getsource(history)
