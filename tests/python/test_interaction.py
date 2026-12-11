import unittest

from btklib import interaction


class PointerDragTests(unittest.TestCase):
    def test_drag_points_and_check_record(self):
        box = {"x": 20.0, "y": 40.0, "width": 100.0, "height": 60.0}
        viewport = {"width": 400, "height": 300}
        pts = interaction.drag_points(box, viewport, 35, -15)
        self.assertEqual(pts["start"], {"x": 70, "y": 70})
        self.assertEqual(pts["end"], {"x": 105, "y": 55})
        record = interaction._drag_record(box, pts, 8, {"tag": "div", "self": True})
        ok, lines = interaction.check([record])
        self.assertTrue(ok)
        self.assertIn("drag mouse 70,70->105,55 steps=8", lines[0])

    def test_drag_points_rejects_out_of_viewport_or_nonfinite(self):
        box = {"x": 20.0, "y": 40.0, "width": 100.0, "height": 60.0}
        viewport = {"width": 400, "height": 300}
        with self.assertRaises(ValueError):
            interaction.drag_points(box, viewport, 500, 0)
        for bad in (float("nan"), float("inf"), True):
            with self.assertRaises(ValueError):
                interaction.drag_points(box, viewport, bad, 0)


if __name__ == "__main__":
    unittest.main()
