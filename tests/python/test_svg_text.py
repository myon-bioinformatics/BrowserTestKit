"""Solid SVG paint and transformed em size, including inherited line failures."""

import importlib.util
import math
from pathlib import Path

import pytest

from btklib.svg_text import evaluate_svg_text, observe_svg_text


ROOT = Path(__file__).resolve().parents[2]


def observation(**changes):
    return {"label": "状態ABC123", "font_size": 1, "matrix": [14.4, 0, 0, 14.4],
            "box": {"x": 0, "y": 0, "width": 100, "height": 15}, "advance": 7,
            "visible": True, "fill": "rgb(0, 0, 0)", "fill_opacity": 1, "opacity": 1,
            "background": "rgb(255, 255, 255)", "unsupported": [], "lines": [], **changes}


def evaluate(value, **thresholds):
    return evaluate_svg_text(value, **{"minimum_css_px": 12, "minimum_contrast": 4.5, **thresholds})


@pytest.mark.parametrize("matrix, expected", [
    ([0, 14.4, -14.4, 0], 14.4),
    ([18, 0, 0, 12], 12),
    ([14.4, 0, 14.4, 14.4], 14.4 * (math.sqrt(5) - 1) / 2),
    ([14.4, 0, 0, 0], 0),
])
def test_effective_size_accounts_for_rotation_stretch_shear_and_flattening(matrix, expected):
    result = evaluate(observation(matrix=matrix))
    assert result["font_css_px"] == pytest.approx(expected)
    assert (result["status"] == "pass") == (expected >= 12)


@pytest.mark.parametrize("changes, status, reason", [
    ({"fill": "none"}, "fail", "contrast_ratio"),
    ({"fill": "rgba(0, 0, 0, 0)"}, "fail", "contrast_ratio"),
    ({"fill_opacity": .01}, "fail", "contrast_ratio"),
    ({"opacity": .01}, "fail", "contrast_ratio"),
    ({"visible": False}, "fail", "invisible"),
    ({"font_size": .05}, "fail", "font_css_px"),
    ({"matrix": None}, "fail", "font_css_px"),
    ({"advance": 0}, "fail", "empty_geometry"),
    ({"box": {"width": 0, "height": 15}}, "fail", "empty_geometry"),
    ({"fill": "url(#gradient)"}, "unsupported", "solid_srgb_fill_required"),
    ({"fill": "color(display-p3 0 0 0)"}, "unsupported", "solid_srgb_fill_required"),
    ({"background": "rgba(255, 255, 255, 0.5)"}, "unsupported", "opaque_srgb_background_required"),
    ({"unsupported": ["stroke"]}, "unsupported", "stroke"),
])
def test_measured_failures_and_unsupported_paint_are_distinct(changes, status, reason):
    result = evaluate(observation(**changes))
    assert result["status"] == status
    assert reason in result["failed"] + result["unsupported"]


def test_pure_tspan_groups_keep_the_worst_line_and_all_raw_evidence():
    value = observation(lines=[observation(label="日本語ABC"), observation(label="細い行123", font_size=.05)])
    result = evaluate(value)
    assert result["status"] == "fail" and result["failed"] == ["line_failed"]
    assert result["font_css_px"] == pytest.approx(.72)
    assert result["contrast_ratio"] == 21
    assert result["lines"][1]["label"] == "細い行123"
    assert value["lines"][1]["font_size"] == .05 and "status" not in value


@pytest.mark.parametrize("changes", [{"fill": "none"}, {"fill": "rgba(0, 0, 0, 0)"}, {"fill_opacity": 0}])
def test_no_paint_fails_even_at_the_lowest_contrast_threshold(changes):
    result = evaluate(observation(**changes), minimum_contrast=1)
    assert result["status"] == "fail" and result["failed"] == ["unpainted"]
    assert result["contrast_ratio"] == 1 and result["effective_alpha"] == 0


@pytest.mark.parametrize("thresholds", [
    {"minimum_css_px": 0}, {"minimum_css_px": math.nan},
    {"minimum_css_px": True}, {"minimum_contrast": 22},
])
def test_invalid_thresholds_fail_before_browser_access(thresholds):
    with pytest.raises(ValueError):
        observe_svg_text(object(), background_selector="#ground", **{
            "minimum_css_px": 12, "minimum_contrast": 4.5, **thresholds})


def test_missing_background_selector_fails_before_browser_access():
    with pytest.raises(ValueError, match="background_selector"):
        observe_svg_text(object(), background_selector=" ", minimum_css_px=12, minimum_contrast=4.5)


def test_empty_selection_cannot_pass():
    class EmptyLocator:
        def evaluate_all(self, script, argument):
            return []
    result = observe_svg_text(EmptyLocator(), background_selector="#ground", minimum_css_px=12, minimum_contrast=4.5)
    assert result["status"] == "fail" and result["count"] == 0 and result["items"] == []


@pytest.fixture(scope="module", params=("chromium", "firefox", "webkit"))
def browser_name(request):
    return request.param


@pytest.fixture(scope="module")
def text_browser(browser_name):
    from playwright.sync_api import sync_playwright

    spec = importlib.util.spec_from_file_location("svg_text_browser_finder", ROOT / "btk.py")
    finder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(finder)
    with sync_playwright() as pw:
        engine = getattr(pw, browser_name)
        found = finder.find_browser(browser_name, engine.executable_path)
        browser = engine.launch(**({"executable_path": found["path"]} if found["path"] else {}))
        try:
            yield browser
        finally:
            browser.close()


