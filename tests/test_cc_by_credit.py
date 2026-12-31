"""CC BY scenes of the private archive: the caption names their author (31 Dec: ten published Reels did not)."""
from types import SimpleNamespace

import pytest

from carlecool import approve, library, licences, scene_store
from carlecool.reel_delivery import caption_for

CC = "Creative Commons Attribution 3.0 (YouTube CC BY)"
URL = "https://creativecommons.org/licenses/by/3.0/"
TRACK = SimpleNamespace(title="do ya", permalink_url="")


def scene(n, licence=CC, attribution="Film My Run (YouTube)", **more):
    return {"id": f"scene-{n:032x}", "source": "upload", "title": "Runner at dawn", "director": "sport", "theme": "running",
            "private_scene": True, "consent": True, "seconds": 5.0, "dna": {"quality": 0.6, "motion": 9.0},
            "page_url": f"urn:carlecool:private:{n}", "licence": "Licensed by the owner (CarleCool)", "licence_url": "urn:x",
            "provenance": {"licence": licence, "licence_url": URL, "attribution": attribution}, **more}


def video(entry):
    return library.to_video(licences.with_author(dict(entry)))


def test_the_author_and_the_real_licence_reach_caption_and_licence_log():
    clips = [video(scene(1)), video(scene(2)), video(scene(3, attribution="_8mm (YouTube)")), video(scene(4, licence="own", attribution=None))]
    caption = caption_for(TRACK, clips)
    assert caption.splitlines()[-1] == "🎬 Film My Run, _8mm (YouTube, CC BY 3.0, edited)"
    record = licences.proof(clips[0])
    assert (record["creator"], record["licence"], record["licence_url"]) == ("Film My Run", "CC BY 3.0 (YouTube)", URL)
    assert record["page"].startswith("urn:carlecool:private:")          # the source address stays in the private index
    approve.validate_footage_rights({"footage_sources": [licences.proof(v) for v in clips], "caption": caption})


def test_own_scenes_need_no_credit():
    assert "🎬" not in caption_for(TRACK, [video(scene(1, licence="Own recording", attribution=None))])


@pytest.mark.parametrize("attribution", ["Film My Run (YouTube)", ""])
def test_nothing_is_published_without_the_authors_name(attribution):
    record = licences.proof(video(scene(1, attribution=attribution)))
    with pytest.raises(RuntimeError, match="Author credit"):
        approve.validate_footage_rights({"footage_sources": [record], "caption": "🎧 carl e cool - do ya"})


def test_the_archive_offers_no_cc_by_scene_without_a_known_author(monkeypatch):
    known, nameless, own = scene(1), scene(2, attribution=None), scene(3, licence="Own recording", attribution=None)
    index = {e["id"]: licences.with_author(e) for e in (known, nameless, own)}
    monkeypatch.setattr(scene_store, "runtime", lambda: (None, "", index))
    monkeypatch.setattr(scene_store, "fetch", lambda *a: None)
    data = {}
    scene_store.hydrate(data, "sport", "running", set(), set(), set(), 12)
    assert set(data["clips"]) == {known["id"], own["id"]}


def test_the_catalogue_adds_the_author(monkeypatch):
    from carlecool import scene_bundle
    e = scene(1)
    monkeypatch.setattr(scene_bundle, "listing", lambda *a: [{"Key": "index/a.json"}])
    monkeypatch.setattr(scene_bundle, "read_all", lambda *a: [{"clips": {e["id"]: e}}])
    assert scene_store.catalog(None, "")[e["id"]]["creator_name"] == "Film My Run"


def test_the_credit_does_not_change_the_ranking(monkeypatch, tmp_path):
    """Clips of one producer are preferred together; for private scenes the name is only a credit."""
    (tmp_path / "x.mp4").write_bytes(b"x")
    monkeypatch.setattr(library, "file_for", lambda cid: tmp_path / "x.mp4")
    monkeypatch.setattr(library, "v2_fit", lambda e, *a, **k: {"score": e["dna"]["quality"]})
    monkeypatch.setattr(library, "below_floor", lambda *a: False)
    monkeypatch.setenv("CARLECOOL_QUARANTINE", "off")
    own = scene(9, licence="Own recording", attribution=None, dna={"quality": 0.61})
    clips = [own] + [licences.with_author(scene(n)) for n in range(1, 4)]
    found = library.candidates({"clips": {e["id"]: e for e in clips}}, director="sport", theme="running", limit=4, exclude=set())
    assert len(found) == 4 and found[0].id == own["id"]
