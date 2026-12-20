"""Temporary HTML block hide, restore, overlap and duplicate-text observations."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

import btk
from btklib.block_hide import SCHEMA, annotate, overlay_source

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
