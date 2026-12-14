"""Synthetic beat grids for Mandler's Ride world."""
import unittest

from carlecool import direction


class RideMontage(unittest.TestCase):
    def setUp(self):
        self.plan = direction.reel_plan("anthony_mandler", "ranch_rodeo", [], "test")
        self.grid = [i / 2 for i in range(40)]
        self.bars = list(range(2, 20, 2))

    def test_scoped_to_ride(self):
        self.assertEqual(self.plan["bildwelt"], "ride")
        self.assertTrue(self.plan["look"]["burst_to_hold"])
        self.assertFalse(self.plan["look"]["light_leaks"])
        for theme in ("classic_tennis", "california_skate"):
            other = direction.reel_plan("anthony_mandler", theme, [], "test")
            self.assertNotIn("burst_to_hold", other["look"])
            self.assertNotIn("film_gate_share", other["look"])

    def test_one_burst_at_hook(self):
        original = [2.] * 10
        result = direction.burst_to_hold(original, self.plan["cut"], self.grid, self.bars, 12., 5.)
        self.assertEqual(result, [2.] * 5 + [1., 1., 4., 2., 2.])
        self.assertEqual(original, [2.] * 10)
        self.assertEqual(sum(result), sum(original))

    def test_skip_without_room_or_grid(self):
        for beats, bars, available in (([], self.bars, 5.), (self.grid, [], 5.),
                                       (self.grid, self.bars, 3.), ([11.5], [12.], 5.)):
            original = [2.] * 10
            self.assertEqual(direction.burst_to_hold(
                original, self.plan["cut"], beats, bars, 12., available), original)

    def test_no_hook_and_short_plan(self):
        for count in (4, 8):
            result = direction.burst_to_hold([2.] * count, self.plan["cut"], self.grid, self.bars, 0., 5.)
            self.assertEqual(result, [2.] * 4 if count == 4 else [2., 2., 2., 1., 1., 4., 2., 2.])
