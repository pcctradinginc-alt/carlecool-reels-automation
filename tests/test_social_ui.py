"""Screen recordings of the apps: the surface is found, the cut stays clean, authorship marks are never cut away.

The recordings are drawn here; the words are given instead of read, so the tests need no text recognition."""
import hashlib
import io
import json
import subprocess

import cv2
import numpy as np
import pytest

from carlecool import camera_batch, creators, scene_import, scene_vision, social_ui

W, H = 540, 1170
IG = [("15:39", (.10, .025, .20, .042)), ("Reels", (.21, .09, .37, .11)), ("Freunde", (.41, .09, .64, .11)),
      ("636", (.89, .468, .95, .48)), ("2", (.91, .55, .93, .562)), ("25", (.90, .64, .94, .652)), ("15", (.90, .722, .94, .734)),
      ("36", (.90, .808, .94, .82)), ("37.sena", (.17, .798, .30, .813)), ("Pixies", (.23, .82, .34, .832)),
      ("Folgen", (.65, .81, .78, .825)), ("Because", (.04, .858, .18, .87)), ("Kommentar", (.09, .93, .29, .945))]
TT = [("15:39", (.10, .025, .20, .042)), ("Following", (.30, .07, .47, .09)), ("Explore", (.10, .07, .25, .09)), ("You", (.60, .07, .68, .09)),
      ("12.4K", (.86, .50, .96, .512)), ("310", (.88, .58, .95, .592)), ("1,204", (.86, .66, .96, .672)), ("88", (.89, .74, .94, .752)),
      ("@ada_dance", (.04, .80, .28, .818)), ("Inbox", (.62, .96, .72, .975)), ("Profile", (.82, .96, .94, .975))]


@pytest.fixture
def recording(tmp_path, monkeypatch):
    """A film with a dancer (a bright moving bar) below the given surface."""
    def make(words, *, x=lambda k: 0.2 + 0.4 * abs(np.sin(k / 9)), rows=(0.0, 0.9), n=60):
        path = tmp_path / "rec.mp4"
        out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 30, (W, H))
        noise = np.random.default_rng(3).integers(40, 90, (H, W, 3), np.uint8)
        for k in range(n):
            im = np.roll(noise, 3 * k, axis=1)
            left = int(x(k) * W)
            cv2.rectangle(im, (left, int(.3 * H)), (left + 60, int(.68 * H)), (235, 235, 235), -1)
            im[:int(rows[0] * H)] = 12
            im[int(rows[1] * H):] = 12
            for text, (a, b, c, d) in words:
                cv2.rectangle(im, (int(a * W), int(b * H)), (int(c * W), int(d * H)), (255, 255, 255), 2)
            out.write(im)
        out.release()
        monkeypatch.setattr(scene_vision, "words", lambda frame, width=540, block=False: iter(within(frame, words)))
        return path
    return make


def within(frame, words):
    """The given words as a reader of this picture would report them (the whole one or one strip of the surface)."""
    h, w = frame.shape[:2]
    for x0, y0, x1, y1 in social_ui.STRIPS:
        if (h - 40, w - 40) == (int(y1 * H) - int(y0 * H), int(x1 * W) - int(x0 * W)):
            return [(t, (((a - x0) * W + 20) / w, ((b - y0) * H + 20) / h, ((c - x0) * W + 20) / w, ((d - y0) * H + 20) / h))
                    for t, (a, b, c, d) in words if x0 <= a and c <= x1 and y0 <= b and d <= y1]
    return words


def overlaps(area, box):
    return area[0] < box[2] * W and area[2] > box[0] * W and area[1] < box[3] * H and area[3] > box[1] * H


@pytest.mark.parametrize("words, app, handle, numbers", [
    (IG, "instagram", "37.sena", {"likes": 636, "comments": 2, "reposts": 25, "shares": 15, "saves": 36}),
    (TT, "tiktok", "ada_dance", {"likes": 12400, "comments": 310, "saves": 1204, "shares": 88})])
