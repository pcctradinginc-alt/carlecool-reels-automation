"""Colour in zones (grading.zone_grade): the BLUR CLUB palette as fragments in a raw picture, not a pastel filter."""
import copy
import json
import subprocess

import numpy as np
import pytest

from carlecool import blur_club, direction, grading, reach
from carlecool.edit_plan import EditPlan
from carlecool.cinematic import Shot
from carlecool.render import _full_colour

D = "diamond_visuals"
DOC = json.loads(blur_club.CONFIG.read_text(encoding="utf-8"))
WORLDS = [dict(DOC["colours"][w], lead=c["palette"]["lead"][w], neon=c["palette"]["neon"])
          for c in DOC["chapters"].values() for w in blur_club.COLOURS]
SKIN = ["#e0b092", "#c68e6b", "#8d5a3c", "#6b4430"]


@pytest.fixture(autouse=True)
def _no_chapter():
    blur_club.reset()
    yield
    blur_club.reset()


def rgb(colour):
    return np.array([[int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]])


def lab(values):
    return grading.rgb_to_lab(values)[0]


def chroma(v):
    return float(np.hypot(v[1], v[2]))


def hue(v):
    return float(np.degrees(np.arctan2(v[2], v[1])))


@pytest.mark.parametrize("zones", WORLDS)
def test_skin_keeps_its_hue_and_black_stays_black(zones):
    for colour in SKIN:
        before, after = lab(rgb(colour)), lab(grading.zone_grade(rgb(colour), zones))
        assert abs(hue(after) - hue(before)) < 8, colour
        assert chroma(after) > 0.6 * chroma(before), colour           # skin stays alive, also in the raw world
        assert abs(after[0] - before[0]) < 1.5
    black = grading.zone_grade(rgb("#0a0a0a"), zones)
    assert np.abs(black - rgb("#0a0a0a")).max() < 0.012


@pytest.mark.parametrize("zones", WORLDS)
def test_the_middle_of_the_picture_stays_raw(zones):
    concrete = lab(grading.zone_grade(rgb("#777777"), zones))
    assert chroma(concrete) < 3.0                                      # no pastel filter over the whole picture
    day = (np.array([55.0, 0.0, 0.0]), np.array([22.0, 9.0, 9.0]))
    table = grading.zone_lut(day, zones).reshape(33, 33, 33, 3)
    for colour in ("#4c7a3a", "#3a5f8a"):                              # a green tree, a blue wall: turned down by day
        r, g, b = (int(round(x * 32)) for x in rgb(colour)[0])
        most = 0.8 if zones["share"] == 0.2 else 0.65                  # Neon Pastel has violet shadows of its own
        assert chroma(lab(table[b, g, r][None])) < most * chroma(lab(rgb(colour)))


def test_the_lead_colour_lives_in_the_lights():
    for code, chapter in DOC["chapters"].items():
        zones = dict(DOC["colours"]["cover_pastel"], lead=chapter["palette"]["lead"]["cover_pastel"],
                     neon=chapter["palette"]["neon"])
        light, lead = lab(grading.zone_grade(rgb("#e6e6e6"), zones)), grading.hex_lab(zones["lead"])
        assert chroma(light) > 6 and abs(hue(light) - hue(lead)) < 8, code
        raw = dict(DOC["colours"]["urban_raw"], lead=zones["lead"], neon=zones["neon"])
        grey = rgb("#c6c6c6")
        assert chroma(lab(grading.zone_grade(grey, raw))) < 0.5 * chroma(lab(grading.zone_grade(grey, zones))), code


def test_coloured_club_light_takes_the_hue_of_the_chapter():
    chapter = DOC["chapters"]["ff"]["palette"]
    zones = dict(DOC["colours"]["neon_pastel"], lead=chapter["lead"]["neon_pastel"], neon=chapter["neon"])
    red = lab(grading.zone_grade(rgb("#d01038"), zones))
    assert min(abs(hue(red) - hue(grading.hex_lab(c))) for c in chapter["neon"]) < 6
    assert chroma(red) > 40                                            # it still glows
    # by day a strong colour is a thing, not a lamp: a yellow shirt never turns blue or pink
    violet = dict(WORLDS[2], day=1.0)
    shirt = lab(grading.zone_grade(rgb("#ffd21c"), violet))
    assert chroma(shirt) < 0.6 * chroma(lab(rgb("#ffd21c"))) and abs(hue(shirt) - hue(lab(rgb("#ffd21c")))) < 25
    raw = dict(zones, **DOC["colours"]["urban_raw"])
    assert chroma(lab(grading.zone_grade(rgb("#d01038"), raw))) < 0.6 * chroma(red)


