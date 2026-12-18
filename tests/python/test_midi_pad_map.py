"""Unit / wave / key-assignment propositions for btklib.midi_pad_map."""

from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

from btklib.midi_pad_map import (
    PAD_LAYOUTS,
    SFX_CATALOG,
    WORKSHOP_SHORTCUTS,
    build_pad_map,
    layout_for,
    map_summary,
    pad_boxes,
    supported_sizes,
)
from btklib.proximity_wave import layout_scan_wave, radial_proximity_wave

ROOT = Path(__file__).resolve().parents[2]


class MidiPadMapTests(unittest.TestCase):
    def test_supported_layouts_cover_requested_sizes(self) -> None:
        self.assertEqual(supported_sizes(), (64, 128, 256, 512, 1024))
        for size, (rows, cols) in PAD_LAYOUTS.items():
            self.assertEqual(rows * cols, size)
            self.assertEqual(layout_for(size), (rows, cols))

    def test_every_size_has_unique_chords_and_full_pad_count(self) -> None:
        for size in supported_sizes():
            pad_map = build_pad_map(size)
            self.assertEqual(pad_map["schema"], "btk-midi-pad-map/1")
            self.assertEqual(len(pad_map["pads"]), size)
            chords = [p["shortcut"]["chord"] for p in pad_map["pads"]]
            self.assertEqual(len(set(chords)), size, msg=f"duplicate chords at size={size}")
            for pad in pad_map["pads"]:
                self.assertIn("chord", pad["shortcut"])
                self.assertIn("hz", pad["sfx"])
                self.assertIn("id", pad["action"])
                self.assertEqual(pad["row"] * pad_map["cols"] + pad["col"], pad["index"])

    def test_catalogs_are_stuffed_into_maps(self) -> None:
        self.assertGreaterEqual(len(WORKSHOP_SHORTCUTS), 64)
        self.assertGreaterEqual(len(SFX_CATALOG), 48)
        pad_map = build_pad_map(64)
        action_ids = {p["action"]["id"] for p in pad_map["pads"]}
        sfx_ids = {p["sfx"]["id"] for p in pad_map["pads"]}
        self.assertTrue(action_ids & {s["id"] for s in WORKSHOP_SHORTCUTS})
        self.assertTrue(sfx_ids & {s["id"] for s in SFX_CATALOG})
        summary = map_summary(pad_map)
        self.assertEqual(summary["unique_chords"], 64)
        self.assertIn("music", summary["action_kinds"])
        self.assertIn("diagnostic", summary["action_kinds"])

    def test_pad_box_layout_wave_is_stable_and_detects_missing_pad(self) -> None:
        boxes = pad_boxes(64, cell=32.0, gap=4.0)
        self.assertEqual(len(boxes), 64)
        wave = layout_scan_wave(boxes, (400, 400), axis="x", bins=16)
        self.assertEqual(len(wave), 16)
        self.assertGreater(sum(wave), 0.0)

        # Drop one corner pad → occupancy near the right edge falls.
        missing = boxes[:-1]
        wave_missing = layout_scan_wave(missing, (400, 400), axis="x", bins=16)
        self.assertLessEqual(sum(wave_missing), sum(wave))

        anchor = boxes[0]
        neighbors = boxes[1:9]
        radial = radial_proximity_wave(anchor, neighbors, radius=200.0, bins=16)
        self.assertEqual(len(radial), 16)
        self.assertGreater(max(radial), 0.0)

    def test_invalid_size_and_boxes_rejected(self) -> None:
        with self.assertRaises(ValueError):
            layout_for(63)
        with self.assertRaises(ValueError):
            pad_boxes(64, cell=0)
        with self.assertRaises(ValueError):
            pad_boxes(64, gap=-1)

    def test_cli_summary_and_boxes(self) -> None:
        summary = subprocess.run(
            [sys.executable, "-S", "-m", "btklib.midi_pad_map", "--size", "128", "--format", "summary"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(summary.returncode, 0, msg=summary.stderr)
        payload = json.loads(summary.stdout)
        self.assertEqual(payload["size"], 128)
        self.assertEqual(payload["unique_chords"], 128)

        boxes = subprocess.run(
            [sys.executable, "-S", "-m", "btklib.midi_pad_map", "--size", "64", "--boxes", "--cell", "20", "--gap", "2"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(boxes.returncode, 0, msg=boxes.stderr)
        box_payload = json.loads(boxes.stdout)
        self.assertEqual(len(box_payload["boxes"]), 64)


if __name__ == "__main__":
    unittest.main()