def test_the_surface_the_name_and_the_numbers_are_found(recording, monkeypatch, words, app, handle, numbers):
    monkeypatch.setattr(social_ui, "MIN_SIDE", 300)         # the drawn recording is small
    found = social_ui.study(recording(words))
    assert found["app"] == app and not found["refused"]
    assert found["creator"]["creator_handle"] == handle and found["creator"]["seen_counts"] == numbers
    assert found["creator"]["creator_role"] == "uploader" and found["creator"]["metadata_confidence"] == "read"
    assert not any(overlaps(area, box) for _, box in words for area in found["areas"])
    assert (found["areas"][0][3] - found["areas"][0][1]) * 9 / 16 / W > 0.7                         # not a needlessly small picture
    assert creators.named(found["creator"]) == []           # read from the picture: never in a caption
    json.dumps(found)


def test_a_film_with_signs_in_it_is_no_app_recording(recording):
    found = social_ui.study(recording([("BRONX", (.3, .2, .5, .24)), ("23", (.45, .5, .5, .53))]))
    assert found["app"] == "" and found["areas"] == [] and found["creator"] == {} and found["refused"]


@pytest.mark.parametrize("mark", ["@studio.k", "TikTok", "©", "CapCut", "www.studio.com"])
def test_a_mark_inside_the_film_asks_for_the_clean_original(recording, monkeypatch, mark):
    monkeypatch.setattr(social_ui, "MIN_SIDE", 300)
    assert social_ui.study(recording(IG + [(mark, (.3, .4, .5, .43))]))["refused"] == "mark in the film"


def test_a_dance_is_not_cut_in_half(recording, monkeypatch):
    monkeypatch.setattr(social_ui, "MIN_SIDE", 300)
    side = recording(IG, x=lambda k: 0.80 + 0.08 * (k % 2))     # the dancer moves behind the buttons
    found = social_ui.study(side)
    assert social_ui.framing(side, found["areas"], found["rows"], "ballet_dance")["refused"] == "movement cut off"


def test_a_picture_that_would_be_too_small_is_refused(recording):
    assert social_ui.study(recording(IG))["refused"] == "crop too small"


def test_the_owner_can_let_in_one_small_recording(recording, monkeypatch, tmp_path):
    """2 Jan: four wide club films, 375 to 474 pixels after the cut. Only a recording marked so in the delivery list."""
    path = recording(IG)
    monkeypatch.setattr(social_ui, "MIN_SMALL", 300)        # the drawn recording is small
    found = social_ui.study(path, small=True)
    assert not found["refused"] and not any(overlaps(area, box) for _, box in IG for area in found["areas"])
    assert "geringe Auflösung" in " ".join(social_ui.framing(path, found["areas"], found["rows"])["warnings"])
    monkeypatch.setattr(social_ui, "MIN_SMALL", 470)
    assert social_ui.study(path, small=True)["refused"] == "crop too small"                 # not without any limit

    asked = []
    monkeypatch.setattr(camera_batch, "restore", lambda client, item, path: path.write_bytes(b"x"))
    monkeypatch.setattr(scene_import, "validate_media", lambda path: None)
    monkeypatch.setattr(creators, "remember", lambda *a: None)
    monkeypatch.setattr(social_ui, "study", lambda src, told, avoid, small: asked.append(small) or
                        {"app": "instagram", "creator": {}, "refused": "crop too small"})
    client = type("Store", (), {"get_object": lambda self, **k: {"Body": io.BytesIO(b"x")}})()
    item = {"id": "CEC-NGT-000", "theme": "nightlife_dj", "director": "dexter_navy", "rights": "licensed", "licence": "Permission",
            "licence_url": "https://example.org/permission", "owner_reviewed": True, "download_authorized": True, "consent": True,
            "sha256": hashlib.sha256(b"x").hexdigest(), "app_recording": True}
    for more in ({}, {"small_cut_ok": True}, {"small_cut_ok": "yes"}):
        assert camera_batch.import_camera(camera_batch.CameraJob(item, **more), client, "b")["accepted"] == 0
    assert asked == [False, True, False]


def test_readings_that_do_not_agree_are_no_reading():
    good, bad = [("ada", (.17, .80, .3, .81)), ("Folgen", (.65, .81, .78, .825))], [("adc", (.17, .80, .3, .81)), ("Folgen", (.65, .81, .78, .825))]
    assert social_ui.poster([good] * 7 + [bad] * 3, "instagram")["creator_handle"] == "ada"
    assert social_ui.poster([good] * 5 + [bad] * 5, "instagram") == {}
    assert social_ui.counts([[("636", (.9, .5, .95, .51))]] * 5 + [[("686", (.9, .5, .95, .51))]] * 5) == []


