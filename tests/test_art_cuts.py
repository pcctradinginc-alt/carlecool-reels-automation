"""Art cuts (owner, 2 Jan): short pictures of a design video over the finished film, on the music, without touching the edit."""
import copy
import json
import subprocess
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from carlecool import art_cuts, blur_club, quarantine, reel_check, reel_delivery, review, scene_store, social_ui, stylegate, sync_v4
from carlecool.cinematic import FPS, Shot
from carlecool.edit_plan import EditPlan, PlanError

RULES = json.loads(blur_club.CONFIG.read_text(encoding="utf-8"))["art"]
BEAT = 60 / 141
SHOTS = [4 * BEAT] * 12                     # a cut on every bar, twelve bars
STARTS = [4 * BEAT * k for k in range(12)]
HEARD = {BEAT * k: 0.5 for k in range(48)}


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    for name in ("CARLECOOL_REPLACED_CLIPS", "CARLECOOL_PREFER_CLIPS", "CARLECOOL_FOOTAGE"):
        monkeypatch.delenv(name, raising=False)
    blur_club.reset()
    yield
    blur_club.reset()


def film(path, pictures):
    """A video of held pictures: [(number of a pattern or a grey level as "#", frames)]."""
    def picture(what):
        if isinstance(what, str):
            return np.full((160, 90, 3), int(what[1:], 16), dtype=np.uint8)
        blocks = np.random.default_rng(what).integers(0, 2, (8, 5, 1), dtype=np.uint8) * 220 + 20
        return np.kron(blocks, np.ones((20, 18, 3), dtype=np.uint8))
    raw = b"".join(picture(what).tobytes() * n for what, n in pictures)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", "90x160", "-r", str(FPS), "-i", "-",
                    "-c:v", "libx264", "-qp", "0", "-pix_fmt", "yuv420p", str(path)], input=raw, check=True)
    return path


def frames(path):
    cap, out = cv2.VideoCapture(str(path)), []
    while True:
        ok, im = cap.read()
        if not ok:
            return np.asarray(out, dtype=np.int16)
        out.append(im)


# ---------------------------------------------------------------- where
def spots(**kw):
    args = dict(starts=STARTS, lengths=SHOTS, accents=HEARD, points=[], rules=RULES, shortest=0.4) | kw
    return art_cuts.places(**args)


def test_two_to_four_short_ones_on_the_music_and_apart():
    found = spots()
    assert RULES["count"][0] <= len(found) <= RULES["count"][1]
    assert sum(p["frames"] for p in found) / FPS <= RULES["total_s"]
    at = sorted(p["start_s"] for p in found)
    assert all(b - a >= RULES["apart_s"] for a, b in zip(at, at[1:]))
    for p in found:
        end = p["start_s"] + p["frames"] / FPS
        assert min(abs(end - t) for t in HEARD) <= 0.5 / FPS + 1e-6 and p["start_s"] >= 2.0 and end <= 48 * BEAT - 2.6


def test_the_strongest_accent_is_taken_first():
    assert spots(accents=HEARD | {STARTS[6]: 1.9})[0]["shot"] == 6


def test_what_stays_as_it_is():
    free = {p["shot"] for p in spots(rules=dict(RULES, apart_s=1.0, count=[1, 4]))}
    assert free
    for i in free:
        again = lambda **kw: {p["shot"] for p in spots(rules=dict(RULES, apart_s=1.0, count=[1, 4]), **kw)}  # noqa: B023,E731
        assert i not in again(barred={i})                                       # payoff, effect, loop ...
        assert i not in again(calm=[(STARTS[i], STARTS[i] + 1)])                # a break
        assert i not in again(points=[STARTS[i] + 0.3])                         # a movement on the music under it ...
        assert i not in again(points=[STARTS[i] + BEAT])                        # ... or where the film comes back
        assert i in again(points=[STARTS[i] + 2 * BEAT])
        assert i not in again(accents={t: s for t, s in HEARD.items() if abs(t - STARTS[i]) > 0.01})
    assert spots(shortest=4 * BEAT - 0.1) == []                                 # too little of the scene would be left
    assert spots(accents={}) == []


