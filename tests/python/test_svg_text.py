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
            "background": "rgb(255, 255, 255)", "background_visible": True,
            "background_kind": "css_ancestor", "unsupported": [],
            "line_count": len(changes["lines"]) if isinstance(changes.get("lines"), list) else 0,
            "lines": [], **changes}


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
    ({"label": ""}, "fail", "blank_label"),
    ({"label": "   "}, "fail", "blank_label"),
    ({"label": "\u00a0\u3000"}, "fail", "blank_label"),
    ({"label": "\u00a0\u200b\u3000"}, "fail", "blank_label"),
    ({"label": "\u00a0\u2060\u00a0"}, "fail", "blank_label"),
    ({"label": "\u00a0\u200c\u200d\ufeff"}, "fail", "blank_label"),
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


@pytest.mark.parametrize("field, value, reason", [
    ("background_visible", False, "background_not_painted"),
    ("background_visible", None, "background_visibility_unverified"),
    ("background_visible", 1, "background_visibility_unverified"),
    ("background_kind", "guess", "invalid_background_kind"),
    ("visible", "true", "invalid_visibility_evidence"),
    ("unsupported", None, "invalid_unsupported_evidence"),
    ("lines", None, "invalid_line_evidence"),
    ("lines", [None], "invalid_line_evidence"),
    ("line_count", None, "invalid_line_count_evidence"),
    ("line_count", False, "invalid_line_count_evidence"),
    ("line_count", -1, "invalid_line_count_evidence"),
    ("line_count", 1, "invalid_line_count_evidence"),
])
def test_raw_svg_evidence_cannot_pass_when_required_fields_are_invalid(field, value, reason):
    raw = observation(**{field: value})
    result = evaluate(raw)
    assert result["status"] == "unsupported"
    assert reason in result["unsupported"]
    assert result["contrast_ratio"] is None
    assert "status" not in raw


@pytest.mark.parametrize("field, reason", [
    ("background_visible", "background_visibility_unverified"),
    ("background_kind", "invalid_background_kind"),
    ("visible", "invalid_visibility_evidence"),
    ("unsupported", "invalid_unsupported_evidence"),
    ("lines", "invalid_line_evidence"),
    ("line_count", "invalid_line_count_evidence"),
])
def test_raw_svg_evidence_cannot_pass_when_required_fields_are_missing(field, reason):
    raw = observation()
    del raw[field]
    result = evaluate(raw)
    assert result["status"] == "unsupported"
    assert reason in result["unsupported"]
    assert field not in raw



@pytest.mark.parametrize("changes, reason", [
    ({"box": None}, "invalid_box_evidence"),
    ({"box": []}, "invalid_box_evidence"),
    ({"box": {"width": 100, "height": 15}}, "invalid_box_evidence"),
    ({"box": {"x": math.nan, "y": 0, "width": 100, "height": 15}}, "invalid_box_evidence"),
    ({"advance": None}, "invalid_advance_evidence"),
    ({"advance": True}, "invalid_advance_evidence"),
    ({"fill": 123}, "solid_srgb_fill_required"),
    ({"background": []}, "opaque_srgb_background_required"),
])
def test_malformed_geometry_and_paint_receipts_are_unsupported(changes, reason):
    raw = observation(**changes)
    result = evaluate(raw)
    assert result["status"] == "unsupported"
    assert reason in result["unsupported"]
    assert result["contrast_ratio"] is None
    assert "status" not in raw
    group = evaluate(observation(lines=[raw]))
    assert group["status"] == "unsupported"
    assert "line_unsupported" in group["unsupported"]



@pytest.mark.parametrize("coordinate,extent", [("x", "width"), ("y", "height")])
def test_corrupted_svg_geometry_never_passes_or_raises_incidental_overflow(coordinate, extent):
    raw = observation(background_kind="svg_rect",
                      background_box={"x": 0, "y": 0, "width": 120, "height": 20})
    for changes in (
        {"box": dict(raw["box"], **{coordinate: 10**400})},
        {"background_box": dict(raw["background_box"], **{extent: 10**400})},
        {"box": dict(raw["box"], **{coordinate: 1.7e308, extent: 9e307}),
         "background_box": dict(raw["background_box"], **{coordinate: 1e308, extent: 9e307})},
    ):
        altered = dict(raw, **changes)
        checked = evaluate(altered)
        assert checked["status"] == "unsupported", checked
        assert "background_rect_not_containing_text" in checked["unsupported"]
        assert "status" not in altered
    for value in (10**400, -10**400):
        altered = dict(observation(), box=dict(raw["box"], **{coordinate: value}))
        assert "invalid_box_evidence" in evaluate(altered)["unsupported"]
    assert evaluate(raw)["status"] == "pass"


