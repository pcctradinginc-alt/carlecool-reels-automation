"""The must-haves of a BLUR CLUB Reel: measured on the finished file, one repair, otherwise no mail."""
import subprocess

import cv2
import numpy as np
import pytest

from carlecool import delivery_check, quality_gate, reel_check, scene_vision, social_ui

CLEAN = {"clean": True, "found": [], "readings": 40}


def details(**change):
    good = {"loop_sealed": True, "loop_seam": 0.9, "cut_times": [2.0, 4.0],
            "edit_plan": [{"source_index": k, "source_offset": 0.0, "duration": 2.0} for k in (3, 1, 3)],
            "v3": {"validation": {"true_peak_dbfs": -1.2, "audio": {"clipping": False}, "unexpected_silence": False,
                                  "verdict": {"violations": []}, "twice": {"problems": [], "unmeasured": []},
                                  "cuts_on_music": {"planned": 2, "visible": 2, "measured": 2, "within_80ms": 2, "share": 1.0}}}}
    good["v3"]["validation"].update(change.pop("v", {}))
    return {**good, **change}


def misses(d, seen=CLEAN):
    return {i["item"] for i in quality_gate.required(d, seen) if not i["ok"]}


def test_a_good_reel_meets_them_all_and_each_fault_is_named():
    assert misses(details()) == set()
    assert misses(details(), {"clean": False, "found": [{"shot": 2, "what": "text"}]}) == {"text"}
    assert misses(details(v={"true_peak_dbfs": -0.8})) == {"sound"}
    assert misses(details(v={"audio": {"clipping": True}})) == {"sound"}
    assert misses(details(v={"verdict": {"violations": ["A/V end: 90"]}})) == {"sound"}
    assert misses(details(v={"cuts_on_music": {"planned": 9, "visible": 9, "measured": 9, "within_80ms": 8, "share": 0.889}})) == {"cuts"}
    assert misses(details(loop_sealed=False)) == misses(details(loop_seam=2.4)) == {"loop"}
    assert misses(details(v={"twice": {"problems": ["click at the repeat: x5"], "unmeasured": []}})) == {"loop"}


def test_what_was_not_measured_is_not_met():
    assert misses(details(), {"clean": None, "found": [], "readings": 0, "error": "FileNotFoundError"}) == {"text"}
    assert misses(details(v={"true_peak_dbfs": None})) == {"sound"}
    assert misses(details(v={"cuts_on_music": {}})) == {"cuts"}
    assert misses(details(v={"cuts_on_music": {"planned": 9, "visible": 9, "measured": 6, "within_80ms": 6, "share": 1.0}})) == {"cuts"}
    assert misses(details(loop_seam=None)) == misses(details(v={"twice": {}})) == {"loop"}
    assert misses({}) == {"sound", "cuts", "loop"}


def run(renders, readings, left=""):
    """(ranks rendered, clips left out, result)"""
    ranks, gone, seen = [], [], iter(readings)
    todo = iter(renders)

    def render(rank):
        ranks.append(rank)
        return next(todo)
    try:
        out = quality_gate.deliverable(render, lambda d: next(seen), lambda clips: gone.append(clips) or left)
    except quality_gate.Rejected as exc:
        out = str(exc)
    return ranks, gone, out


def test_one_repair_that_fits_the_fault_and_no_second_one():
    text = {"clean": False, "found": [{"shot": 2, "what": "app"}]}
    ranks, gone, out = run([details()], [CLEAN])
    assert ranks == [0] and not gone and "gate_repair" not in out and all(i["ok"] for i in out["must_haves"])
    ranks, gone, out = run([details(), details()], [text, CLEAN])
    assert ranks == [0, 0] and gone == [{1}] and out["gate_repair"]["helped"]                 # without the clip that shows it
    ranks, gone, out = run([details(loop_seam=3.0), details()], [CLEAN, CLEAN])
    assert ranks == [0, 1] and not gone and out["gate_repair"]["how"] == "edit"               # the next arrangement
    ranks, _, out = run([details(), details(), details()], [text, text, CLEAN])
    assert ranks == [0, 0] and out.startswith("Must-haves not met: text: shot 2: app")        # discarded, with its reason


