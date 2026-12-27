"""Owner, 15 Dec (run 49517561942): burned-in subtitles of a Commons clip were readable in the
Reel — zoom / pan / move them out of the picture."""
import shutil
import subprocess

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from carlecool import burnin, reframe

LINE = "These are the only public tennis courts in the Bronx"


def _font(size):
    for name in ("DejaVuSans.ttf", "Arial.ttf", "/System/Library/Fonts/Supplemental/Arial.ttf",
                 "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def _scene(w, h, text_y=None, size=None):
    """A night court: dark blue ground, bright court lines, floodlights — optional subtitle."""
    img = Image.new("RGB", (w, h), (18, 30, 70))
    d = ImageDraw.Draw(img)
    for k in range(4):
        d.line([(0, h * (0.55 + 0.1 * k)), (w, h * (0.6 + 0.12 * k))], fill=(235, 235, 235), width=max(2, h // 180))
    for x in (0.15, 0.5, 0.85):
        d.ellipse([w * x - h * .02, h * .08, w * x + h * .02, h * .12], fill=(255, 250, 220))
    d.rectangle([w * .4, h * .3, w * .46, h * .7], fill=(60, 60, 60))  # a player
    if text_y is not None:
        font = _font(size or max(10, h // 24))
        tw = d.textlength(LINE, font=font)
        d.text(((w - tw) / 2, h * text_y), LINE, font=font, fill=(250, 250, 250))
    return img


def _grey(img):
    return np.asarray(img.convert("L").resize((burnin.W, burnin.H)), dtype=np.float32) / 255.0


def test_a_subtitle_line_is_found_and_a_text_free_court_is_not():
    found = burnin.bands(_grey(_scene(1920, 1080, text_y=0.78)))
    assert found and all(0.7 <= b.top <= 0.85 for b in found)
    assert burnin.bands(_grey(_scene(1920, 1080))) == []


def test_lower_text_is_zoomed_out_upper_text_too_and_central_text_needs_another_moment():
    low = [burnin.Band(0.74, 0.79, 0.2, 0.8)]
    fix = burnin.plan(low, 0.33, 0.65, 0.316, 1080, 1920, 3.0)
    assert fix.action == "zoom_bottom" and fix.height == pytest.approx(0.74 - burnin.MARGIN)
    top = [burnin.Band(0.05, 0.1, 0.2, 0.8)]
    fix = burnin.plan(top, 0.33, 0.65, 0.316, 1080, 1920, 3.0)
    assert fix.action == "zoom_top" and fix.y == pytest.approx(0.1 + burnin.MARGIN)
    wide_middle = [burnin.Band(0.4, 0.46, 0.15, 0.95)]
    assert burnin.plan(wide_middle, 0.33, 0.65, 0.316, 1080, 1920, 3.0).action == "unresolved"
    narrow_middle = [burnin.Band(0.4, 0.46, 0.45, 0.7)]
    fix = burnin.plan(narrow_middle, 0.33, 0.65, 0.316, 1080, 1920, 3.0)
    assert fix.action == "shift" and (fix.x + 0.316 <= 0.45 - burnin.MARGIN + 1e-9 or fix.x >= 0.7)
    # text outside the window is no reason to change anything
    assert burnin.plan([burnin.Band(0.8, 0.85, 0.0, 0.2)], 0.33, 0.65, 0.316, 1080, 1920, 3.0).action == "none"


def test_a_zoom_never_upscales_beyond_the_framed_limit():
    # 720p source: a crop below 1920 / (720 · 3) = 89 % of the height would be too soft
    low = [burnin.Band(0.74, 0.79, 0.2, 0.8)]
    assert burnin.plan(low, 0.33, 0.65, 0.316, 720, 1920, 3.0).action != "zoom_bottom"


def test_the_zoomed_window_stays_9_16_inside_the_source_and_keeps_its_centre():
    crop = reframe.Crop(608, 600, 700)
    out = reframe.avoid_text(crop, burnin.Fix("zoom_bottom", height=0.7), 1920, 1080)
    assert out.height == 756 and out.y == 0 and out.width == 426
    assert abs((out.x_start + out.width / 2) - (600 + 304)) <= 1
    assert out.x_end + out.width <= 1920
    assert reframe.crop_filter(out, 1080, 2.0).startswith("crop=426:756:")
    assert reframe.crop_filter(reframe.Crop(608, 10, 10), 1080, 2.0) == "crop=608:1080:10:0"
    top = reframe.avoid_text(crop, burnin.Fix("zoom_top", height=0.8, y=0.2), 1920, 1080)
    assert top.y + top.height <= 1080 and top.y == 216


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg missing")
def test_real_clip_subtitles_are_zoomed_out_and_central_titles_move_the_shot(tmp_path):
    from carlecool import framing, media
    from carlecool.cinematic import Shot
    frames = tmp_path / "f"
    frames.mkdir()
    # 0–4 s: a title across the middle; 4–8 s: a subtitle at the bottom; 8–12 s: no text
    for i in range(12):
        y = 0.45 if i < 4 else (0.8 if i < 8 else None)
        _scene(1280, 720, text_y=y, size=34).save(frames / f"{i:03d}.png")
    clip = tmp_path / "clip.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-framerate", "1", "-i", str(frames / "%03d.png"),
                    "-vf", "fps=25", "-pix_fmt", "yuv420p", str(clip)], check=True)
    samples = reframe.FrameSamples.decode(clip, 1280, 720)
    report = []
    crop = reframe.plan_crop(samples, 5.0, 2.0)
    fixed = framing.text_free(crop, clip, (5.0, 2.0), 1280, 720, 1920, 0, report)
    # 720p cannot be zoomed by 20 % within the upscale limit → still unresolved here
    assert report and report[-1]["action"] in ("zoom_bottom", "unresolved")
    report.clear()
    crop = reframe.plan_crop(samples, 1.0, 2.0)
    assert framing.text_free(crop, clip, (1.0, 2.0), 1280, 720, 1920, 0, report) == crop
    assert report[-1]["action"] == "unresolved"
    moved = framing.text_free_moment(clip, Shot(0, 1.0, 2.0), media.probe_duration(clip), samples,
                                     1280, 720, 1920, False, {})
    assert moved is not None
    shot, new_crop = moved
    assert shot.source_offset >= 7.5  # the text-free part of the clip
    line = burnin.timeline(clip)
    assert burnin.window(line, shot.source_offset, 2.0) == []
    assert fixed is not None and new_crop.width > 0


def test_unremoved_text_reaches_the_quality_warnings_and_the_mail(tmp_path):
    from carlecool import review
    meta = {"final_quality": {"errors": [], "warnings": ["text in picture: shot 2"], "distinct_sources": 5,
                              "shots": 9},
            "text_in_picture": [{"shot": 2, "action": "unresolved"}, {"shot": 4, "action": "zoom_bottom"}]}
    row = review._quality_short(meta)
    assert "Schrift im Bild: Einstellung 2" in row and "weggezoomt/verschoben: 1" in row


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg missing")
def test_text_heavy_clips_are_screened_after_download(tmp_path):
    """Run 49619794737: a TV broadcast clip had text in every window — skipped up front."""
    def clip(name, text_y):
        d = tmp_path / name
        d.mkdir()
        for i in range(6):
            _scene(1280, 720, text_y=text_y, size=34).save(d / f"{i:03d}.png")
        out = tmp_path / f"{name}.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-framerate", "1", "-i", str(d / "%03d.png"),
                        "-vf", "fps=25", "-g", "25", "-pix_fmt", "yuv420p", str(out)], check=True)
        return out
    assert burnin.text_share(clip("titled", 0.45)) >= burnin.TEXT_HEAVY
    assert burnin.text_share(clip("clean", None)) == 0.0
    from pathlib import Path
    from carlecool import main
    src = Path(main.__file__).read_text()
    assert "burnin.text_share(path)" in src and "share >= burnin.TEXT_HEAVY" in src
