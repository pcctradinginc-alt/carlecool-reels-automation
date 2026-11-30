"""PeerTube source (owner, 30 Nov): CC BY / CC0 only, licence recorded per clip."""
from carlecool import licences, peertube
from carlecool.video import Video

UUID = "a4b4cc23-9ef9-466b-be54-bab77d60f0e5"
HIT = {"uuid": UUID, "name": "A storm rolled in", "url": f"https://pt.example.org/videos/watch/{UUID}",
       "duration": 32, "licence": {"id": 1}, "nsfw": False, "isLive": False}


def test_only_cc_by_and_cc0_hits():
    assert peertube.hit_ok(HIT)
    for lic in (2, 3, 4, 5, 6, None):
        assert not peertube.hit_ok(dict(HIT, licence={"id": lic}))
    assert not peertube.hit_ok(dict(HIT, nsfw=True))
    assert not peertube.hit_ok(dict(HIT, duration=3000))


def test_instance_record_must_confirm_the_licence():
    class R:
        def __init__(self, data): self.data = data
        def raise_for_status(self): pass
        def json(self): return self.data
    class S:
        def __init__(self, lic): self.lic = lic
        def get(self, url, **kw): return R({"licence": {"id": self.lic}, "url": HIT["url"]})
    assert peertube.video_record(HIT, S(7)) is not None
    assert peertube.video_record(HIT, S(4)) is None          # NonCommercial on the instance → no


def test_best_file_same_host_mp4_up_to_1080():
    rec = {"files": [{"fileUrl": "https://pt.example.org/static/a-0.mp4", "resolution": {"id": 0}, "size": 10}],
           "streamingPlaylists": [{"files": [
               {"fileUrl": "https://pt.example.org/static/hls/x-1080.mp4", "resolution": {"id": 1080}, "size": 10},
               {"fileUrl": "https://pt.example.org/static/hls/x-2160.mp4", "resolution": {"id": 2160}, "size": 10},
               {"fileUrl": "https://evil.example.com/x-720.mp4", "resolution": {"id": 720}, "size": 10}]}]}
    assert peertube.best_file(rec, "pt.example.org")["fileUrl"].endswith("x-1080.mp4")


def test_licence_is_recorded_with_creator_and_link():
    name, url = peertube.LICENCES[1]
    v = Video("pt-" + UUID, "peertube", title="A storm", creator_name="eric (pt.example.org)",
              page_url=HIT["url"], licence=name, licence_url=url)
    proof = licences.proof(v)
    assert proof["licence"].startswith("CC BY 4.0") and proof["licence_url"].endswith("/by/4.0/")
    assert proof["creator"] == "eric (pt.example.org)" and proof["page"] == HIT["url"]


def test_switch_off(monkeypatch, tmp_path):
    monkeypatch.setenv("CARLECOOL_PEERTUBE", "off")
    assert peertube.fetch_peertube(["beach"], set(), tmp_path) == []


def test_title_must_contain_every_search_word():
    assert not peertube.title_matches("Sharing in Nextcloud", "sharing coffee")
    assert peertube.title_matches("Two friends sharing a coffee at dawn", "sharing coffee")
    assert peertube.title_matches("Dogs greeting their owners", "dog greeting")
