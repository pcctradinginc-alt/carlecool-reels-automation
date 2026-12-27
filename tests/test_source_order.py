"""Owner, 26 Dec: own archive, Wikimedia, Prelinger, Europeana, NARA, DVIDS, PeerTube, Openverse;
Pixabay and Coverr only when the clip is really good."""
import ast
from pathlib import Path

import reel_source
import pytest

from carlecool import library, reel_direction, reel_footage, reel_run, source_order as so
from carlecool.video import Video

SRC = reel_source.text()


def v(source, n=0, **kw):
    cid = f"scene-{n:032x}" if source == "own" else f"{source}-{n}"
    return Video(cid, "upload" if source == "own" else source, title=f"{source} {n}", **kw)


def test_the_order_is_the_owners():
    names = ["own", "wikimedia", "prelinger", "europeana", "nara", "dvids", "peertube", "openverse", "newsreels", "pixabay"]
    assert [so.rank(v(n)) for n in names] == list(range(10))
    assert so.rank(v("owned")) == 0 and so.rank(v("coverr")) == so.rank(v("pixabay"))
    assert [n for n in names + ["coverr", "owned"] if so.is_stock(v(n))] == ["pixabay", "coverr"]


@pytest.mark.parametrize("quality,score,good", [(.5, .55, True), (.49, .9, False), (.9, .54, False), (None, .9, False), (.9, None, False)])
def test_stock_has_to_be_proven_good(quality, score, good):
    assert so.good(quality, score) is good
    assert so.good_entry({"dna": {"quality": quality}, "director_fit": {"sport": {"score": score}}}, "sport") is good
    assert not so.good_entry({"dna": {"quality": .9}, "director_fit": {"sport": {"score": .9}}}, "woodkid")


def test_places_left_for_stock():
    own, wiki = [v("own", n) for n in range(10)], [v("wikimedia", n) for n in range(6)]
    assert so.free_places(own, 18, 4) == 8
    assert so.free_places(own + wiki, 18, 4) == 4          # two archive clips are above the director's share
    assert so.free_places(own + wiki, 18, None) == 2
    assert so.free_places(own + wiki[:2], 18, 4, weak=2) == 8
    assert so.free_places(own * 3, 18, 0) == 0


def test_library_archives_before_good_stock_before_weak_stock():
    def entry(q, s):
        return {"dna": {"quality": q}, "director_fit": {"woodkid": {"score": s}}}
    pool = [v("pixabay", 1), v("coverr", 1), v("nara", 1), v("wikimedia", 1), v("own", 1), v("europeana", 1)]
    entries = {x.id: entry(.4, .4) for x in pool}
    entries["coverr-1"] = entry(.6, .7)
    entries[pool[4].id]["private_scene"] = True
    got = library.private_first(pool, entries, 6, 6, "woodkid")
    assert [so.source(x) for x in got] == ["own", "wikimedia", "europeana", "nara", "coverr", "pixabay"]
    assert [so.source(x) for x in library.private_first(pool, entries, 3, 6, "woodkid")] == ["own", "wikimedia", "europeana"]


def _order(function, needles):
    body = SRC[SRC.index(f"def {function}("):]
    body = body[:body.index("\ndef ", 5)]
    at = [body.index(n) for n in needles]
    assert at == sorted(at), dict(zip(needles, at))


def test_archives_are_searched_in_the_order_and_stock_comes_last():
    _order("process", ["_select_stock_and_library(run)", "_add_archive_footage(run)", "_fill_with_stock(run)", "_prepare_shots(run)"])
    _order("_add_archive_footage", ["wikimedia_theme", 'output_dir / "archive"', 'output_dir / "europeana"',
                                    'output_dir / "nara"', 'output_dir / "dvids"', 'output_dir / "peertube"'])
    # every archive adds to the list; none replaces what an earlier one found
    tree = next(n for n in ast.parse(SRC).body if isinstance(n, ast.FunctionDef) and n.name == "_add_archive_footage")
    plain = [n for n in ast.walk(tree) if isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "archival" for t in n.targets)]
    assert [type(n.value).__name__ for n in plain] == ["List", "ListComp"]


# --- the stock step with real code, only the network replaced -----------------------------------------------------

