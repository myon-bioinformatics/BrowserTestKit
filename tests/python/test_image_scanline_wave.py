"""Unit tests for btklib.image_diff.scanline_wave."""

from __future__ import annotations

import unittest

from btklib.image_backend import load_backend
from btklib.image_diff import scanline_wave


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

    def test_invalid_inputs_rejected(self) -> None:
        Image = load_backend().Image
        img = Image.new("RGBA", (8, 4), (0, 0, 0, 255))
        with self.assertRaises(ValueError):
            scanline_wave(img, axis="z")
        with self.assertRaises(ValueError):
            scanline_wave(img, axis="x", index=4)
        with self.assertRaises(ValueError):
            scanline_wave(img, axis="y", index=True)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