def test_format_controls_with_visible_content_keep_raw_label():
    label = "日本語\u200dABC"
    result = evaluate(observation(label=label))
    assert result["status"] == "pass" and result["label"] == label


def test_pure_tspan_groups_keep_the_worst_line_and_all_raw_evidence():
    value = observation(label="日本語ABC細い行123",
                        lines=[observation(label="日本語ABC"), observation(label="細い行123", font_size=.05)])
    result = evaluate(value)
    assert result["status"] == "fail" and result["failed"] == ["line_failed"]
    assert result["font_css_px"] == pytest.approx(.72)
    assert result["contrast_ratio"] == 21
    assert result["lines"][1]["label"] == "細い行123"
    assert value["lines"][1]["font_size"] == .05 and "status" not in value


def test_group_opacity_receipt_cannot_be_missing_invalid_or_contradict_its_lines():
    first = observation(label="日本語ABC")
    second = observation(label="混合XYZ")
    raw = observation(label="日本語ABC混合XYZ", lines=[first, second])
    assert evaluate(raw)["status"] == "pass"
    missing = dict(raw)
    del missing["opacity"]
    for altered in (missing, *(dict(raw, opacity=value) for value in
                              (None, True, -.1, 1.1, math.nan, math.inf))):
        result = evaluate(altered)
        assert result["status"] == "unsupported", result
        assert "invalid_opacity" in result["unsupported"]
    for opacity in (0, .01, .5, .8, .999):
        result = evaluate(dict(raw, opacity=opacity))
        assert result["status"] == "unsupported", result
        assert "inconsistent_group_opacity" in result["unsupported"]
    coherent = dict(raw, opacity=.9, lines=[dict(first, opacity=.8), dict(second, opacity=.9)])
    assert evaluate(coherent)["status"] == "pass"
    inconsistent = dict(coherent, lines=[dict(first, opacity=.8), second])
    assert evaluate(inconsistent)["status"] == "unsupported"
    nested = observation(label=raw["label"], lines=[dict(raw, opacity=.8)])
    result = evaluate(nested)
    assert result["status"] == "unsupported"
    assert "inconsistent_group_opacity" in result["lines"][0]["unsupported"]
    assert evaluate(dict(raw, opacity=.01, lines=[dict(first, opacity=.01),
                                                  dict(second, opacity=.01)]))["status"] == "fail"
    # Unlike group compositing opacity, visibility and fill can be overridden.
    assert evaluate(dict(raw, visible=False))["status"] == "pass"
    assert evaluate(dict(raw, fill="none", fill_opacity=0))["status"] == "pass"
    assert evaluate(dict(raw, opacity=.9, lines=[dict(first, opacity=.9),
                                                 dict(second, opacity=.9)]))["status"] == "pass"
    assert raw["opacity"] == 1 and raw["lines"] == [first, second]
    assert "status" not in raw and "status" not in first and "status" not in second


def test_group_fill_opacity_receipt_is_valid_even_when_children_override_it():
    child = observation(label="日本語ABC")
    raw = observation(label=child["label"], lines=[child])
    missing = dict(raw)
    del missing["fill_opacity"]
    for altered in (missing, *(dict(raw, fill_opacity=value) for value in
                              (None, True, -.1, 1.1, math.nan, math.inf, 10**400, "1"))):
        checked = evaluate(altered)
        assert checked["status"] == "unsupported", checked
        assert "invalid_opacity" in checked["unsupported"]
        assert "status" not in altered
        nested = observation(label=raw["label"], lines=[altered])
        assert "line_unsupported" in evaluate(nested)["unsupported"]
    for opacity in (0, .3, 1):
        assert evaluate(dict(raw, fill_opacity=opacity))["status"] == "pass"
    assert evaluate(dict(raw, lines=[dict(child, fill_opacity=0)]))["status"] == "fail"
    assert raw["fill_opacity"] == 1 and "status" not in raw and "status" not in child


