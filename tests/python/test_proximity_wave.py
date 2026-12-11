"""Unit tests for btklib.proximity_wave."""

from __future__ import annotations

import math
import unittest

from btklib.proximity_wave import layout_scan_wave, radial_proximity_wave


class ProximityWaveTests(unittest.TestCase):
    def test_missing_or_moved_neighbor_changes_radial_wave(self) -> None:
        anchor = {"x": 200, "y": 200, "width": 80, "height": 36}
        btn_right = {"x": 310, "y": 202, "width": 70, "height": 32}
        btn_below = {"x": 205, "y": 270, "width": 70, "height": 32}

        baseline = radial_proximity_wave(anchor, [btn_right, btn_below], radius=240.0, bins=32)
        self.assertEqual(len(baseline), 32)
        self.assertGreater(max(baseline), 0.0)

        # Missing btn_right -> wave energy drops around bin 0 (0 rad)
        missing = radial_proximity_wave(anchor, [btn_below], radius=240.0, bins=32)
        self.assertLess(missing[0], baseline[0])

        # Moved btn_right to left side -> peak shifts toward pi (bin 16)
        btn_left = {"x": 90, "y": 202, "width": 70, "height": 32}
        moved = radial_proximity_wave(anchor, [btn_left, btn_below], radius=240.0, bins=32)
        self.assertGreater(moved[16], baseline[16])

    def test_layout_scan_wave_tracks_horizontal_and_vertical_occupancy(self) -> None:
        boxes = [
            {"x": 20, "y": 20, "width": 160, "height": 40},
            {"x": 20, "y": 100, "width": 360, "height": 80},
        ]
        wx = layout_scan_wave(boxes, (400, 200), axis="x", bins=16)
        wy = layout_scan_wave(boxes, (400, 200), axis="y", bins=16)
        self.assertEqual(len(wx), 16)
        self.assertEqual(len(wy), 16)
        self.assertGreater(wx[1], wx[14])
        self.assertGreater(wy[10], wy[5])

    def test_invalid_inputs_rejected(self) -> None:
        anchor = {"x": 0, "y": 0, "width": 10, "height": 10}
        with self.assertRaises(ValueError):
            radial_proximity_wave({"x": 0, "y": 0, "width": 0, "height": 10}, [])
        with self.assertRaises(ValueError):
            radial_proximity_wave(anchor, [], radius=-1.0)
        with self.assertRaises(ValueError):
            radial_proximity_wave(anchor, [], bins=True)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            radial_proximity_wave(anchor, [{"x": math.nan, "y": 0, "width": 10, "height": 10}])
        with self.assertRaises(ValueError):
            layout_scan_wave([], (800, 600), axis="z")


if __name__ == "__main__":
    unittest.main()