def test_one_missed_number_drops_them_all(recording, monkeypatch):
    monkeypatch.setattr(social_ui, "MIN_SIDE", 300)
    assert "seen_counts" not in social_ui.study(recording([w for w in IG if w[0] != "2"]))["creator"]


def test_a_rest_of_the_profile_picture_is_no_name():
    words = [("»", (.05, .80, .07, .81)), ("9", (.08, .80, .09, .81)), ("olivia_inara", (.17, .80, .4, .81)), ("Folgen", (.65, .81, .78, .825))]
    assert social_ui.poster([words] * 3, "instagram")["creator_handle"] == "olivia_inara"


def test_a_name_read_in_pieces_is_no_name():
    """ "olivia_inara" must never become the account "olivia"."""
    words = [("olivia", (.17, .80, .27, .81)), ("inara", (.285, .80, .38, .81)), ("Folgen", (.65, .81, .78, .825))]
    assert social_ui.poster([words] * 3, "instagram") == {}


def test_the_film_disappears_and_the_surface_stays():
    text = np.zeros((400, 400), bool)
    text[300:305, 40:60] = True          # as tall as a letter
    text[320:360, 40:60] = True          # an icon
    frames = [np.full((400, 400, 3), v, np.uint8) for v in (30, 240, 90, 200, 60, 255, 40, 180, 20)]
    for f in frames:
        f[text] = 255
    got = []
    original, scene_vision.words = scene_vision.words, lambda im, width=540, block=False: got.append(im) or iter(())
    try:
        assert social_ui.surface_words(frames) == [[], [], []]
    finally:
        scene_vision.words = original
    name = got[0][20:-20, 20:-20, 0]
    assert name[5:8, 42:58].max() == 0 and name[24:].min() == 255 and name[:, 100:].min() == 255       # only the letter is left


@pytest.mark.parametrize("text, value", [("636", 636), ("15,3 Tsd.", 15300), ("1.204", 1204), ("2,1 Mio.", 2100000), ("12.4K", 12400),
                                         ("1,5", None), ("abc", None), ("", None)])
def test_numbers_as_the_apps_write_them(text, value):
    assert social_ui.number(text) == value


def test_the_largest_clean_picture():
    assert social_ui.places(1080, 1920, [])[0] == (0, 0, 1080, 1920)
    x0, y0, x1, y1 = social_ui.places(1180, 2556, [(0, 0, 1, .13), (.87, .4, 1, 1), (0, .77, 1, 1)])[0]
    assert y0 >= .13 * 2556 - 1 and y1 <= .77 * 2556 + 1 and (x1 <= .87 * 1180 + 1 or y1 <= .4 * 2556 + 1)
    assert (y1 - y0) * 9 / 16 > 900
    assert social_ui.places(1080, 1920, [(0, 0, 1, 1)]) == []


def test_the_cut_goes_up_for_the_head_and_down_for_the_legs(recording, monkeypatch):
    src, areas = recording([], rows=(0, 1)), [(0, 300, 460, 1050), (0, 100, 460, 800)]
    monkeypatch.setattr(social_ui, "moved", lambda *a: 0.9)
    monkeypatch.setattr(social_ui, "faces", lambda frame: [])
    assert social_ui.framing(src, areas, (0, 1))["area"] == list(areas[0])             # nothing speaks against the largest
    monkeypatch.setattr(social_ui, "faces", lambda frame: [(.3, .2, .5, .3)])
    head = social_ui.framing(src, areas, (0, 1))
    assert head["area"] == list(areas[1]) and "Kopf teilweise angeschnitten" not in head["warnings"]
    assert "Kopf teilweise angeschnitten" in social_ui.framing(src, areas[:1], (0, 1))["warnings"]
    monkeypatch.setattr(social_ui, "faces", lambda frame: [])
    monkeypatch.setattr(social_ui, "moved", lambda pairs, a: 0.95 if a[1] * H < 200 else 0.6)
    assert social_ui.framing(src, areas, (0, 1))["area"] == list(areas[1])