def test_group_background_receipt_must_use_one_mode_and_one_svg_rect():
    rect = {"background_kind": "svg_rect",
            "background_box": {"x": 0, "y": 0, "width": 120, "height": 20}}
    first = observation(label="日本語ABC", **rect)
    second = observation(label="混合XYZ", **rect)
    raw = observation(label=first["label"] + second["label"], lines=[first, second], **rect)
    css = observation(label=first["label"], lines=[observation(label=first["label"])])
    missing = dict(raw)
    del missing["background"]
    for altered in (
        dict(raw, lines=[first, dict(second, background_kind="css_ancestor")]),
        missing, dict(raw, background="rgb(0, 0, 0)"),
        dict(raw, lines=[first, dict(second, background="rgb(240, 240, 240)")]),
        dict(raw, lines=[first, dict(second, background_box=dict(rect["background_box"], width=140))]),
        observation(label=raw["label"], lines=[dict(raw, background="rgb(0, 0, 0)")], **rect),
        dict(css, lines=[first]),
    ):
        result = evaluate(altered)
        assert result["status"] == "unsupported", result
        assert "inconsistent_group_background" in result["unsupported"]
        assert "status" not in altered
    assert evaluate(raw)["status"] == "pass"
    assert evaluate(css)["status"] == "pass"
    assert evaluate(dict(raw, background="rgba(255, 255, 255, 1)"))["status"] == "pass"
    # Closest matching CSS ancestor can differ for nested runs.
    assert evaluate(dict(css, background="rgb(240, 240, 240)"))["status"] == "pass"
    assert evaluate(dict(raw, lines=[first, dict(second, fill="rgb(255, 255, 255)")]))["status"] == "fail"
    assert raw["lines"] == [first, second] and "status" not in raw
    assert "status" not in first and "status" not in second


@pytest.mark.parametrize("background", [
    None, [], "transparent", "rgba(255, 255, 255, 0.5)",
    "color(display-p3 1 1 1)", "rgb(256, 255, 255)",
])
def test_css_group_requires_opaque_parent_background_evidence(background):
    child = observation(label="日本語ABC")
    raw = observation(label=child["label"], lines=[child])
    assert evaluate(raw)["status"] == "pass"
    altered = dict(raw, background=background)
    missing = dict(raw)
    del missing["background"]
    for value in (altered, missing):
        checked = evaluate(value)
        assert checked["status"] == "unsupported", checked
        assert "opaque_srgb_background_required" in checked["unsupported"]
        assert checked["lines"][0]["status"] == "pass"
        assert "status" not in value and "status" not in child
        nested = observation(label=child["label"], lines=[value])
        assert evaluate(nested)["status"] == "unsupported"
    # A different, opaque nearest ancestor remains valid.
    assert evaluate(dict(raw, background="rgb(240, 240, 240)"))["status"] == "pass"
    assert evaluate(dict(altered, lines=[dict(child, font_size=.05)]))["status"] == "fail"


def test_group_transform_receipt_cannot_hide_missing_or_invalid_parent_measurement():
    child = observation(label="日本語ABC")
    raw = observation(label=child["label"], lines=[child])
    for field, values in (
        ("matrix", (None, [], [1, 0, 0], [math.nan, 0, 0, 1], [True, 0, 0, 1])),
        ("font_size", (None, True, -1, math.nan, math.inf)),
    ):
        missing = dict(raw)
        del missing[field]
        for altered in (missing, *(dict(raw, **{field: value}) for value in values)):
            checked = evaluate(altered)
            assert checked["status"] == "unsupported", checked
            assert "invalid_group_transform_evidence" in checked["unsupported"]
            assert "status" not in altered
    # A smaller (including zero) inherited em may be overridden by a tspan.
    for size in (0, .05, 1):
        checked = evaluate(dict(raw, font_size=size))
        assert checked["status"] == "pass"
        assert checked["font_css_px"] == pytest.approx(14.4)
    assert evaluate(dict(raw, lines=[dict(child, font_size=.05)]))["status"] == "fail"
    nested = observation(label=raw["label"], lines=[dict(raw, matrix=None)])
    assert "line_unsupported" in evaluate(nested)["unsupported"]
    assert "status" not in raw and "status" not in child


def test_truncated_group_receipt_cannot_hide_a_failed_line():
    raw = observation(label="日本語ABC細い行123", lines=[observation(label="日本語ABC"),
                             observation(label="細い行123", font_size=.05)])
    assert evaluate(raw)["status"] == "fail"
    for remaining in (raw["lines"][:1], []):
        altered = dict(raw, lines=remaining)
        result = evaluate(altered)
        assert result["status"] == "unsupported"
        assert "invalid_line_count_evidence" in result["unsupported"]
    assert len(raw["lines"]) == raw["line_count"] == 2
    assert "status" not in raw


