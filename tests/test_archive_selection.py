"""22 Dec (run 51050192783): 225 suitable ballet scenes in the private archive, 4 used."""
from carlecool import direction, library, scene_store


def scene(n, film, quality, composition, **extra):
    cid = "scene-" + f"{n:032x}"
    return cid, dict(private_scene=True, consent=True, source="upload", director="woodkid", theme="ballet_dance",
                     title="ballet dancer on stage", query="ballet dance", source_hash=film, width=1080,
                     height=1920, seconds=6, page_url="urn:x", licence="CC BY", licence_url="urn:x",
                     dna={"quality": quality, "composition": composition}, **extra)


def setup(monkeypatch, clips):
    got = []
    monkeypatch.setattr(scene_store, "runtime", lambda: (None, "b", dict(clips)))
    monkeypatch.setattr(scene_store, "fetch", lambda client, bucket, cid, e: got.append(cid))
    return got


def plan():
    return {"director": "woodkid", "quality_floor": {"composition": 0.35}}


def fake_fit(entry, director, theme, plan, rule, uses=None):
    return {"score": 0.5, "parts": {"composition": entry["dna"]["composition"]}}


def test_refused_scenes_do_not_use_up_the_downloads(monkeypatch):
    monkeypatch.setattr(library, "v2_fit", fake_fit)
    bad = [scene(n, f"bad{n}", 0.9, 0.1) for n in range(30)]
    good = [scene(100 + n, f"good{n}", 0.5, 0.6) for n in range(10)]
    got = setup(monkeypatch, bad + good)
    data = {}
    scene_store.hydrate(data, "woodkid", "ballet_dance", set(), set(), set(), 7, plan=plan())
    assert set(got) == {cid for cid, _ in good} == set(data["clips"])


def test_the_same_gate_still_applies_after_the_download(monkeypatch):
    monkeypatch.setattr(library, "v2_fit", fake_fit)
    assert direction.is_v2("woodkid")
    cid, bad = scene(1, "a", 0.9, 0.1)
    assert library.refused(dict(bad, id=cid), "woodkid", "ballet_dance", plan()) == "below_director_floor"
    assert library.refused(dict(bad, id=cid, title="grilled meat", query="food"), "woodkid", "ballet_dance",
                           plan()) == "off_theme"


def test_films_take_turns_before_a_second_scene_of_the_same_film(monkeypatch):
    monkeypatch.setattr(library, "v2_fit", fake_fit)
    clips = [scene(n, "one-film", 0.9, 0.6) for n in range(20)] + [scene(50 + n, f"f{n}", 0.5, 0.6) for n in range(5)]
    got = setup(monkeypatch, clips)
    scene_store.hydrate({}, "woodkid", "ballet_dance", set(), set(), set(), 3, plan=plan())
    films = dict(clips)
    assert len(got) == 6 and len({films[c]["source_hash"] for c in got}) == 6


def test_only_private_scenes_are_counted_by_film():
    assert scene_store.source_of(scene(1, "film", 1, 1)[1]) == "film"
    assert scene_store.source_of({"source_hash": "x", "source": "coverr"}) is None
    assert scene_store.source_of({"private_scene": True}) is None


def first(monkeypatch, tmp_path, private, other, locked=(), limit=7, private_limit=11):
    monkeypatch.setenv("CARLECOOL_PRIVATE_SCENES", "off")
    monkeypatch.setattr(library, "v2_fit", fake_fit)
    clip = tmp_path / "x.mp4"
    clip.write_bytes(b"x")
    monkeypatch.setattr(library, "file_for", lambda cid: clip)
    from carlecool import quarantine
    monkeypatch.setattr(quarantine, "enabled", lambda: False)
    stock = {f"pxb-{n}": dict(scene(n, None, 0.9, 0.9)[1], private_scene=False, source="pixabay", query=f"ballet {n}")
             for n in range(other)}
    found = library.candidates_fresh_first(
        {"clips": {**stock, **dict(private)}}, director="woodkid", theme="ballet_dance", exclude=set(),
        locked=set(locked), used_at={}, limit=limit, private_limit=private_limit, plan=plan())
    ids = [v.id for v in found]
    return [i for i in ids if i.startswith("scene-")], [i for i in ids if not i.startswith("scene-")]


def test_private_scenes_fill_most_slots_before_stock(monkeypatch, tmp_path):
    private, other = first(monkeypatch, tmp_path, [scene(n, f"f{n}", 0.5, 0.6) for n in range(20)], 20)
    assert len(private) == 11 and other == []


