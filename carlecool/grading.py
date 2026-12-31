"""Cover-matched colour grading: Reinhard colour transfer baked into a 3D LUT.

For every licensed clip we measure its colour statistics (CIE Lab mean/std over a few
frames) and those of the album cover, then write a `.cube` LUT that moves the clip
towards the cover's palette. FFmpeg applies it with `lut3d`. Strength and per-channel
ratios are bounded so a loud graphic cover cannot destroy the footage.
"""
from __future__ import annotations

from pathlib import Path
import subprocess

import numpy as np

LUT_SIZE = 17
STRENGTH = 0.65
_M = np.array([[0.4124564, 0.3575761, 0.1804375],
               [0.2126729, 0.7151522, 0.0721750],
               [0.0193339, 0.1191920, 0.9503041]])
_M_INV = np.linalg.inv(_M)
_WHITE = np.array([0.95047, 1.0, 1.08883])


def _to_linear(c):
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def _to_srgb(c):
    c = np.clip(c, 0.0, 1.0)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * np.power(c, 1 / 2.4) - 0.055)


def rgb_to_lab(rgb: np.ndarray) -> np.ndarray:
    xyz = _to_linear(np.clip(rgb, 0, 1)) @ _M.T / _WHITE
    eps = 216 / 24389
    f = np.where(xyz > eps, np.cbrt(xyz), (24389 / 27 * xyz + 16) / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]),
                     200 * (f[..., 1] - f[..., 2])], axis=-1)


def lab_to_rgb(lab: np.ndarray) -> np.ndarray:
    fy = (lab[..., 0] + 16) / 116
    fx = fy + lab[..., 1] / 500
    fz = fy - lab[..., 2] / 200
    eps = 216 / 24389
    def inv(f):
        return np.where(f ** 3 > eps, f ** 3, (116 * f - 16) / (24389 / 27))
    xyz = np.stack([inv(fx), inv(fy), inv(fz)], axis=-1) * _WHITE
    return _to_srgb(xyz @ _M_INV.T)


def _frames(path: Path, *, video: bool, samples=(0.5, 1.5, 3.0)) -> np.ndarray:
    pixels = []
    for second in (samples if video else (0.0,)):
        cmd = ["ffmpeg", "-v", "error"]
        if video and second > 0:
            cmd += ["-ss", str(second)]
        cmd += ["-i", str(path), "-frames:v", "1", "-vf", "scale=64:64",
                "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
        proc = subprocess.run(cmd, capture_output=True, timeout=30)
        if proc.returncode == 0 and len(proc.stdout) == 64 * 64 * 3:
            pixels.append(np.frombuffer(proc.stdout, dtype=np.uint8).reshape(-1, 3))
    if not pixels:
        raise ValueError("No frames decoded for colour statistics")
    return np.concatenate(pixels).astype(np.float64) / 255.0


def lab_stats(path: Path, *, video: bool) -> tuple[np.ndarray, np.ndarray]:
    lab = rgb_to_lab(_frames(path, video=video))
    return lab.mean(axis=0), lab.std(axis=0) + 1e-6


def transfer_lut(src_stats, ref_stats, *, strength: float = STRENGTH,
                 size: int = LUT_SIZE) -> np.ndarray:
    """Return a (size³, 3) RGB table in .cube order (red fastest)."""
    (src_mean, src_std), (ref_mean, ref_std) = src_stats, ref_stats[:2]
    luma_only = len(ref_stats) > 2 and ref_stats[2] == "luma"
    ratio = np.clip(ref_std / src_std, [0.75, 0.6, 0.6], [1.3, 1.5, 1.5])
    target_mean = ref_mean.copy()
    # Keep exposure close to the footage: only nudge lightness, mostly move colour.
    target_mean[0] = src_mean[0] + np.clip(ref_mean[0] - src_mean[0], -12, 12)
    target_mean[1:] = src_mean[1:] + np.clip(ref_mean[1:] - src_mean[1:], -18, 18)
    if luma_only:
        # Homogeneous look (25 Nov): exposure + contrast towards the owner's references,
        # colour intensity evened out a little, the clip's own colours kept.
        target_mean[1:] = src_mean[1:]
        ratio[1:] = np.clip(ratio[1:], 0.85, 1.15)
    axis = np.linspace(0.0, 1.0, size)
    b, g, r = np.meshgrid(axis, axis, axis, indexing="ij")
    grid = np.stack([r, g, b], axis=-1).reshape(-1, 3)
    lab = rgb_to_lab(grid)
    moved = (lab - src_mean) * ratio + target_mean
    out = lab_to_rgb(lab + strength * (moved - lab))
    return np.clip(out, 0.0, 1.0)


def write_cube(table: np.ndarray, path: Path, *, size: int = LUT_SIZE) -> Path:
    lines = ["TITLE \"CarleCool cover match\"", f"LUT_3D_SIZE {size}",
             "DOMAIN_MIN 0 0 0", "DOMAIN_MAX 1 1 1"]
    lines += [f"{r:.6f} {g:.6f} {b:.6f}" for r, g, b in table]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="ascii")
    return path