def test_the_cut_stays_inside_the_clean_area(recording, tmp_path):
    """The real cut: nothing outside the area ever reaches the finished clip."""
    src, area = recording([]), (0, 150, 460, 900)
    cap = cv2.VideoCapture(str(src))
    painted = tmp_path / "painted.mp4"
    out = cv2.VideoWriter(str(painted), cv2.VideoWriter_fourcc(*"mp4v"), 30, (W, H))
    while True:
        ok, im = cap.read()
        if not ok:
            break
        red = np.full_like(im, (0, 0, 255))
        red[area[1]:area[3], area[0]:area[2]] = im[area[1]:area[3], area[0]:area[2]]
        out.write(red)
    out.release()
    piece = tmp_path / "piece.mp4"
    assert scene_vision.portrait(painted, 0, 1.8, piece, allow_text=True, area=area) is None
    for im in social_ui.pictures(piece, 5):
        h, w = im.shape[:2]
        assert abs(w / h - 9 / 16) < 0.01
        b, g, r = (im[8:-8, 8:-8, c].astype(int) for c in range(3))
        assert ((r > 150) & (g < 80) & (b < 80)).mean() == 0


def test_the_finished_cut_is_read_once_more(monkeypatch):
    frames = [np.zeros((1920, 1080, 3), np.uint8)] * 6
    monkeypatch.setattr(social_ui, "pictures", lambda src, n: frames)
    for words, left in (([("Folgen", (.6, .9, .8, .92))], "app"), ([("636", (.9, .5, .95, .51)), ("25", (.9, .6, .95, .61))], "app"),
                        ([("Sundance", (.3, .5, .6, .55))], "text"), ([], "")):
        monkeypatch.setattr(scene_vision, "words", lambda frame, width=540, words=words: iter(words))
        assert social_ui.left_over("x") == left


# ---- in the import ------------------------------------------------------------------------------
def test_only_marked_deliveries_take_this_way_and_older_ones_stay_as_they_were(monkeypatch, tmp_path):
    source = (scene_import.Path(camera_batch.__file__)).read_text(encoding="utf-8")
    assert 'item.get("app_recording") is True' in source
    words = [("Hello", (0, 0, .1, .1)), ("1", (.5, .5, .6, .6))]
    monkeypatch.setattr(scene_vision, "words", lambda frame, width=540: iter(words))
    assert list(scene_vision.text_boxes(None)) == [(0, 0, .1, .1)]      # as before: single signs are no text


def test_a_phone_recording_is_recognised_without_being_told(monkeypatch, tmp_path):
    for size, phone in (((1180, 2556), True), ((1080, 2340), True), ((1080, 1920), False), ((1920, 1080), False)):
        path = tmp_path / f"{size[0]}x{size[1]}.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=gray:s={size[0]}x{size[1]}:r=10:d=0.4", str(path)], check=True)
        assert social_ui.phone_screen(path) is phone


def test_a_recording_can_be_cut_anew_without_its_app():
    from carlecool import blur_club
    old = {"private_scene": True, "consent": True, "shared_ballet": True, "theme": "ballet_dance", "camera_id": "CEC-BAL-071",
           "title": "Ballet dance - Silhouette choreography against bright window", "dna": {"palette": {"luma": 0.4}}}
    assert blur_club.group(old) is None                                          # buttons and numbers are in the picture
    assert blur_club.group(dict(old, prep={"app": "instagram"})) is None         # an older version of the clean cut
    assert blur_club.group(dict(old, prep={"v": social_ui.CUT, "app": "instagram"})) == "ballet"     # cut from the clean picture
    assert blur_club.group(dict(old, camera_id="CEC-BAL-040")) == "ballet"


FROM_PROFILE = [w for w in IG if w[0] not in ("Reels", "Freunde", "636", "2", "25", "15", "36")]     # opened from a profile
ICONS = [(.893, y, .953, y + .025) for y in (.42, .50, .58, .66, .74)]