def fill(monkeypatch, tmp_path, selected, candidates, places=8, archive=(0, .2), planned=16, entries=None, memory=()):
    from carlecool import media, quarantine, video
    from carlecool import theme_gate
    import collections
    monkeypatch.setattr(theme_gate, "clip_reason", lambda x: None)
    monkeypatch.setattr(quarantine, "rights_issue", lambda x: None)
    monkeypatch.setattr(quarantine, "file_issue", lambda p: None)
    monkeypatch.setattr(reel_footage, "text_screen_on", lambda: False)
    monkeypatch.setattr(reel_footage, "motif_of", lambda x: None)
    monkeypatch.setattr(video, "landscape_equal", lambda: True)
    monkeypatch.setattr(video, "coverr_blocked", lambda: None)
    monkeypatch.setattr(media, "is_portrait", lambda p: True)
    fetched = []

    def get(url, target):
        fetched.append(url)
        Path(target).write_bytes(b"x")
        return Path(target)
    monkeypatch.setattr(reel_footage, "download_video", get)
    monkeypatch.setattr(reel_footage, "fetch_owned_stock", lambda x, target: get(x.url, target))
    selected, paths = list(selected), [tmp_path / f"{x.id}.mp4" for x in selected]

    def accept(x, p):
        selected.append(x)
        paths.append(p)
    run = reel_run.ReelRun(accept=accept, archival=[], candidates=list(candidates), footage_library={"clips": entries or {}},
                       homecoming_fallback=set(), landscape_reserve=[], long_memory=set(memory),
                       motif_count=collections.Counter(), output_dir=tmp_path, paths=paths, planned_shots=planned,
                       portrait_paths=set(paths), selected=selected, sporty=False, stock_limit=places,
                       unique=lambda *a, **k: True, direction_plan={"cut": {"archive": list(archive)}})
    reel_footage._fill_with_stock(run)
    return fetched, run


def stock(n):
    return [v(("pixabay", "coverr")[k % 2], k, url=f"u{k}") for k in range(n)]


def test_no_stock_when_own_scenes_fill_every_place(monkeypatch, tmp_path):
    fetched, run = fill(monkeypatch, tmp_path, [v("own", n) for n in range(8)], stock(20))
    assert fetched == [] and len(run.take("selected")) == 8


def test_stock_gets_a_choice_for_the_places_left_and_never_more_than_before(monkeypatch, tmp_path):
    fetched, run = fill(monkeypatch, tmp_path, [v("own", n) for n in range(5)], stock(20))
    assert len(fetched) == 6                                              # three places, twice as many looked at
    assert len(run.take("portrait_paths")) == 11                          # they may open and close the Reel
    assert len(fill(monkeypatch, tmp_path, [], stock(40))[0]) == 8        # no more downloads than places in all


def test_own_stock_first_and_clips_of_the_last_reels_behind(monkeypatch, tmp_path):
    c = stock(4) + [v("owned", 9, url="mine"), v("owned", 8, url="mine again")]
    fetched, _ = fill(monkeypatch, tmp_path, [v("own", n) for n in range(5)], c, memory={"owned-8", "pixabay-0"})
    assert fetched[0] == "mine" and set(fetched[-2:]) == {"u0", "mine again"} and fetched[-2] == "mine again"


# --- the director step: who is given up ---------------------------------------------------------------------------