def test_group_labels_reject_substitution_or_reordering_without_new_observation():
    first = observation(label="日本語ABC")
    second = observation(label="混合XYZ")
    raw = observation(label="\n日本語ABC\n 混合XYZ\n", lines=[first, second])
    assert evaluate(raw)["status"] == "pass"
    for altered in (dict(raw, lines=[second, first]), dict(raw, lines=[first, first]),
                    dict(raw, label=None), dict(raw, lines=[first], line_count=1)):
        result = evaluate(altered)
        assert result["status"] == "unsupported"
        assert "inconsistent_line_labels" in result["unsupported"]
    assert raw["lines"] == [first, second] and "status" not in raw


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
        assert group["line_count"] == 2 and single["line_count"] == 0
        # Detached receipt mutations must not silently turn a group into a leaf.
        for remaining in (group["lines"][:1], []):
            truncated = evaluate(dict(group, lines=remaining))
            assert truncated["status"] == "unsupported", truncated
            assert "invalid_line_count_evidence" in truncated["unsupported"]
        for altered in (dict(group, lines=group["lines"][::-1]),
                        dict(group, lines=[group["lines"][0]] * 2),
                        dict(group, lines=group["lines"][:1], line_count=1)):
            detached = evaluate(altered)
            assert detached["status"] == "unsupported", detached
            assert "inconsistent_line_labels" in detached["unsupported"]
        assert evaluate(group)["status"] == "pass"
        for opacity in (None, True, -.1, 1.1, math.nan, math.inf, 0, .01, .5, .999):
            altered = evaluate(dict(group, opacity=opacity))
            assert altered["status"] == "unsupported", altered
        missing = dict(group)
        del missing["opacity"]
        assert evaluate(missing)["status"] == "unsupported"
        assert evaluate(group)["status"] == "pass"
        # Re-evaluate only the existing browser receipt; no new locator read.
        for original in (single, group["lines"][0]):
            for field in ("background_visible", "background_kind", "visible", "unsupported", "lines"):
                altered = dict(original)
                del altered[field]
                assert evaluate(altered)["status"] == "unsupported", (field, altered)
                assert field in original
            altered = dict(original, background_visible=False)
            assert evaluate(altered)["status"] == "unsupported"
            for altered in (dict(original, box=None),
                            dict(original, box={"width": 100, "height": 15}),
                            dict(original, advance=None),
                            dict(original, fill=123)):
                assert evaluate(altered)["status"] == "unsupported"
            assert evaluate(original)["status"] == "pass"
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

        # Nonbreaking spaces have advance but do not paint a readable label.
        target = page.locator("#single")
        original_text = target.text_content()
        for label in ("\u00a0" * 4, "\u00a0\u200b\u3000", "\u00a0\u2060\u00a0"):
            target.evaluate("(e, value) => e.textContent = value", label)
            try:
                blank = read("#single")["items"][0]
                assert blank["label"] == label and blank["advance"] > 0, blank
                assert blank["status"] == "fail" and "blank_label" in blank["failed"], blank
                assert evaluate(blank, minimum_contrast=1)["status"] == "fail"
            finally:
                target.evaluate("(e, value) => e.textContent = value", original_text)
            assert read()["status"] == "pass"
        visible_label = "日本語\u200dABC"
        target.evaluate("(e, value) => e.textContent = value", visible_label)
        try:
            visible = read("#single")["items"][0]
            assert visible["status"] == "pass" and visible["label"] == visible_label, visible
        finally:
            target.evaluate("(e, value) => e.textContent = value", original_text)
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