def test_a_repeat_that_shows_is_repaired_with_another_opening_clip(monkeypatch):
    """31 Dec: the same clip opened again and the repair came to the same seam."""
    from carlecool import reel_delivery, social_ui
    monkeypatch.setattr(social_ui, "finished", lambda *a: CLEAN)

    def made(first, **over):
        return details(**over) | {"edit_plan": [{"source_index": first}, {"source_index": 7}], "cut_times": []}

    def deliver(renders, may=True):
        asked, ranks, todo = [], [], iter(renders)
        out = reel_delivery._with_must_haves(lambda rank: ranks.append(rank) or next(todo), "x.mp4", lambda clips: "",
                                             lambda clip: asked.append(clip) or may)
        return asked, ranks, out
    asked, ranks, out = deliver([made(4, loop_seam=2.11), made(5)])
    assert asked == [4] and ranks == [0, 1] and out["gate_repair"]["helped"]
    asked, ranks, _ = deliver([made(4, loop_seam=2.11), made(4)], may=False)
    assert asked == [4] and ranks == [0, 1]                                      # no other one there: only the arrangement changes
    asked, ranks, _ = deliver([made(4, v={"cuts_on_music": {}}), made(4)])
    assert asked == [] and ranks == [0, 1]                                       # the clip was not the fault
    assert deliver([made(4)])[0] == []


def test_no_repair_where_a_new_edit_cannot_help():
    ranks, _, out = run([details()], [{"clean": None, "found": [], "error": "FileNotFoundError"}])
    assert ranks == [0] and "could not be checked" in out
    ranks, _, out = run([details(v={"true_peak_dbfs": 0.2})], [CLEAN])                        # the renderer corrected it twice already
    assert ranks == [0] and "true peak 0.2" in out
    ranks, gone, out = run([details()], [{"clean": False, "found": [{"shot": 1, "what": "text"}]}], left="too few clips of dance would be left")
    assert ranks == [0] and gone == [{3}] and "text" in out


# ---------------------------------------------------------------- text in the finished picture
def film(path, shots, size=(270, 480)):
    """A Reel of moving noise; (seconds, still picture or not) per shot."""
    w, h = size
    rng, frames = np.random.default_rng(5), []
    for seconds, moving in shots:
        base = rng.integers(20, 200, (h, w), np.uint8)
        frames += [np.roll(base, 5 * k if moving else 0, axis=1) for k in range(round(seconds * 24))]
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{w}x{h}", "-r", "24", "-i", "-",
                    "-c:v", "libx264", "-qp", "12", "-pix_fmt", "yuv420p", str(path)], input=np.array(frames).tobytes(), check=True)
    return path


@pytest.fixture
def reader(monkeypatch):
    """The words are given per reading instead of read: no text recognition needed."""
    monkeypatch.setattr(social_ui, "READERS", 1)      # one after the other: the readings are counted

    def give(per_reading):
        n = iter(range(10 ** 6))
        monkeypatch.setattr(scene_vision, "words", lambda frame, width=540, block=False: iter(per_reading(next(n))))
    return give


def test_text_is_found_over_the_whole_shot(tmp_path, reader):
    path = film(tmp_path / "r.mp4", [(2.0, True), (2.0, True)])                # 8 readings each
    reader(lambda n: [])
    assert social_ui.finished(path, [2.0]) == {"clean": True, "found": [], "readings": 16}
    title = ("GRACE", (.3, .70, .6, .73))
    reader(lambda n: [title] if n >= 11 else [])                                # only in the second half of shot 2
    seen = social_ui.finished(path, [2.0])
    assert not seen["clean"] and [(f["shot"], f["what"]) for f in seen["found"]] == [(2, "text")]
    assert "GRACE" not in str(seen)                                             # what was read is not kept


