"""Owner feedback 28 Nov (Reel #112 "donkey"): two Reels per run (A without, B with trend),
choice per platform as feedback, musical merging, no look-alike clips."""
import json
from pathlib import Path

import numpy as np

from carlecool import trend_compatibility as tc, verdicts
from carlecool.cinematic import cut_strengths, merge_to_count, plan_cuts_from_beats
from carlecool.coherence import near_duplicates
from carlecool.review import review_html, review_plain_text, variant_label, deliver_variant_b
from carlecool.shot_analysis import _b64

URL = "https://github.com/o/r/issues/7"


def test_merge_removes_the_weakest_musical_cut_first():
    # 76 BPM: bars every 3.16 s; cuts at 1.58 (half bar), 3.16 (bar), 4.74 (half), 6.32 (bar)
    iv = [1.58, 1.58, 1.58, 1.58, 1.58, 1.58]
    bars = [0.0, 3.16, 6.32, 9.48]
    s = cut_strengths(iv, bars)
    assert s[1] > s[0] and s[1] > s[2]          # the bar start outweighs a half bar
    out = merge_to_count(iv, 4, max_len=6.6, strengths=s)
    starts = [round(sum(out[:i]), 2) for i in range(1, len(out))]
    assert 3.16 in starts and 6.32 in starts    # cuts on "the one" survive
    assert len(out) == 4


def test_merge_without_strengths_is_unchanged():
    assert merge_to_count([1.0, 4.0, 4.0, 1.0], 2) == [1.0, 4.0, 4.0, 1.0]


def test_density_half_gives_more_cuts_for_the_trend_variant():
    beats = [i * 0.5 for i in range(40)]
    downbeats = beats[::4]
    energy = [0.5] * len(beats)
    a = plan_cuts_from_beats(20.0, beats, downbeats, energy, sections=True)
    b = plan_cuts_from_beats(20.0, beats, downbeats, energy, sections=True, density=0.5)
    assert len(b) > len(a)
    assert abs(sum(b) - 20.0) < 1e-3


def _dna(vec, q):
    v = np.asarray(vec, dtype=np.float32)
    return {"embedding": _b64(v / np.linalg.norm(v)), "quality": q}


def test_look_alike_clips_keep_only_the_better_one():
    dna = [_dna([1, 0, 0, 0], 0.8), _dna([0.99, 0.05, 0, 0], 0.5), _dna([0, 1, 0, 0], 0.6),
           _dna([0, 0, 1, 0], 0.6), _dna([0, 0, 0, 1], 0.6)]
    assert near_duplicates(dna, set(), keep_min=3) == {1}
    assert near_duplicates(dna, {0}, keep_min=3) == {1}
    assert near_duplicates(dna, {1}, keep_min=3) == {0}      # a protected clip stays
    assert near_duplicates(dna, set(), keep_min=5) == set()  # never below keep_min


def test_pair_choice_takes_best_compatible_trend_with_text():
    decision = {"considered": [
        {"id": "x", "score": 80, "veto": "expired", "adaptation": {"text": "t"}},
        {"id": "y", "score": 63, "veto": None, "adaptation": {"text": "pov", "edit": {"pace": "fast"}}},
        {"id": "z", "score": 50, "veto": None, "adaptation": {"text": "t"}}]}
    assert tc.pair_choice(decision)["id"] == "y"
    assert tc.pair_choice({"considered": [decision["considered"][2]]}) is None


def test_pair_is_the_default_mode(monkeypatch):
    monkeypatch.delenv("CARLECOOL_TREND_MODE", raising=False)
    assert tc.mode() == "pair"
    monkeypatch.setenv("CARLECOOL_TREND_MODE", "shadow")
    assert tc.mode() == "shadow"


def test_registry_trends_carry_an_edit_recipe():
    data = json.loads(Path("data/trend_registry.json").read_text(encoding="utf-8"))
    assert all(t.get("edit", {}).get("pace") in ("medium", "fast") for t in data["trends"])


def test_choice_is_recorded_as_with_or_without_trend():
    data = {"verdicts": [{"issue": 5, "verdict": "rejected"}]}
    a = {"run_id": 1, "reel_facts": {"trend_variant": "A", "trend_pair": "nostalgic-memory-edit"}}
    b = {"run_id": 1, "reel_facts": {"trend_variant": "B", "trend_id": "nostalgic-memory-edit"}}
    data = verdicts.add_choice(data, 10, a, "tiktok")
    data = verdicts.add_choice(data, 11, b, "instagram")
    data = verdicts.add_choice(data, 11, b, "instagram")  # repeated command: no duplicate
    assert verdicts.trend_preference(data) == {"with": 1, "without": 1}
    assert data["verdicts"][0]["issue"] == 5                # older verdicts stay
    assert verdicts.add_choice(data, 12, {"reel_facts": {}}, "tiktok") is None
    kept = verdicts.add(data, 13)
    assert len(kept["trend_choices"]) == 2                  # a verdict never drops the choices