@pytest.mark.browser
@pytest.mark.parametrize("width", (320, 1280))
@pytest.mark.parametrize("dark", (False, True))
def test_css_background_requires_painted_layout_surface(text_browser, width, dark):
    page = text_browser.new_page(viewport={"width": width, "height": 720})
    ink, ground = ("#ffffff", "#000000") if dark else ("#000000", "#ffffff")
    try:
        # The two internal SVG nodes expose computed background-color and
        # positive geometry, but do not paint that color behind their text.
        page.set_content(f"""<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">
          <body style="margin:0;background:{ink}">
          <div class="ground" style="background:{ground};width:288px">
            <svg width="288" height="120" style="display:block">
              <text class="label" x="12" y="40" font-size="20" fill="{ink}">HTML ABC</text>
            </svg>
          </div>
          <svg class="ground" width="288" height="120" style="display:block;background:{ground}">
            <text class="label" x="12" y="40" font-size="20" fill="{ink}">SVG ABC</text>
          </svg>
          <svg width="288" height="120" style="display:block">
            <g class="ground" style="background:{ground}">
              <rect width="288" height="120" fill="none"/>
              <text class="label" x="12" y="40" font-size="20" fill="{ink}">GROUP ABC</text>
            </g>
          </svg>
          <svg width="288" height="120" style="display:block">
            <svg class="ground" width="288" height="120" style="background:{ground}">
              <text class="label" x="12" y="40" font-size="20" fill="{ink}">INNER ABC</text>
            </svg>
          </svg></body>""")
        receipt = observe_svg_text(page.locator(".label"), background_selector=".ground",
                                   minimum_css_px=12, minimum_contrast=4.5)
        assert receipt["count"] == 4 and receipt["status"] == "unsupported", receipt
        items = receipt["items"]
        assert [row["label"] for row in items] == ["HTML ABC", "SVG ABC", "GROUP ABC", "INNER ABC"]
        assert [row["status"] for row in items] == ["pass", "pass", "unsupported", "unsupported"], receipt
        assert all(row["background"] == items[0]["background"] for row in items)
        for row in items[2:]:
            assert row["background_box"]["width"] > 0 and row["background_box"]["height"] > 0
            assert not row["background_visible"]
            assert "css_background_not_svg_paint" in row["unsupported"]
            assert row["contrast_ratio"] is None
            assert evaluate(row)["status"] == "unsupported"
    finally:
        page.close()


def test_invalid_background_kind_rejects_before_browser_access():
    with pytest.raises(ValueError, match="background_kind"):
        observe_svg_text(object(), background_selector="#ground", background_kind="guess",
                         minimum_css_px=12, minimum_contrast=4.5)


def test_svg_rect_evidence_can_be_reused_without_another_browser_call():
    class Locator:
        calls = 0

        def evaluate_all(self, script, argument):
            self.calls += 1
            assert argument == {"backgroundSelector": "#paper", "backgroundKind": "svg_rect"}
            return [observation(background_kind="svg_rect",
                                background_box={"x": 0, "y": 0, "width": 120, "height": 20})]

    locator = Locator()
    receipt = observe_svg_text(locator, background_selector="#paper", background_kind="svg_rect",
                               minimum_css_px=12, minimum_contrast=4.5)
    assert receipt["status"] == "pass"
    item = receipt["items"][0]
    assert evaluate(item, minimum_css_px=15)["status"] == "fail"
    assert evaluate(item, minimum_contrast=7)["status"] == "pass"
    assert locator.calls == 1
    assert item["status"] == "pass"
    outside = dict(item, background_box={"x": 0, "y": 0, "width": 90, "height": 20})
    assert evaluate(outside)["status"] == "unsupported"


@pytest.mark.parametrize("requested, substituted", [
    ("svg_rect", "css_ancestor"),
    ("css_ancestor", "svg_rect"),
])
def test_observed_background_kind_must_match_request(requested, substituted):
    paper = {"x": 0, "y": 0, "width": 120, "height": 20}
    correct = observation(background_kind=requested, background_box=paper)
    wrong = observation(background_kind=substituted, background_box=paper)
    group = observation(background_kind=substituted, background_box=paper,
                        lines=[wrong])
    # Both receipts are valid in isolation, but not for this request.
    assert evaluate(correct)["status"] == evaluate(wrong)["status"] == "pass"
    assert evaluate(group)["status"] == "pass"

    class Locator:
        calls = 0

        def evaluate_all(self, script, argument):
            self.calls += 1
            assert argument["backgroundKind"] == requested
            return [correct, wrong, group]

    locator = Locator()
    receipt = observe_svg_text(locator, background_selector="#paper",
                               background_kind=requested,
                               minimum_css_px=12, minimum_contrast=4.5)
    assert locator.calls == 1
    assert receipt["status"] == "unsupported"
    assert receipt["count"] == 3
    assert receipt["items"][0]["status"] == "pass"
    for item in receipt["items"][1:]:
        assert item["status"] == "unsupported"
        assert "unexpected_background_kind" in item["unsupported"]
        assert evaluate(item)["status"] == "unsupported"
    assert all("status" not in item and item["unsupported"] == []
               for item in (correct, wrong, group))