def test_the_owners_scenes_may_fill_every_slot_and_scarcity_is_reported(monkeypatch, tmp_path):
    from carlecool import health
    notes = []
    monkeypatch.setattr(health, "note", lambda *a, **k: notes.append(a))
    monkeypatch.setattr(scene_store, "hydrate", lambda *a, **k: None)
    assert library.PRIVATE_SHARE == 1.0
    real = monkeypatch.setenv
    monkeypatch.setattr(monkeypatch, "setenv", lambda k, v: real(k, "on" if k == "CARLECOOL_PRIVATE_SCENES" else v))
    first(monkeypatch, tmp_path, [scene(n, f"f{n}", 0.5, 0.6) for n in range(14)], 20, private_limit=14)
    assert notes == []
    first(monkeypatch, tmp_path, [scene(n, f"f{n}", 0.5, 0.6) for n in range(3)], 20, private_limit=14)
    assert [n[0] for n in notes] == ["Eigenes Material"] and "ballet dance: 3 freie Szenen" in notes[0][1]


def test_an_unreadable_archive_is_an_error_in_the_mail_not_scarce_material(monkeypatch, tmp_path):
    from carlecool import health
    from carlecool.scene_store_github import AccessDenied
    notes = []
    monkeypatch.setattr(health, "note", lambda *a, **k: notes.append(a))

    def denied(*a, **k):
        raise AccessDenied("GitHub storage: HTTP 401 on GET")
    monkeypatch.setattr(scene_store, "hydrate", denied)
    real = monkeypatch.setenv
    monkeypatch.setattr(monkeypatch, "setenv", lambda k, v: real(k, "on" if k == "CARLECOOL_PRIVATE_SCENES" else v))
    private, other = first(monkeypatch, tmp_path, [], 20)
    assert private == [] and len(other) == 7                      # the Reel is still made
    assert len(notes) == 1 and notes[0][0] == "Privates Archiv" and notes[0][2] == "error"
    assert "FOOTAGE_TOKEN abgelaufen" in notes[0][1]


def test_a_small_theme_keeps_the_old_share(monkeypatch, tmp_path):
    private, other = first(monkeypatch, tmp_path, [scene(n, f"f{n}", 0.5, 0.6) for n in range(3)], 20)
    assert len(private) == 3 and len(other) == 4


def test_two_scenes_per_film_at_most(monkeypatch, tmp_path):
    private, other = first(monkeypatch, tmp_path, [scene(n, f"f{n % 3}", 0.5, 0.6) for n in range(20)], 20)
    assert len(private) == 6 and len(other) == 1


def test_locked_scenes_never_use_the_larger_share(monkeypatch, tmp_path):
    clips = [scene(n, f"f{n}", 0.5, 0.6) for n in range(20)]
    private, other = first(monkeypatch, tmp_path, clips, 0, locked=[cid for cid, _ in clips[2:]])
    assert len(private) == 7  # 2 fresh, 5 of the reserve: the old limit, not 11


def downloads(monkeypatch, clips, run, **kw):
    monkeypatch.setattr(library, "v2_fit", fake_fit)
    monkeypatch.setenv("GITHUB_RUN_ID", run)
    got = setup(monkeypatch, clips)
    scene_store.hydrate({}, "woodkid", "ballet_dance", set(), kw.get("prefer", set()), kw.get("locked", set()), 7,
                        used_at=kw.get("used_at"), plan=plan())
    return got


def test_the_next_run_gets_other_scenes_but_one_run_stays_the_same(monkeypatch):
    clips = [scene(n, f"f{n}", 0.40 + n * 0.001, 0.6) for n in range(100)]
    a, again, b = (downloads(monkeypatch, clips, run) for run in ("1", "1", "2"))
    assert a == again and len(a) == len(b) == 14
    assert len(set(a) & set(b)) <= 7


def test_a_clearly_better_scene_still_comes_first(monkeypatch):
    clips = [scene(n, f"weak{n}", 0.35, 0.6) for n in range(60)] + [scene(100 + n, f"top{n}", 0.55, 0.6) for n in range(5)]
    top = {cid for cid, _ in clips[60:]}
    for run in "123456":
        assert set(downloads(monkeypatch, clips, run)[:5]) == top


def test_chance_never_beats_kept_locked_or_last_use(monkeypatch):
    clips = [scene(n, f"f{n}", 0.45, 0.6) for n in range(40)]
    ids = [cid for cid, _ in clips]
    for run in "123":
        got = downloads(monkeypatch, clips, run, prefer={ids[39]}, locked=set(ids[:20]),
                        used_at={cid: "2026-12-01" for cid in ids[20:30]})
        assert got[0] == ids[39]                          # kept by the owner
        assert set(got[1:10]) == set(ids[30:39])          # never used
        assert set(got[10:]) <= set(ids[20:30])           # used long ago; locked ones not at all
