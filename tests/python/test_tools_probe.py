"""Tools audit probe (#442): every /tools/ hash sub-page at mobile width.

Pure judging runs everywhere; the browser lane probes the local fixture only,
never the live site, so CI does not depend on the deployment.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from btklib import tools_probe

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "fixtures" / "tools_probe.html"
ROUTES = ["slide-studio", "tetris-board", "model-studio"]


def view(route, **overrides):
    base = {"hash": route, "active_views": [route], "title": route, "headings": [f"{route} 工房"],
            "heading_scopes": [{"title": f"{route} 工房", "scope": -1}],
            "viewport": {"width": 390, "height": 844}, "overflow_px": 0,
            "broken_images": [], "unrendered_markup": [], "child_scrollers": [],
            "canvases": [{"selector": "#board", "top": 300.0, "left": 12.0,
                          "right": 212.0, "bottom": 420.0, "width": 200.0,
                          "height": 120.0, "footer_overlap_px2": 0.0}],
            "footer": {"top": 800.0, "left": 0.0, "right": 390.0, "bottom": 848.0,
                       "width": 390.0, "height": 48.0},
            "error_texts": [], "overlay_overlaps": [],
            "signature": f"signature:{route}"}
    return {**base, **overrides}


def record(**overrides):
    base = {"url": "https://example.org/tools/", "http_status": 200,
            "viewport": {"width": 390, "height": 844},
            "page_errors": [], "console_errors": [],
            "expected_routes": list(ROUTES), "expected_route_count": len(ROUTES),
            "declared_views": ["home", *ROUTES],
            "initial_signature": "signature:home",
            "views": {route: view(route) for route in ROUTES}}
    return {**base, **overrides}


def failed_checks(rec):
    return {c["name"] for c in tools_probe.judge(rec) if not c["ok"]}


def test_judge_passes_a_healthy_tour():
    assert failed_checks(record()) == set()


@pytest.mark.parametrize("overrides,expected", [
    ({"page_errors": ["TypeError: boom"]}, "no_page_errors"),
    ({"page_errors": ["Error: x", "Error: x"]}, "no_duplicate_page_errors"),
    ({"console_errors": ["Error: x", "Error: x"]}, "no_duplicate_page_errors"),
    ({"viewport": {"width": 1280, "height": 800}}, "mobile_viewport"),
    ({"http_status": 500}, "http_ok"),
    ({"expected_route_count": 18}, "route_plan_complete"),
])
def test_judge_names_each_tour_failure(overrides, expected):
    assert expected in failed_checks(record(**overrides))


@pytest.mark.parametrize("mutation,check", [
    (lambda v: v.update(hash="other"), "view_updates:tetris-board"),
    (lambda v: v.update(active_views=["slide-studio"]), "active_view:tetris-board"),
    (lambda v: v.pop("active_views"), "active_view:tetris-board"),
    (lambda v: v.update(signature="signature:slide-studio"), "view_updates:tetris-board"),
    (lambda v: v.update(overflow_px=30), "no_horizontal_overflow:tetris-board"),
    (lambda v: v.update(broken_images=[{"src": "", "natural_width": 0}]),
     "no_broken_images:tetris-board"),
    (lambda v: v.update(unrendered_markup=[r"\(x^2\)"]), "no_unrendered_markup:tetris-board"),
    (lambda v: v.update(child_scrollers=[{"selector": ".ui-math-scroll",
                                          "scroll_width": 600, "client_width": 360}]),
     "no_unintended_child_h_scroll:tetris-board"),
    (lambda v: v["canvases"][0].update(right=460.0), "canvas_in_viewport:tetris-board"),
    (lambda v: v["canvases"][0].update(footer_overlap_px2=1200.0),
     "canvas_not_under_footer:tetris-board"),
    (lambda v: v.update(heading_scopes=[{"scope": -1, "title": "テトリス盤"}] * 2),
     "no_duplicate_titles:tetris-board"),
    (lambda v: v.update(error_texts=["エラー: x", "エラー: x"]),
     "no_duplicate_errors:tetris-board"),
    (lambda v: v.update(overlay_overlaps=[{"overlay": ".ticker", "target": "h1",
                                           "overlap_px2": 240.0}]),
     "no_overlay_overlap:tetris-board"),
])
def test_judge_names_each_view_failure(mutation, check):
    rec = record()
    mutation(rec["views"]["tetris-board"])
    assert failed_checks(rec) == {check}


@pytest.mark.parametrize("mutation", [
    lambda r: r.update(views={}),
    lambda r: r["views"].pop("model-studio"),
    lambda r: r["views"].update(extra=view("extra")),
    lambda r: r.update(expected_routes=[]),
    lambda r: r["expected_routes"].append("slide-studio"),
])
def test_missing_or_extra_views_never_pass(mutation):
    rec = record()
    mutation(rec)
    assert "route_plan_complete" in failed_checks(rec)



@pytest.mark.parametrize("signature", [None, "", " ", False, 42, [], {"fake": 1}])
def test_missing_or_invalid_initial_signature_is_not_a_baseline(signature):
    assert failed_checks(record(initial_signature=signature)) == {"initial_view_observed"}


def test_missing_initial_signature_is_not_a_baseline():
    rec = record()
    rec.pop("initial_signature")
    assert failed_checks(rec) == {"initial_view_observed"}


@pytest.mark.parametrize("signature", [None, "", " ", True, 42, [], {"fake": 1}])
def test_invalid_view_signature_cannot_be_used_for_next_transition(signature):
    rec = record()
    rec["views"]["tetris-board"]["signature"] = signature
    assert failed_checks(rec) == {
        "view_updates:tetris-board", "view_updates:model-studio"}


def test_missing_view_signature_cannot_be_used_for_next_transition():
    rec = record()
    rec["views"]["tetris-board"].pop("signature")
    assert failed_checks(rec) == {
        "view_updates:tetris-board", "view_updates:model-studio"}


@pytest.mark.parametrize("count", [3.0, True, "3", None])
def test_route_count_requires_an_integer(count):
    assert failed_checks(record(expected_route_count=count)) == {"route_plan_complete"}


def test_boolean_route_count_cannot_equal_one():
    rec = record(expected_routes=[ROUTES[0]], expected_route_count=True,
                 views={ROUTES[0]: view(ROUTES[0])})
    assert failed_checks(rec) == {"route_plan_complete"}


@pytest.mark.parametrize("observed", [None, [], False])
def test_route_observation_requires_a_mapping(observed):
    rec = record()
    rec["views"]["tetris-board"] = observed
    assert failed_checks(rec) == {"route_plan_complete"}


def test_judge_load_error_is_the_only_check():
    checks = tools_probe.judge({"url": "https://example.org/tools/",
                                "load_error": "TimeoutError: goto"})
    assert [(c["name"], c["ok"]) for c in checks] == [("loads", False)]


def test_module_help_runs_without_site_packages():
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    done = subprocess.run([sys.executable, "-S", "-m", "btklib.tools_probe", "--help"],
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
def test_fixture_tour_passes_mobile_audit(browser_name):
    _skip_unless(browser_name)
    rec = tools_probe.probe(str(FIXTURE), routes=tuple(ROUTES),
                            browser_name=browser_name, settle_ms=0)
    assert rec["status"] == "pass", rec["checks"]
    assert rec["viewport"]["width"] == 390
    assert list(rec["views"]) == ROUTES
    for view in rec["views"].values():
        assert view["child_scrollers"] and view["child_scrollers"][0]["contract"] == "math"
        assert view["hidden_image_candidates"]
        assert view["error_like_prose"]
        assert view["headings"].count("どのカードかな？") == 2


@pytest.mark.browser
@pytest.mark.parametrize("browser_name", ["chromium", "webkit"])
def test_responsive_image_source_observation(browser_name):
    _skip_unless(browser_name)
    from playwright.sync_api import sync_playwright

    pixel = "data:image/gif;base64,R0lGODlhAQABAAAAACH5BAEKAAEALAAAAAABAAEAAAICTAEAOw=="
    cases = [
        (f'<img src="{pixel}">', False),
        (f'<img srcset="{pixel} 1x">', False),
        (f'<picture><source srcset="{pixel}"><img></picture>', False),
        (f'<img src="" srcset="{pixel} 1x">', False),
        ('<img>', True),
        ('<img src="">', True),
        ('<img srcset="data:image/png,broken 1x">', True),
        ('<img src="data:image/png,broken">', True),
    ]
    with sync_playwright() as runtime:
        browser = getattr(runtime, browser_name).launch()
        try:
            for width in (320, 1280):
                for theme in ("light", "dark"):
                    page = browser.new_page(viewport={"width": width, "height": 800},
                                            color_scheme=theme)
                    try:
                        for markup, broken in cases:
                            page.set_content(
                                '<style>img{width:8px;height:8px;display:block}</style>' + markup,
                                wait_until="load")
                            observed = page.evaluate(tools_probe._OBSERVE)
                            assert len(observed["broken_images"]) == int(broken), (
                                width, theme, markup, observed["broken_images"])
                            assert observed["hidden_image_candidates"] == []
                    finally:
                        page.close()
        finally:
            browser.close()


@pytest.mark.browser
def test_fixture_discovery_uses_view_declarations_not_nested_hash_links():
    _skip_unless("chromium")
    rec = tools_probe.probe(str(FIXTURE), expected_route_count=len(ROUTES),
                            browser_name="chromium", settle_ms=0)
    assert rec["status"] == "pass", rec["checks"]
    assert rec["expected_routes"] == ROUTES
    assert rec["declared_views"] == ["home", *ROUTES]
    short = tools_probe.probe(str(FIXTURE), browser_name="chromium", settle_ms=0)
    assert "route_plan_complete" in {c["name"] for c in short["checks"] if not c["ok"]}


@pytest.mark.browser
def test_fixture_faults_are_named_per_view():
    _skip_unless("chromium")
    rec = tools_probe.probe(FIXTURE.resolve().as_uri() + "?fault=broken",
                            routes=tuple(ROUTES), browser_name="chromium", settle_ms=0)
    assert rec["status"] == "fail", rec["checks"]
    failed = {c["name"] for c in rec["checks"] if not c["ok"]}
    for route in ROUTES:
        assert {f"no_broken_images:{route}", f"no_unrendered_markup:{route}",
                f"no_duplicate_titles:{route}", f"no_duplicate_errors:{route}"} <= failed


@pytest.mark.browser
def test_already_selected_first_view_is_left_and_revisited():
    _skip_unless("chromium")
    rec = tools_probe.probe(FIXTURE.resolve().as_uri() + "#slide-studio",
                            routes=tuple(ROUTES), browser_name="chromium", settle_ms=0)
    assert rec["status"] == "pass", rec["checks"]
    assert rec["initial_signature"] != rec["views"]["slide-studio"]["signature"]


def test_duplicate_title_requires_same_scope_and_checks_late_errors():
    rec = record()
    seen = rec["views"]["model-studio"]
    seen["heading_scopes"] = [{"scope": 1, "title": "問題"}, {"scope": 2, "title": "問題"}]
    assert failed_checks(rec) == set()
    seen["heading_scopes"].append({"scope": 1, "title": "問題"})
    seen["error_texts"] = [f"Error: {i}" for i in range(21)] + ["Error: 21", "Error: 21"]
    assert failed_checks(rec) == {"no_duplicate_titles:model-studio", "no_duplicate_errors:model-studio"}


def test_canvas_footer_overlap_requires_verified_reachability():
    rec = record()
    canvas = rec["views"]["model-studio"]["canvases"][0]
    canvas["footer_overlap_px2"] = 42
    for observed in ({}, {"footer_overlap_px2": 0, "center_hit": False, "within_viewport": True},
                     {"footer_overlap_px2": 1, "center_hit": True, "within_viewport": True},
                     {"footer_overlap_px2": 0, "center_hit": True, "within_viewport": False}):
        canvas["after_scroll"] = observed
        assert "canvas_not_under_footer:model-studio" in failed_checks(rec)
    canvas["after_scroll"] = {"footer_overlap_px2": 0, "center_hit": True, "within_viewport": True}
    assert failed_checks(rec) == set()


@pytest.mark.browser
def test_fixed_canvas_remains_covered_after_scroll():
    _skip_unless("chromium")
    rec = tools_probe.probe(FIXTURE.resolve().as_uri() + "?fault=covered",
                            routes=tuple(ROUTES), browser_name="chromium", settle_ms=0)
    assert rec["status"] == "fail"
    for route in ROUTES:
        assert f"canvas_not_under_footer:{route}" in failed_checks(rec)
        canvas = rec["views"][route]["canvases"][0]
        assert canvas["footer_overlap_px2"] > 0
        assert canvas["after_scroll"]["footer_overlap_px2"] > 0


def test_declared_scroll_needs_accessibility_and_actual_range():
    rec = record()
    seen = rec["views"]["model-studio"]
    good = {"contract": "math", "selector": ".ui-math-scroll", "scroll_width": 600, "client_width": 300,
            "overflow_x": "auto", "overflow_y": "auto", "client_height": 48, "scroll_height": 48,
            "aria_label": "数式", "role": "group", "tab_index": 0,
            "restored": True, "scroll_range": 300}
    seen["child_scrollers"] = [good]
    assert failed_checks(rec) == set()
    for value in (299, 299.5, 300, 300.5, 301):
        seen["child_scrollers"] = [{**good, "scroll_range": value}]
        assert failed_checks(rec) == set()
    for missing in ("client_width", "scroll_width", "scroll_range", "tab_index", "aria_label"):
        seen["child_scrollers"] = [{key: value for key, value in good.items() if key != missing}]
        assert failed_checks(rec) == {"no_unintended_child_h_scroll:model-studio"}
    for overrides in ({"overflow_x": "hidden"}, {"scroll_range": 0}, {"restored": False},
                      {"tab_index": -1}, {"aria_label": ""}, {"contract": "unverified"},
                      {"overflow_y": "hidden", "scroll_height": 120},
                      {"overflow_y": "clip", "scroll_height": 120}, {"overflow_y": None},
                      {"scroll_height": None}, {"client_height": None}, {"scroll_height": True},
                      {"client_width": 0, "scroll_range": 600},
                      {"client_width": -1, "scroll_range": 601},
                      {"client_width": True, "scroll_range": 599},
                      {"scroll_width": 300, "scroll_range": 0},
                      {"scroll_range": 298.99}, {"scroll_range": 301.01}, {"scroll_range": 10**9},
                      {"scroll_range": float("inf")}, {"scroll_range": float("nan")},
                      {"scroll_range": None}, {"scroll_width": "600"}, {"client_width": None},
                      {"tab_index": True}, {"tab_index": None}, {"aria_label": "  "},
                      {"aria_label": 123}, {"role": []}):
        seen["child_scrollers"] = [{**good, **overrides}]
        assert failed_checks(rec) == {"no_unintended_child_h_scroll:model-studio"}


def test_clipped_hint_requires_real_nonnegative_integer_dimensions():
    rec = record()
    seen = rec["views"]["model-studio"]
    good = {"contract": "clipped-hint", "selector": ".ui-scroll-hint",
            "client_width": 1, "client_height": 1, "scroll_width": 85,
            "position": "absolute", "clip_path": "inset(50%)", "overflow_x": "hidden"}
    failure = {"no_unintended_child_h_scroll:model-studio"}
    for size in (0, 1):
        seen["child_scrollers"] = [{**good, "client_width": size, "client_height": size}]
        assert failed_checks(rec) == set()
    for key in ("client_width", "client_height"):
        for value in (None, True, False, -1, .5, float("inf"), float("nan"), "1", 2):
            seen["child_scrollers"] = [{**good, key: value}]
            assert failed_checks(rec) == failure
    for value in (None, True, -1, 0, 1, 2, 3.5, float("inf"), "600"):
        seen["child_scrollers"] = [{**good, "scroll_width": value}]
        assert failed_checks(rec) == failure
    for key in ("client_width", "client_height", "scroll_width"):
        seen["child_scrollers"] = [{k: v for k, v in good.items() if k != key}]
        assert failed_checks(rec) == failure
    for overrides in ({"position": "relative"}, {"clip_path": "none"}, {"overflow_x": "auto"}):
        seen["child_scrollers"] = [{**good, **overrides}]
        assert failed_checks(rec) == failure


@pytest.mark.browser
@pytest.mark.parametrize("browser_name", ["chromium", "webkit"])
def test_observed_clipped_hint_accepts_zero_or_one_client_pixel(browser_name):
    _skip_unless(browser_name)
    from playwright.sync_api import sync_playwright

    with sync_playwright() as runtime:
        browser = getattr(runtime, browser_name).launch()
        try:
            for width in (320, 1280):
                for theme in ("light", "dark"):
                    page = browser.new_page(viewport={"width": width, "height": 800},
                                            color_scheme=theme)
                    try:
                        for size in (0, 1):
                            page.set_content(
                                '<span class="ui-scroll-hint" style="position:absolute;'
                                'clip-path:inset(50%);overflow:hidden;border:1px solid;'
                                f'white-space:nowrap;width:{size}px;height:{size}px">'
                                '日本語 ABC</span>')
                            rows = page.evaluate(tools_probe._OBSERVE)["child_scrollers"]
                            assert len(rows) == 1, rows
                            row = rows[0]
                            assert row["contract"] == "clipped-hint"
                            assert row["client_width"] == row["client_height"] == size
                            assert tools_probe._intentional_scroll(row), row
                    finally:
                        page.close()
        finally:
            browser.close()


@pytest.mark.browser
def test_declared_but_noninteractive_scroll_is_not_accepted():
    _skip_unless("chromium")
    rec = tools_probe.probe(FIXTURE.resolve().as_uri() + "?fault=clipped-scroll",
                            routes=tuple(ROUTES), browser_name="chromium", settle_ms=0)
    assert rec["status"] == "fail"
    for route in ROUTES:
        assert f"no_unintended_child_h_scroll:{route}" in failed_checks(rec)


@pytest.mark.browser
@pytest.mark.parametrize("browser_name", ["chromium", "webkit"])
@pytest.mark.parametrize("attrs,overflow,wide,expected", [
    ("", "auto", True, "unintended"),
    ("data-ui-math-scroll", "auto", True, "math"),
    ("data-ui-scroll", "hidden", True, "unintended"),
    ("", "auto", False, "absent"),
])
def test_scroll_discovery_survives_class_rename(tmp_path, browser_name, attrs, overflow, wide, expected):
    _skip_unless(browser_name)
    source = FIXTURE.read_text(encoding="utf-8")
    source = source.replace('class="ui-math-scroll"',
                            f'class="renamed-box" {attrs} style="overflow-x:{overflow};max-width:100%"')
    if not wide:
        source = source.replace("min-width:600px", "min-width:120px")
    target = tmp_path / "tools.html"
    target.write_text(source, encoding="utf-8")
    rec = tools_probe.probe(str(target), routes=tuple(ROUTES),
                            browser_name=browser_name, settle_ms=0)
    failures = {c["name"] for c in rec["checks"] if not c["ok"]}
    for route in ROUTES:
        rows = [row for row in rec["views"][route]["child_scrollers"]
                if row["selector"] == "div.renamed-box"]
        check = f"no_unintended_child_h_scroll:{route}"
        if expected == "absent":
            assert rows == []
            assert check not in failures
        else:
            assert len(rows) == 1
            assert rows[0]["scroll_width"] > rows[0]["client_width"]
            assert (check in failures) == (expected == "unintended")
            if expected == "math":
                assert rows[0]["contract"] == "math"
                assert rows[0]["restored"] is True


@pytest.mark.browser
@pytest.mark.parametrize("browser_name", ["chromium", "webkit"])
@pytest.mark.parametrize("direction", ["ltr", "rtl"])
def test_smooth_scroll_contract(tmp_path, browser_name, direction):
    _skip_unless(browser_name)
    source = FIXTURE.read_text(encoding="utf-8")
    source = source.replace('class="ui-math-scroll"',
                            f'class="ui-math-scroll" dir="{direction}" style="scroll-behavior:smooth"')
    target = tmp_path / "tools.html"
    target.write_text(source, encoding="utf-8")
    rec = tools_probe.probe(str(target), routes=tuple(ROUTES),
                            browser_name=browser_name, settle_ms=0)
    assert rec["status"] == "pass", rec["checks"]
    for route in ROUTES:
        rows = [row for row in rec["views"][route]["child_scrollers"]
                if row["contract"] == "math"]
        assert len(rows) == 1
        row = rows[0]
        assert abs(row["scroll_range"] - (row["scroll_width"] - row["client_width"])) <= 1
        assert row["restored"] is True


@pytest.mark.browser
@pytest.mark.parametrize("browser_name", ["chromium", "webkit"])
@pytest.mark.parametrize("overflow,tall", [("auto", False), ("auto", True), ("hidden", False), ("hidden", True)])
def test_horizontal_scroll_waiver_does_not_hide_vertical_clipping(tmp_path, browser_name, overflow, tall):
    _skip_unless(browser_name)
    source = FIXTURE.read_text(encoding="utf-8")
    source = source.replace('class="ui-math-scroll"',
                            f'class="ui-math-scroll" style="height:48px;overflow-y:{overflow}"')
    source = source.replace("min-width:600px", f"min-width:600px;height:{120 if tall else 24}px")
    target = tmp_path / "tools.html"
    target.write_text(source, encoding="utf-8")
    rec = tools_probe.probe(str(target), routes=tuple(ROUTES),
                            browser_name=browser_name, settle_ms=0)
    failures = {c["name"] for c in rec["checks"] if not c["ok"]}
    for route in ROUTES:
        rows = [row for row in rec["views"][route]["child_scrollers"] if row["contract"] == "math"]
        assert len(rows) == 1
        row = rows[0]
        assert row["overflow_y"] == overflow
        assert (row["scroll_height"] > row["client_height"]) is tall
        assert row["restored"] is True
        assert abs(row["scroll_range"] - (row["scroll_width"] - row["client_width"])) <= 1
        assert (f"no_unintended_child_h_scroll:{route}" in failures) is (overflow == "hidden" and tall)