def _clip(path, colour, size="90x160"):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c={colour}:s={size}:r=24:d=4", "-c:v",
                    "libx264", "-qp", "0", "-pix_fmt", "yuv444p", str(path)], check=True)
    return path


def test_one_lut_per_clip_and_the_colour_comes_and_goes(tmp_path):
    zones = WORLDS[1]
    clips = [_clip(tmp_path / "a.mp4", "0xD8D8D8"), _clip(tmp_path / "b.mp4", "0xD8D8D8")]
    full, trace = grading.zone_luts(zones, clips, tmp_path / "work", {0})

    def shown(lut):
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(clips[0]), "-frames:v", "1", "-vf",
                              f"lut3d=file={lut}:interp=tetrahedral,scale=1:1,format=rgb24", "-f", "rawvideo", "-"],
                             capture_output=True, check=True).stdout
        return lab(np.frombuffer(raw[:3], np.uint8)[None] / 255)
    assert chroma(shown(full)) > 2 * chroma(shown(trace)) > 0.5
    unreadable = grading.zone_luts(zones, [tmp_path / "missing.mp4"], tmp_path / "work")
    assert unreadable[0].is_file()                                     # the colour world does not fail open


def test_the_payoff_and_every_third_clip_carry_the_colour():
    plan = EditPlan(100, shots=[Shot(k, 0.0, 1.0) for k in (4, 7, 2, 9, 4, 1)], payoff={"clip": 2})
    assert _full_colour(plan) == {4, 9, 2}
    assert _full_colour(EditPlan(10, shots=[Shot(3, 0.0, 1.0)])) == {3}


def test_shares_of_the_colour_worlds():
    """40 % Urban Raw, 40 % Cover Pastel, 20 % Neon Pastel (owner, 31 Dec)."""
    assert {w: c["share"] for w, c in DOC["colours"].items()} == {"urban_raw": .4, "cover_pastel": .4, "neon_pastel": .2}
    history, songs = [], [c["track_id"] for c in DOC["chapters"].values()]
    for i in range(30):
        reel = blur_club.use(songs[i % 3], "", history, str(i))
        history.append({"theme": "blur_club", "chapter": reel["code"], "variant": reel["variant"], "colour_world": reel["colour"]})
    seen = [h["colour_world"] for h in history]
    assert (seen.count("urban_raw"), seen.count("cover_pastel"), seen.count("neon_pastel")) == (12, 12, 6)
    assert all(len(set(seen[i:i + 3])) >= 2 for i in range(28))        # three a day never look the same
    nine = [v["colour"] for c in DOC["chapters"].values() for v in c["variants"].values()]
    assert (nine.count("urban_raw"), nine.count("cover_pastel"), nine.count("neon_pastel")) == (3, 4, 2)


def test_the_plan_carries_the_colour_world_and_no_flash():
    blur_club.use(DOC["chapters"]["0x"]["track_id"], "B")
    plan = blur_club.direct(direction.reel_plan(D, "blur_club", [], "x", bildwelt=blur_club.REEL["colour"]))
    assert plan["bildwelt"] == "neon_pastel" and plan["dominant_colour"] == "Acid Concrete" and plan["grade"] == []
    look = plan["look"]
    assert look["zones"]["neon"] == DOC["chapters"]["0x"]["palette"]["neon"]
    assert look["flash"] is False and look["transitions"] == [] and look["bw_share"] == 0.0
    assert {direction.choose_bildwelt(D, "blur_club", [], str(i)) for i in range(40)} == set(blur_club.COLOURS)
    # every other theme keeps its grade
    other = direction.reel_plan(D, "street_sports", [], "x")
    assert "zones" not in other["look"] and other["grade"]


def test_no_flash_only_where_the_theme_asks_for_it():
    class Song:
        hook_at, beats, beat_energy = 2.0, [i * 0.5 for i in range(16)], [1.0] * 16
        energy, structure_events, downbeats = 0.9, (), ()
    starts, lengths = [0.0, 2.0, 4.0, 6.0], [2.0] * 4
    look = [{"dissolve_in": 0.0, "punch_in": False} for _ in starts]
    assert any(f["flash"] for f in reach.plan(None, Song, starts, lengths, look, motion=[0.5] * 4))
    assert not any(f["flash"] for f in reach.plan(None, Song, starts, lengths, look, motion=[0.5] * 4, flashes=False))


def test_settings_name_a_broken_colour():
    for change in (lambda d: d["colours"]["urban_raw"].update(share=0.5),
                   lambda d: d["chapters"]["00"]["palette"].update(neon=[]),
                   lambda d: d["chapters"]["00"]["variants"]["A"].update(colour="club_red")):
        doc = copy.deepcopy(DOC)
        change(doc)
        with pytest.raises(ValueError, match="blur-club.json"):
            blur_club.check(doc)