def test_where_no_accent_is_heard_soon_it_ends_on_the_beat():
    """[ff], 2 Jan: after most cuts nothing was heard for 0.8 s, and no art cut found room."""
    bars = {t: 1.0 for t in STARTS}
    assert spots(accents=bars) == []
    found = spots(accents=bars, beats=tuple(HEARD))
    assert len(found) >= 2 and {p["frames"] for p in found} == {round(BEAT * FPS)}
    sooner = spots(accents=bars | {t + 0.3: 0.1 for t in STARTS}, beats=tuple(HEARD))
    assert {p["frames"] for p in sooner} == {round(0.3 * FPS)}                  # a heard one is better than the beat
    early = spots(accents=bars | {t + 0.2: 0.1 for t in STARTS}, beats=tuple(HEARD))
    assert early == []                                                          # the beat would sit beside what is heard


# ---------------------------------------------------------------- which pictures
def test_clear_pictures_without_a_change_inside_and_no_twins(tmp_path):
    path = film(tmp_path / "design.mp4", [(1, 14), ("#08", 14), (2, 14), (1, 14), (3, 5)])
    found = art_cuts.pictures(path, 0.45)
    held = [(0, 14), (14, 28), (28, 42), (42, 56)]
    where = [next(k for k, (a, b) in enumerate(held) if a <= f and f + n <= b) for f, n in found]
    assert all(11 <= n <= 14 for _, n in found)
    assert sorted(where) == [0, 2, 3]                                           # not the black one, none across a change
    assert where[-1] in (0, 3) and 2 in where[:2]                               # the same picture again comes last
    assert art_cuts.pictures(path, 5.0) == []


# ---------------------------------------------------------------- the finished edit
def finished_edit(**kw):
    n, look = len(SHOTS), [{"leak": False, "dissolve_in": 0.0} for _ in SHOTS]
    plan = EditPlan(round(sum(SHOTS) * FPS), shots=[Shot(i, 0.0, d) for i, d in enumerate(SHOTS)], look=look, payoff={"slot": 9},
                    tempo=[sync_v4.REAL_TIME] * n, framing=[None] * n, moves=[{}] * n)
    for k, v in kw.items():
        setattr(plan, k, v)
    return plan


@pytest.fixture
def design(tmp_path):
    path = film(tmp_path / "design.mp4", [(1, 14), (2, 14), (3, 14), (4, 14)])
    return dict(RULES, id="scene-d", title="Design", path=str(path))


@pytest.fixture
def sync():
    return SimpleNamespace(heard=tuple(HEARD), points=[], song_events=[])


def test_the_plan_says_what_lies_where_and_why_not(tmp_path, design, sync):
    shots, report = art_cuts.plan(design, finished_edit(), sync, HEARD, (), 0.4)
    assert 2 <= len(shots) <= 4 and not {0, 9, 11} & set(shots) and report["clip"] == "scene-d" and not report["why"]
    assert len({a["from_frame"] for a in shots.values()}) == len(shots)         # every picture once
    busy = finished_edit(effects={i: {"kind": "motion_echo"} for i in range(11) if i != 5})
    assert art_cuts.plan(design, busy, sync, HEARD, (), 0.4)[0] == {}
    assert "1 accents" in art_cuts.plan(design, busy, sync, HEARD, (), 0.4)[1]["why"]
    flat = dict(design, path=str(film(tmp_path / "flat.mp4", [("#80", 48)])))
    assert "0 clear pictures" in art_cuts.plan(flat, finished_edit(), sync, HEARD, (), 0.4)[1]["why"]


def test_never_on_the_loop_or_over_a_whole_shot():
    brief = SimpleNamespace(videos=range(12), exclude_sources=set())
    for art in ({0: {"from_frame": 0, "frames": 10}}, {11: {"from_frame": 0, "frames": 10}}, {3: {"from_frame": 0, "frames": 99}}):
        with pytest.raises(PlanError, match="art cut"):
            finished_edit(art=art).hand_over(brief, [9.0] * 12)


