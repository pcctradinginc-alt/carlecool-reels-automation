"""The end title card (offline)."""
import pytest


def test_title_card_png_is_transparent_and_centred(tmp_path):
    pytest.importorskip("PIL")
    from PIL import Image
    from carlecool.titlecard import make_title_card
    path = make_title_card("carl e cool", "nastro azzuro: 'take 2'", 270, 480, tmp_path / "c.png")
    with Image.open(path) as img:
        assert img.size == (270, 480) and img.mode == "RGBA"
        alpha = img.getchannel("A")
        assert alpha.getpixel((5, 5)) == 0 and alpha.getpixel((5, 470)) == 0  # corners clear
        box = alpha.getbbox()
        assert box and 150 < (box[1] + box[3]) / 2 < 270  # text block slightly above centre
    assert make_title_card("carl e cool", "   ", 270, 480, tmp_path / "x.png") is None
