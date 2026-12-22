"""Temporary HTML block hide, restore, overlap and duplicate-text observations."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

import btk
from btklib.block_hide import SCHEMA, annotate, judge_display, overlay_source

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "fixtures" / "block_hide.html"


def _have_chrome() -> bool:
    try:
        btk.resolve_chromium()
        return True
    except FileNotFoundError:
        return False


def test_annotate_reports_overlap_duplicates_and_unset_zero_area():
    observation = {
        "blocks": [
            {"id": "a", "label": "cover", "visible": True, "hidden": False,
             "box": {"x": 0, "y": 0, "width": 40, "height": 20}, "text": "重複ナビ 保存"},
            {"id": "b", "label": "dup", "visible": True, "hidden": False,
             "box": {"x": 10, "y": 5, "width": 40, "height": 20}, "text": "重複ナビ 保存"},
            {"id": "c", "label": "empty", "visible": False, "hidden": False,
             "box": {"x": 0, "y": 0, "width": 0, "height": 10}, "text": ""},
        ],
        "controls": [{"id": "save", "hit": False, "blocker": "header"}],
    }
    result = annotate(observation)
    assert result["schema"] == SCHEMA
    assert result["overlaps"] and result["overlaps"][0]["ids"] == ["a", "b"]
    assert result["overlaps"][0]["iou"] is not None
    assert result["duplicates"] == [{"text": "重複ナビ 保存", "ids": ["a", "b"]}]
    assert result["covered_controls"][0]["id"] == "save"
    assert result["unset_boxes"] == [{"id": "c", "reason": "missing_or_zero_area"}]
    touch = annotate({
        "blocks": [
            {"id": "a", "label": "a", "visible": True, "hidden": False,
             "box": {"x": 0, "y": 0, "width": 10, "height": 10}, "text": "left-block"},
            {"id": "b", "label": "b", "visible": True, "hidden": False,
             "box": {"x": 10, "y": 0, "width": 10, "height": 10}, "text": "right-block"},
        ],
        "controls": [],
    })
    assert touch["overlaps"] == []


def test_cli_help_and_overlay_source():
    env = {"PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1"}
    done = subprocess.run([sys.executable, "-S", "-m", "btklib.block_hide", "--help"],
                          cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
    assert done.returncode == 0 and "usage" in done.stdout.lower()
    source = overlay_source()
    assert "data-btk-block-host" in source and "restoreAll" in source
    assert "hideSelector" in source and "addTag" in source and "markBoxes" in source
    missing = subprocess.run(
        [sys.executable, "-m", "btklib.block_hide", "check", str(FIXTURE)],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
    assert missing.returncode == 2 and "hide or add" in missing.stderr


@pytest.mark.browser
@pytest.mark.skipif(not _have_chrome(), reason="needs Chromium")
def test_scan_hides_cover_and_restores_save_hit():
    from btklib.block_hide import scan_page
    report = scan_page(str(FIXTURE), width=800, height=600)
    assert report["schema"] == SCHEMA
    baseline = report["baseline"]
    assert any(item["text"] == "重複ナビ 保存" and len(item["ids"]) >= 2 for item in baseline["duplicates"])
    assert any(item["id"] == "save" for item in baseline["covered_controls"])
    assert any(item["id"] == "save" for trial in report["trials"] for item in [{"id": cid} for cid in trial["controls_freed"]])
    cover = next(block for block in baseline["blocks"] if block["selector"] == "#cover")
    hidden_cover = next(trial for trial in report["trials"] if trial["id"] == cover["id"])
    assert "save" in hidden_cover["controls_freed"]
    assert all(trial["restored_hidden"] == [] for trial in report["trials"])
    assert not any(set(pair["ids"]) == {"b3", "b4"} or pair["iou"] == 1 for pair in baseline["overlaps"])


def test_judge_display_uses_tolerance_and_leaves_unset_ratios():
    measured = [
        {"selector": "#save", "present": True, "visible": True,
         "box": {"x": 40, "y": 48, "width": 96, "height": 32}},
        {"selector": "#gone", "present": False, "visible": False, "box": None},
    ]
    passed = judge_display(
        measured[:1],
        {"#save": {"x": 40.4, "y": 48, "width": 96, "height": 32}},
        tolerance=0.5,
    )
    assert passed["ok"] and passed["comparisons"][0]["max_edge_delta"] == pytest.approx(0.4)
    failed = judge_display(
        measured[:1],
        {"#save": {"x": 41, "y": 48, "width": 96, "height": 32}},
        tolerance=0.5,
    )
    assert not failed["ok"] and failed["failures"][0]["reason"] == "coordinate_mismatch"
    missing = judge_display(measured[1:], {"#gone": {"x": 0, "y": 0, "width": 10, "height": 10}})
    assert not missing["ok"]
    assert missing["comparisons"][0]["iou"] is None
    assert missing["comparisons"][0]["max_edge_delta"] is None
    assert missing["failures"][0]["reason"] == "missing_or_zero_area"
    touching = judge_display(
        [
            {"selector": "#a", "present": True, "visible": True, "box": {"x": 0, "y": 0, "width": 10, "height": 10}},
            {"selector": "#b", "present": True, "visible": True, "box": {"x": 10, "y": 0, "width": 10, "height": 10}},
        ],
        {
            "#a": {"x": 0, "y": 0, "width": 10, "height": 10},
            "#b": {"x": 10, "y": 0, "width": 10, "height": 10},
        },
    )
    assert touching["ok"] and touching["overlaps"] == []
    overlapped = judge_display(
        [
            {"selector": "#a", "present": True, "visible": True, "box": {"x": 0, "y": 0, "width": 20, "height": 10}},
            {"selector": "#b", "present": True, "visible": True, "box": {"x": 10, "y": 0, "width": 20, "height": 10}},
        ],
        {
            "#a": {"x": 0, "y": 0, "width": 20, "height": 10},
            "#b": {"x": 10, "y": 0, "width": 20, "height": 10},
        },
    )
    assert not overlapped["ok"] and overlapped["failures"][0]["reason"] == "overlap"
    allowed = judge_display(
        [
            {"selector": "#a", "present": True, "visible": True, "box": {"x": 0, "y": 0, "width": 20, "height": 10}},
            {"selector": "#b", "present": True, "visible": True, "box": {"x": 10, "y": 0, "width": 20, "height": 10}},
        ],
        {
            "#a": {"x": 0, "y": 0, "width": 20, "height": 10},
            "#b": {"x": 10, "y": 0, "width": 20, "height": 10},
        },
        allow_overlap=[("#a", "#b")],
    )
    assert allowed["ok"] and allowed["overlaps"][0]["allowed"] is True


@pytest.mark.browser
@pytest.mark.skipif(not _have_chrome(), reason="needs Chromium")
def test_check_hide_add_predicted_and_expected_coordinates():
    from btklib.block_hide import check_page

    kept = check_page(str(FIXTURE), hide=["#cover"], watch=["#save"], width=800, height=600)
    assert kept["ok"] and kept["coordinate_source"] == "predicted"
    assert kept["comparisons"][0]["selector"] == "#save"
    assert kept["comparisons"][0]["max_edge_delta"] <= kept["tolerance"]
    assert kept["overlaps"] == []
    assert any(mark["kind"] == "expected" for mark in kept["marks"])
    assert any(mark["kind"] == "measured" for mark in kept["marks"])
    assert kept["restored"]["ok"]

    covered = check_page(
        str(FIXTURE), add=["div"], add_box=["40,48,96,32"], watch=["#save"], width=800, height=600)
    assert not covered["ok"]
    assert any(item["reason"] == "overlap" for item in covered["failures"])
    assert covered["restored"]["ok"]
    added = next(row for row in covered["measured"] if row["selector"] == "#btk-added-1")
    assert added["present"] and added["visible"]

    allowed = check_page(
        str(FIXTURE), add=["div"], add_box=["40,48,96,32"], watch=["#save"],
        allow_overlap=[("#save", "#btk-added-1")], width=800, height=600)
    assert allowed["ok"]

    moved = check_page(str(FIXTURE), hide=["#lead"], watch=["#follow"], width=800, height=600)
    assert not moved["ok"]
    assert any(item["reason"] == "coordinate_mismatch" for item in moved["failures"])
    follow = next(row for row in moved["measured"] if row["selector"] == "#follow")
    baseline = next(row for row in moved["baseline"] if row["selector"] == "#follow")
    assert follow["box"]["y"] < baseline["box"]["y"]
    agreed = check_page(
        str(FIXTURE), hide=["#lead"], watch=["#follow"],
        expect={"#follow": follow["box"]}, width=800, height=600)
    assert agreed["ok"] and agreed["coordinate_source"] == "expected"
    assert agreed["restored"]["ok"]