def reference_stats(world: str | None):
    """Lab mean/std of the owner's reference images for a style (data/style-refs)."""
    import json
    if not world:
        return None
    try:
        doc = json.loads((Path(__file__).resolve().parent.parent / "data" / "style-refs"
                          / f"{world}.json").read_text(encoding="utf-8"))
        stats = doc["lab_stats"]
        mean = np.array(stats["mean"], dtype=float)
        std = np.array(stats["std"], dtype=float) + 1e-6
        # Compared on real Coverr + archive frames (25 Nov): the full colour transfer
        # towards the references gives the most even look (warm, slightly muted, archive
        # and digital alike). A magenta cast in the first try came from the halation
        # blend, not from this transfer. transfer_lut bounds every shift.
        return mean, std
    except (OSError, ValueError, KeyError, TypeError):
        return None


def cover_luts(cover: Path | None, videos: list[Path], work: Path,
               *, strength: float = STRENGTH, reference=None) -> list[Path | None]:
    """One LUT per clip (None where statistics are unavailable).

    25 Nov (homogeneous look): with `reference` (Lab stats of the owner's example images
    for the style) every clip is moved towards THAT palette, so stock, archive and
    Wikimedia footage meet on one look; the album cover is only the fallback target."""
    if strength <= 0:
        return [None] * len(videos)
    if reference is not None:
        ref = reference
    elif cover is None or not Path(cover).is_file():
        return [None] * len(videos)
    else:
        try:
            ref = lab_stats(Path(cover), video=False)
        except (OSError, ValueError, subprocess.SubprocessError):
            return [None] * len(videos)
    luts: list[Path | None] = []
    for index, video in enumerate(videos):
        try:
            table = transfer_lut(lab_stats(video, video=True), ref, strength=strength)
            luts.append(write_cube(table, work / f"cover_match_{index:02d}.cube"))
        except (OSError, ValueError, subprocess.SubprocessError):
            luts.append(None)
    return luts


# ---------------------------------------------------------------- colour in zones (BLUR CLUB)
#
# A cover match moves the whole picture towards the cover; with a pastel cover that is a pastel filter over
# everything. Here each zone has its own rule: one tone curve for the whole EP, deep cool shadows, midtones that
# lose some colour, the colours of the cover flowing into each other in the lights, coloured light takes the nearest
# colour of the cover (green light the green of its lettering), skin keeps its hue. A chapter only weighs the same
# colours differently. The rules describe the full look; `intensity` is how much of it lies over the picture, so
# every scene keeps its own character.

ZONE_SIZE = 33
GLOW_FROM = (26, 48)     # strength from which a colour counts as coloured light: in a dark picture, by day
LIGHTS = (48, 80)        # lightness in which the lights take their colour; the colours of the cover follow each other from here ...
LIGHTS_END = 95          # ... to here, from the shade of the figure to the source of the light
PASTEL_CAP = 1.8         # coloured light is at most this much stronger than its colour on the cover
GREENISH = 0.80          # cosine: only light that is green already takes the green of the lettering
LEAN = np.radians(25)    # the cover has no red: red light becomes its pink, orange light its peach


def _step(x, lo: float, hi: float):
    t = np.clip((x - lo) / (hi - lo), 0.0, 1.0)
    return t * t * (3 - 2 * t)


def hex_lab(colour: str) -> np.ndarray:
    return rgb_to_lab(np.array([int(colour[i:i + 2], 16) / 255.0 for i in (1, 3, 5)]))


def skin(lab: np.ndarray) -> np.ndarray:
    """0–1: how much a colour looks like skin of any tone (hue of orange to yellow-red, moderate strength)."""
    chroma, hue = np.hypot(lab[..., 1], lab[..., 2]), np.degrees(np.arctan2(lab[..., 2], lab[..., 1]))
    return (_step(hue, 18, 34) * (1 - _step(hue, 72, 86)) * _step(chroma, 6, 14) * (1 - _step(chroma, 46, 62))
            * _step(lab[..., 0], 12, 24))


