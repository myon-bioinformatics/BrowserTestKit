"""Unit tests for pen-plotter stroke drawing in btklib.element_overlay."""

from __future__ import annotations

import math
import unittest
from xml.etree import ElementTree

from btklib.element_overlay import check_mark, mark_to_strokes, pen_draw_svg


class PenPlotterTests(unittest.TestCase):
    def test_mark_to_strokes_covers_all_mark_shapes(self) -> None:
        box = {"x": 40, "y": 50, "width": 100, "height": 40}
        for shape in ("rect", "ellipse", "triangle", "arrow"):
            mark = {**check_mark({"shape": shape, "pad": 4}), "box": box}
            strokes = mark_to_strokes(mark)
            self.assertGreaterEqual(len(strokes), 1)
            for stroke in strokes:
                self.assertGreaterEqual(len(stroke), 2)

    def test_pen_draw_svg_progress_pen_up_and_pen_tip(self) -> None:
        strokes = [
            [(10, 10), (110, 10)],
            [(10, 50), (110, 50)],
        ]
        empty_svg = pen_draw_svg(strokes, (200, 100), progress=0.0)
        root_empty = ElementTree.fromstring(empty_svg)
        self.assertEqual(len(root_empty), 0)

        mid_svg = pen_draw_svg(strokes, (200, 100), progress=0.75)
        root_mid = ElementTree.fromstring(mid_svg)
        tags_mid = [el.tag.split("}")[-1] for el in root_mid]
        self.assertIn("path", tags_mid)
        self.assertIn("line", tags_mid)    # pen-up travel between strokes
        self.assertIn("circle", tags_mid)  # active pen-tip marker

        full_svg = pen_draw_svg(strokes, (200, 100), progress=1.0)
        root_full = ElementTree.fromstring(full_svg)
        tags_full = [el.tag.split("}")[-1] for el in root_full]
        self.assertEqual(tags_full.count("path"), 2)
        self.assertNotIn("circle", tags_full)

    def test_handwriting_jitter_is_deterministic_with_seed(self) -> None:
        mark = {**check_mark({"shape": "rect"}), "box": {"x": 20, "y": 20, "width": 80, "height": 30}}
        strokes = mark_to_strokes(mark)
        svg1 = pen_draw_svg(strokes, (200, 100), jitter=1.5, seed=42)
        svg2 = pen_draw_svg(strokes, (200, 100), jitter=1.5, seed=42)
        svg3 = pen_draw_svg(strokes, (200, 100), jitter=1.5, seed=7)
        self.assertEqual(svg1, svg2)
        self.assertNotEqual(svg1, svg3)

    def test_invalid_inputs_rejected(self) -> None:
        with self.assertRaises(ValueError):
            pen_draw_svg([[(0, 0), (10, 10)]], (100, 100), progress=1.5)
        with self.assertRaises(ValueError):
            pen_draw_svg([[(0, 0), (10, 10)]], (100, 100), progress=math.nan)
        with self.assertRaises(ValueError):
            pen_draw_svg([[(0, 0), (10, 10)]], (100, 100), width=True)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            pen_draw_svg([[(0, 0)]], (100, 100))
        with self.assertRaises(ValueError):
            mark_to_strokes({"box": {"x": 0, "y": 0, "width": -5, "height": 10}})


if __name__ == "__main__":
    unittest.main()