def with_buttons(recording, monkeypatch, words, reads):
    """A recording whose buttons are drawn, of whose words only `reads(n)` are recognised in picture n."""
    path = recording(words + [("", box) for box in ICONS])
    turn = iter(range(10 ** 6))
    monkeypatch.setattr(scene_vision, "words", lambda frame, width=540, block=False: iter(
        within(frame, reads(next(turn)) if frame.shape[:2] == (H, W) else words)))
    monkeypatch.setattr(social_ui, "MIN_SIDE", 300)
    return path


def test_a_post_from_a_profile_is_recognised_by_its_buttons(recording, monkeypatch):
    """31 Dec: four of 21 recordings were refused, because hardly a word was read and no number at all."""
    path = with_buttons(recording, monkeypatch, FROM_PROFILE, lambda n: FROM_PROFILE if n in (2, 7) else [])
    assert len(social_ui.buttons(social_ui.pictures(path))) >= 3
    found = social_ui.study(path)
    assert found["app"] == "instagram" and not found["refused"]
    assert not any(overlaps(area, box) for box in ICONS + [b for _, b in FROM_PROFILE] for area in found["areas"])
    monkeypatch.setattr(social_ui, "buttons", lambda frames: [])            # without them two words are no proof
    path = with_buttons(recording, monkeypatch, FROM_PROFILE, lambda n: FROM_PROFILE if n in (2, 7) else [])
    assert social_ui.study(path)["refused"] == "no app surface found"


def test_a_button_nobody_read_is_not_in_the_cut():
    """The widest number and the first button stay outside, even when neither was seen."""
    mask, words = np.zeros((585, 270), np.uint8), [[("Folgen", (.65, .81, .78, .825))]] * 6
    seen = [(.893, y, .953, y + .025) for y in (.58, .66, .74)]
    zone = next(z for z in social_ui.zones(words, mask, (0, 1), (), seen) if z[2] == 1.0 and z[0] > 0.5)
    assert zone[0] <= .867 and zone[1] <= .40                               # "251 Tsd." and the heart above it
    assert not [z for z in social_ui.zones(words, mask, (0, 1)) if z[0] > 0.5]


def test_the_edits_badge_is_part_of_the_surface():
    rng, mask, words = np.random.default_rng(5), np.zeros((585, 270), np.uint8), [[("Folgen", (.65, .81, .78, .825))]] * 6
    pictures = [np.repeat(np.repeat(rng.integers(20, 200, (32, 18, 3), np.uint8), 30, axis=0), 30, axis=1) for _ in range(8)]
    assert social_ui.badges(pictures) == []
    passing = [f.copy() for f in pictures]
    for n, f in enumerate(passing):
        f[600 + 8 * n:629 + 8 * n, 22:196] = (230, 30, 150)                 # something coloured that moves is film
    assert social_ui.badges(passing) == []
    for f in pictures:
        f[711:740, 22:196] = (230, 30, 150)
    found = social_ui.badges(pictures)
    assert len(found) == 1 and abs(found[0][1] - .74) < .005
    low = min(z[1] for z in social_ui.zones(words, mask, (0, 1), (), (), found) if z[3] == 1.0)
    assert low < .735 and min(z[1] for z in social_ui.zones(words, mask, (0, 1)) if z[3] == 1.0) > .78
    assert social_ui.left_over_words([[("Edits", (.19, .95, .25, .965))]] * 2)      # and a rest of it is a rest of the app


def test_buttons_in_the_finished_cut_are_an_app(monkeypatch):
    pictures = [np.full((960, 540, 3), 40 + 10 * k, np.uint8) for k in range(6)]
    monkeypatch.setattr(scene_vision, "words", lambda frame, width=540, block=False: iter(()))
    monkeypatch.setattr(social_ui, "pictures", lambda src, n=14: pictures)
    assert social_ui.left_over("cut.mp4") == ""
    for f in pictures:
        for y in (480, 580, 680, 780):
            f[y:y + 20, 480:500] = 250
    assert social_ui.left_over("cut.mp4") == "app"


