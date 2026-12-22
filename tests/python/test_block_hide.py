"""Temporary HTML block hide, restore, overlap and duplicate-text observations."""
from __future__ import annotations

import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

import btk
from btklib.block_hide import SCHEMA, annotate, judge_display, overlay_source
from btklib.kagebunshin import worker_budget
from btklib.platform_adapter import rectangle_agreement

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


def test_judge_display_paint_layout_and_slack_boundary():
    box = {"x": 24, "y": 24, "width": 236, "height": 88}
    paint = judge_display(
        [{"selector": "#cover", "present": True, "visible": False, "box": box}],
        {"#cover": box},
        hidden={"#cover": "paint"},
    )
    assert paint["ok"] and paint["comparisons"][0]["max_edge_delta"] == 0
    stayed = judge_display(
        [{"selector": "#cover", "present": True, "visible": True, "box": box}],
        {"#cover": box},
        hidden={"#cover": "paint"},
    )
    assert not stayed["ok"] and stayed["failures"][0]["reason"] == "hidden_paint_still_visible"
    gone = judge_display(
        [{"selector": "#lead", "present": True, "visible": False,
          "box": {"x": 0, "y": 0, "width": 0, "height": 0}}],
        {},
        hidden={"#lead": "layout"},
    )
    assert gone["ok"] and gone["comparisons"][0]["iou"] is None
    boxed = judge_display(
        [{"selector": "#lead", "present": True, "visible": False, "box": box}],
        {},
        hidden={"#lead": "layout"},
    )
    assert not boxed["ok"] and boxed["failures"][0]["reason"] == "hidden_layout_still_boxed"
    touching = judge_display(
        [
            {"selector": "#a", "present": True, "visible": True, "box": {"x": 0, "y": 0, "width": 10.5, "height": 10}},
            {"selector": "#b", "present": True, "visible": True, "box": {"x": 10, "y": 0, "width": 10, "height": 10}},
        ],
        {
            "#a": {"x": 0, "y": 0, "width": 10.5, "height": 10},
            "#b": {"x": 10, "y": 0, "width": 10, "height": 10},
        },
        slack=0.5,
    )
    assert touching["ok"] and touching["overlaps"] == []
    crossed = judge_display(
        [
            {"selector": "#a", "present": True, "visible": True, "box": {"x": 0, "y": 0, "width": 10.6, "height": 10}},
            {"selector": "#b", "present": True, "visible": True, "box": {"x": 10, "y": 0, "width": 10, "height": 10}},
        ],
        {
            "#a": {"x": 0, "y": 0, "width": 10.6, "height": 10},
            "#b": {"x": 10, "y": 0, "width": 10, "height": 10},
        },
        slack=0.5,
    )
    assert not crossed["ok"] and crossed["failures"][0]["reason"] == "overlap"