@pytest.mark.browser
@pytest.mark.parametrize("width", (320, 1280))
@pytest.mark.parametrize("dark", (False, True))
def test_browser_observes_declared_svg_rect_background(text_browser, width, dark):
    page = text_browser.new_page(viewport={"width": width, "height": 720})
    ink, ground = ("#f6f8fa", "#101820") if dark else ("#1f2328", "#f6f8fa")
    # The HTML background intentionally has the opposite color from the SVG paper.
    page.set_content(f"""<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">
      <div style="background:{ink}">
        <svg width="288" height="144" viewBox="0 0 288 144">
          <rect id="paper" width="288" height="144" fill="{ground}"/>
          <text id="label" x="12" y="42" font-size="16" fill="{ink}">申請状態ABC123長い日本語</text>
          <text id="paper-group" x="12" y="100" font-size="16" fill="{ink}"><tspan>日本語ABC</tspan><tspan>混合XYZ</tspan></text>
        </svg>
      </div>""")
    svg = page.locator("svg")
    original = svg.evaluate("e => e.outerHTML")
    paper = page.locator("#paper")
    label = page.locator("#label")

    def read(selector="#paper"):
        return observe_svg_text(label, background_selector=selector, background_kind="svg_rect",
                                minimum_css_px=12, minimum_contrast=4.5)

    try:
        baseline = read()
        assert baseline["status"] == "pass", baseline
        item = baseline["items"][0]
        assert item["label"] == "申請状態ABC123長い日本語"
        assert item["font_css_px"] == pytest.approx(16)
        assert item["contrast_ratio"] >= 4.5
        assert item["background"] != item["fill"]
        # Observe the real group once; all corruptions below reuse that receipt.
        group_receipt = observe_svg_text(page.locator("#paper-group"), background_selector="#paper",
                                        background_kind="svg_rect", minimum_css_px=12, minimum_contrast=4.5)
        assert group_receipt["status"] == "pass", group_receipt
        group = group_receipt["items"][0]
        assert group["line_count"] == 2
        first, second = group["lines"]
        for altered in (
            dict(group, background=group["fill"]),
            dict(group, background_box=dict(group["background_box"], width=group["background_box"]["width"] + 1)),
            dict(group, lines=[dict(first, background_kind="css_ancestor"), second]),
        ):
            checked = evaluate(altered)
            assert checked["status"] == "unsupported", checked
            assert "inconsistent_group_background" in checked["unsupported"]
        assert evaluate(group)["status"] == "pass"
        for altered in (dict(group, matrix=None), dict(group, font_size=True)):
            checked = evaluate(altered)
            assert checked["status"] == "unsupported", checked
            assert "invalid_group_transform_evidence" in checked["unsupported"]
        checked = evaluate(dict(group, fill_opacity=None))
        assert checked["status"] == "unsupported", checked
        assert "invalid_opacity" in checked["unsupported"]
        # Corrupt detached geometry only: reuse the observed receipt, not another browser read.
        for coordinate, extent in (("x", "width"), ("y", "height")):
            for altered in (
                dict(item, box=dict(item["box"], **{coordinate: 10**400})),
                dict(item, background_box=dict(item["background_box"], **{extent: 10**400})),
                dict(item, box=dict(item["box"], **{coordinate: 1.7e308, extent: 9e307}),
                     background_box=dict(item["background_box"], **{coordinate: 1e308, extent: 9e307})),
            ):
                checked = evaluate(altered)
                assert checked["status"] == "unsupported"
                assert "background_rect_not_containing_text" in checked["unsupported"]
        assert evaluate(item)["status"] == "pass"
        assert svg.evaluate("e => e.outerHTML") == original
        faults = [
            (paper, "fill", ink, "fail", "contrast_ratio"),
            (paper, "fill-opacity", ".5", "unsupported", "background_rect_nonopaque"),
            (paper, "width", "4", "unsupported", "background_rect_not_containing_text"),
            (paper, "rx", "4", "unsupported", "background_rect_rounded"),
            (paper, "transform", "rotate(10)", "unsupported", "background_rect_non_axis_aligned"),
            (paper, "stroke", "red", "unsupported", "background_rect_stroke"),
            (label, "font-size", "2", "fail", "font_css_px"),
            (label, "fill", ground, "fail", "contrast_ratio"),
        ]
        for target, name, value, status, reason in faults:
            previous = target.get_attribute(name)
            target.evaluate("(e, a) => e.setAttribute(a[0], a[1])", [name, value])
            try:
                measured = read()
                observed = measured["items"][0]
                assert measured["status"] == status, (name, value, measured)
                assert reason in observed["failed"] + observed["unsupported"], measured
            finally:
                target.evaluate("(e, a) => a[1] === null ? e.removeAttribute(a[0]) : e.setAttribute(a[0], a[1])",
                                [name, previous])
            assert svg.evaluate("e => e.outerHTML") == original
            assert read()["status"] == "pass"
        # Preserve the exact childNodes position, including whitespace text nodes.
        paper_index = paper.evaluate("e => [...e.parentNode.childNodes].indexOf(e)")
        paper.evaluate("e => e.parentElement.append(e)")
        try:
            measured = read()
            assert measured["status"] == "unsupported", measured
            assert "background_rect_not_before_text" in measured["items"][0]["unsupported"]
        finally:
            paper.evaluate("(e, index) => e.parentNode.insertBefore(e, e.parentNode.childNodes[index])",
                           paper_index)
        assert svg.evaluate("e => e.outerHTML") == original
        assert read()["status"] == "pass"
        paper.evaluate("e => {const copy = e.cloneNode(); copy.id = 'other'; e.after(copy)}")
        try:
            measured = read("rect")
            assert measured["status"] == "unsupported", measured
            assert "background_rect_not_unique_direct_child" in measured["items"][0]["unsupported"]
        finally:
            page.locator("#other").evaluate("e => e.remove()")
        assert read("#missing")["status"] == "unsupported"
        assert read()["status"] == "pass"
        assert svg.evaluate("e => e.outerHTML") == original
    finally:
        page.close()

