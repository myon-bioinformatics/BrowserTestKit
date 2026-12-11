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
        res = backproject_shadow_map(ref_p, obs_p, (w, h))

        px, py = res["peak_xy"]
        self.assertGreater(res["max_shadow"], 0.0)
        self.assertLessEqual(abs(px - 30), 2)
        self.assertLessEqual(abs(py - 10), 2)

    def test_identical_images_produce_zero_shadow(self) -> None:
        Image = load_backend().Image
        img = Image.new("RGBA", (16, 16), (40, 40, 40, 255))
        p = multi_angle_projections(img, bins=16)
        res = backproject_shadow_map(p, p, (16, 16))
        self.assertEqual(res["max_shadow"], 0.0)
        self.assertEqual(res["mean_shadow"], 0.0)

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
            backproject_shadow_map({0.0: [0.1, 0.2]}, {90.0: [0.1, 0.2]}, (16, 16))


if __name__ == "__main__":
    unittest.main()
