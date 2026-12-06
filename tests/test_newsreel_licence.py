from carlecool import archives


class _Resp:
    def __init__(self, data):
        self._d = data

    def raise_for_status(self):
        pass

    def json(self):
        return self._d


class _Session:
    def __init__(self, data):
        self.data, self.params = data, None

    def get(self, url, timeout=None, params=None):
        self.params = params
        return _Resp(self.data)


def _doc(ident, title, lic=None):
    d = {"identifier": ident, "title": title, "description": title}
    if lic is not None:
        d["licenseurl"] = lic
    return d


def test_newsreels_without_licenseurl_are_public_domain():
    s = _Session({"response": {"docs": [
        _doc("nr1", "First Lady At Play. She Joins Glenn At Water Skiing"),
        _doc("nr2", "Riviera Regatta", "http://creativecommons.org/licenses/by-nc/3.0/"),
        _doc("nr3", "Monaco Beach Fashion", "http://creativecommons.org/publicdomain/mark/1.0/"),
    ]}})
    items = archives.search_newsreels(["Kennedy"], set(), session=s)
    assert [i["identifier"] for i in items] == ["nr1", "nr3"]
    assert "licenseurl" not in s.params["q"]


def test_newsreel_download_requires_the_collection():
    files = [{"name": "a.mp4", "width": "640", "length": "120"}]
    ok = _Session({"metadata": {"collection": ["universal_newsreels"]}, "files": files})
    item = {"identifier": "nr1", "gate": "newsreel"}
    url, _ = archives.prelinger_media(item, session=ok)
    assert url.endswith("/nr1/a.mp4") and item["licence_url"]
    bad = _Session({"metadata": {"collection": ["opensource_movies"]}, "files": files})
    import pytest
    with pytest.raises(ValueError):
        archives.prelinger_media({"identifier": "x", "gate": "newsreel"}, session=bad)
    with pytest.raises(ValueError):
        archives.prelinger_media({"identifier": "x"}, session=bad)
