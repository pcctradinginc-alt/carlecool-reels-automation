"""The sound of the finished Reel reaches the end of the picture (dry run 52380739788: 99 ms short).

With a quiet part of a song the last packets of sound were dropped when FFmpeg stopped at the frame limit of the
copied picture; loud songs were not affected. Both kinds are muxed here with the real function.
"""
import re
import shutil
import subprocess

import numpy as np
import pytest

from carlecool import render
from carlecool.cinematic import FPS

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
RATE, AAC_FRAME = 48000, 1024 / 48000
QUIET_SONG = "0.05*sin(2*PI*220*t)"                                                       # louder without a limiter
LOUD_SONG = "0.9*sin(2*PI*55*t)*exp(-6*mod(t\\,0.4878))+0.3*(random(0)-0.5)"             # peaks at full scale


def ff(*args):
    return subprocess.run(["ffmpeg", "-hide_banner", "-y", *map(str, args)], check=True, capture_output=True)


@pytest.fixture(scope="module")
def songs(tmp_path_factory):
    folder, made = tmp_path_factory.mktemp("songs"), {}
    for name, wave in (("quiet", QUIET_SONG), ("loud", LOUD_SONG)):
        made[name] = folder / f"{name}.mp3"
        ff("-f", "lavfi", "-i", f"aevalsrc='{wave}|{wave}':d=30:s=44100", "-c:a", "libmp3lame", "-b:a", "192k", made[name])
    return made


def muxed(folder, song, frames, start):
    picture, reel = folder / "picture.mp4", folder / "reel.mp4"
    ff("-f", "lavfi", "-i", f"testsrc2=s=108x192:r={FPS}", "-frames:v", frames, "-c:v", "libx264", "-pix_fmt", "yuv420p", picture)
    render._mux(picture, song, start, frames / FPS, reel)
    pcm = ff("-i", reel, "-map", "0:a", "-f", "s16le", "-ac", "1", "-ar", RATE, "-").stdout
    counted = ff("-i", reel, "-map", "0:v", "-f", "null", "-").stderr.decode()
    return np.frombuffer(pcm, dtype=np.int16) / 32768, int(re.findall(r"frame=\s*(\d+)", counted)[-1])


@pytest.mark.parametrize("start", [0.0, 12.0])        # with and without music before the excerpt (two audio graphs)
@pytest.mark.parametrize("frames", [178, 202, 216, 245, 368])
@pytest.mark.parametrize("kind", ["quiet", "loud"])
def test_sound_ends_with_the_picture(tmp_path, songs, kind, frames, start):
    sound, pictures = muxed(tmp_path, songs[kind], frames, start)
    assert pictures == frames                         # the picture keeps its exact length: no hitch at the loop
    late = len(sound) / RATE - frames / FPS
    assert -0.001 <= late <= AAC_FRAME + 0.001        # AAC only knows whole packets of 21 ms


def test_the_last_tenth_of_a_second_is_music(tmp_path, songs):
    """Not only long enough: the song itself runs up to the loop point, no silence is put there."""
    frames = 178
    sound, _ = muxed(tmp_path, songs["quiet"], frames, 12.0)
    end = round(frames / FPS * RATE)
    last, middle = sound[end - RATE // 10:end - RATE // 100], sound[end // 2:end // 2 + RATE // 10]
    assert np.sqrt(np.mean(last ** 2)) > 0.5 * np.sqrt(np.mean(middle ** 2)) > 0.01
