"""Synthetic timing and theme routing. No reference media required."""
import unittest

from carlecool import direction


class Gathering(unittest.TestCase):
    def setUp(self):
        self.plan = direction.reel_plan("the_blaze", "summer_gathering", [], "test")
        self.grid = [i / 2 for i in range(41)]

    def test_theme_scope(self):
        self.assertEqual(direction.validate("the_blaze"), [])
        self.assertTrue(self.plan["look"]["group_interlude"])
        self.assertTrue(any("backlight" in s for s in self.plan["wanted"]))
        for theme in ("family_homecoming", "mediterranean", None):
            other = direction.reel_plan("the_blaze", theme, [], "test")
            self.assertNotIn("group_interlude", other["look"])
            self.assertFalse(set(self.plan["wanted"]) & set(other["wanted"]))

    def test_two_beats_and_unchanged_landing(self):
        cuts = [2.5] * 8
        for slot in (4, None):
            result = direction.group_interlude(cuts, self.plan["cut"], self.grid, slot, 5.)
            self.assertEqual(result, [2.5, 4.5, 1.5, 1.5] + cuts[4:])
            self.assertEqual(cuts, [2.5] * 8)

    def test_preserve_extended_payoff(self):
        cuts = [2.5, 2.5, 2.5, 1., 4., 2.5, 2.5, 2.5]
        out = direction.group_interlude(cuts, self.plan["cut"], self.grid, 4, 4.)
        self.assertGreater(out[1], cuts[1])
        self.assertEqual(out[4:], cuts[4:])
        self.assertEqual(sum(out), sum(cuts))
        for i in (2, 3):
            self.assertIn(sum(out[:i]), self.grid)

    def test_skip_when_constrained(self):
        cuts = [2.5] * 8
        for slot, grid, cap in ((3, self.grid, 5.), (4, [], 5.), (4, self.grid, 2.5),
                                (7, self.grid, 5.), (4, [6., 6.1], 5.)):
            self.assertEqual(direction.group_interlude(cuts, self.plan["cut"], grid, slot, cap), cuts)