def test_a_name_nobody_could_read_is_not_in_the_cut(recording, monkeypatch):
    """31 Dec: a white name on a light floor. Only the caption below it was read, and the name stayed in four cuts."""
    mask, caption = np.zeros((585, 270), np.uint8), [[("Because", (.04, .858, .18, .87))]] * 6
    low = lambda **k: min(z[1] for z in social_ui.zones(caption, mask, (0, 1), **k) if z[3] == 1.0)
    assert low() > .83                                                                  # where the cut ended before
    assert low(name_line=social_ui.NAME_LINE) <= .772                                   # above the picture and the name
    badge = [(.04, .74, .36, .77)]
    assert low(name_line=social_ui.NAME_LINE, fields=badge) < .735                      # what stands higher still counts
    seen = []
    zones = social_ui.zones
    monkeypatch.setattr(social_ui, "zones", lambda *a: seen.append(a[-1]) or zones(*a))
    social_ui.study(recording(IG))
    assert seen == [social_ui.NAME_LINE]


def test_an_older_clean_cut_makes_room_for_a_new_one():
    assert social_ui.CLEAN < social_ui.CUT and social_ui.version({"prep": {"v": 2}}) < social_ui.CUT
    assert social_ui.clean({"prep": {"v": social_ui.CLEAN}})                            # seen one by one, they stay in use
    assert not social_ui.clean({}) and not social_ui.clean({"prep": {"app": "instagram"}})
    assert social_ui.clean({"prep": {"v": social_ui.CUT}})
    from carlecool import blur_club
    assert {"CEC-HIP-059", "CEC-HIP-067", "CEC-HIP-075"} <= blur_club.WITH_APP      # a rest of the app is in their first cuts


def test_instagram_on_a_whole_phone_is_known_when_nothing_can_be_read(recording, monkeypatch):
    """1 Jan: nine of 27 recordings were refused although the delivery list names the app: hardly a word was read."""
    path = recording(IG)
    monkeypatch.setattr(scene_vision, "words", lambda frame, width=540, block=False: iter([]))
    monkeypatch.setattr(social_ui, "MIN_SIDE", 300)
    monkeypatch.setattr(social_ui, "buttons", lambda frames: [])
    assert social_ui.study(path)["refused"] == social_ui.study(path, "tiktok")["refused"] == "no app surface found"
    found = social_ui.study(path, "instagram")
    assert found["app"] == "instagram" and not found["refused"] and found["creator"] == {}         # a name is never guessed
    assert found["areas"] and not any(overlaps(area, box) for _, box in IG for area in found["areas"])
    seen = social_ui.study(path, "instagram", [(0.0, 0.0, 1.0, .05)])         # seen by eye: no heading below the clock
    assert min(a[1] for a in seen["areas"]) < .125 * H <= min(a[1] for a in found["areas"])
    monkeypatch.setattr(social_ui, "PHONE", 3.0)               # not the whole screen: nothing stands where it is expected
    assert social_ui.study(path, "instagram")["refused"] == "no app surface found"


def test_places_seen_by_eye_stay_outside(recording, monkeypatch):
    """A friend's picture and bubble above the name (1 Jan, five cuts): no word, no button, and seen only by eye."""
    monkeypatch.setattr(social_ui, "MIN_SIDE", 300)
    bubble = (.03, .70, .28, .76)
    path = recording(IG)
    assert any(overlaps(area, bubble) for area in social_ui.study(path)["areas"])
    found = social_ui.study(path, avoid=[(0.0, .69, 1.0, 1.0)])
    assert not found["refused"] and not any(overlaps(area, bubble) for area in found["areas"])


def test_white_icons_on_a_black_bar_are_no_film():
    """1 Jan: the bar below a small film was kept in the cut, because the buttons beside it count as a picture."""
    rng, frames = np.random.default_rng(2), []
    for _ in range(8):
        im = np.zeros((H, W, 3), np.uint8)
        im[int(.24 * H):int(.64 * H)] = np.repeat(np.repeat(rng.integers(0, 255, (1, 18, 3), np.uint8), 30, axis=1), int(.64 * H) - int(.24 * H), axis=0)
        for y in (.66, .70, .76):
            cv2.circle(im, (int(.92 * W), int(y * H)), 16, (255, 255, 255), -1)
        frames.append(im)
    top, bottom = social_ui.film_rows(frames)
    assert top == pytest.approx(.24, abs=.01) and bottom == pytest.approx(.64, abs=.01)
