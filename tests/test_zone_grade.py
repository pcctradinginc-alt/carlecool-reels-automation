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
WORLDS = [blur_club.zones(code, w) for code in DOC["chapters"] for w in blur_club.COLOURS]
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


def test_the_master_palette_is_the_one_the_owner_gave():
    look = DOC["look"]
    assert look["intensity"] == 0.45
    assert [c.upper() for c in look["palette"]["urban"].values()] == ["#191A20", "#3F3A5C", "#5D6670", "#A6A4AA", "#DAD5D2"]
    assert [c.upper() for c in look["palette"]["pastel"].values()] == ["#C0B5D9", "#F1ADAA", "#C4DCAE", "#8FDCFF", "#ECD89F"]
    assert [c.upper() for c in look["palette"]["electronic"].values()] == ["#B48CFF", "#C8F25C", "#FF5FB0", "#7FF0C8"]


def test_three_chapters_share_one_look_and_differ_only_in_their_light():
    own = {"lead", "neon", "share", "lights", "glow", "trace"}
    shared = [{k: v for k, v in z.items() if k not in own} for z in WORLDS]
    assert all(s == shared[0] for s in shared)
    greys = np.linspace(0.02, 1, 25)[:, None] * np.ones(3)
    ramps = [grading.rgb_to_lab(grading.zone_grade(greys, z)) for z in WORLDS]
    dark = grading.rgb_to_lab(greys)[:, 0] < 45
    for r in ramps:
        assert np.abs(r[:, 0] - ramps[0][:, 0]).max() < 1.5            # the same contrast ...
        assert np.abs(r[dark] - ramps[0][dark]).max() < 0.05           # ... and exactly the same shadows
        assert (np.diff(r[:, 0]) > 0).all()                            # no step in the curve
        assert (r[dark][1:, 2] < 0).all()                              # cool
    lights = {c: hue(lab(grading.zone_grade(rgb("#e6e6e6"), blur_club.zones(c, "cover_pastel")))) for c in DOC["chapters"]}
    assert min(abs(a - b) for a in lights.values() for b in lights.values() if a != b) > 40


@pytest.mark.parametrize("zones", WORLDS)
def test_skin_keeps_its_hue_and_black_is_charcoal(zones):
    for colour in SKIN:
        before, after = lab(rgb(colour)), lab(grading.zone_grade(rgb(colour), zones))
        assert abs(hue(after) - hue(before)) < 8, colour
        assert chroma(after) > 0.8 * chroma(before), colour
        assert abs(after[0] - before[0]) < 4, colour
    black = lab(grading.zone_grade(rgb("#050505"), zones))
    assert 3 < black[0] < 7 and chroma(black) < 3                      # deep, never a hole and never grey mist


@pytest.mark.parametrize("zones", WORLDS)
def test_the_look_lies_over_the_picture_with_its_intensity(zones):
    colours = np.array([[.5, .5, .5], [.4, .5, .6], [.75, .7, .72], [.2, .22, .25]])
    start, some, full = (grading.rgb_to_lab(c) for c in (colours, grading.zone_grade(colours, zones),
                                                         grading.zone_grade(colours, dict(zones, intensity=1.0))))
    assert np.abs((some - start) - 0.45 * (full - start)).max() < 0.05
    assert chroma(lab(grading.zone_grade(rgb("#777777"), zones))) < 3.0        # no pastel filter over the whole picture


def test_the_lead_colour_lives_in_the_lights():
    for code in DOC["chapters"]:
        zones, raw = blur_club.zones(code, "cover_pastel"), blur_club.zones(code, "urban_raw")
        light, lead = lab(grading.zone_grade(rgb("#e6e6e6"), zones)), grading.hex_lab(zones["lead"])
        assert chroma(light) > 6 and abs(hue(light) - hue(lead)) < 8, code
        grey = rgb("#c6c6c6")
        assert chroma(lab(grading.zone_grade(grey, raw))) < 0.6 * chroma(lab(grading.zone_grade(grey, zones))), code


def test_coloured_club_light_moves_towards_the_hue_of_the_chapter():
    zones = blur_club.zones("ff", "neon_pastel")
    red, before = lab(grading.zone_grade(rgb("#d01038"), zones)), lab(rgb("#d01038"))
    pink = hue(grading.hex_lab(zones["neon"][0]))
    assert abs(hue(red) - pink) < abs(hue(before) - pink) - 8 and chroma(red) > 40     # on its way, and it still glows
    # by day a strong colour is a thing, not a lamp: a yellow shirt never turns blue or pink
    violet = dict(blur_club.zones("00", "neon_pastel"), day=1.0)
    shirt = lab(grading.zone_grade(rgb("#ffd21c"), violet))
    assert chroma(shirt) < 0.75 * chroma(lab(rgb("#ffd21c"))) and abs(hue(shirt) - hue(lab(rgb("#ffd21c")))) < 25


def test_clips_are_brought_together_before_the_look():
    even = WORLDS[0]["even"]
    red = (np.array([20.0, 45.0, 28.0]), np.array([18.0, 26.0, 16.0]))         # a club in red light
    grey = (np.array([40.0, 0.0, 0.0]), np.array([22.0, 3.0, 3.0]))
    points = np.array([[30.0, 60.0, 40.0], [30.0, 10.0, 5.0]])
    out = grading.evened(points, red, even)
    assert np.hypot(*out[0, 1:]) < 0.65 * np.hypot(60, 40) and out[0, 0] > 30  # calmer, a little lighter
    assert np.allclose(grading.evened(points, grey, even), points, atol=1e-6)  # nothing is made stronger
    # the calmed red lamp is still treated as light, not as skin: it goes to pink and never to orange
    table = grading.zone_lut(red, blur_club.zones("ff", "cover_pastel")).reshape(33, 33, 33, 3)
    r, g, b = (int(round(x * 32)) for x in rgb("#d81030")[0])
    assert hue(lab(table[b, g, r][None])) < hue(lab(rgb("#d81030"))) - 5


def test_the_film_is_the_same_for_every_reel_of_the_ep(tmp_path):
    film = DOC["look"]["film"]
    assert film["grain"] <= 3 and film["halation"] <= 0.12                     # fine grain, very subtle halation
    from carlecool.render import halation_filter
    own = halation_filter(0, film["halation"], film["halation_from"], film["halation_tint"])
    assert "rimin=0.80" in own and "all_opacity=0.10" in own
    assert "rimin=0.72" in halation_filter(0) and "rr=1.0:gg=0.45:bb=0.2" in halation_filter(0)     # all other directors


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
    assert chroma(shown(full)) > 1.3 * chroma(shown(trace)) > 0.5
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
    assert look["zones"]["neon"] == ["#c8f25c", "#ff5fb0"] and look["zones"]["intensity"] == 0.45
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
                   lambda d: d["chapters"]["00"]["variants"]["A"].update(colour="club_red"),
                   lambda d: d["look"].update(intensity=1.2), lambda d: d["look"].update(shade="petrol"),
                   lambda d: d["chapters"]["ff"]["palette"].update(neon=["#ff6fb5"])):
        doc = copy.deepcopy(DOC)
        change(doc)
        with pytest.raises(ValueError, match="blur-club.json"):
            blur_club.check(doc)
