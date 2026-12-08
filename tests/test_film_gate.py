"""Owner, 8 Dec: Super 8 film-gate frame (Lana demo reel), on about a third of Lana Reels."""
from carlecool import look


def test_film_gate_mask_is_black_outside_and_clear_inside(tmp_path):
    from PIL import Image
    path = look.make_film_gate(1080, 1920, tmp_path / "gate.png")
    img = Image.open(path)
    assert img.size == (1080, 1920)
    assert img.getpixel((4, 4))[3] > 240            # corner: black gate
    assert img.getpixel((540, 960))[3] < 10         # centre: picture visible
    assert img.getpixel((540, 40))[3] > 200         # top margin covered


def test_film_gate_share_is_deterministic_and_roughly_a_third():
    on = [look.film_gate_on({"film_gate_share": 0.33}, f"seed{i}") for i in range(600)]
    assert on == [look.film_gate_on({"film_gate_share": 0.33}, f"seed{i}") for i in range(600)]
    assert 0.25 < sum(on) / len(on) < 0.41
    assert not look.film_gate_on({}, "x") and not look.film_gate_on(None, "x")
