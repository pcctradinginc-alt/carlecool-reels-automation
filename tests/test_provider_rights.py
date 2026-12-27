"""Every footage source the renderer can use must also pass the publication check.

29 Nov, issue #129: National Archives (nara) clips were rendered and mailed, but the
approval step rejected them as an unknown source.
"""
import pytest

from carlecool import approve, licences
from carlecool.reel_delivery import caption_for
from carlecool.video import Video


class Track:
    id = "1"
    title = "song"
    permalink_url = "https://soundcloud.com/carlecool/song"


def test_every_licensed_provider_is_publishable():
    assert set(licences.DEFAULTS) <= set(approve.REQUIRED_CREDITS)


@pytest.mark.parametrize("provider", sorted(licences.DEFAULTS))
def test_rendered_caption_passes_rights_check(provider):
    video = Video(f"{provider}-1", provider, creator_name="Wikimedia Commons (public domain)"
                  if provider == "wikimedia" else "Someone", creator_url="https://example.org")
    approval = {"footage_sources": [licences.proof(video)],
                "caption": caption_for(Track(), [video])}
    approve.validate_footage_rights(approval)


def test_issue_129_mix_is_publishable():
    videos = [Video("c1", "coverr"), Video("pl-x", "prelinger"), Video("nara-1", "nara"),
              Video("w1", "wikimedia", creator_name="Wikimedia Commons (public domain)")]
    approve.validate_footage_rights({"footage_sources": [licences.proof(v) for v in videos],
                                     "caption": caption_for(Track(), videos)})


def test_unknown_provider_still_blocked():
    with pytest.raises(RuntimeError, match="Unknown footage source"):
        approve.validate_footage_rights({"footage_sources": [{"provider": "youtube"}],
                                         "caption": "x"})
