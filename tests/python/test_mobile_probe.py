"""iOS-Safari-like mobile probe (#443): memory APIs absent, /ask fallback usable, workshop dropdowns in view.

Pure judging runs everywhere; the browser lane probes the local fixture only,
never the live site, so CI does not depend on the deployment.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from btklib import mobile_probe

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "fixtures" / "mobile_probe.html"
DEVICES = {"iPhone 13": {"is_mobile": True, "has_touch": True,
                         "viewport": {"width": 390, "height": 844}, "default_browser_type": "webkit"}}


def record(**overrides):
    base = {"url": "https://example.org/", "http_status": 200,
            "viewport": {"width": 390, "height": 844},
            "device_memory": "undefined", "performance_memory": "undefined",
            "overflow_px": 0, "controls": 4, "usable_controls": 3,
            "selects": [{"top": 80.0, "left": 16.0, "right": 200.0, "width": 184.0, "height": 44.0,
                         "disabled": False}],
            "page_errors": [], "expect": {"キーワード検索": True}}
    return {**base, **overrides}


def failed_checks(rec):
    return {c["name"] for c in mobile_probe.judge(rec) if not c["ok"]}


def test_context_options_drop_is_mobile_only_for_firefox():
    firefox = mobile_probe.context_options(DEVICES, "firefox")
    webkit = mobile_probe.context_options(DEVICES, "webkit")
    assert "is_mobile" not in firefox and firefox["has_touch"] is True
    assert webkit["is_mobile"] is True
    assert "default_browser_type" not in firefox and "default_browser_type" not in webkit
    with pytest.raises(ValueError):
        mobile_probe.context_options({}, "webkit")


def test_page_url_accepts_web_and_local_file_only(tmp_path):
    assert mobile_probe.page_url("https://example.org/ask") == "https://example.org/ask"
    assert mobile_probe.page_url(str(FIXTURE)).startswith("file:")
    with pytest.raises(ValueError):
        mobile_probe.page_url("ftp://example.org/page")
    with pytest.raises(ValueError):
        mobile_probe.page_url(str(tmp_path / "missing.html"))


def test_judge_passes_a_guarded_fallback_page():
    assert failed_checks(record()) == set()


@pytest.mark.parametrize("overrides,expected", [
    ({"device_memory": "number"}, "memory_apis_absent"),
    ({"performance_memory": "object"}, "memory_apis_absent"),
    ({"viewport": {"width": 1280, "height": 800}}, "mobile_viewport"),
    ({"page_errors": ["TypeError: cannot read jsHeapSizeLimit"]}, "no_page_errors"),
    ({"overflow_px": 42}, "no_horizontal_overflow"),
    ({"usable_controls": 0}, "fallback_usable"),
    ({"selects": [{"top": 80.0, "left": 300.0, "right": 460.0, "width": 160.0, "height": 44.0,
                   "disabled": False}]}, "selects_reachable"),
    ({"expect": {"キーワード検索": False}}, "expect_text"),
    ({"http_status": 404}, "http_ok"),
])
def test_judge_names_each_failure(overrides, expected):
    assert failed_checks(record(**overrides)) == {expected}


def test_judge_load_error_is_the_only_check():
    checks = mobile_probe.judge({"url": "https://example.org/", "load_error": "TimeoutError: goto"})
    assert [(c["name"], c["ok"]) for c in checks] == [("loads", False)]


def test_compare_tours_measures_dropdown_spread():
    tour = mobile_probe.compare_tours([
        record(url="https://example.org/a"),
        record(url="https://example.org/b",
               selects=[{"top": 104.0, "left": 24.0, "right": 200.0, "width": 176.0,
                         "height": 44.0, "disabled": False}]),
        record(url="https://example.org/c", selects=[]),
    ])
    assert tour["top_spread_px"] == 24.0 and tour["left_spread_px"] == 8.0
    assert set(tour["select_tops"]) == {"https://example.org/a", "https://example.org/b"}
    assert mobile_probe.compare_tours([record()])["top_spread_px"] == 0.0


def test_module_help_runs_without_site_packages():
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    done = subprocess.run([sys.executable, "-S", "-m", "btklib.mobile_probe", "--help"],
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
@pytest.mark.parametrize("browser_name", ["chromium", "firefox", "webkit"])
def test_fixture_fallback_works_without_memory_apis(browser_name):
    _skip_unless(browser_name)
    (rec,) = mobile_probe.probe([str(FIXTURE)], browser_name=browser_name,
                                expect=["キーワード検索", "軽量モデルは使えません"])
    assert rec["status"] == "pass", rec["checks"]
    assert rec["device_memory"] == rec["performance_memory"] == "undefined"
    assert rec["viewport"]["width"] == 390
    assert rec["usable_controls"] >= 3 and len(rec["selects"]) == 1
    assert any("軽量モデルは使えません" in text for text in rec["error_texts"])


@pytest.mark.browser
def test_unguarded_memory_read_and_overflow_fail(tmp_path):
    _skip_unless("chromium")
    broken = tmp_path / "broken.html"
    broken.write_text(
        '<!doctype html><meta name="viewport" content="width=device-width, initial-scale=1">'
        '<div style="width:900px">wide</div>'
        "<script>const limit = performance.memory.jsHeapSizeLimit;</script>",
        encoding="utf-8")
    (rec,) = mobile_probe.probe([str(broken)], browser_name="chromium")
    assert rec["status"] == "fail"
    assert {"no_page_errors", "no_horizontal_overflow", "fallback_usable"} <= failed_checks(rec)



def test_scrollable_select_needs_full_geometry_hit_and_restoration():
    row = {"top": 80.0, "left": 700.0, "right": 940.0, "width": 240.0, "height": 40.0,
           "disabled": False, "restored": True,
           "after_scroll": {"left": 90.0, "right": 330.0, "center_hit": True, "within_viewport": True}}
    assert failed_checks(record(selects=[row])) == set()
    for after in ({"left": -3}, {"right": 400}, {"center_hit": False}, {"within_viewport": False}):
        assert "selects_reachable" in failed_checks(record(selects=[{**row, "after_scroll": {**row["after_scroll"], **after}}]))
    assert "selects_reachable" in failed_checks(record(selects=[{**row, "restored": False}]))


def test_anchor_compares_same_control_and_requires_one_match_per_target():
    a = record(url="a", select_anchor="#door", anchor=[{"viewport_top": 604, "left": 16}])
    b = record(url="b", select_anchor="#door", anchor=[{"viewport_top": 608, "left": 16}])
    tour = mobile_probe.compare_tours([a,b])
    assert tour["anchor_complete"] and tour["anchor_top_spread_px"] == 4
    b["anchor"] = []
    assert "select_anchor" in failed_checks(b)
    assert not mobile_probe.compare_tours([a,b])["anchor_complete"]
    b["anchor"] = [{"viewport_top": 608, "left": 16}] * 2
    assert "select_anchor" in failed_checks(b)


@pytest.mark.browser
@pytest.mark.parametrize("browser_name", ["chromium", "webkit"])
def test_scrolled_card_select_is_reachable_but_fixed_offscreen_select_is_not(tmp_path,browser_name):
    _skip_unless(browser_name)
    page = tmp_path / "cards.html"
    page.write_text(
        '<!doctype html><meta name="viewport" content="width=device-width, initial-scale=1">'
        '<div style="width:300px;overflow:auto"><div style="width:1000px">'
        '<select style="margin-left:650px"><option>card</option></select></div></div>'
        '<select id="door"><option>workshop</option></select>',
        encoding="utf-8")
    (rec,) = mobile_probe.probe([str(page)], browser_name=browser_name, select_anchor="#door", settle_ms=0)
    assert rec["status"] == "pass", rec["checks"]
    assert rec["selects"][0]["left"] > 390 and rec["selects"][0]["after_scroll"]["center_hit"]
    assert rec["selects"][0]["restored"] and len(rec["anchor"])==1
    page.write_text('<!doctype html><meta name="viewport" content="width=device-width, initial-scale=1">'
                    '<select style="position:fixed;left:650px"><option>inaccessible</option></select>'
                    '<select id="door"><option>workshop</option></select>', encoding="utf-8")
    (rec,) = mobile_probe.probe([str(page)], browser_name=browser_name, select_anchor="#door", settle_ms=0)
    assert "selects_reachable" in failed_checks(rec)
