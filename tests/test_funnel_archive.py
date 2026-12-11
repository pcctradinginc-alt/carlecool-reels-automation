"""Owner, 11 Dec: source funnel, provider interleave, library keep / refetch bookkeeping."""
from carlecool import funnel, library, video


def test_funnel_counts_and_save(tmp_path, monkeypatch):
    monkeypatch.setattr(funnel, "PATH", tmp_path / "f.json")
    funnel.reset()
    funnel.META["force"] = True
    funnel.note("pixabay", "raw_hits", 50)
    funnel.note(video.Video("pl-x", "prelinger"), "used")
    funnel.note("pxb-1", "content_excluded")      # id → source
    funnel.note("pixabay", "nonsense")             # unknown stage ignored
    funnel.save("reel")
    funnel.save("reel")                            # idempotent per run
    data = funnel.load()
    assert len(data["runs"]) == 1
    c = data["runs"][0]["counts"]
    assert c["pixabay"] == {"raw_hits": 50, "content_excluded": 1} and c["prelinger"] == {"used": 1}
    funnel.reset()


def test_interleave_is_fair(monkeypatch):
    monkeypatch.setattr(video, "source_weights", lambda names: {n: 1 / len(names) for n in names})
    lists = {"pexels": [video.Video(f"a{i}", "pexels") for i in range(3)],
             "coverr": [video.Video(f"c{i}", "coverr") for i in range(3)]}
    out = [v.source for v in video.interleave_sources(lists)]
    assert out[:4] in (["pexels", "coverr", "pexels", "coverr"], ["coverr", "pexels", "coverr", "pexels"])
    assert len(out) == 6


def test_valuable_clips(monkeypatch):
    assert library.valuable({"id": "pl-1", "keep": True})
    assert library.valuable({"id": "x"}, {"x": 2})
    assert not library.valuable({"id": "x"}, {"x": -1})


def test_only_public_domain_archive_clips_are_shared():
    assert library.shareable({"source": "prelinger", "licence": "Public domain (Prelinger Archives)"})
    assert library.shareable({"source": "wikimedia", "licence": "CC0 (Wikimedia Commons)"})
    assert not library.shareable({"source": "wikimedia", "licence": "CC BY 2.0 (Wikimedia Commons)"})
    assert not library.shareable({"source": "pixabay", "licence": "Pixabay Content License"})


def test_accepted_uses_the_same_runs(tmp_path, monkeypatch):
    monkeypatch.setattr(funnel, "_published_ids", lambda: {"pl-a", "pxb-9"})
    runs = [{"used_ids": ["pl-a", "pl-b", "c1"]}]
    assert funnel._accepted(runs) == {"prelinger": 1}


def test_dvids_peaceful_titles():
    from carlecool import dvids
    assert dvids.peaceful_ok("Fort Hood intramural basketball game")
    assert dvids.peaceful_ok("Navy band concert at sunset")
    for t in ("Marines conduct live-fire exercise", "Soldiers run for fallen comrades", "Convoy patrol",
              "Base youth soccer camp", "Fighter jets at sunset"):
        assert not dvids.peaceful_ok(t), t


def test_people_photo_titles_must_name_the_person():
    from carlecool import wikimedia
    assert wikimedia._name_in("File:Ayrton Senna 1988 Canada.jpg", "Ayrton Senna")
    assert wikimedia._name_in("Ken Griffey Jr. batting 1990.jpg", "Ken Griffey Jr.")
    assert not wikimedia._name_in("Senna at Monaco.jpg", "Ayrton Senna")
    assert not wikimedia._name_in("Ayrton street.jpg", "Ayrton Senna")


def test_openverse_only_free_licences_and_named_people():
    from carlecool import openverse
    base = {"license": "by", "license_version": "2.0", "url": "https://live.staticflickr.com/1/a.jpg",
            "width": 2000, "height": 1500, "title": "Ayrton Senna at Monaco 1990", "tags": []}
    assert openverse.item_ok(base, "Ayrton Senna")
    assert openverse.licence_of(base)[0] == "CC BY 2.0"
    assert not openverse.item_ok(dict(base, license="by-nc"), "Ayrton Senna")
    assert not openverse.item_ok(dict(base, license="by-sa"), "Ayrton Senna")
    assert not openverse.item_ok(dict(base, url="https://example.com/a.jpg"), "Ayrton Senna")
    assert not openverse.item_ok(dict(base, title="Monaco harbour"), "Ayrton Senna")
    assert openverse.item_ok(dict(base, title="F1", tags=[{"name": "ayrton senna"}]), "Ayrton Senna")