@pytest.mark.browser
@pytest.mark.parametrize("width", (320, 1280))
@pytest.mark.parametrize("dark", (False, True))
def test_browser_observes_lines_and_rejects_size_paint_and_compositing_faults(text_browser, width, dark):
    page = text_browser.new_page(viewport={"width": width, "height": 720})
    ink, ground = ("#d1f7c4", "#101820") if dark else ("#1f2328", "#f6f8fa")
    page.set_content(f"""<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">
      <div id="ground" style="background:{ground};width:300px">
        <svg width="288" height="144" viewBox="0 0 20 10" style="fill:{ink};font-size:1px">
          <text id="group" x="1" y="2"><tspan id="line" x="1" dy="0">日本語ABC123</tspan><tspan x="1" dy="1.5">混合XYZ789</tspan></text>
          <text id="single" x="1" y="6">状態ABé</text>
        </svg>
      </div>""")

    def read(selector="svg > text", background_selector="#ground"):
        return observe_svg_text(page.locator(selector), background_selector=background_selector,
                                minimum_css_px=12, minimum_contrast=4.5)

    try:
        markup = page.locator("#ground").evaluate("e => e.outerHTML")
        initial = read()
        assert initial["status"] == "pass" and initial["count"] == 2, initial
        group, single = initial["items"]
        assert group["font_css_px"] == pytest.approx(14.4)
        assert [line["label"] for line in group["lines"]] == ["日本語ABC123", "混合XYZ789"]
        assert single["label"] == "状態ABé"
        assert all(line["contrast_ratio"] >= 4.5 for line in group["lines"])
        assert page.locator("#ground").evaluate("e => e.outerHTML") == markup

        faults = [
            ("#group", "font-size:.05px", "fail"),
            ("#line", "font-size:.05px", "fail"),
            ("#line", "fill:none", "fail"),
            ("#line", "fill:transparent", "fail"),
            ("#line", "fill-opacity:.01", "fail"),
            ("#line", f"fill:{ground}", "fail"),
            ("#line", "visibility:hidden", "fail"),
            ("svg", "opacity:0", "fail"),
            ("#ground", "background-image:linear-gradient(white,black)", "unsupported"),
            ("#ground", "background-color:transparent", "unsupported"),
            ("#ground", "display:contents", "unsupported"),
            ("#ground", "opacity:.5", "unsupported"),
            ("svg", "filter:blur(2px)", "unsupported"),
            ("#line", "stroke:red", "unsupported"),
            ("#line", "clip-path:inset(100%)", "unsupported"),
        ]
        for selector, css, status in faults:
            target = page.locator(selector)
            previous = target.get_attribute("style")
            target.evaluate("(e, css) => e.style.cssText += ';' + css", css)
            try:
                result = read()
                assert result["status"] == status, (selector, css, result)
                assert result["items"][0]["label"] == group["label"]
            finally:
                target.evaluate("(e, s) => s === null ? e.removeAttribute('style') : e.setAttribute('style', s)", previous)
            assert read()["status"] == "pass"

        previous_ground = page.locator("#ground").get_attribute("style")
        previous_svg = page.locator("svg").get_attribute("style")
        page.locator("#ground").evaluate("e => e.style.visibility = 'hidden'")
        page.locator("svg").evaluate("e => e.style.visibility = 'visible'")
        try:
            hidden_ground = read()
            assert hidden_ground["status"] == "unsupported", hidden_ground
            leaf = hidden_ground["items"][0]["lines"][0]
            assert leaf["visible"] and not leaf["background_visible"], leaf
            assert "background_not_painted" in leaf["unsupported"]
            assert leaf["contrast_ratio"] is None
        finally:
            page.locator("#ground").evaluate("(e, s) => e.setAttribute('style', s)", previous_ground)
            page.locator("svg").evaluate("(e, s) => e.setAttribute('style', s)", previous_svg)
        assert read()["status"] == "pass"

        line = page.locator("#line")
        line.evaluate("e => {e.setAttribute('textLength','0.1'); e.setAttribute('lengthAdjust','spacingAndGlyphs')}")
        try:
            compressed = read()
            assert compressed["status"] == "unsupported", compressed
            assert "text_length_adjustment" in compressed["items"][0]["lines"][0]["unsupported"]
        finally:
            line.evaluate("e => {e.removeAttribute('textLength'); e.removeAttribute('lengthAdjust')}")
        assert read()["status"] == "pass"

        page.locator("#group").evaluate("e => {e.setAttribute('textLength','0.1'); e.setAttribute('lengthAdjust','spacingAndGlyphs')}")
        try:
            compressed_line = read("#line")
            assert compressed_line["status"] == "unsupported", compressed_line
            assert "text_length_adjustment" in compressed_line["items"][0]["unsupported"]
        finally:
            page.locator("#group").evaluate("e => {e.removeAttribute('textLength'); e.removeAttribute('lengthAdjust')}")
        assert read()["status"] == "pass"

        page.locator("#single").evaluate("e => e.setAttribute('transform', 'matrix(1 0 1 1 0 0)')")
        try:
            sheared = read()["items"][1]
            assert sheared["status"] == "fail" and sheared["font_css_px"] < 12, sheared
        finally:
            page.locator("#single").evaluate("e => e.removeAttribute('transform')")
        assert read()["status"] == "pass"

        assert read("#missing")["status"] == "fail"
        assert read(background_selector="#missing")["status"] == "unsupported"
        assert read("#ground")["status"] != "pass"
        page.locator("#group").evaluate("e => e.append(document.createTextNode('unwrapped'))")
        try:
            mixed = read()
            assert mixed["status"] == "unsupported", mixed
            assert "mixed_or_unsupported_text" in mixed["items"][0]["unsupported"]
        finally:
            page.locator("#group").evaluate("e => e.lastChild.remove()")
        assert read()["status"] == "pass"
        assert page.locator("#ground").evaluate("e => e.outerHTML") == markup
    finally:
        page.close()
