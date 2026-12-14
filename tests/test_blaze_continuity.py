"""Timing tests use synthetic intervals only."""
import json
import unittest
from pathlib import Path

from carlecool import storytelling as story


class BlazeContinuity(unittest.TestCase):
    def test_profile_and_accent(self):
        profile = json.loads((Path(__file__).resolve().parents[1] /
                              "directors/the_blaze.json").read_text(encoding="utf-8"))
        cfg = story.config(profile)
        self.assertTrue(cfg["continuous_payoff"])
        self.assertFalse(story.config({})["continuous_payoff"])
        cuts = [2.5] * 8
        slot = story.payoff_index(cuts, 10., window=cfg["payoff"])
        self.assertEqual(slot, 4)
        out = story.continuous_payoff(cuts, slot, cfg["hold"], profile["v2"]["cut"]["min"], 10.)
        self.assertEqual(out[slot], 4.)
        self.assertAlmostEqual(sum(out[:slot]), 8.5)
        self.assertEqual(sum(out), 20.)
        self.assertEqual(cuts, [2.5] * 8)

    def test_insufficient_room_and_no_hook(self):
        cuts = [2., 2., 2., 2., 2.]
        self.assertEqual(story.continuous_payoff(cuts, 2, 4., .7, 0.), [2., 1., 4., 1., 2.])
        self.assertEqual(story.continuous_payoff(cuts, None, 4., .7, 0.), cuts)
        self.assertEqual(story.continuous_payoff(cuts, 2, 1., .7, 0.), cuts)

    def test_framing_is_only_a_preference(self):
        from carlecool.director_scoring import payoff_fit

        close, wide = {"shot_size": "close"}, {"shot_size": "wide"}
        f = {"emotion": .6}
        score = payoff_fit("embrace", f, True, close)
        self.assertGreater(score, payoff_fit("embrace", f, True, wide))
        self.assertLess(score, payoff_fit("embrace", {"emotion": .8}, True, wide))
        self.assertIsNone(payoff_fit("embrace", {}, None, close))
        self.assertEqual(payoff_fit("emotion", f, True, close), payoff_fit("emotion", f, True, wide))

    def test_boundaries(self):
        for cuts in ([2., .7, 1., 2.], [1., 3., 2., .8, 2.5, 3.], [2.5] * 8):
            for i in range(1, len(cuts) - 1):
                for hook in (0., sum(cuts[:i]), sum(cuts[:i + 1]) - .01):
                    out = story.continuous_payoff(cuts, i, 4., .7, hook)
                    self.assertEqual(len(out), len(cuts))
                    self.assertEqual((out[0], out[-1]), (cuts[0], cuts[-1]))
                    self.assertAlmostEqual(sum(out), sum(cuts))
                    self.assertGreaterEqual(min(out), .7)
                    self.assertLessEqual(max(out), 4.)
                    self.assertGreaterEqual(out[i], cuts[i])