def test_it_lies_over_exactly_those_frames(tmp_path, design):
    shot = film(tmp_path / "shot.mp4", [("#60", 36)])
    out = tmp_path / "out.mp4"
    art = {"from_frame": 15, "frames": 10, "held": 8}                            # shown a little longer than the design video holds it
    subprocess.run(["ffmpeg", "-v", "error", "-y", *art_cuts.lay_over(shot, out, design["path"], art, 90, 160, [],
                                                                      ["-c:v", "libx264", "-qp", "0", "-r", str(FPS)])], check=True)
    before, after, picture = frames(shot), frames(out), frames(design["path"])
    assert len(after) == len(before) == 36
    assert np.abs(after[:10] - picture[15]).mean() < 2
    assert (after[10:] == before[10:]).all()                                    # the scene below is untouched


def test_a_movement_that_moved_under_it_wins():
    art = {"from_frame": 0, "frames": 10}
    assert art_cuts.hides(art, 5.0, [5.3]) and art_cuts.hides(art, 5.0, [5.5]) and not art_cuts.hides(art, 5.0, [5.6, 4.8])


# ---------------------------------------------------------------- the check of the finished file
def test_the_end_of_an_art_cut_counts_as_a_cut(tmp_path, monkeypatch):
    plan, shots = finished_edit(), SimpleNamespace(art={3: 10})
    seen = reel_check._visible(plan, shots)
    assert len(seen) == 12 and [i for _, i in seen][:5] == [1, 2, 3, None, 4]
    assert seen[3][0] == pytest.approx(STARTS[3] + 10 / FPS)
    parts = [film(tmp_path / "a.mp4", [("#20", 24)]), film(tmp_path / "b.mp4", [("#C0", 10), ("#40", 14)])]
    (tmp_path / "list.txt").write_text("".join(f"file '{p}'\n" for p in parts))
    whole = tmp_path / "whole.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(tmp_path / "list.txt"), "-c", "copy", str(whole)], check=True)
    monkeypatch.setattr(reel_check.validation, "decode_audio", lambda p: np.zeros(100))
    monkeypatch.setattr(reel_check.validation, "band_accents", lambda y: [(1.0, 1.0)])
    end = (1 + 10 / FPS, 1, 10)
    on = reel_check.cuts_on_music(whole, [1.0], [1.0, end[0] + 0.02], [], parts, [end])
    assert (on["planned"], on["visible"], on["within_80ms"]) == (2, 2, 2)
    off = reel_check.cuts_on_music(whole, [1.0], [1.0, end[0] + 0.2], [], parts, [end])
    assert (off["visible"], off["within_80ms"]) == (2, 1)                       # one beside the music lowers the share


# ---------------------------------------------------------------- which design video
def scene(camera, **kw):
    return dict(camera_id=camera, private_scene=True, consent=True, theme="infinite_motion", title="Design", source="upload", source_hash=camera, **kw)


@pytest.fixture
def archive(monkeypatch):
    index = {"d1": scene("CEC-ART-003"), "d2": scene("CEC-ART-005"), "d3": scene("CEC-INF-018"), "other": scene("CEC-INF-017"),
             "open": scene("CEC-ART-006") | {"consent": False}}
    monkeypatch.setattr(scene_store, "runtime", lambda: (None, None, index))
    monkeypatch.setattr(scene_store, "hydrate_ids", lambda data, ids: None)
    from carlecool import library
    monkeypatch.setattr(library, "to_video", lambda e: SimpleNamespace(id=e["id"], title=e["title"], path=f"/x/{e['id']}.mp4"))
    monkeypatch.setattr(blur_club, "group", lambda e: None)
    monkeypatch.setattr(quarantine, "rights_issue", lambda v: None)
    monkeypatch.setattr(stylegate, "blocked_words", lambda v: None)
    monkeypatch.setattr(stylegate, "blocked_clips", lambda: {})
    monkeypatch.setattr(social_ui, "with_text", lambda paths: {})
    return index


def chosen(used=None, prefer=(), key="1"):
    found = blur_club.art({}, used or {}, prefer, key)
    return found and found["id"]


