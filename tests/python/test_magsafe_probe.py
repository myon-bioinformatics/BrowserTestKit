"""Pure stdlib unit tests for btklib.magsafe_probe (#513)."""
from __future__ import annotations

import copy
import pytest

from btklib.magsafe_probe import SCHEMA, detect_overlaps, judge


def _passing_record() -> dict:
    return {
        "schema": SCHEMA,
        "url": "file:///tmp/magsafe.html",
        "profile": "mobile",
        "browser": "chromium",
        "capture_snap": {"state": "snapped", "r_mm": 0.0, "delta_theta_deg": 0.0},
        "outside_drop": {"state": "outside", "auto_snapped": False, "r_mm": 29.1},
        "hygiene": {"overflow_px": 0.0, "scroll_delta_y": 0.0, "label_overlaps": []},
        "reduced_motion": {"state": "snapped", "ripple_suppressed": True, "raf_frames": 0},
        "lifecycle": {
            "cycles": 3,
            "active_raf_after": 0,
            "listener_delta": 0,
            "console_errors": [],
            "page_errors": [],
        },
    }


def test_judge_passes_healthy_record():
    checks = judge(_passing_record())
    assert len(checks) == 5
    assert all(c["ok"] for c in checks)


@pytest.mark.parametrize(
    "mutator,expected_failed",
    [
        (lambda r: r["capture_snap"].update({"state": "capturing", "r_mm": 2.0}), "capture_zone_snap"),
        (lambda r: r["capture_snap"].update({"delta_theta_deg": 2.5}), "capture_zone_snap"),
        (lambda r: r["outside_drop"].update({"state": "snapped", "auto_snapped": True}), "outside_zone_no_snap"),
        (lambda r: r["hygiene"].update({"overflow_px": 12.0}), "mobile_drag_hygiene"),
        (lambda r: r["hygiene"].update({"scroll_delta_y": 14.0}), "mobile_drag_hygiene"),
        (lambda r: r["hygiene"].update({"label_overlaps": [{"a": "x", "b": "y", "intersection_area_px2": 20.0}]}), "mobile_drag_hygiene"),
        (lambda r: r["reduced_motion"].update({"ripple_suppressed": False}), "reduced_motion_suppressed"),
        (lambda r: r["reduced_motion"].update({"raf_frames": 8}), "reduced_motion_suppressed"),
        (lambda r: r["lifecycle"].update({"active_raf_after": 1}), "mount_unmount_no_leak"),
        (lambda r: r["lifecycle"].update({"listener_delta": 2}), "mount_unmount_no_leak"),
        (lambda r: r["lifecycle"].update({"console_errors": ["boom"]}), "mount_unmount_no_leak"),
    ],
)
def test_judge_flags_each_failure(mutator, expected_failed):
    rec = copy.deepcopy(_passing_record())
    mutator(rec)
    checks = {c["name"]: c for c in judge(rec)}
    assert checks[expected_failed]["ok"] is False


def test_judge_load_error():
    checks = judge({"load_error": "TimeoutError: page hung"})
    assert len(checks) == 1 and checks[0]["name"] == "load" and checks[0]["ok"] is False


def test_detect_overlaps_treats_edge_contact_as_zero_area():
    rects = [
        {"id": "a", "left": 0, "top": 0, "right": 100, "bottom": 40},
        {"id": "b", "left": 100, "top": 0, "right": 200, "bottom": 40},
        {"id": "c", "left": 0, "top": 40, "right": 100, "bottom": 80},
    ]
    assert detect_overlaps(rects) == []

    overlapping = rects + [{"id": "d", "left": 80, "top": 20, "right": 120, "bottom": 60}]
    found = detect_overlaps(overlapping)
    assert len(found) == 3
    assert all(item["intersection_area_px2"] > 1.0 for item in found)
