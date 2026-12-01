"""Europeana source (owner, 1 Dec): PD / CC0 / CC BY films only, licence per clip."""
from carlecool import europeana, licences
from carlecool.video import Video

ITEM = {"id": "/2051906/data_euscreenXL_https___www_openbeelden_nl_media_2839", "title": ["Strandgenoegens"],
        "rights": ["http://creativecommons.org/publicdomain/mark/1.0/"],
        "edmIsShownBy": ["https://www.openbeelden.nl/files/BG/WEEKNUMMER412-HRE0000E00B.mp4"],
        "dataProvider": ["Netherlands Institute for Sound & Vision"],
        "guid": "https://www.europeana.eu/item/2051906/x"}


def test_only_free_licences_and_safe_titles():
    assert europeana.item_ok(ITEM)
    for bad in ("http://creativecommons.org/licenses/by-sa/4.0/", "http://creativecommons.org/licenses/by-nc/4.0/",
                "http://rightsstatements.org/vocab/InC/1.0/"):
        assert not europeana.item_ok(dict(ITEM, rights=[bad]))
    assert europeana.item_ok(dict(ITEM, rights=["https://creativecommons.org/licenses/by/4.0"]))
    assert not europeana.item_ok(dict(ITEM, title=["Army parade in Amsterdam"]))
    assert not europeana.item_ok(dict(ITEM, edmIsShownBy=["https://www.openbeelden.nl/media/2839"]))  # no mp4


def test_licence_recorded_with_provider_and_link():
    lic, url = europeana.licence_of(ITEM["rights"][0])
    v = Video("eu-x", "europeana", title="Strandgenoegens", creator_name=europeana.credit_of(ITEM),
              page_url=ITEM["guid"], licence=lic, licence_url=url)
    proof = licences.proof(v)
    assert proof["licence"].startswith("Public Domain Mark") and "publicdomain/mark" in proof["licence_url"]
    assert proof["creator"] == "Netherlands Institute for Sound & Vision"
    assert europeana.media_url(dict(ITEM, edmIsShownBy=["http://www.openbeelden.nl/a.mp4"])).startswith("https://")


def test_without_key_nothing_happens(monkeypatch, tmp_path):
    monkeypatch.delenv("EUROPEANA_API_KEY", raising=False)
    assert europeana.fetch_europeana(["beach"], set(), tmp_path) == []
