"""Simulation-workshop audit probe (#432): fields, ⚙ design modes, mobile layout drift.

Pure judging runs everywhere; the browser lane probes the local fixture only,
never the live site, so CI does not depend on the deployment.
"""
from __future__ import annotations

import copy
import json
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
    names = list(simulation_probe.DEFAULT_CATEGORIES)
    base = {"url": "https://example.org/tools/#simulation", "http_status": 200,
            "profile": "mobile", "viewport": {"width": 390, "height": 844},
            "overflow_px": 0, "page_errors": [],
            "expected_categories": list(simulation_probe.DEFAULT_CATEGORIES),
            "expected_modes": list(simulation_probe.DEFAULT_MODES),
            "expected_category_count": 7, "categories_tagged": True,
            "categories": [{"name": n, "text": n, "height": 44.0} for n in names],
            "category_views": {n: {"found": True, "selected": True, "loading": False, "overflow_px": 0,
                                   "params": params(), "params_total": 2, "headings": []}
                               for n in simulation_probe.DEFAULT_CATEGORIES},
            "design_modes": {label: {"found": True, "selected": True, "overflow_px": 0,
                                     "signature": json.dumps([["condition", 100+i*10, 0, 100, 40]]),
                                     "geometry_total": 1, "geometry_truncated": False, "controls_preserved": True}
                             for i, label in enumerate(simulation_probe.DEFAULT_MODES)},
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
        seen["signature"] = json.dumps([["condition", 100, 0, 100, 40]])
    assert failed_checks(rec) == {"design_modes_differ"}


@pytest.mark.parametrize("variant", ["spacing", "order", "numeric"])
def test_geometry_serialization_does_not_manufacture_a_layout_change(variant):
    rec = record()
    first, second, third = rec["design_modes"].values()
    rows = [["condition", 100, 0, 100, 40], ["observation", 200, 0, 100, 40]]
    first.update(signature=json.dumps(rows, separators=(",", ":")), geometry_total=2)
    if variant == "order":
        rows = rows[::-1]
    elif variant == "numeric":
        rows = [[row[0], *map(float, row[1:])] for row in rows]
    second.update(signature=json.dumps(rows), geometry_total=2)
    assert failed_checks(rec) == {"design_modes_differ"}


def test_geometry_receipt_rejects_unrepresentable_coordinate():
    rec = record()
    label = simulation_probe.DEFAULT_MODES[0]
    rec["design_modes"][label]["signature"] = json.dumps([["condition", 10**400, 0, 100, 40]])
    assert f"mode_geometry_complete:{label}" in failed_checks(rec)


@pytest.mark.parametrize("mutation,check", [
    (lambda r: r.update(category_views={}), "category_plan_complete"),
    (lambda r: r["category_views"].pop("化学"), "category_plan_complete"),
    (lambda r: r.update(design_modes={}), "mode_plan_complete"),
    (lambda r: r["design_modes"].pop(simulation_probe.DEFAULT_MODES[1]), "mode_plan_complete"),
    (lambda r: r["design_modes"].update(D={}), "mode_plan_complete"),
    (lambda r: r.update(expected_categories=[]), "category_plan_complete"),
    (lambda r: r["expected_categories"].append("化学"), "category_plan_complete"),
    (lambda r: r.update(expected_modes=[]), "mode_plan_complete"),
    (lambda r: r["expected_modes"].append(simulation_probe.DEFAULT_MODES[0]), "mode_plan_complete"),
    (lambda r: r["category_views"]["化学"].update(selected=False), "category_opens:化学"),
    (lambda r: r["category_views"]["化学"].update(params_total=41), "param_observation_complete:化学"),
    (lambda r: r["category_views"]["化学"]["params"][0].update(left=-5), "param_rows_in_viewport:化学"),
    (lambda r: r["design_modes"][simulation_probe.DEFAULT_MODES[0]].update(selected=False),
     f"design_mode_switches:{simulation_probe.DEFAULT_MODES[0]}"),
    (lambda r: r["design_modes"][simulation_probe.DEFAULT_MODES[0]].update(controls_preserved=False),
     f"mode_controls_preserved:{simulation_probe.DEFAULT_MODES[0]}"),
    (lambda r: r["design_modes"][simulation_probe.DEFAULT_MODES[0]].update(geometry_truncated=True),
     f"mode_geometry_complete:{simulation_probe.DEFAULT_MODES[0]}"),
    (lambda r: r["design_modes"][simulation_probe.DEFAULT_MODES[0]].update(signature="class-only"),
     f"mode_geometry_complete:{simulation_probe.DEFAULT_MODES[0]}"),
])
def test_missing_or_invalid_observations_never_pass(mutation, check):
    rec = record()
    mutation(rec)
    assert check in failed_checks(rec)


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
@pytest.mark.parametrize("profile,width", [("mobile",390),("desktop",1280)])
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_fixture_workshop_passes_mobile_audit(browser_name, profile, width, theme):
    _skip_unless(browser_name)
    rec = simulation_probe.probe(str(FIXTURE), home=str(FIXTURE), browser_name=browser_name,
                                 profile=profile, theme=theme, settle_ms=0)
    assert rec["status"] == "pass", rec["checks"]
    assert len(rec["categories"]) == 7 and rec["viewport"]["width"] == width
    assert all(seen["found"] and seen["selected"] for seen in rec["category_views"].values())
    assert len(rec["category_views"]) == 7
    assert all(seen["found"] and seen["selected"] and seen["controls_preserved"] for seen in rec["design_modes"].values())


@pytest.mark.browser
@pytest.mark.parametrize("fault,expected", [("class-only", "design_modes_differ"),
                                           ("category-noop", "category_opens:化学")])
def test_fixture_state_changes_are_required(fault, expected):
    _skip_unless("chromium")
    rec = simulation_probe.probe(FIXTURE.resolve().as_uri()+"?fault="+fault,
                                 browser_name="chromium", settle_ms=0)
    assert rec["status"] == "fail", rec["checks"]
    assert expected in {c["name"] for c in rec["checks"] if not c["ok"]}


@pytest.mark.browser
@pytest.mark.parametrize("browser_name", ["chromium", "webkit"])
def test_observe_wrapped_controls_once_and_keep_overflow(browser_name):
    _skip_unless(browser_name)
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser = getattr(pw, browser_name).launch()
        try:
            page = browser.new_page()
            # Root overflow alone does not expose a locally clipped control.
            # For all widths/themes, the fallback label and a tagged pair
            # must retain the actual control boundary without counting twice.
            for width in (320, 1280):
                page.set_viewport_size({"width": width, "height": 400})
                for theme in ("light", "dark"):
                    page.emulate_media(color_scheme=theme)
                    for tagged in (False, True):
                        for oversized in (False, True):
                            control_width = width + 20 if oversized else 80
                            marker = 'data-param="two"' if tagged else ''
                            page.set_content(f"""<style>
                                body {{margin:0}} main {{display:grid;gap:12px;width:100%;overflow:hidden}}
                                label {{display:block;width:100px;height:36px}}
                                input {{display:block;width:80px;height:16px;box-sizing:border-box}}
                                #wide {{width:{control_width}px}} </style>
                                <main><label>One <input data-param="one"></label>
                                <label>Two <input {marker} id="wide"></label>
                                <input data-param="standalone"></main>""")
                            seen = page.evaluate(simulation_probe._OBSERVE, [])
                            condition = (width, theme, tagged, oversized)
                            assert seen["overflow_px"] == 0, condition
                            assert seen["params_total"] == len(seen["params"]) == 3, condition
                            assert [p["label"] for p in seen["params"]] == ["One", "Two", ""], condition
                            actual = page.locator("#wide").evaluate("el => el.getBoundingClientRect().right")
                            assert actual == control_width, condition
                            assert seen["params"][1]["right"] == max(100, actual), condition
                            assert simulation_probe.min_param_gap(seen["params"]) >= 4, condition
                            rec = record(profile="mobile" if width == 320 else "desktop",
                                         viewport={"width": width, "height": 400})
                            rec["category_views"]["化学"].update(params=seen["params"], params_total=3)
                            expected = {"param_rows_in_viewport:化学"} if oversized else set()
                            assert failed_checks(rec) == expected, condition
        finally:
            browser.close()


@pytest.mark.browser
@pytest.mark.parametrize("browser_name", ["chromium", "webkit"])
def test_design_select_revealed_by_settings_including_default_a(browser_name):
    _skip_unless(browser_name)
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser = getattr(pw, browser_name).launch()
        try:
            page = browser.new_page()
            labels = simulation_probe.DEFAULT_MODES
            page.set_content('''<details><summary>⚙</summary><label>
                <select aria-label="design">''' + ''.join(
                    f'<option value="{i}">{label}</option>' for i, label in enumerate(labels)) +
                    '''</select></label></details>''')
            assert page.locator("details").get_attribute("open") is None
            assert simulation_probe._mode_selection(page, labels[0], 1000) == (True, True)
            for label in (labels[1], labels[2], labels[0]):
                assert simulation_probe._mode_selection(page, label, 1000) == (True, True)
                assert page.locator("option:checked").inner_text() == label
            assert simulation_probe._mode_selection(page, "missing", 1000) == (False, False)
        finally:
            browser.close()


@pytest.mark.browser
@pytest.mark.parametrize("browser_name", ["chromium", "webkit"])
def test_common_chrome_precedes_content_header_and_navigation(browser_name):
    _skip_unless(browser_name)
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser = getattr(pw, browser_name).launch()
        try:
            page = browser.new_page()
            common = '''<div data-ui-chrome style="height:48px">common</div>
                <div data-ui-door style="height:56px">dock</div>'''
            page.set_content('<header style="height:76px">home title</header><nav>home nav</nav>' + common)
            home = page.evaluate(simulation_probe._OBSERVE, [])["chrome"]
            page.set_content('<nav style="height:140px">contents</nav>' + common)
            workshop = page.evaluate(simulation_probe._OBSERVE, [])["chrome"]
            assert home["header"]["source"] == workshop["header"]["source"] == "[data-ui-chrome]"
            assert home["dock"]["source"] == workshop["dock"]["source"] == "[data-ui-door]"
            assert simulation_probe.compare_chrome(home, workshop) == []
            page.locator("[data-ui-chrome]").evaluate("e => e.style.height = '96px'")
            larger = page.evaluate(simulation_probe._OBSERVE, [])["chrome"]
            assert simulation_probe.compare_chrome(home, larger) == ["header height home=48px page=96px"]
            # A missing common header is not repaired by a same-height page title.
            page.set_content('<header style="height:48px">substitute</header>' + common.split('\n')[1])
            unrelated = page.evaluate(simulation_probe._OBSERVE, [])["chrome"]
            assert len(simulation_probe.compare_chrome(home, unrelated)) == 1
            assert "header source" in simulation_probe.compare_chrome(home, unrelated)[0]
        finally:
            browser.close()