def test_subtitles_that_keep_changing_are_text(tmp_path, reader):
    path = film(tmp_path / "r.mp4", [(2.0, True)])
    words = ["never", "stop", "moving", "because", "tonight", "belongs", "only", "yours"]
    reader(lambda n: [(words[n], (.5 - .03 * len(words[n]) / 2, .641, .5 + .03 * len(words[n]) / 2, .665))])
    assert social_ui.finished(path)["found"][0]["what"] == "text"


def test_lettering_in_the_film_and_misreadings_are_no_text(tmp_path, reader):
    path = film(tmp_path / "r.mp4", [(2.0, True)])
    reader(lambda n: [("APE", (.4, .4 + .02 * n, .6, .44 + .02 * n))])          # a printed shirt moves with the dancer
    assert social_ui.finished(path)["clean"]
    odd = ["wii", "lll", "vvw", "ija", "oec", "rnm", "xck", "ttz"]
    reader(lambda n: [(odd[n], ((n * .37) % .8, (n * .29) % .9, (n * .37) % .8 + .1, (n * .29) % .9 + .02))])
    assert social_ui.finished(path)["clean"]


def test_the_own_line_at_the_start_is_not_a_fault_and_an_app_is(tmp_path, reader):
    path, line = film(tmp_path / "r.mp4", [(3.0, True)]), ("carl e cool", (.3, .13, .7, .15))
    reader(lambda n: [line] if n < 8 else [])
    assert social_ui.finished(path, (), [((.29, .125, .71, .155), 2.0)])["clean"]
    reader(lambda n: [line] if n < 8 else [])
    assert not social_ui.finished(path, (), [((.29, .125, .71, .155), 0.5)])["clean"]      # it stays longer than planned
    for word, box in (("Reels", (.2, .09, .35, .11)), ("12:41", (.1, .02, .2, .04)), ("@studio.k", (.1, .5, .4, .52))):
        reader(lambda n, w=word, b=box: [(w, b)] if n in (3, 9) else [])        # twice at one place is enough
        assert social_ui.finished(path)["found"][0]["what"] in ("app", "mark"), word
        reader(lambda n, w=word, b=box: [(w, tuple(v + .03 * n for v in b))] if n in (3, 9) else [])     # imagined here and there
        assert social_ui.finished(path)["clean"], word
    reader(lambda n: [("\u00a9", (.5, .5, .54, .52))])                          # a lamp; with a name beside it, a mark
    assert social_ui.finished(path)["clean"]
    reader(lambda n: [("\u00a9", (.5, .5, .54, .52)), ("Studio", (.55, .5, .7, .52))] if n in (3, 9) else [])
    assert social_ui.finished(path)["found"][0]["what"] == "mark"
    reader(lambda n: [("12,4K", (.9, .5, .96, .51)), ("318", (.9, .6, .96, .61))] if n > 7 else [])
    assert social_ui.finished(path)["found"][0]["what"] == "app"                 # the numbers under the buttons
    reader(lambda n: [("99", (.90, .5, .94, .51)), ("251 Tsd.", (.867, .6, .972, .61))] if n > 7 else [])
    assert social_ui.finished(path)["found"][0]["what"] == "app"                 # a wide number has the same middle
    reader(lambda n: [("7", (.961, .121, 1.0, .144)), ("7", (.87, .49, .919, .514))])      # twigs and a window (CEC-HIP-059)
    assert social_ui.finished(path)["clean"]


