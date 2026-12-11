"""Unit tests for btklib.xray_tomography."""

from __future__ import annotations

import math
import unittest

from btklib.image_backend import load_backend
from btklib.xray_tomography import backproject_shadow_map, multi_angle_projections


class XrayTomographyTests(unittest.TestCase):
    def test_backprojection_localizes_off_center_anomalous_shadow(self) -> None:
        Image = load_backend().Image
        w, h = 40, 40
        ref_img = Image.new("RGBA", (w, h), (0, 0, 0, 255))
        obs_img = Image.new("RGBA", (w, h), (0, 0, 0, 255))

        # Place an anomalous bright block around (30, 10)
        for y in range(8, 13):
            for x in range(28, 33):
                obs_img.putpixel((x, y), (255, 255, 255, 255))

        ref_p = multi_angle_projections(ref_img, angles_deg=(0.0, 45.0, 90.0, 135.0), bins=32)
        obs_p = multi_angle_projections(obs_img, angles_deg=(0.0, 45.0, 90.0, 135.0), bins=32)
        res = backproject_shadow_map(ref_p, obs_p)

        px, py = res["peak_xy"]
        self.assertGreater(res["max_shadow"], 0.0)
        self.assertLessEqual(abs(px - 30), 2)
        self.assertLessEqual(abs(py - 10), 2)

    def test_identical_images_produce_zero_shadow(self) -> None:
        Image = load_backend().Image
        img = Image.new("RGBA", (16, 16), (40, 40, 40, 255))
        p = multi_angle_projections(img, bins=16)
        res = backproject_shadow_map(p, p)
        self.assertEqual(res["max_shadow"], 0.0)
        self.assertEqual(res["mean_shadow"], 0.0)
        self.assertIsNone(res["peak_xy"])
        self.assertEqual(res["sampled_points"], 256)

    def test_invalid_inputs_rejected(self) -> None:
        Image = load_backend().Image
        img = Image.new("RGBA", (16, 16), (0, 0, 0, 255))
        with self.assertRaises(ValueError):
            multi_angle_projections(img, angles_deg=[])
        with self.assertRaises(ValueError):
            multi_angle_projections(img, angles_deg=[math.nan])
        with self.assertRaises(ValueError):
            multi_angle_projections(img, bins=2)
        with self.assertRaises(ValueError):
            backproject_shadow_map(
                multi_angle_projections(img, angles_deg=[0]),
                multi_angle_projections(img, angles_deg=[90]),
            )
        with self.assertRaisesRegex(ValueError, "distinct"):
            multi_angle_projections(img, angles_deg=[0, 180])

    def test_different_image_dimensions_are_not_a_zero_difference(self) -> None:
        Image = load_backend().Image
        a = multi_angle_projections(Image.new("RGBA", (16, 16), (0, 0, 0, 255)))
        b = multi_angle_projections(Image.new("RGBA", (32, 16), (0, 0, 0, 255)))
        with self.assertRaisesRegex(ValueError, "dimensions"):
            backproject_shadow_map(a, b)

    def test_empty_bins_differ_from_observed_black(self) -> None:
        Image = load_backend().Image
        p = multi_angle_projections(Image.new("RGBA", (1, 1), (0, 0, 0, 255)),
                                    angles_deg=[0], bins=4)
        self.assertEqual(p["projections"][0], [None, None, 0.0, None])
        self.assertIsNone(backproject_shadow_map(p, p)["peak_xy"])
        missing = {"size": p["size"], "projections": {0: [None, None, None, None]}}
        with self.assertRaisesRegex(ValueError, "mask"):
            backproject_shadow_map(p, missing)
        with self.assertRaisesRegex(ValueError, "no observations"):
            backproject_shadow_map(missing, missing)
        wrong_bin = {"size": p["size"], "projections": {0: [0.0, None, None, None]}}
        with self.assertRaisesRegex(ValueError, "sampled pixel"):
            backproject_shadow_map(wrong_bin, wrong_bin)

    def test_invalid_evidence_and_coarse_grid(self) -> None:
        Image = load_backend().Image
        p = multi_angle_projections(Image.new("RGBA", (5, 3), (0, 0, 0, 255)),
                                    angles_deg=[0], bins=4)
        for invalid in (math.nan, math.inf, -0.1, 1.1, True):
            bad = {"size": p["size"], "projections": {0: [
                invalid if value is not None else None for value in p["projections"][0]
            ]}}
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                backproject_shadow_map(bad, bad)
        with self.assertRaisesRegex(ValueError, "requires size"):
            backproject_shadow_map(p["projections"], p)
        result = backproject_shadow_map(p, p, grid_step=2)
        self.assertEqual(result["sampled_points"], 6)
        self.assertEqual(result["grid_step"], 2)
        self.assertIsNone(result["peak_xy"])


if __name__ == "__main__":
    unittest.main()