def tone_curve(light: np.ndarray, tone: dict) -> np.ndarray:
    """Lightness (0–100) on the curve of the look: a soft S around the middle, its ends on the palette's black and white."""
    black, white = hex_lab(tone["black"])[0], hex_lab(tone["white"])[0]
    x = np.clip(light / 100.0, 0.0, 1.0)
    bent = x + tone["contrast"] * (x * x * (3 - 2 * x) - x)
    return black + (white - black) * bent


def cover_colours(path, named: dict[str, str]) -> dict[str, tuple[str, float]]:
    """The colours a cover really has: {name: (#rrggbb, share of the picture)}. `named` are colours read by eye; each
    pixel belongs to the nearest one (CIE Lab), the median of its area is the colour. Lettering (strong green, dark) and
    its glow are left out: it is measured from itself, see tests/test_cover_palette.py."""
    from PIL import Image
    with Image.open(path) as image:
        lab = rgb_to_lab(np.asarray(image.convert("RGB").resize((500, 500), Image.BOX), dtype=float) / 255).reshape(-1, 3)
    chroma, hue = np.hypot(lab[:, 1], lab[:, 2]), np.degrees(np.arctan2(lab[:, 2], lab[:, 1])) % 360
    ground = lab[~((hue > 120) & (hue < 150) & (chroma > 25)) & (lab[:, 0] > 62)]
    near = np.argmin(np.stack([np.linalg.norm(ground - hex_lab(c), axis=1) for c in named.values()]), axis=0)
    out = {}
    for i, name in enumerate(named):
        r, g, b = np.round(np.clip(lab_to_rgb(np.median(ground[near == i], axis=0)), 0, 1) * 255).astype(int)
        out[name] = (f"#{r:02x}{g:02x}{b:02x}", float((near == i).mean()))
    return out


def light_colours(light: np.ndarray, colours) -> np.ndarray:
    """a and b of the lights: the colours of the cover one after the other with soft transitions. colours: [(#rrggbb,
    weight), …] in the order of the cover; the weight is how much of the way from LIGHTS to LIGHTS_END a colour gets."""
    weights = np.array([w for _, w in colours], dtype=float)
    ends = np.cumsum(weights) / weights.sum()
    middle = LIGHTS[0] + (LIGHTS_END - LIGHTS[0]) * (ends - weights / weights.sum() / 2)
    ab = np.stack([hex_lab(c)[1:] for c, _ in colours])
    return np.stack([np.interp(light, middle, ab[:, k]) for k in (0, 1)], axis=-1)


def zone_grade(rgb: np.ndarray, zones: dict, clip: np.ndarray | None = None) -> np.ndarray:
    """One colour world on RGB values 0–1. `clip`: the same colours (Lab) before the clip was evened out; what is skin and
    what is coloured light is decided there, because a calmed red lamp has the colour of skin.
    zones: tone (see tone_curve), base (share of the original colour that stays), skin (the same for skin), mid and mids
    (colour of the midtones and how strong), shade and shadows (the same for the shadows), colours and lights (for the
    lights, see light_colours), accent and accent_strength (for green light), glow (share of its strength that coloured
    light keeps), intensity (0–1, the whole look)."""
    lab = rgb_to_lab(np.clip(rgb, 0, 1))
    light, ab = lab[..., 0], lab[..., 1:]
    chroma = np.hypot(ab[..., 0], ab[..., 1])
    clip = lab if clip is None else clip
    hue, strong = clip[..., 1:], np.hypot(clip[..., 1], clip[..., 2])
    body = skin(clip)[..., None]
    out = ab * (zones["base"] * (1 - body) + zones["skin"] * body)
    # coloured light (club lamps, neon signs): the nearest colour of the cover, as strong as the cover allows it
    day = float(zones.get("day", 0.0))
    start = GLOW_FROM[0] + (GLOW_FROM[1] - GLOW_FROM[0]) * day
    accents = np.stack([hex_lab(c)[1:] for c in [zones["accent"], *(c for c, _ in zones["colours"])]])
    size = np.linalg.norm(accents, axis=1)
    accents, cap = accents / size[:, None], size * PASTEL_CAP
    cap[0] = max(size[0], 60.0) * zones["accent_strength"]      # the lettering is meant to shine
    unit = hue / (strong[..., None] + 1e-6)
    leaned = unit @ np.array([[np.cos(LEAN), -np.sin(LEAN)], [np.sin(LEAN), np.cos(LEAN)]])
    alike = leaned @ accents.T
    green = unit @ accents[0]
    alike[..., 0] = np.where(green >= GREENISH, 2.0, -1.0)
    alike[..., 1:][..., size[1:] < 8] = -1.0                    # concrete has no hue to give
    choice = np.argmax(alike, axis=-1)
    near = accents[choice]
    # a calmed lamp of the pastel colours stays calm, green light keeps the strength it has in the clip
    held = np.where(choice == 0, np.maximum(chroma, strong), chroma)
    # by day only colours that are close already: a yellow shirt must not turn blue
    glow = (_step(strong, start, start + 22) * (1 - day * (1 - _step((unit * near).sum(axis=-1), 0.5, 0.85))))[..., None] * (1 - body)
    out = out * (1 - glow) + near * np.minimum(held * zones["glow"], cap[choice])[..., None] * glow
    # the cover in the lights, concrete in the midtones, a cool shade in the shadows; all leave skin and coloured light alone
    free = (1 - body) * (1 - glow)
    low = (_step(light, 3, 12) * (1 - _step(light, 24, 46)))[..., None]
    middle = (_step(light, 24, 46) * (1 - _step(light, 52, 80)))[..., None]
    out = out + hex_lab(zones["shade"])[1:] * zones["shadows"] * low * free \
        + hex_lab(zones["mid"])[1:] * zones["mids"] * middle * free
    # by day a light area is a window or a wall and not a lamp: less of the tint, none on things with a colour of their own
    free = free * (1 - 0.35 * day) * (1 - day * _step(strong, 16, 36))[..., None]
    high = (_step(light, *LIGHTS) * (1 - 0.5 * _step(light, 90, 100)))[..., None]
    out = out + light_colours(light, zones["colours"]) * zones["lights"] * high * free
    graded = np.concatenate([tone_curve(light, zones["tone"])[..., None], out], axis=-1)
    return lab_to_rgb(lab + zones["intensity"] * (graded - lab))