def test_buttons_stand_still_before_a_moving_picture():
    rng = np.random.default_rng(2)
    base = np.repeat(np.repeat(rng.integers(20, 160, (32, 18, 3), np.uint8), 30, axis=0), 30, axis=1)
    moving = [np.roll(base, (23 * k, 37 * k), axis=(0, 1)).copy() for k in range(8)]
    assert not social_ui.buttons(moving)
    for f in moving:
        for y in (480, 580, 680, 780):
            f[y:y + 20, 480:500] = 250
    assert len(social_ui.buttons(moving)) == 4
    # the same column in a picture that stands still cannot be told from buttons: in doubt it counts as an app
    assert len(social_ui.buttons([moving[0]] * 8)) == 4
    windows = [np.roll(base, (23 * k, 37 * k), axis=(0, 1)).copy() for k in range(8)]
    for k, f in enumerate(windows):                                             # lit windows of a house: not white, not all of one size
        for y, size, light in ((480, 20, 140), (560, 44, 200), (700, 16, 130)):
            f[y:y + size, 480:500] = light
    assert not social_ui.buttons(windows)


def test_a_badge_nobody_can_read_is_still_an_app(tmp_path, reader):
    """CEC-HIP-075: text recognition did not read "Mit Edits erstellt" on its coloured field, the cut passed."""
    path = tmp_path / "badge.mp4"
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 24, (540, 960))
    rng = np.random.default_rng(7)
    for k in range(48):
        im = np.repeat(np.repeat(rng.integers(20, 160, (32, 18, 3), np.uint8), 30, axis=0), 30, axis=1)
        im[915:958, 30:225] = (230, 30, 150)
        out.write(im)
    out.release()
    reader(lambda n: [])
    found = social_ui.finished(path)
    assert not found["clean"] and found["found"][0]["what"] == "app"


def test_without_text_recognition_nothing_passes(tmp_path, monkeypatch):
    def missing(*a, **k):
        raise FileNotFoundError("tesseract")
    monkeypatch.setattr(scene_vision, "words", missing)
    assert social_ui.finished(film(tmp_path / "r.mp4", [(1.0, True)]))["clean"] is None


# ---------------------------------------------------------------- cuts against the music
def test_every_visible_cut_is_looked_up_in_the_file(tmp_path, monkeypatch):
    dark = lambda name, level: _flat(tmp_path / name, level)  # noqa: E731
    parts = [dark("a.mp4", 30), dark("b.mp4", 42), dark("c.mp4", 42)]
    whole = tmp_path / "whole.mp4"
    (tmp_path / "list.txt").write_text("".join(f"file '{p}'\n" for p in parts))
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(tmp_path / "list.txt"), "-c", "copy", str(whole)], check=True)
    monkeypatch.setattr(reel_check.validation, "decode_audio", lambda p: np.zeros(100))
    monkeypatch.setattr(reel_check.validation, "band_accents", lambda y: [(1.02, 1.0)])
    got = reel_check.cuts_on_music(whole, [1.0, 2.0], [0.5, 1.0, 1.5, 2.0], [], parts)
    # the detectors saw neither; the first is there (30 to 42), the second joins two equal pictures and shows no cut
    assert (got["planned"], got["visible"], got["measured"], got["within_80ms"]) == (2, 1, 1, 1) and got["errors_ms"] == [-20.0]
    late = reel_check.cuts_on_music(whole, [1.0], [0.5, 1.5], [1.11], parts)
    assert late["errors_ms"] == [90.0] and late["within_80ms"] == 0


def _flat(path, level):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=0x{level:02x}{level:02x}{level:02x}:s=90x160:r=24:d=1",
                    "-c:v", "libx264", "-qp", "0", "-pix_fmt", "yuv420p", str(path)], check=True)
    return path


# ---------------------------------------------------------------- before the mail
def test_the_mail_waits_for_every_must_have(monkeypatch):
    monkeypatch.setenv("CARLECOOL_ACTIVE_PROJECT", "blur_club")
    must = [{"item": n, "ok": True, "detail": "x"} for n in ("text", "sound", "cuts", "loop")]
    song = "2461963974"

    def hard(**change):
        meta = {"track_id": song, "caption": "BLUR CLUB\n\n#carlecool", "reel_facts": {"theme": "blur_club", "director": "x"},
                "footage_sources": [], "must_haves": must, **change}
        return {f.split(":")[0] for f in delivery_check.hard_failures(delivery_check.checklist(meta))}
    ours = {"text", "sound", "cuts", "loop", "creators", "project"}
    assert not hard() & ours
    assert hard(must_haves=[]) & ours == {"text", "sound", "cuts", "loop"}
    assert hard(must_haves=must[:3] + [{"item": "loop", "ok": False, "detail": "seam"}]) & ours == {"loop"}
    assert hard(caption="Danke @somebody\n\n#carlecool") & ours == {"creators"}
    assert hard(track_id="1") & ours == {"project"}
    other = {"track_id": "1", "reel_facts": {"theme": "grace_grit", "director": "x"}, "footage_sources": []}
    assert not {i["item"] for i in delivery_check.checklist(other)} & ours      # all other directors: as before


