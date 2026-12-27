"""Simulation-workshop audit probe (#432): fields, ⚙ design modes, mobile layout drift.

Pure judging runs everywhere; the browser lane probes the local fixture only,
never the live site, so CI does not depend on the deployment.
"""
from __future__ import annotations

import copy
import os
import subprocess
import sys
from pathlib import Path

import pytest

from btklib import simulation_probe

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "fixtures" / "simulation_probe.html"
CHROME = {"font_family": "sans-serif", "font_size": "16px",
          "header": {"height": 48.0}, "dock": {"height": 56.0}}


def params(gap=12.0, right=300.0):
    rows, top = [], 200.0
    for label in ("拡散係数", "刻みdt"):
        rows.append({"label": label, "top": top, "left": 12.0, "right": right,
                     "bottom": top + 36.0, "width": right - 12.0, "height": 36.0})
        top += 36.0 + gap
    return rows


def record(**overrides):
    names = ["物理", *simulation_probe.DEFAULT_CATEGORIES, "数学"]
    base = {"url": "https://example.org/tools/#simulation", "http_status": 200,
            "profile": "mobile", "viewport": {"width": 390, "height": 844},
            "overflow_px": 0, "page_errors": [],
            "expected_categories": list(simulation_probe.DEFAULT_CATEGORIES),
            "expected_category_count": 7, "categories_tagged": True,
            "categories": [{"name": n, "text": n, "height": 44.0} for n in names],
            "category_views": {n: {"found": True, "loading": False, "overflow_px": 0,
                                   "params": params(), "headings": []}
                               for n in simulation_probe.DEFAULT_CATEGORIES},
            "design_modes": {label: {"found": True, "overflow_px": 0, "signature": label}
                             for label in simulation_probe.DEFAULT_MODES},
            "chrome": copy.deepcopy(CHROME), "home_chrome": copy.deepcopy(CHROME)}
    return {**base, **overrides}


def failed_checks(rec):
    return {c["name"] for c in simulation_probe.judge(rec) if not c["ok"]}


def test_judge_passes_a_healthy_workshop():
    assert failed_checks(record()) == set()


@pytest.mark.parametrize("overrides,expected", [
    ({"page_errors": ["TypeError: boom"]}, "no_page_errors"),
    ({"overflow_px": 30}, "no_horizontal_overflow"),
    ({"viewport": {"width": 1280, "height": 800}}, "mobile_viewport"),
    ({"categories": [{"name": "化学", "text": "化学", "height": 44.0}]}, "categories_present"),
    ({"expected_category_count": 8}, "category_count"),
    ({"http_status": 500}, "http_ok"),
])
def test_judge_names_each_failure(overrides, expected):
    assert expected in failed_checks(record(**overrides))


def test_judge_detects_uneven_category_button_heights():
    rec = record()
    rec["categories"][1]["height"] = 62.0        # wrapped label, taller than its neighbours
    assert failed_checks(rec) == {"category_button_heights_uniform"}


def test_judge_detects_cramped_and_clipped_param_rows():
    rec = record()
    rec["category_views"]["確率・統計"]["params"] = params(gap=1.0, right=460.0)
    assert failed_checks(rec) == {"param_rows_not_cramped:確率・統計",
                                  "param_rows_in_viewport:確率・統計"}


def test_judge_detects_stuck_loading_and_missing_mode():
    rec = record()
    rec["category_views"]["化学"]["loading"] = True
    rec["design_modes"][simulation_probe.DEFAULT_MODES[2]]["found"] = False
    assert failed_checks(rec) == {"category_opens:化学",
                                  f"design_mode_switches:{simulation_probe.DEFAULT_MODES[2]}"}


def test_judge_detects_modes_that_do_not_differ():
    rec = record()
    for seen in rec["design_modes"].values():
        seen["signature"] = "same layout"
    assert failed_checks(rec) == {"design_modes_differ"}


def test_compare_chrome_names_font_header_and_dock_drift():
    page = copy.deepcopy(CHROME)
    page["font_family"] = "serif"
    page["header"] = {"height": 72.0}
    page["dock"] = None
    diffs = simulation_probe.compare_chrome(CHROME, page)
    assert len(diffs) == 3 and any("font-family" in d for d in diffs)
    assert simulation_probe.compare_chrome(CHROME, copy.deepcopy(CHROME)) == []
    rec = record(chrome=page)
    assert failed_checks(rec) == {"chrome_matches_home"}


def test_min_param_gap_vertical_horizontal_and_single():
    assert simulation_probe.min_param_gap(params(gap=8.0)) == 8.0
    side_by_side = [{"top": 0.0, "left": 0.0, "right": 100.0, "bottom": 36.0},
                    {"top": 0.0, "left": 104.0, "right": 204.0, "bottom": 36.0}]
    assert simulation_probe.min_param_gap(side_by_side) == 4.0
    assert simulation_probe.min_param_gap(params()[:1]) is None


def test_judge_load_error_is_the_only_check():
    checks = simulation_probe.judge({"url": "https://example.org/", "load_error": "TimeoutError: goto"})
    assert [(c["name"], c["ok"]) for c in checks] == [("loads", False)]


def test_module_help_runs_without_site_packages():
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    done = subprocess.run([sys.executable, "-S", "-m", "btklib.simulation_probe", "--help"],
                          cwd=ROOT, env=env, text=True, capture_output=True, timeout=30)
    assert done.returncode == 0, done.stderr
    assert "usage" in done.stdout.lower()


def _skip_unless(browser_name):
    playwright = pytest.importorskip("playwright.sync_api")
    try:
        with playwright.sync_playwright() as runtime:
            browser = getattr(runtime, browser_name).launch()
            browser.close()
    except Exception as exc:
        pytest.skip(f"{browser_name} is not available: {exc}".splitlines()[0])


@pytest.mark.browser
@pytest.mark.parametrize("browser_name", ["chromium", "webkit"])
def test_fixture_workshop_passes_mobile_audit(browser_name):
    _skip_unless(browser_name)
    rec = simulation_probe.probe(str(FIXTURE), home=str(FIXTURE), browser_name=browser_name)
    assert rec["status"] == "pass", rec["checks"]
    assert len(rec["categories"]) == 7 and rec["viewport"]["width"] == 390
    assert all(seen["found"] for seen in rec["design_modes"].values())
