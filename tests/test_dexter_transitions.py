"""Dexter transition tests using synthetic motion and luminance only."""
import shutil
import subprocess
import unittest
from types import SimpleNamespace

from carlecool import direction, reach


class DexterTransitions(unittest.TestCase):
    def setUp(self):
        self.look = direction.reel_plan("dexter_navy", "tokyo", [], "test")["look"]
        self.assertTrue(self.look["match_transitions"])
        self.board = [SimpleNamespace(source_index=i) for i in range(5)]
        self.styles = [{} for _ in self.board]
        self.fx = [{"flash": .16 if i == 1 else 0.} for i in range(5)]

    def match(self, a, b):
        return direction.match_transitions(self.board, [a, b], self.styles, self.fx,
                                           self.look["transitions"])

    def test_wraparound_pan_replaces_flash(self):
        pans, _ = self.match({"camera_motion": 2, "camera_direction": 175},
                             {"camera_motion": 1, "camera_direction": -170})
        self.assertEqual(pans, {0: -1})
        self.assertTrue(self.styles[1]["whip_in"])
        self.assertFalse(self.fx[1]["flash"])

    def test_no_reverse_or_vertical_whip(self):
        for angle in (180, 90, None):
            pans, _ = self.match({"camera_motion": 2, "camera_direction": 0},
                                 {"camera_motion": 1, "camera_direction": angle})
            self.assertFalse(pans)
            self.assertEqual(self.fx[1]["flash"], .16)
        self.assertEqual(self.match(None, None), ({}, set()))

    def test_dark_bridge_moves_effect_away_from_seam(self):
        a = {"edge_out": {"luma": .09}, "luma": .32}
        b = {"edge_in": {"luma": .10}, "luma": .28}
        self.assertFalse(self.match(dict(a, luma=.1), b)[1])
        _, dark = self.match(a, b)
        self.assertEqual(dark, {1})
        counts = direction.cap_specials(self.styles, self.fx, [0, 2, 4, 6, 8], [2.] * 5,
                                        self.look, snares=[2., 4.], dark_cuts=dark)
        self.assertEqual(counts, {"flash": 1})
        self.assertFalse(self.fx[1]["flash"])
        self.assertTrue(self.fx[2]["flash"])

    @unittest.skipUnless(shutil.which("ffmpeg"), "needs FFmpeg")
    def test_rendered_motion(self):
        for sign in (-1, 1):
            filters = reach.whip_filter(320, 180, sign) + ["format=gray"]
            raw = subprocess.check_output([
                "ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                "color=black:s=320x180:r=24:d=0.25,drawbox=x=156:y=0:w=8:h=180:color=white:t=fill",
                "-vf", ",".join(filters), "-f", "rawvideo", "-"])
            self.assertEqual(len(raw), 6 * 320 * 180)
            centers = []
            for i in range(6):
                offset = (180 * i + 90) * 320
                row = raw[offset:offset + 320]
                centers.append(sum(x * w for x, w in enumerate(row)) / sum(row))
            self.assertGreater(sign * (centers[3] - centers[0]), 15)
            self.assertAlmostEqual(centers[3], centers[5], places=1)
