"""Pixabay as an additional video source (owner, 4 Dec)."""
from carlecool import approve, licences, pixabay, quarantine
from carlecool.main import caption_for


def hit(i, w=1080, h=1920, page=None, user="Anna", uid=42, tags="woman, beach, sunset"):
    return {"id": i, "pageURL": page or f"https://pixabay.com/videos/beach-{i}/", "tags": tags, "duration": 12,
            "user": user, "user_id": uid,
            "videos": {"large": {"url": f"https://cdn.pixabay.com/video/{i}_large.mp4", "width": w * 2,
                                 "height": h * 2, "thumbnail": f"https://cdn.pixabay.com/video/{i}_large.jpg"},
                       "medium": {"url": f"https://cdn.pixabay.com/video/{i}_medium.mp4", "width": w,
                                  "height": h, "thumbnail": f"https://cdn.pixabay.com/video/{i}_medium.jpg"},
                       "small": {"url": f"https://cdn.pixabay.com/video/{i}_small.mp4", "width": w // 2,
                                 "height": h // 2}}}


class Session:
    def __init__(self, hits):
        self.hits, self.calls = hits, []

    def get(self, url, timeout=None, params=None):
        self.calls.append(params)
        hits = self.hits

        class R:
            def raise_for_status(self):
                return None

            def json(self):
                return {"hits": hits}
        return R()


class Track:
    id = "1"
    title = "song"
    permalink_url = "https://soundcloud.com/carlecool/song"


def test_portrait_clips_with_page_and_credit(monkeypatch):
    monkeypatch.setenv("CARLECOOL_PORTRAIT_ONLY", "true")
    session = Session([hit(1), hit(2, w=1920, h=1080), hit(3, page="http://evil.example/x"), hit(4)])
    got = pixabay.search_pixabay("key", ["beach sunset"], {"pb-4"}, session=session, wanted=10)
    assert [v.id for v in got] == ["pb-1"]
    v = got[0]
    assert v.source == "pixabay" and v.url.endswith("_medium.mp4") and v.vertical
    assert v.page_url == "https://pixabay.com/videos/beach-1/"
    assert v.creator_name == "Anna" and v.creator_url == "https://pixabay.com/users/Anna-42/"
    assert v.title == "woman beach sunset" and v.tags == ("woman", "beach", "sunset")
    assert session.calls[0]["key"] == "key" and session.calls[0]["safesearch"] == "true"


def test_request_budget_per_reel():
    session = Session([])
    pixabay.search_pixabay("key", [f"word{i} more" for i in range(10)], set(), session=session)
    assert len(session.calls) <= pixabay.MAX_REQUESTS


def test_no_key_no_request():
    session = Session([hit(1)])
    assert pixabay.search_pixabay("", ["beach"], set(), session=session) == []
    assert session.calls == []


def test_licence_credit_and_quarantine_accept_pixabay_clips():
    v = pixabay.search_pixabay("key", ["beach"], set(), session=Session([hit(7)]))[0]
    proof = licences.proof(v)
    assert proof["provider"] == "pixabay" and "Pixabay" in proof["licence"]
    assert proof["licence_url"].startswith("https://pixabay.com/")
    assert quarantine.rights_issue(v) is None
    caption = caption_for(Track(), [v])
    assert "Pixabay" in caption and "Anna" in caption
    approve.validate_footage_rights({"footage_sources": [proof], "caption": caption})