@pytest.mark.browser
@pytest.mark.parametrize("dark", (False, True))
@pytest.mark.parametrize("width", (320, 1280))
def test_browser_observes_inline_unit_runs_without_ignoring_parent_or_child(text_browser, dark, width):
    page = text_browser.new_page(viewport={"width": width, "height": 360})
    ink, ground = ("#eeeeee", "#101820") if dark else ("#111111", "#ffffff")
    page.set_content(f"""<!doctype html><div id="ground" style="background:{ground};width:300px">
      <svg width="288" height="144" style="fill:{ink};font-size:16px">
        <text id="inline" x="5" y="40">速さ (<tspan id="unit" font-weight="bold">km/h</tspan>)</text>
        <text id="positioned" x="5" y="76">速さ (<tspan x="40">km/h</tspan>)</text>
      </svg></div>""")
    def read(selector="#inline"):
        return observe_svg_text(page.locator(selector), background_selector="#ground",
                                minimum_css_px=12, minimum_contrast=4.5)
    try:
        original = page.locator("#inline").evaluate("e => e.outerHTML")
        receipt = read()
        assert receipt["status"] == "pass", receipt
        item = receipt["items"][0]
        assert item["label"] == "速さ (km/h)" and item["line_count"] == 3
        assert [v["label"] for v in item["lines"]] == ["速さ (", "km/h", ")"]
        assert [v["geometry_kind"] for v in item["lines"]] == ["text_range", "svg_text", "text_range"]
        assert all(v["box"]["width"] > 0 and v["box"]["height"] > 0 for v in item["lines"])
        assert evaluate(item)["status"] == "pass"
        assert evaluate(dict(item, lines=item["lines"][1:]))["status"] == "unsupported"
        assert read("#positioned")["status"] == "unsupported"
        for selector, css in [
            ("#inline", f"fill:{ground}"), ("#unit", f"fill:{ground}"),
            ("#inline", "font-size:6px"), ("#unit", "font-size:6px"),
            ("#unit", "visibility:hidden"),
        ]:
            el = page.locator(selector)
            el.evaluate("(e, css) => e.style.cssText = css", css)
            try:
                bad = read()
                assert bad["status"] == "fail", (selector, css, bad)
                assert bad["items"][0]["failed"] == ["line_failed"]
            finally:
                el.evaluate("e => e.removeAttribute('style')")
            assert read()["status"] == "pass"
        assert page.locator("#inline").evaluate("e => e.outerHTML") == original
    finally:
        page.close()
