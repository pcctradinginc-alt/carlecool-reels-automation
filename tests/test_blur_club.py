import json
import subprocess
from unittest.mock import patch

import numpy as np
import pytest

from carlecool import blur_club, direction, directors, material, mixes, programme, scene_store, theme_gate
from carlecool.cinematic import Shot
from carlecool.video import Video

D = "diamond_visuals"


def entry(kind, i=0, **kw):
    base = {"club": ("nightlife_dj", "DJ and dancing crowd in a dark nightclub"),
            "ballet": ("ballet_dance", "Ballet dance – Dark studio solo on pointe"),
            "dance": ("hiphop_archive", "Hip-hop street culture – Two dancers in dust and backlight")}[kind]
    out = dict(theme=base[0], title=base[1], director="dexter_navy", private_scene=True, consent=True, source="upload",
               licence="owner licensed", dna={"quality": 0.4, "luma": 0.2, "sharpness": 500.0 + i},
               shared_ballet=kind == "ballet",
               shared_archive_routes=[["visual_sampling", "hiphop_archive"]] if kind == "dance" else [])
    return dict(out, **kw)


def test_only_approved_private_scenes_belong_to_a_world():
    for kind in blur_club.GROUPS:
        assert blur_club.group(entry(kind)) == kind
        assert blur_club.group(entry(kind, consent=False)) is None
        assert blur_club.group(entry(kind, private_scene=False)) is None
        rule = theme_gate.topic_rule(D, "blur_club")
        assert theme_gate.topic_reason(entry(kind)["title"], "", rule) is None
    assert blur_club.group(entry("club", title="Rotating gears of a machine")) is None
    assert blur_club.group(entry("dance", title="Hip-hop street culture – Night driving")) is None
    assert blur_club.group(entry("ballet", title="Ballet dance – Urban costume and dance montage")) is None
    assert theme_gate.topic_reason("Boxer in a nightclub", "", rule)


def test_on_demand_only_and_other_mixes_untouched():
    cfg = directors.get(D)["themes"]["blur_club"]
    assert cfg["mix"] == blur_club.MIX and cfg["rotation"] == "off" and cfg["private_only"]
    assert "blur_club" not in programme.theme_candidates(D)
    assert mixes.of("grace_grit").TARGET == 0.7 and mixes.of("street_sports") is None and mixes.of(None) is None
    seen = {direction.choose_bildwelt(D, "blur_club", [], str(i)) for i in range(40)}
    assert seen == {"club_red", "night_haze", "mono_graphic"}
    strong = next(p for p in (direction.reel_plan(D, "blur_club", [], str(i)) for i in range(40))
                  if p["bildwelt"] == "club_red")
    assert strong["dominant_colour"] == "Signal Red"
    assert strong["grade"][-1] == direction.tint_filter("#D3182A", cfg["tint"])
    assert strong["look"]["bw_share"] == 0.0 and strong["look"]["bw_share_range"] is None
    normal = direction.reel_plan(D, "street_sports", [], "x")
    if normal["bildwelt"] != "mono_graphic":
        assert normal["grade"][-1] == direction.tint_filter(normal["colour_hex"], 0.07)


def _index():
    return {f"scene-{k:032x}": entry(kind, k) for k, kind in
            enumerate(["club"] * 3 + ["ballet"] * 2 + ["dance"] * 2)}


def test_material_check_needs_all_three_worlds():
    index = _index()
    with patch.object(scene_store, "configured", return_value=True), \
            patch.object(scene_store, "runtime", return_value=(None, None, index)), patch.object(scene_store, "fetch"):
        found = material.estimate(D, "blur_club", set())
        assert found["ready"] and found["private_groups"] == {"club": 3, "ballet": 2, "dance": 2}
        assert not material.estimate(D, "blur_club", {f"scene-{6:032x}"})["ready"]
        data = {}
        scene_store.hydrate(data, D, "blur_club", set(), set(), set(), 12)
        assert set(data["clips"]) == set(index)
        data = {}
        scene_store.hydrate(data, "woodkid", "blur_club", set(), set(), set(), 12)
        assert not data.get("clips")


def test_ballet_and_dance_are_taken_from_the_dark_scenes():
    entries = {str(i): {"dna": {"luma": i / 20}} for i in range(20)}
    assert blur_club.dark(entries, 2) == {str(i) for i in range(7)}       # everything up to 0.34
    assert blur_club.dark(entries, 4) == {str(i) for i in range(12)}      # small archive: next darkest
    assert blur_club.counts(14) == {"club": 6, "ballet": 4, "dance": 4}
    assert sum(blur_club.counts(20).values()) == 20