META = {"title": "donkey", "song_label": "carl e cool - donkey", "duration": 25, "caption": "c",
        "footage_sources": [], "sha256": "a" * 64, "track_id": "1"}


def test_mail_names_the_variant_on_every_button():
    a = dict(META, reel_facts={"trend_variant": "A"})
    b = dict(META, reel_facts={"trend_variant": "B", "trend_id": "nostalgic-memory-edit"},
             creative_plan={"trend_variant": {"name": "Nostalgic Memory Edit"}})
    assert variant_label(a) == "Variante A – ohne Trend"
    assert "Nostalgic Memory Edit" in variant_label(b)
    assert variant_label(META) == ""
    html_b = review_html(URL, b)
    assert "Video auf TikTok" in html_b and "Video auf Instagram" in html_b  # 10 Dec: "Video", not "Variante B"
    assert "Variante A auf TikTok" in review_html(URL, a)
    assert "VARIANTE A – OHNE TREND" in review_plain_text(URL, a)
    assert "Nur TikTok" in review_html(URL, META)            # single Reels unchanged


def test_no_variant_b_file_means_nothing_to_deliver(tmp_path):
    assert deliver_variant_b(tmp_path / "variant_b" / "reel_metadata.json", 1) is None


def test_variant_b_metadata_is_its_own_reel(tmp_path):
    from carlecool.reel_delivery import write_trend_variant
    out = tmp_path / "variant_b" / "b.mp4"
    out.parent.mkdir()
    out.write_bytes(b"video-b")
    meta_a = {"sha256": "a" * 64, "output": "a.mp4", "edit_plan": [1], "scenes": 9, "resolution": "1080x1920",
              "footage_sources": [{"id": "x"}, {"id": "y"}],
              "reel_facts": {"trend_mode": "pair", "trend_id": None, "hook_line": ""}, "creative_plan": {}}
    pair = {"trend": {"id": "nostalgic-memory-edit", "name": "Nostalgic Memory Edit", "score": 63.0,
                      "adaptation": {"text": "pov"}},
            "details": {"scenes": 14, "edit_plan": [2], "hook_text": "pov", "used_sources": [1],
                        "critic": {"score": 0.8}, "resolution": "1080x1920"},
            "output": out, "quality": {"errors": []}}
    path = write_trend_variant(meta_a, pair, [object(), object()])
    b = json.loads(path.read_text(encoding="utf-8"))
    assert b["reel_facts"]["trend_variant"] == "B" and b["reel_facts"]["trend_id"] == "nostalgic-memory-edit"
    assert b["reel_facts"]["hook_line"] == "pov" and b["scenes"] == 14 and b["pair_of"] == "a" * 64
    assert b["sha256"] != meta_a["sha256"] and b["output"] == str(out)
    assert [s["used"] for s in b["footage_sources"]] == [False, True]
    assert meta_a["reel_facts"]["trend_id"] is None          # A is not touched


def test_variant_b_never_keeps_a_s_edit_facts(tmp_path):
    # audit, 13 Dec: B copied A's opening clip, roles and library count
    from types import SimpleNamespace
    from carlecool.reel_delivery import write_trend_variant
    out = tmp_path / "variant_b" / "b.mp4"
    out.parent.mkdir()
    out.write_bytes(b"video-b")
    clips = [SimpleNamespace(id="x", source="coverr", query="horse"),
             SimpleNamespace(id="y", source="library", query="race car")]
    meta_a = {"sha256": "a" * 64, "footage_sources": [{"id": "x"}, {"id": "y"}], "creative_plan": {},
              "reel_facts": {"opening_clip": "x", "opening_source": "coverr", "opening_motif": "horse",
                             "roles": ["woman"], "library_clips": 2, "reach_fx": True, "human_moment": "gesture"}}
    pair = {"trend": {"id": "t", "name": "T", "score": 60.0},
            "details": {"opening_clip": 1, "used_sources": [1], "signature_shots": {}, "payoff": {"moment": None}},
            "output": out, "quality": {"errors": []}}
    b = json.loads(write_trend_variant(meta_a, pair, clips, {"y"}).read_text(encoding="utf-8"))["reel_facts"]
    assert (b["opening_clip"], b["opening_source"], b["opening_motif"]) == ("y", "library", "race car")
    assert b["roles"] == [] and b["reach_fx"] is False and b["human_moment"] is None
    assert b["library_clips"] == 1 and b["library_clips_selected"] == 1