def test_one_design_video_per_reel_in_turns(archive, monkeypatch):
    blur_club.use(blur_club.settings()["chapters"]["0x"]["track_id"], "A")
    assert {chosen(key=str(k)) for k in range(40)} == {"d1", "d2", "d3"}        # never another scene, never one without consent
    assert chosen({"d1": "2027-01-02", "d3": "2027-01-01"}) == "d2"             # the one not shown yet ...
    assert chosen({"d1": "2027-01-02", "d3": "2027-01-01", "d2": "2027-01-03"}) == "d3"      # ... then the one shown longest ago
    assert chosen({"d1": "2027-01-02"}, prefer={"d1"}) == "d1"                  # kept in a revision
    monkeypatch.setenv("CARLECOOL_REPLACED_CLIPS", "d1")
    assert chosen({"d2": "2", "d3": "3"}) == "d2"
    monkeypatch.setattr(social_ui, "with_text", lambda paths: {k: "text" for k in paths if k == "d2"})
    assert chosen({"d2": "2", "d3": "3"}) == "d3"
    monkeypatch.setattr(quarantine, "rights_issue", lambda v: "no source page")
    assert chosen() is None


def test_an_archive_that_does_not_answer_costs_only_the_ornament(archive, monkeypatch):
    blur_club.use(blur_club.settings()["chapters"]["0x"]["track_id"], "A")

    def down(data, ids):
        raise OSError("no connection")
    monkeypatch.setattr(scene_store, "hydrate_ids", down)
    assert chosen() is None


def test_none_in_the_calm_variant_and_none_when_switched_off(archive, monkeypatch):
    song = blur_club.settings()["chapters"]["0x"]["track_id"]
    assert chosen() is None                                                     # no Reel of the EP
    blur_club.use(song, "C")
    assert chosen() is None
    blur_club.use(song, "B")
    assert chosen()
    off = copy.deepcopy(blur_club.settings())
    off["art"]["on"] = False
    monkeypatch.setattr(blur_club, "settings", lambda: off)
    assert chosen() is None


def test_the_settings_are_checked():
    for change in ({"count": [3, 2]}, {"count": [2, 6]}, {"seconds": [0.5, 1.2]}, {"total_s": 5}, {"apart_s": 0}, {"recordings": []}, {"on": "yes"}):
        with pytest.raises(ValueError, match="art"):
            blur_club.check(dict(blur_club.settings(), art=dict(RULES, **change)))


def test_a_design_video_leaves_no_gap_when_a_scene_is_replaced(monkeypatch):
    index = {"d1": scene("CEC-ART-003"), **{c: {"world": "ballet"} for c in ("b1", "b2", "new", "new2")}}
    monkeypatch.setattr(scene_store, "runtime", lambda: (None, None, index))
    monkeypatch.setattr(blur_club, "group", lambda e: e.get("world"))
    monkeypatch.setenv("CARLECOOL_PREFER_CLIPS", "b1,d1")
    monkeypatch.setenv("CARLECOOL_REPLACED_CLIPS", "b2")
    out = set()
    reel_delivery._only_the_gap(dict(enumerate(["b1", "new", "new2"])), lambda clips: not out.update(clips))
    assert out == {2}                                                           # one scene went, one comes in


def test_the_mail_says_where_they_are():
    told = {"chapter": {"code": "0x", "variant": "A", "name": "SYSTEM OVERLOAD", "form": "cut", "effect": None, "colour": "urban_raw"},
            "art_cuts": {"clip": "d1", "shown": [{"shot": 4, "from_s": 6.792, "seconds": 0.458}, {"shot": 8, "from_s": 13.6, "seconds": 0.417}]}}
    row = dict(review.chapter_row(told))["KUNST-SCHNITTE"]
    assert row == "2 kurze Einblendungen aus einem Design-Video: bei 6,8 s (0,46 s) · bei 13,6 s (0,42 s)"
    assert "kein Platz" in dict(review.chapter_row(dict(told, art_cuts={"clip": "d1", "shown": []})))["KUNST-SCHNITTE"]
    assert "KUNST-SCHNITTE" not in dict(review.chapter_row(dict(told, art_cuts=None)))


def test_from_the_finished_reel_on_it_is_a_source_like_every_other():
    """Credits, licence log and rotation read `selected` and `used_sources`; both get the design video after the last check of the edit."""
    import inspect
    text = inspect.getsource(reel_delivery._render)
    added = text.index('selected.append(story_cfg["art"]["video"])')
    assert text.index("off_theme_used:") < added < text.index("funnel.production(") and "used_sources" in text[added:added + 200]