def test_balance_reaches_the_mix_and_keeps_opening_payoff_and_cuts():
    groups = {**{i: "club" for i in range(10)}, **{i: "ballet" for i in range(10, 15)},
              **{i: "dance" for i in range(15, 19)}}
    durations = [6.0] * 19
    lengths = [1.0, 0.8, 1.2, 1.0, 1.6, 0.9, 1.1, 1.0, 1.0, 1.0]
    board = [Shot(i, 0.0, d) for i, d in enumerate(lengths)]
    board[4] = Shot(10, 0.0, 1.6)
    out = blur_club.balance(board, durations, groups, range(19), {0, 4, 9})
    assert blur_club.ratio(out, groups)["ok"] and not blur_club.ratio(board, groups)["ok"]
    assert [s.duration for s in out] == lengths
    assert [out[k] for k in (0, 4, 9)] == [board[k] for k in (0, 4, 9)]
    assert not blur_club.ratio([{"source_index": 99, "duration": 1}], groups)["ok"]
    assert not blur_club.ratio([], groups)["ok"]


def test_a_quota_never_empties_a_world():
    groups = {0: "club", 1: "club", 2: "club", 3: "ballet", 4: "ballet", 5: "dance", 6: "dance"}
    assert not any(blur_club.keeps_mix(i, groups, range(7), 7) for i in groups)
    assert blur_club.keeps_mix(99, groups, range(7), 7)


def test_blur_opens_and_a_sharp_ballet_scene_is_the_payoff():
    groups = {0: "club", 1: "club", 2: "club", 3: "club", 4: "ballet", 5: "ballet", 6: "ballet", 7: "dance"}
    dna = [{"sharpness": s} for s in (900, 250, 300, 1500, 700, 2000, 1200, 3000)]
    assert blur_club.openers(groups, dna) == {1, 2}
    assert blur_club.openers(groups, dna, {1}) == {0, 2}
    best = blur_club.payoffs(groups, dna)
    assert set(best) == {5, 6} and best[5] > best[6]
    dna[6]["motion"], dna[5]["motion"] = 40.0, 3.0   # both sharp: the turn wins over the held pose
    best = blur_club.payoffs(groups, dna)
    assert best[6] > best[5]
    edit = {"edit_plan": [{"source_index": 1}, {"source_index": 5}], "payoff": {"clip": 5}}
    assert blur_club.signature(edit, groups, dna)["ok"]
    assert not blur_club.signature(dict(edit, payoff={"clip": 7}), groups, dna)["ok"]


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
    assert blur_club.flashes_per_second(safe.path) <= blur_club.MAX_FLASHES
    assert blur_club.steady(strobe, smooth=False) is None  # ballet stays sharp: another scene instead


def test_black_stretches_are_cut_off(tmp_path):
    whole = _write(tmp_path / "whole.mp4", [60] * 72)
    assert blur_club.lit(whole) is whole
    part = _write(tmp_path / "part.mp4", [4] * 24 + [70] * 72 + [4] * 24)
    out = blur_club.lit(part)
    assert out.path != part.path and out.duration == pytest.approx(3.0, abs=0.05)
    assert blur_club.lit(out) is out
    assert blur_club.lit(_write(tmp_path / "black.mp4", [4] * 48 + [70] * 24)) is None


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


def test_pool_fails_closed_when_a_world_is_missing():
    index = {cid: e for cid, e in _index().items() if blur_club.group(e) != "dance"}
    videos = {cid: Video(cid, "upload", path=cid) for cid in index}

    def found(scoped, **kw):
        return [videos[c] for c in scoped["clips"] if c not in kw["exclude"]][:kw["limit"]]
    with patch.object(scene_store, "runtime", return_value=(None, None, index)), \
            patch.object(scene_store, "hydrate", side_effect=lambda data, *a, **k: data.setdefault("clips", {}).update(index)), \
            patch("carlecool.library.candidates", side_effect=found), \
            patch.object(blur_club, "steady", side_effect=lambda v, smooth=True: v), \
            patch.object(blur_club, "lit", side_effect=lambda v: v):
        with pytest.raises(ValueError, match="dance"):
            blur_club.pool({}, 8, set(), set(), set(), {}, None)
    with pytest.raises(ValueError):
        blur_club.pool({}, 8, set(), set(), set(), {}, None, director="woodkid")


def test_profile_is_valid():
    assert direction.validate(D) == []
    json.dumps(directors.get(D))


def test_the_scene_check_may_still_take_a_clip_after_the_quotas():
    """Run 51532035061: the quotas left two dance clips, the scene check took one, no Reel came out."""
    kinds = [g for g, n in blur_club.counts(14).items() for _ in range(n)]
    groups = dict(enumerate(kinds))
    left = set(groups)
    for i in groups:                      # every quota takes whatever it may take
        if blur_club.keeps_mix(i, groups, left, 9):
            left.discard(i)
    for g, least in blur_club.MIN_CLIPS.items():
        assert sum(groups[i] == g for i in left) - 1 >= least
