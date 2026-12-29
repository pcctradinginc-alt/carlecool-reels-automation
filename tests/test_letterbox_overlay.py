"""A small landscape recording keeps its whole picture; app buttons at a side are cut off."""
import subprocess

import cv2
import numpy as np
import pytest

from carlecool import scene_vision


def recording(path):
    """1000x560, green picture, white app buttons in the last tenth of the width."""
    frame = np.zeros((560, 1000, 3), np.uint8)
    frame[:] = (40, 160, 40)
    frame[200:500, 920:980] = 255
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", "1000x560",
                    "-r", "30", "-i", "-", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)],
                   input=frame.tobytes() * 30, check=True)
    return path


def first(path):
    ok, frame = cv2.VideoCapture(str(path)).read()
    assert ok and frame.shape == (1280, 720, 3)
    return frame


def test_the_widest_strip_beside_the_buttons_is_used():
    assert scene_vision.free_columns([]) == (0.0, 1.0)
    assert scene_vision.free_columns([(.9, 0, 1, 1)]) == (0.0, .9)
    assert scene_vision.free_columns([(0, .5, .1, 1), (.9, .2, 1, .8)]) == (.1, .9)
    with pytest.raises(ValueError, match="covers"):
        scene_vision.free_columns([(.4, 0, .6, 1)])


def test_buttons_are_gone_and_a_recording_without_buttons_is_unchanged(tmp_path):
    src = recording(tmp_path / "s.mp4")
    scene_vision.fit_letterbox(src, 0, .8, tmp_path / "with.mp4", [0, 560])
    scene_vision.fit_letterbox(src, 0, .8, tmp_path / "without.mp4", [0, 560], [(.9, 0, 1, 1)])
    assert first(tmp_path / "with.mp4").min(axis=2).max() > 220          # the buttons are in the picture
    assert first(tmp_path / "without.mp4").min(axis=2).max() < 90        # neither there nor in the background