def test_cli_rejects_bad_hide_tag():
    env = {"PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1"}
    bad = subprocess.run(
        [sys.executable, "-m", "btklib.block_hide", "check", str(FIXTURE), "--hide-tag", "DIV"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
    assert bad.returncode == 2 and "hide-tag" in bad.stderr


def _cli_check(*args):
    env = {"PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1"}
    return subprocess.run(
        [sys.executable, "-m", "btklib.block_hide", "check", str(FIXTURE), *args],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)


def _playwright_page(width, height):
    playwright = pytest.importorskip("playwright.sync_api")
    chrome = btk.resolve_chromium()["path"]
    runtime = playwright.sync_playwright().start()
    browser = runtime.chromium.launch(executable_path=chrome)
    page = browser.new_page(viewport={"width": width, "height": height})
    page.goto(FIXTURE.resolve().as_uri())
    return runtime, browser, page


def _close_playwright(runtime, browser):
    browser.close()
    runtime.stop()


def _box(page, selector):
    box = page.locator(selector).bounding_box()
    assert box is not None
    return {"x": box["x"], "y": box["y"], "width": box["width"], "height": box["height"]}


def _hit_id(page, selector):
    box = _box(page, selector)
    return page.evaluate(
        """([x, y]) => {
            const hit = document.elementFromPoint(x, y);
            if (!hit) return null;
            return hit.id || (hit.closest('[id]') && hit.closest('[id]').id) || hit.tagName.toLowerCase();
        }""",
        [box["x"] + box["width"] / 2, box["y"] + box["height"] / 2],
    )


CHECK_CASES = (
    {"name": "hide-cover", "kwargs": {"hide": ["#cover"], "watch": ["#save"]}, "ok": True, "reasons": []},
    {"name": "add-overlap", "kwargs": {"add": ["div"], "add_box": ["40,48,96,32"], "watch": ["#save"]},
     "ok": False, "reasons": ["overlap"]},
    {"name": "reflow-predicted", "kwargs": {"hide": ["#lead"], "watch": ["#follow"]},
     "ok": False, "reasons": ["coordinate_mismatch"]},
    {"name": "paint-cover", "kwargs": {"hide": ["#cover"], "watch": ["#cover"], "mode": "paint"},
     "ok": True, "reasons": []},
    {"name": "hide-tag-header", "kwargs": {"hide_tag": ["header"], "watch": ["#save"]},
     "ok": True, "reasons": []},
)


def _run_check_case(case):
    from btklib.block_hide import check_page
    report = check_page(str(FIXTURE), width=800, height=600, **case["kwargs"])
    return {
        "name": case["name"],
        "ok": report["ok"],
        "reasons": sorted({item["reason"] for item in report["failures"]}),
        "restored": report["restored"]["ok"],
        "source": report["coordinate_source"],
    }


@pytest.mark.browser
@pytest.mark.skipif(not _have_chrome(), reason="needs Chromium")
def test_playwright_boxes_hits_and_restore_match_the_check():
    from btklib.block_hide import add_tag, hide_selector, mark_boxes, measure, restore, run_page

    runtime, browser, page = _playwright_page(800, 600)
    try:
        save = _box(page, "#save")
        cover = _box(page, "#cover")
        assert _hit_id(page, "#save") == "cover"
        page.locator("#cover").evaluate("el => el.style.setProperty('display', 'none', 'important')")
        assert _hit_id(page, "#save") == "save"
        page.locator("#cover").evaluate("el => { el.style.removeProperty('display'); el.style.setProperty('visibility', 'hidden', 'important'); }")
        painted = _box(page, "#cover")
        assert rectangle_agreement(cover, painted)["max_edge_delta"] <= 0.5
        assert _hit_id(page, "#save") == "save"
    finally:
        _close_playwright(runtime, browser)

    def session(client, proc, url, resolved):
        before = {row["selector"]: row for row in measure(client, ["#save", "#cover", "#follow"])}
        assert rectangle_agreement(save, before["#save"]["box"])["max_edge_delta"] <= 0.5
        assert rectangle_agreement(cover, before["#cover"]["box"])["max_edge_delta"] <= 0.5
        hide_selector(client, "#cover", mode="layout")
        hidden = measure(client, ["#cover", "#save"])
        assert hidden[0]["visible"] is False
        mark_boxes(client, [
            {"selector": "#save", "kind": "expected", "box": before["#save"]["box"]},
            {"selector": "#save", "kind": "measured", "box": hidden[1]["box"]},
        ])
        marks = btk._cdp_eval(
            client,
            "[...document.querySelectorAll('[data-btk-mark]')].map(el => el.getAttribute('data-btk-mark')).sort()",
        )
        assert marks == ["expected", "measured"]
        added = add_tag(client, "div", box=save)
        assert added["selector"] == "#btk-added-1"
        restored = restore(client)
        after = {row["selector"]: row for row in measure(client, ["#save", "#cover", "#btk-added-1"])}
        assert restored["hidden"] == []
        assert after["#btk-added-1"]["present"] is False
        assert after["#cover"]["visible"] is True
        assert rectangle_agreement(before["#save"]["box"], after["#save"]["box"])["max_edge_delta"] <= 0.5
        leftover = btk._cdp_eval(client, "document.querySelectorAll('[data-btk-mark],[data-btk-added]').length")
        assert leftover == 0
        return before

    run_page(str(FIXTURE), session, width=800, height=600)

    narrow = _playwright_page(390, 844)
    try:
        mobile_save = _box(narrow[2], "#save")
    finally:
        _close_playwright(narrow[0], narrow[1])
    from btklib.block_hide import check_page
    kept = check_page(str(FIXTURE), hide=["#cover"], watch=["#save"], width=390, height=844)
    assert kept["ok"]
    measured = next(row for row in kept["baseline"] if row["selector"] == "#save")
    assert rectangle_agreement(mobile_save, measured["box"])["max_edge_delta"] <= 0.5


@pytest.mark.browser
@pytest.mark.skipif(not _have_chrome(), reason="needs Chromium")
def test_parallel_chromium_checks_match_serial_receipts():
    workers = min(4, worker_budget(), len(CHECK_CASES))
    assert workers >= 2
    serial = [_run_check_case(case) for case in CHECK_CASES]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        parallel = list(pool.map(_run_check_case, CHECK_CASES))
    assert serial == parallel
    by_name = {item["name"]: item for item in parallel}
    for case in CHECK_CASES:
        got = by_name[case["name"]]
        assert got["ok"] is case["ok"]
        assert got["reasons"] == case["reasons"]
        assert got["restored"] is True


@pytest.mark.browser
@pytest.mark.skipif(not _have_chrome(), reason="needs Chromium")
def test_cli_check_exit_codes_follow_the_display_case():
    passed = _cli_check("--hide", "#cover", "--watch", "#save")
    assert passed.returncode == 0
    assert json.loads(passed.stdout)["ok"] is True
    failed = _cli_check("--add", "div", "--add-box", "40,48,96,32", "--watch", "#save")
    assert failed.returncode == 1
    assert any(item["reason"] == "overlap" for item in json.loads(failed.stdout)["failures"])
    missing = _cli_check("--hide", "#missing", "--watch", "#save")
    assert missing.returncode == 2
    wrong = _cli_check("--hide", "#cover", "--watch", "#save", "--expect", "#save=0,0,10,10")
    assert wrong.returncode == 1
    assert any(item["reason"] == "coordinate_mismatch" for item in json.loads(wrong.stdout)["failures"])
