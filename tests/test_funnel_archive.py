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