# ---------------------------------------------------------------- before the edit
def test_a_cut_nobody_hears_is_left_out_instead_of_kept():
    from carlecool import sync_plan
    heard = [1.0, 2.0, 3.0, 4.0, 4.65, 7.0]                 # 5.0 is silent and 4.65 too close to the cut at 4.0
    plan = [1.0, 1.0, 1.0, 1.0, 1.0, 3.0]
    asked = dict(shot_min=0.8, shot_max=4.5, beat=0.4)
    assert sync_plan.cuts_on_heard(plan, heard, (), **asked)[:4] == plan[:4]                   # the others: as before
    fewer = sync_plan.cuts_on_heard(plan, heard, (), **asked, fewer=True)
    edges = [round(sum(fewer[:k]), 3) for k in range(1, len(fewer))]
    assert len(fewer) == 5 and sum(fewer) == pytest.approx(8.0)
    assert all(min(abs(e - h) for h in heard) <= 0.03 for e in edges)
    assert len(sync_plan.cuts_on_heard([1.0, 1.0, 1.0], [9.0], (), fewer=True)) == 3           # never fewer than three shots
    assert 5.0 in [round(sum(x[:k]), 3) for x in [sync_plan.cuts_on_heard(plan, heard, (5.0,), **asked, fewer=True)] for k in range(1, len(x))]


def test_a_drop_is_cut_where_it_is_heard():
    from carlecool import song_structure
    events = ({"type": "drop", "time_s": 6.89}, {"type": "break_end", "time_s": 3.0}, {"type": "stop", "time_s": 6.9})
    moved = song_structure.on_heard(events, [1.0, 3.4, 6.808])
    assert [e["time_s"] for e in moved] == [6.808, 3.0, 6.9]
    assert song_structure.on_heard(events, None) == events


def test_the_loop_moves_its_cuts_only_to_accents():
    from carlecool import edit
    heard = [1.7, 3.4, 3.83, 7.66, 10.2, 11.9]
    got = edit.loop_cuts([6.8, 6.8], 8.0, heard, 2.0, 8.5)                      # two shots: no invented place in between
    edges = [round(sum(got[:k]), 2) for k in range(1, len(got))]
    assert len(got) >= 3 and got[0] + got[-1] <= 8.0
    assert all(min(abs(e - h) for h in [*heard, 6.8]) <= 0.03 for e in edges)


def test_clips_with_text_stay_out_as_long_as_enough_others_remain(monkeypatch, tmp_path):
    from carlecool import reel_delivery
    clip = film(tmp_path / "c.mp4", [(5.0, True)])
    asked = []

    def finished(path, cuts=(), reads=4):
        asked.append((list(cuts), reads))
        return {"clean": False, "found": [{"shot": 1, "what": "text"}, {"shot": 2, "what": "app"}]}
    monkeypatch.setattr(social_ui, "finished", finished)
    assert social_ui.with_text({7: clip}) == {7: "app"} and asked == [([2.0], 2)]
    monkeypatch.setattr(social_ui, "with_text", lambda paths: {1: "text", 2: "app", 3: "text"})
    out = []
    reel_delivery._without_text({k: clip for k in range(5)}, lambda c: "too few" if len(out) == 2 else out.append(c) or "")
    assert out == [{2}, {1}]                    # an app first
