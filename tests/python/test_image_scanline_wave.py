"""Unit tests for btklib.image_diff.scanline_wave."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from btklib.image_backend import load_backend
from btklib.image_diff import LumaWave, region_projection_waves, scanline_wave
from btklib.xray_tomography import multi_angle_projections


class ImageScanlineWaveTests(unittest.TestCase):
    def test_scanline_wave_detects_peak_shift_and_blur(self) -> None:
        Image = load_backend().Image
        img_a = Image.new("RGBA", (16, 8), (0, 0, 0, 255))
        img_b = Image.new("RGBA", (16, 8), (0, 0, 0, 255))
        for y in range(8):
            img_a.putpixel((4, y), (255, 255, 255, 255))
            img_b.putpixel((9, y), (255, 255, 255, 255))

        wave_a = scanline_wave(img_a, axis="x")
        wave_b = scanline_wave(img_b, axis="x")
        self.assertEqual(len(wave_a), 16)
        self.assertAlmostEqual(wave_a[4], 1.0, places=6)
        self.assertAlmostEqual(wave_a[0], 0.0, places=6)
        self.assertAlmostEqual(wave_b[9], 1.0, places=6)

        col_wave = scanline_wave(img_a, axis="y", index=4)
        self.assertEqual(len(col_wave), 8)
        self.assertTrue(all(abs(v - 1.0) < 1e-6 for v in col_wave))

    def test_region_projection_waves_captures_off_center_changes_and_rebins(self) -> None:
        Image = load_backend().Image
        img_a = Image.new("RGBA", (32, 16), (0, 0, 0, 255))
        img_b = Image.new("RGBA", (32, 16), (0, 0, 0, 255))
        # Off-center patch in top-right quadrant (invisible to center scanlines)
        for y in range(1, 4):
            for x in range(24, 30):
                img_b.putpixel((x, y), (255, 255, 255, 255))

        proj_a = region_projection_waves(img_a, bins=8)
        proj_b = region_projection_waves(img_b, bins=8)
        self.assertEqual(len(proj_a["x"]), 8)
        self.assertEqual(len(proj_a["y"]), 8)
        self.assertEqual(proj_a["x"], [0.0] * 8)
        self.assertGreater(proj_b["x"][6], 0.0)
        self.assertGreater(proj_b["y"][1], 0.0)

        clipped = region_projection_waves(img_b, clip=(24, 1, 6, 3), bins=None)
        self.assertEqual(len(clipped["x"]), 6)
        self.assertEqual(len(clipped["y"]), 3)
        self.assertTrue(all(abs(v - 1.0) < 1e-6 for v in clipped["x"]))

    def test_shared_luma_wave_reuses_one_snapshot_without_resampling(self) -> None:
        Image = load_backend().Image
        image = Image.new("RGBA", (3, 2), (0, 0, 0, 255))
        for xy, rgba in (((0, 0), (255, 0, 0, 255)), ((1, 0), (0, 255, 0, 0)),
                         ((2, 0), (0, 0, 255, 255)), ((0, 1), (23, 51, 199, 128)),
                         ((1, 1), (255, 255, 255, 255))):
            image.putpixel(xy, rgba)
        from btklib import image_diff
        with patch.object(image_diff, "_rgb_luma", wraps=image_diff._rgb_luma) as sample:
            expected = (scanline_wave(image, index=0), scanline_wave(image, axis="y", index=1),
                        region_projection_waves(image, bins=7),
                        region_projection_waves(image, clip=(1, 0, 2, 2), bins=None),
                        multi_angle_projections(image, bins=8))
            self.assertEqual(sample.call_count, 21)
            self.assertEqual(expected[0], [0.2126, 0.7152, 0.0722])
            self.assertEqual(expected[3], {"x": [0.8576, 0.0361], "y": [0.3937, 0.5]})
            sample.reset_mock()
            wave = LumaWave(image)
            self.assertEqual(wave.size, (3, 2))
            self.assertEqual(sample.call_count, 6)
            image.putpixel((0, 0), (0, 0, 0, 255))
            actual = (scanline_wave(wave, index=0), scanline_wave(wave, axis="y", index=1),
                      region_projection_waves(wave, bins=7),
                      region_projection_waves(wave, clip=(1, 0, 2, 2), bins=None),
                      multi_angle_projections(wave, bins=8))
            self.assertEqual(sample.call_count, 6)
        self.assertEqual(actual, expected)
        self.assertNotEqual(scanline_wave(image, index=0), expected[0])

    def test_single_scanline_and_crop_do_not_compute_full_luma_wave(self) -> None:
        from btklib import image_diff
        image = load_backend().Image.new("RGBA", (8, 4), (0, 0, 0, 255))
        with patch.object(image_diff, "_rgb_luma", wraps=image_diff._rgb_luma) as sample:
            scanline_wave(image, axis="y")
            self.assertEqual(sample.call_count, 4)
            sample.reset_mock()
            region_projection_waves(image, clip=(2, 1, 3, 2))
            self.assertEqual(sample.call_count, 6)

    def test_wave_rejects_invalid_image_dimensions_and_rgba_length(self) -> None:
        from types import SimpleNamespace
        for size, raw in (((0, 1), b""), ((True, 1), b"1234"),
                          ((1, 1), b"123"), ((1, 1), b"12345")):
            image = SimpleNamespace(mode="RGBA", size=size, tobytes=lambda: raw)
            with self.subTest(size=size, raw=raw), self.assertRaises(ValueError):
                LumaWave(image)

    def test_invalid_inputs_rejected(self) -> None:
        Image = load_backend().Image
        img = Image.new("RGBA", (8, 4), (0, 0, 0, 255))
        with self.assertRaises(ValueError):
            scanline_wave(img, axis="z")
        with self.assertRaises(ValueError):
            scanline_wave(img, axis="x", index=4)
        with self.assertRaises(ValueError):
            scanline_wave(img, axis="y", index=True)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            region_projection_waves(img, clip=(0, 0, 10, 2))
        with self.assertRaises(ValueError):
            region_projection_waves(img, bins=1)


if __name__ == "__main__":
    unittest.main()