def direct(monkeypatch, tmp_path, clips, planned=10, plan=None, signature=None):
    """clips: (source, quality, score)"""
    from carlecool import director_scoring, health, look, scene_store, semantic, signature as sig, sync_v4, theme_gate
    notes = []
    monkeypatch.setattr(health, "note", lambda *a, **k: notes.append(a))
    monkeypatch.setattr(semantic, "semantic_enabled", lambda: False)
    monkeypatch.setattr(sig, "largest_face_ratio", lambda p: 0.0)
    monkeypatch.setattr(sync_v4, "enabled", lambda: False)
    monkeypatch.setattr(theme_gate, "topic_strength", lambda *a, **k: 1.0)
    monkeypatch.setattr(reel_run, "classic_pipeline", lambda: False)
    selected = [v(s, n) for n, (s, _, _) in enumerate(clips)]
    by = {x.id: c for x, c in zip(selected, clips)}
    monkeypatch.setattr(director_scoring, "features", lambda video, dna, plan, **k: {"id": video.id})
    monkeypatch.setattr(director_scoring, "score", lambda w, f: {"score": by[f["id"]][2], "coverage": 1.0})
    monkeypatch.setattr(director_scoring, "opening_fit", lambda *a: None)
    monkeypatch.setattr(director_scoring, "payoff_fit", lambda *a: None)
    monkeypatch.setattr(director_scoring, "ending_fit", lambda *a: None)
    run = reel_run.ReelRun(director_v2="woodkid", direction_plan=plan or {"cut": {"archive": [0, 1]}},
                       paths=[tmp_path / str(n) for n in range(len(clips))], planned_shots=planned, previews=[],
                       reel_length=16.0, selected=selected, shot_dna=[{"quality": q} for _, q, _ in clips],
                       signature_slots=dict(signature or {}), theme="ocean")
    reel_direction._direct(run)
    left = run.take("director_left_out")
    return [so.source(x) for i, x in enumerate(selected) if i not in left], run, notes


def test_the_last_source_of_the_list_is_given_up_first(monkeypatch, tmp_path):
    kinds = ["own"] * 8 + ["wikimedia", "prelinger", "nara", "peertube", "openverse", "pixabay", "coverr"]
    clips = [(k, .6, .9 - .8 * (k == "own")) for k in kinds]             # the own scenes have the lowest scores
    kept, _, notes = direct(monkeypatch, tmp_path, clips)
    assert kept == ["own"] * 8 + ["wikimedia", "prelinger", "nara", "peertube"] and not notes


def test_weak_stock_goes_even_when_places_stay_empty_but_never_costs_the_reel(monkeypatch, tmp_path):
    own = [("own", .4, .3)] * 7
    kept, _, notes = direct(monkeypatch, tmp_path, own + [("pixabay", .45, .8), ("coverr", .8, .4), ("coverr", .6, .7)])
    assert kept == ["own"] * 7 + ["coverr"] and not notes                 # only the good one stays, two places empty
    kept, run, notes = direct(monkeypatch, tmp_path, own[:2] + [("pixabay", .4, .1 * n) for n in range(9)])
    need = reel_run.needed_distinct(10, 16.0) + 1
    assert kept == ["own"] * 2 + ["pixabay"] * (need - 2)
    left = run.take("director_left_out")
    assert left == set(range(2, 2 + 11 - need))                           # the weakest are the ones that went
    assert [n[0] for n in notes] == ["Stockmaterial"] and str(need - 2) in notes[0][1]


def test_the_directors_archive_share_still_binds_and_gives_up_the_last_archives(monkeypatch, tmp_path):
    clips = [("own", .6, .5)] * 9 + [("wikimedia", .6, .1), ("nara", .6, .9), ("wikimedia", .6, .2), ("openverse", .6, .9)]
    kept, _, _ = direct(monkeypatch, tmp_path, clips, plan={"cut": {"archive": [0, .15]}})
    assert kept.count("wikimedia") == 2 and "nara" not in kept and "openverse" not in kept


def test_a_directors_insert_needs_a_good_picture_only(monkeypatch, tmp_path):
    clips = [("own", .6, .5)] * 9 + [("coverr", .6, .1), ("pixabay", .4, .9)]
    _, run, _ = direct(monkeypatch, tmp_path, clips, signature={"flag": 9, "car": 10})
    assert run.take("signature_slots") == {"flag": 9}
    assert 10 in run.take("director_left_out") and 9 not in run.take("director_left_out")


# --- a spare clip moves up when the coherence check leaves too few (run 52016392571) --------------------------------

def _dna(look, luma=0.5, quality=.6):
    """Clips of one look are practically the same picture; different looks fit together."""
    import base64
    import numpy as np
    emb = np.zeros(40, dtype=np.float16)
    emb[0], emb[look + 1] = .95, .3122                  # two looks: cosine 0.90, below NEAR_DUPLICATE
    return {"embedding": base64.b64encode(emb.tobytes()).decode(), "quality": quality, "lab": [50, 0, 0], "luma": luma,
            "contrast": .4, "motion": 3.0, "shot_size": "medium", "ref_score": .3, "warmth": 0}


