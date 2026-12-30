"""Unit tests for btklib.magsafe_probe pure judge (#513)."""
from __future__ import annotations

import math
import unittest

from btklib import magsafe_probe


def _good_record(profile: str = "mobile") -> dict:
    return {
        "schema": magsafe_probe.SCHEMA,
        "profile": profile,
        "inside_release": {"state": "snapped", "offset_mm": 0.2, "angle_deg": -0.8},
        "outside_release": {"state": "outside"},
        "mobile": {"overflow_px": 0.0, "scroll_delta_px": 0.0, "label_overlaps": 0},
        "reduced_motion": {"animation_suppressed": True, "raf_scheduled": 0},
        "lifecycle": {"console_errors": 0, "listener_delta": 0, "pending_raf": 0},
        "screenshot_path": "/tmp/magsafe-mobile.png",
        "state_log": [{"step": "after_drag", "state": "snapped"}],
    }


class MagsafeProbeJudgeTests(unittest.TestCase):
    def test_accepts_passing_desktop_and_mobile_records(self):
        for profile in ("desktop", "mobile"):
            verdict = magsafe_probe.judge(_good_record(profile))
            self.assertTrue(verdict["passed"])
            self.assertEqual(verdict["profile"], profile)
            self.assertEqual(verdict["evidence"], {})

    def test_rejects_failures_and_preserves_evidence(self):
        rec = _good_record("mobile")
        rec["inside_release"] = {"state": "capturing", "offset_mm": 2.0, "angle_deg": 5.0}
        rec["outside_release"] = {"state": "snapped"}
        rec["mobile"] = {"overflow_px": 4.0, "scroll_delta_px": 12.0, "label_overlaps": 1}
        rec["reduced_motion"] = {"animation_suppressed": False, "raf_scheduled": 3}
        rec["lifecycle"] = {"console_errors": 1, "listener_delta": 2, "pending_raf": 1}

        verdict = magsafe_probe.judge(rec)
        self.assertFalse(verdict["passed"])
        for check in verdict["checks"]:
            self.assertFalse(check["passed"], msg=f"expected failure for {check['name']}")
        self.assertEqual(verdict["evidence"]["screenshot_path"], "/tmp/magsafe-mobile.png")
        self.assertTrue(verdict["evidence"]["state_log"])

    def test_threshold_boundaries(self):
        rec = _good_record("desktop")
        rec["inside_release"] = {"state": "snapped", "offset_mm": 0.5, "angle_deg": -1.5}
        self.assertTrue(magsafe_probe.judge(rec)["passed"])

        rec["inside_release"] = {"state": "snapped", "offset_mm": 0.501, "angle_deg": 0.0}
        self.assertFalse(magsafe_probe.judge(rec)["passed"])

        rec["inside_release"] = {"state": "snapped", "offset_mm": 0.0, "angle_deg": 1.51}
        self.assertFalse(magsafe_probe.judge(rec)["passed"])

    def test_rejects_bad_schema_and_non_finite_thresholds(self):
        with self.assertRaises(ValueError):
            magsafe_probe.judge({"schema": "other/1"})
        with self.assertRaises(ValueError):
            magsafe_probe.judge(_good_record(), max_snap_radius_mm=math.nan)
        with self.assertRaises(ValueError):
            magsafe_probe.judge(_good_record(), max_snap_angle_deg=-1.0)


if __name__ == "__main__":
    unittest.main()