def test_trend_variant_renders_denser_with_text(tmp_path, monkeypatch):
    """Variant B through the real renderer (cinematic): denser cuts, extra grain, text line."""
    import subprocess
    from carlecool import style
    from carlecool.analysis import AudioFeatures
    from carlecool.render import render_reel
    monkeypatch.setenv("REEL_WIDTH", "270")
    monkeypatch.setenv("REEL_HEIGHT", "480")
    monkeypatch.setenv("CARLECOOL_PIPELINE", "cinematic")
    clips = []
    for k in range(5):
        c = tmp_path / f"c{k}.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                        f"testsrc2=s=360x640:r=30:d=10,hue=h={k * 60}", "-pix_fmt", "yuv420p", str(c)], check=True)
        clips.append(c)
    audio = tmp_path / "a.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=220:d=14", str(audio)], check=True)
    beats = tuple(i * 0.79 for i in range(18))  # 76 BPM like "donkey"
    f = AudioFeatures(76.0, 1.0, 0.0, "cinematic", 12.0, beats=beats, downbeats=beats[::4],
                      beat_energy=tuple(0.5 for _ in beats))
    a = render_reel(audio, clips, f, tmp_path / "a/r.mp4", 12.0, fit_email=False, look=style.look("lana"))
    edit = next(t["edit"] for t in json.loads(Path("data/trend_registry.json").read_text(encoding="utf-8"))["trends"]
                if t["id"] == "nostalgic-memory-edit")
    b = render_reel(audio, clips, f, tmp_path / "b/r.mp4", 12.0, fit_email=False,
                    look=dict(style.look("lana"), **tc.safe_look(edit["look"])),
                    style_grade=tc.safe_grade(edit["grade"]),
                    hook_text="pov: the summer you never really left", cut_density=0.5, grain_extra=2)
    assert abs(b["duration"] - 12.0) < 0.1 and b["hook_text"]
    assert b["scenes"] >= a["scenes"]
    # the memory look is visible: warmer and less saturated than A
    def mean_rgb(p):
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(p), "-vf", "scale=16:16,format=rgb24",
                              "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
        return np.frombuffer(raw, np.uint8).reshape(-1, 3).astype(float).mean(axis=0)
    ra, rb = mean_rgb(tmp_path / "a/r.mp4"), mean_rgb(tmp_path / "b/r.mp4")
    assert (rb[0] - rb[2]) > (ra[0] - ra[2])


def test_registry_looks_are_safe_and_kept():
    data = json.loads(Path("data/trend_registry.json").read_text(encoding="utf-8"))
    for t in data["trends"]:
        e = t["edit"]
        assert tc.safe_look(e["look"]) == e["look"] and tc.safe_grade(e["grade"]) == e["grade"]
    assert tc.safe_look({"evil": "x", "slowmo": 9}) == {"slowmo": 1.6}
    assert tc.safe_grade(["eq=saturation=1", "movie=/etc/passwd", "eq=a=1,drawtext=x", 3]) == ["eq=saturation=1"]


def test_jogging_is_only_kept_when_it_fits_the_other_pictures():
    from carlecool import directors
    from carlecool.coherence import outliers
    d = directors.get("lana")
    assert "woman jogging" in d["conditional_motifs"]
    assert d["themes"]["dynasty"]["role_queries"]["woman"][0] != "woman jogging"  # an option, not forced
    base = [_dna([1, 0.3 * k, 0, 0], 0.6) for k in range(4)]
    odd = _dna([1, 0.5, 0.8, 0], 0.6)   # slightly below the median fit
    dna = base + [odd]
    assert 4 not in outliers(dna, set(), keep_min=3)
    assert outliers(dna, set(), keep_min=3, strict={4}) == {4}


def test_loop_is_sealed_even_when_the_opener_sits_before_the_last_shot():
    """Reel #112: 'loop jumps at the restart' — the opening clip was the penultimate shot."""
    from carlecool import look
    from carlecool.cinematic import Shot
    shots = [Shot(0, 2.0, 1.5), Shot(1, 0.0, 2.0), Shot(2, 0.0, 2.0), Shot(1, 2.0, 2.0),
             Shot(0, 4.0, 2.0), Shot(2, 2.0, 2.5)]
    sealed, ok = look.seal_loop(shots, [8.0, 8.0, 8.0])
    assert ok and sealed[-1].source_index == sealed[0].source_index == 0
    idx = [s.source_index for s in sealed]
    assert all(a != b for a, b in zip(idx, idx[1:]))
    assert [s.duration for s in sealed] == [s.duration for s in shots]   # music timing unchanged
    assert abs(sealed[-1].source_offset + sealed[-1].duration - sealed[0].source_offset) < 1e-3


def test_trend_text_varies_and_skips_recent_lines():
    """Owner, 30 Nov: "immer der gleiche Text – mehr Variation"."""
    data = json.loads(Path("data/trend_registry.json").read_text(encoding="utf-8"))
    for t in data["trends"]:
        for tr in t["translations"].values():
            assert isinstance(tr["text"], list) and len(tr["text"]) >= 4
    lines = data["trends"][0]["translations"]["lana"]["text"]
    seen = {tc.pick_text(lines, [], str(k)) for k in range(40)}
    assert len(seen) >= 4
    recent = [{"hook_line": l} for l in lines[:-1]]
    assert tc.pick_text(lines, recent, "x") == lines[-1]
    assert tc.pick_text("single line", [], "x") == "single line"