def coherent(monkeypatch, looks, left, spare, scene_out=(), title=lambda i: "runner", weak=()):
    from carlecool import semantic, storytelling, theme_gate
    monkeypatch.setattr(reel_run, "classic_pipeline", lambda: False)
    monkeypatch.setattr(semantic, "semantic_enabled", lambda: False)
    monkeypatch.setattr(theme_gate, "clip_reason", lambda video: None if "runner" in video.title else "not running")
    monkeypatch.setattr(storytelling, "scene_outliers", lambda *a, **k: set(scene_out))
    selected = [Video(f"scene-{n:032x}", "upload", title=title(n)) for n in range(len(looks))]
    run = reel_run.ReelRun(archival=[], paths=[Path(f"{n}.mp4") for n in range(len(looks))], people_queries=[], planned_shots=5,
                       reel_length=7.7, required_session=None, scene={"scene_reject": ()},
                       scene_prompts=("running",) if scene_out else (), selected=selected,
                       shot_dna=[_dna(k) for k in looks], signature_slots={}, sporty=False, theme="running",
                       director_left_out=set(left), director_spare=list(spare), director_weak_stock=set(weak))
    reel_footage._check_theme_and_coherence(run)
    return [i for i in range(len(looks)) if i not in run.take("left_out")]


def test_spare_clips_move_up_instead_of_losing_the_reel(monkeypatch):
    looks = [0, 1, 2, 3, 3, 3, 3, 4, 5]                 # 7 clips kept, 4 of them the same picture; 2 spare ones
    assert coherent(monkeypatch, looks, {7, 8}, [8, 7]) == [0, 1, 2, 3, 8]        # the better spare one, only as many as needed
    with pytest.raises(reel_run.QualityTooLow):
        coherent(monkeypatch, looks, {7, 8}, [])        # left out for another reason: stays out, no Reel as before
    with pytest.raises(reel_run.QualityTooLow):
        coherent(monkeypatch, looks[:7] + [3, 2], {7, 8}, [8, 7])                 # spare clips that look the same do not help


def test_a_spare_clip_has_to_pass_the_theme_and_scene_check(monkeypatch):
    looks = [0, 1, 2, 3, 3, 3, 3, 4, 5]
    assert coherent(monkeypatch, looks, {7, 8}, [8, 7], scene_out=(8,)) == [0, 1, 2, 3, 7]
    assert coherent(monkeypatch, looks, {7, 8}, [8, 7], title=lambda i: "cooking" if i == 8 else "runner") == [0, 1, 2, 3, 7]


def test_the_scene_check_counts_the_spare_clips_and_the_mail_names_weak_stock(monkeypatch):
    from carlecool import health
    notes = []
    monkeypatch.setattr(health, "note", lambda *a, **k: notes.append(a))
    looks = list(range(9))                               # 6 clips kept, the scene check takes 2: run 52016389172
    assert coherent(monkeypatch, looks, {6, 7, 8}, [6, 8, 7], scene_out=(0, 1), weak=(8, 7)) == [2, 3, 4, 5, 6] and not notes
    assert coherent(monkeypatch, looks, {6, 7, 8}, [6, 8, 7], scene_out=(0, 1, 6), weak=(8, 7)) == [2, 3, 4, 5, 8]
    assert [n[0] for n in notes] == ["Stockmaterial"] and notes[0][1].startswith("1 Clips")
    with pytest.raises(reel_run.QualityTooLow, match="selected scene"):
        coherent(monkeypatch, looks, {6, 7, 8}, [6, 8, 7], scene_out=(0, 1, 2, 6, 7, 8), weak=(8, 7))


def test_nothing_moves_up_when_there_are_enough(monkeypatch):
    assert coherent(monkeypatch, [0, 1, 2, 3, 4, 5, 6], {6}, [6]) == [0, 1, 2, 3, 4, 5]


def test_the_director_names_the_spare_clips_best_first(monkeypatch, tmp_path):
    clips = [("own", .6, .3 + .02 * n) for n in range(14)] + [("pixabay", .3, .9)]
    _, run, _ = direct(monkeypatch, tmp_path, clips)
    assert run.take("director_spare") == [1, 0, 14]      # weak stock is the last in line
    assert run.take("director_weak_stock") == {14}
    assert run.take("director_left_out") == {0, 1, 14}
