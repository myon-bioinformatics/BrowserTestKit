"""Unit tests for btklib.proximity_wave."""

from __future__ import annotations

import math
import unittest

from btklib.proximity_wave import layout_scan_wave, radial_proximity_wave, wave_gate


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

    def test_wave_gate_skips_unchanged_and_triggers_on_sensory_face_drift(self) -> None:
        face = {"x": 100, "y": 100, "width": 176, "height": 176}
        pupil_l = {"x": 150, "y": 150, "width": 14, "height": 14}
        pupil_r = {"x": 214, "y": 150, "width": 14, "height": 14}
        btn_play = {"x": 120, "y": 300, "width": 120, "height": 32}

        ref_prox = radial_proximity_wave(face, [pupil_l, pupil_r, btn_play], radius=240.0, bins=32)
        gate_same = wave_gate(ref_prox, ref_prox, max_l2_eps=0.15)
        self.assertFalse(gate_same["capture"])
        self.assertEqual(gate_same["l2_distance"], 0.0)

        # Missing control button triggers screenshot capture
        obs_missing = radial_proximity_wave(face, [pupil_l, pupil_r], radius=240.0, bins=32)
        gate_missing = wave_gate(ref_prox, obs_missing, max_l2_eps=0.15)
        self.assertTrue(gate_missing["capture"])
        self.assertGreater(gate_missing["l2_distance"], 0.15)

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
        with self.assertRaises(ValueError):
            wave_gate([0.1, 0.2], [0.1], max_l2_eps=0.1)
        with self.assertRaises(ValueError):
            wave_gate([0.1, 0.2], [0.1, 0.2], max_l2_eps=-0.1)


if __name__ == "__main__":
    unittest.main()
