"""Owner, 6 Dec: the PIXABAY_API_KEY secret was set but never used."""
import json
from pathlib import Path

import reel_source
from carlecool import approve, licences, pixabay
from carlecool.reel_delivery import footage_credits
from carlecool.video import Video, _check_host


def hit(i, w=1080, h=1920, tags="woman, beach, summer", size=9_000_000):
    f = {"url": f"https://cdn.pixabay.com/video/{i}/medium.mp4", "width": w, "height": h, "size": size,
         "thumbnail": f"https://cdn.pixabay.com/video/{i}/thumb.jpg"}
    return {"id": i, "pageURL": f"https://pixabay.com/videos/id-{i}/", "tags": tags, "duration": 14,
            "user": "Someone", "videos": {"large": dict(f, width=w * 2, height=h * 2), "medium": f,
                                         "small": dict(f, width=w // 2, height=h // 2)}}


class Resp:
    def __init__(self, hits, status=200):
        self.hits, self.status_code = hits, status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)

    def json(self):
        return {"hits": self.hits}


class Session:
    def __init__(self, hits):
        self.hits, self.calls = hits, []

    def get(self, url, params=None, timeout=None):
        self.calls.append(params)
        assert url == pixabay.API and params["video_type"] == "film" and params["safesearch"] == "true"
        return Resp(self.hits)


def setup_function(_):
    pixabay.REQUESTS = 0
    pixabay._CACHE.clear()


def test_portrait_first_no_ai_no_4k(monkeypatch):
    monkeypatch.setenv("CARLECOOL_PORTRAIT_ONLY", "false")
    hits = [hit(1, 1920, 1080), hit(2), hit(3, tags="ai generated, woman"), hit(4, tags="3d, render"),
            hit(5, 1280, 640), hit(6)]
    out = pixabay.search_pixabay("k", ["summer beach"], {"pxb-6"}, session=Session(hits))
    assert [v.id for v in out] == ["pxb-2", "pxb-1"]  # portrait first, landscape fills up
    assert all(v.source == "pixabay" and "medium" in v.url for v in out)
    assert out[0].vertical and out[0].page_url.startswith("https://pixabay.com/")


def test_requests_are_capped_and_cached():
    s = Session([hit(1)])
    for _ in range(3):
        pixabay.search_pixabay("k", ["beach", "beach"], set(), session=s)
    assert len(s.calls) <= 2  # 'beach' + its ladder step, then cache
    pixabay._CACHE.clear()
    pixabay.REQUESTS = pixabay.MAX_REQUESTS
    assert pixabay.search_pixabay("k", ["boat"], set(), session=Session([hit(9)])) == []


def test_without_key_nothing(monkeypatch):
    monkeypatch.delenv("PIXABAY_API_KEY", raising=False)
    assert not pixabay.configured() and pixabay.search_pixabay("", ["x"], set()) == []


def test_download_host_rights_and_credit(monkeypatch):
    monkeypatch.setattr("socket.getaddrinfo", lambda *a, **k: [(0, 0, 0, "", ("104.18.20.1", 443))])
    _check_host("https://cdn.pixabay.com/video/1/medium.mp4")
    v = Video("pxb-1", "pixabay", creator_name="Someone", page_url="https://pixabay.com/videos/id-1/")
    caption = footage_credits([v])
    assert "Pixabay https://pixabay.com" in caption and "Video by Someone" in caption
    approve.validate_footage_rights({"footage_sources": [licences.proof(v)], "caption": caption})


def test_workflows_pass_the_secret():
    for wf in ("daily-reel", "library-build", "revise-reel"):
        assert "PIXABAY_API_KEY: ${{ secrets.PIXABAY_API_KEY }}" in Path(f".github/workflows/{wf}.yml").read_text()


def test_night_and_studio_archive_never_sunny_home_movies():
    src = reel_source.text()
    assert 'if style_variant == "night" or scene.get("prelinger") is False:' in src
    lana = json.loads(Path("directors/lana.json").read_text())["themes"]["studio"]
    assert lana["archive"] == 1 and lana["prelinger"] is False and lana["archive_prompts"]
    night = json.loads(Path("directors/night.json").read_text())["themes"]
    assert night["projects"]["archive_prompts"] and night["stadium"]["archive_prompts"]