def evened(lab: np.ndarray, src_stats, even: dict) -> np.ndarray:
    """The clip brought to the level of the others before the look goes over it: exposure and contrast as in
    transfer_lut, a part of its colour cast taken out, colours that are far stronger than in the other clips calmed.
    Weak colours are never made stronger. even: exposure (level, spread), cast (share taken out), colour (spread)."""
    mean, std = src_stats
    level, spread = even["exposure"]
    ratio = 1 + STRENGTH * (float(np.clip(spread / std[0], 0.75, 1.3)) - 1)
    light = mean[0] + (lab[..., :1] - mean[0]) * ratio + STRENGTH * float(np.clip(level - mean[0], -12, 12))
    calm = float(np.clip(even["colour"] / max(1e-6, np.hypot(std[1], std[2])), 0.5, 1.0))
    middle = mean[1:] - even["cast"] * np.clip(mean[1:], -20, 20)
    return np.concatenate([light, middle * calm + (lab[..., 1:] - mean[1:]) * calm], axis=-1)


def zone_lut(src_stats, zones: dict, *, size: int = ZONE_SIZE) -> np.ndarray:
    """The clip evened out, then the zones."""
    axis = np.linspace(0.0, 1.0, size)
    b, g, r = np.meshgrid(axis, axis, axis, indexing="ij")
    grid = rgb_to_lab(np.stack([r, g, b], axis=-1).reshape(-1, 3))
    # a strong colour is a lamp in a dark club, but a tree or a painted wall in daylight
    day = float(_step(np.asarray(src_stats[0][0], dtype=float), 28, 46))
    return np.clip(zone_grade(lab_to_rgb(evened(grid, src_stats, zones["even"])), dict(zones, day=day), grid), 0.0, 1.0)


def zone_luts(zones: dict, videos: list[Path], work: Path, full=frozenset()) -> list[Path | None]:
    """One LUT per clip. `full`: the clips that show the colour world at full strength; the lights of all others
    carry only a trace of it, so the colour comes and goes instead of lying over the whole Reel."""
    luts: list[Path | None] = []
    for index, video in enumerate(videos):
        world = zones if index in full else dict(zones, lights=zones["lights"] * zones.get("trace", 1.0))
        try:
            stats = lab_stats(video, video=True)
        except (OSError, ValueError, subprocess.SubprocessError):
            level, spread = zones["even"]["exposure"]
            stats = (np.array([level, 0.0, 0.0]), np.array([spread, 1.0, 1.0]))
        luts.append(write_cube(zone_lut(stats, world), work / f"zones_{index:02d}.cube", size=ZONE_SIZE))
    return luts
