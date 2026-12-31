"""On-screen text hook in the first seconds — as an A/B test (owner, 25 Nov).

The first 7 TikTok Reels were watched ~2.4 s on average, whatever their length. A short,
quiet line at the top ("pov: 2 am, driving nowhere") is a known lever for instrumental
music: it gives the viewer a scene to project the song into. It is tested, not assumed:
half of the Reels get a line, half don't, and performance.py compares both once enough
posts exist (then the better variant is used more often, the other keeps being tested).

Lowercase, understated, English (international audience), no hashtags, no claims about
how the music was made. Rendered with Pillow as a transparent PNG and laid over the first
~2.6 s by render.py (works with any FFmpeg build, no drawtext needed).
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

SAFE_TOP, SAFE_BOTTOM = 0.12, 0.22
HOOK_SECONDS = 2.6  # visible from the start, gone before the first musical phrase ends
LINES = {
    "rubin": ("pov: 2 am, one more take",
              "for the quiet hours",
              "pov: the studio after everyone left",
              "music for thinking in the dark",
              "pov: sunday morning, nowhere to be"),
}
# Creative Directors (27 Nov): fallback lines per director (themes bring their own).
from . import directors as _directors  # noqa: E402
for _n, _d in _directors.load_all().items():
    if _d.get("hook_lines"):
        LINES[_n] = tuple(_d["hook_lines"])
_ASSETS = Path(__file__).resolve().parent.parent / "assets" / "fonts"
# Owner, 28 Nov: the font of the Twin Peaks opening credits — ITC Avant Garde Gothic
# Condensed in green. TeX Gyre Adventor is its free clone (GUST licence, assets/fonts);
# the condensed cut is made by narrowing the rendered line (CONDENSE).
TWIN_PEAKS_GREEN = (118, 196, 96, 245)
GLOW = (14, 46, 20, 200)
CONDENSE = 0.82
FONTS = (
    str(_ASSETS / "texgyreadventor-regular.otf"),
    "/usr/share/fonts/truetype/liberation/LiberationSerif-Italic.ttf",   # GitHub ubuntu runners
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Italic.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
    "/System/Library/Fonts/Supplemental/Georgia Italic.ttf",             # macOS
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)


def enabled() -> bool:
    return os.getenv("CARLECOOL_TEXT_HOOK", "test").strip().lower() not in ("off", "false", "0", "no")


def _share(key: str) -> float:
    return int.from_bytes(hashlib.sha256(key.encode()).digest()[:2], "big") / 65535


def choose(world: str | None, variant: str | None, run_key: str, prefer: str | None = None,
           lines: tuple[str, ...] | None = None) -> str:
    """The line for this Reel, or "" (no text). 50/50 while testing; once performance.py
    has a winner ("text" / "none"), 70 % of the Reels follow it and 30 % keep testing.
    CARLECOOL_TEXT_HOOK=always / off forces it."""
    mode = os.getenv("CARLECOOL_TEXT_HOOK", "test").strip().lower()
    if mode in ("off", "false", "0", "no"):
        return ""
    key = _directors.key(world, variant)
    key = key if key in LINES else "lana"
    pool = tuple(lines) if lines else LINES[key]  # theme lines: only what the pictures can keep
    line = pool[int.from_bytes(hashlib.sha256(f"{run_key}|hookline".encode()).digest()[:2], "big") % len(pool)]
    if mode == "always":
        return line
    want = 0.5
    if prefer == "text":
        want = 0.7
    elif prefer == "none":
        want = 0.3
    return line if _share(f"{run_key}|hooktext") < want else ""


def _font(size: int, *, bold=False):
    from PIL import ImageFont
    paths = (str(_ASSETS / "texgyreadventor-bold.otf"), *FONTS) if bold else FONTS
    for path in paths:
        if Path(path).is_file():
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return None


SPORT_LINES = {
    "running": ("breathe. settle. go.", "before the city wakes", "one more lap"),
    "gym": ("focus. lift. repeat.", "one more round", "after hours"),
    "basketball": ("one more possession", "after the buzzer", "the whole bench knows"),
}
WORD_HOOKS = {"breathe. settle. go.", "focus. lift. repeat."}


def word_cues(text, beats, until):
    """Show three short words on real beats, or keep the entire line together."""
    if text not in WORD_HOOKS:
        return []
    from itertools import combinations

    early = sorted({float(b) for b in beats if 0.55 <= b <= 2.85})
    choices = []
    for first, second in combinations(early, 2):
        end = max(until, second + 0.6)
        if second - first >= 0.55 and end <= 3.4:
            cost = abs(first - end / 3) + abs(second - 2 * end / 3) + (end - until)
            choices.append((cost, first, second, end))
    if not choices:
        return []
    _, first, second, end = min(choices)
    points = [0.0, first, second, end]
    return list(zip(text.split(), points, points[1:]))


def make_png(text: str, width: int, height: int, path: Path, *, sport=False) -> Path | None:
    """Transparent full-frame PNG within the safe area, or None without a font."""
    if not text:
        return None
    from PIL import Image, ImageDraw, ImageFilter
    if sport:
        text = text.upper()
    font = _font(max(14 if sport else 18, int(width * (0.047 if sport else 0.055))), bold=sport)
    if font is None:
        print("Text hook skipped: no font available")
        return None
    layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    max_w = int(width * 0.8)
    words, lines, cur = text.split(), [], ""
    for w in words:
        trial = (cur + " " + w).strip()
        if draw.textlength(trial, font=font) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    lines.append(cur)
    line_h = int(font.size * 1.3)
    # Phase 4: platform safe zones — TikTok / Instagram UI covers ~12 % at the top and
    # ~22 % at the bottom; the text block always starts at 20 % and must end above 78 %.
    y0 = int(height * (0.62 if sport else 0.2))
    if y0 + len(lines) * line_h > height * (1 - SAFE_BOTTOM):
        y0 = max(int(height * SAFE_TOP), int(height * (1 - SAFE_BOTTOM)) - len(lines) * line_h)
    # Owner, 16 Dec ("Es wird nicht mehr die Twin Peaks Schrift verwendet"): sports text was
    # white capitals since #338 — every on-screen line is the green condensed Twin Peaks look
    twin_peaks = Path(getattr(font, "path", "")).name.startswith("texgyreadventor")
    fill = TWIN_PEAKS_GREEN if twin_peaks else (255, 250, 240, 235)
    halo = GLOW if twin_peaks else (0, 0, 0, 170)
    shadow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(shadow)
    for i, ln in enumerate(lines):
        x = (width - draw.textlength(ln, font=font) * (CONDENSE if twin_peaks else 1.0)) / 2
        y = y0 + i * line_h
        if twin_peaks:
            # render the line wide, then narrow it horizontally (Avant Garde *Condensed* look)
            w_line = int(draw.textlength(ln, font=font)) + 8
            line = Image.new("RGBA", (w_line, line_h), (0, 0, 0, 0))
            ImageDraw.Draw(line).text((0, 0), ln, font=font, fill=fill)
            line = line.resize((max(1, int(w_line * CONDENSE)), line_h), Image.LANCZOS)
            glow = Image.new("RGBA", line.size, halo)
            glow.putalpha(line.getchannel("A").point(lambda a: int(a * halo[3] / 255)))
            shadow.alpha_composite(glow, (int(x), int(y)))
            layer.alpha_composite(line, (int(x), int(y)))
        else:
            sdraw.text((x + 2, y + 2), ln, font=font, fill=halo)
            draw.text((x, y), ln, font=font, fill=fill,
                      stroke_width=max(1, round(width / 600)) if sport else 0,
                      stroke_fill=(0, 0, 0, 190))
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=max(2, width // (180 if twin_peaks else 270))))
    out = Image.alpha_composite(shadow, layer)
    path.parent.mkdir(parents=True, exist_ok=True)
    out.save(path)
    return path


# Owner, 16 Dec: a recurring, discreet Carl E Cool signature in the Twin Peaks look within the
# first two seconds (the end title card reaches only the few who watch to the end).
SIGNATURE_FROM, SIGNATURE_UNTIL = 0.15, 2.0
SIGNATURE_BOLD = 0.5      # at 1080 pixels of width


def signature_enabled() -> bool:
    import os
    return os.getenv("CARLECOOL_SIGNATURE", "on").strip().lower() not in ("off", "false", "0", "no")


def make_signature_png(artist: str, title: str, width: int, height: int, path: Path, colour: str = "") -> Path | None:
    """Small 'carl e cool · title' line, green condensed, just below the platform's top bar. `colour` (#rrggbb): this
    colour on a dark shadow instead, for Reels with their own palette (BLUR CLUB: the green of the lettering on the cover).
    It is drawn solid and SIGNATURE_BOLD pixels wider on each side: a video keeps colour at half the resolution, and in
    strokes as thin as the font has them #7ed957 arrived as #73af5a (owner, 31 Dec)."""
    from PIL import Image, ImageColor, ImageDraw, ImageFilter
    ink, halo = TWIN_PEAKS_GREEN[:3], GLOW
    if colour:
        ink, halo = ImageColor.getrgb(colour), (0, 0, 0, 210)
    text = " · ".join(x.strip().lower() for x in (artist, title) if x and x.strip())
    font = _font(max(12, int(width * 0.03)))
    if not text or font is None:
        return None
    layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    probe = ImageDraw.Draw(layer)
    while probe.textlength(text, font=font) * CONDENSE > width * 0.8 and font.size > 12:
        font = _font(font.size - 2)
    condense = CONDENSE if Path(getattr(font, "path", "")).name.startswith("texgyreadventor") else 1.0
    w_line = int(probe.textlength(text, font=font)) + 8
    line_h = int(font.size * 1.35)
    fine = 4 if colour else 1       # drawn larger first: half a pixel can be drawn only then
    line = Image.new("RGBA", (w_line * fine, line_h * fine), ink + (0,) if colour else (0, 0, 0, 0))
    ImageDraw.Draw(line).text((0, 0), text, font=_font(font.size * fine), fill=ink + (255 if colour else 220,),
                              stroke_width=round(SIGNATURE_BOLD * fine * width / 1080) if colour else 0)
    line = line.resize((max(1, int(w_line * condense)), line_h), Image.LANCZOS)
    if colour:                      # making it smaller lets the colour overshoot at the edges: only the shape is kept
        shape, line = line.getchannel("A"), Image.new("RGBA", line.size, ink)
        line.putalpha(shape)
    x, y = (width - line.width) // 2, int(height * (SAFE_TOP + 0.015))
    glow = Image.new("RGBA", line.size, halo)
    glow.putalpha(line.getchannel("A").point(lambda a: int(a * halo[3] / 255)))
    shadow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    shadow.alpha_composite(glow, (x, y))
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=max(2, width // 220)))
    for _ in range(2 if colour else 0):   # the blur thins the shadow out: laid over itself, the line stays readable on a bright window
        shadow = Image.alpha_composite(shadow, shadow)
    layer.alpha_composite(line, (x, y))
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.alpha_composite(shadow, layer).save(path)
    return path
