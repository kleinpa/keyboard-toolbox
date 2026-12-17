"""Tests for laying keys out and converting layouts."""

import unittest

import shapely.geometry

from kbtb.keyboard_pb2 import Keyboard, Position
from kbtb.kle import keyboard_to_kle, kle_to_keyboard
from kbtb.layout import grid, mirror_keys, pose_closest_point, project_to_outline, rotate_keys
from kbtb.plate import generate_plate


class LayoutTest(unittest.TestCase):
    def test_mirrored_keys_are_symmetric_with_the_gap_asked_for(self):
        half = rotate_keys([grid(x, 0) for x in range(3)], angle=30)
        keys = list(mirror_keys(half, middle_space=20))
        self.assertEqual(len(keys), 6)
        for left, right in zip(keys, reversed(keys)):
            self.assertAlmostEqual(left.pose.x, -right.pose.x)
            self.assertAlmostEqual(left.pose.y, right.pose.y)
            self.assertAlmostEqual(left.pose.r, -right.pose.r)
        self.assertEqual({round(abs(key.pose.r)) for key in keys}, {15})  # half the angle each
        self.assertGreater(keys[3].pose.x, 10)

    def test_arc_keys_fan_out_evenly(self):
        keys = [grid(x, arc_radius=90) for x in range(3)]
        self.assertAlmostEqual(keys[2].pose.r, 0)  # the arc's base column
        self.assertAlmostEqual(keys[0].pose.r, 2 * keys[1].pose.r)

    def test_poses_on_an_outline_run_along_it(self):
        square = shapely.geometry.LinearRing([(0, 0), (40, 0), (40, 40), (0, 40)])
        on = pose_closest_point(square, Position(x=10, y=3))
        self.assertEqual((round(on.x, 6), round(on.y, 6), round(on.r, 6)), (10, 0, 0))
        inside = project_to_outline(square, Position(x=10, y=3), offset=-2)
        self.assertAlmostEqual(inside.y, 2)


class KleTest(unittest.TestCase):
    KLE = [
        {"name": "test"},
        ["", {"w": 2}, ""],
        [{"w": 1.5}, "", "", {"x": 0.25}, ""],
        [{"r": 15, "rx": 4, "ry": 1, "x": 1}, "", {"h": 2}, ""],
    ]

    def test_round_trip_keeps_every_key(self):
        kb = kle_to_keyboard(self.KLE)
        again = kle_to_keyboard(keyboard_to_kle(kb))
        self.assertEqual(again.name, "test")
        self.assertEqual(len(kb.keys), 7)
        self.assertEqual(len(again.keys), len(kb.keys))
        # KLE has no origin, so compare places relative to the first key.
        for key, copy in zip(kb.keys, again.keys):
            self.assertAlmostEqual(key.pose.x - kb.keys[0].pose.x, copy.pose.x - again.keys[0].pose.x, places=4)
            self.assertAlmostEqual(key.pose.y - kb.keys[0].pose.y, copy.pose.y - again.keys[0].pose.y, places=4)
            self.assertAlmostEqual(key.pose.r, copy.pose.r, places=4)
            self.assertEqual((key.unit_width, key.unit_height), (copy.unit_width, copy.unit_height))

    def test_long_keys_get_stabilizers(self):
        kb = kle_to_keyboard(self.KLE)
        self.assertEqual([key.stabilizer.size for key in kb.keys if key.HasField("stabilizer")], [2, 2])


class PlateTest(unittest.TestCase):
    def test_plate_has_a_hole_per_switch_or_per_screw(self):
        kb = kle_to_keyboard([["", "", ""]], controller=Keyboard.CONTROLLER_RP2040)
        kb.hole_positions.add(x=kb.keys[0].pose.x + 9.525, y=kb.keys[0].pose.y)
        self.assertEqual(len(generate_plate(kb, cutouts=True).interiors), 3)
        self.assertEqual(len(generate_plate(kb, cutouts=False, mounting_holes=True).interiors), 1)


if __name__ == "__main__":
    unittest.main()
