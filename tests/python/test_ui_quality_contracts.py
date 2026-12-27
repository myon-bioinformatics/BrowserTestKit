"""🧩 ui_contracts, post-render quality: `contrast` (WCAG text contrast from computed styles) and `tap_target` (minimum size of
interactive elements). The verdicts are made in Python from page evidence, so the rules are tested here without a browser
(judge_contrast, judge_tap_targets, the colour maths); then the page-side evidence is checked in Chromium, Firefox and WebKit
at 320x568, 390x844 and 1440x900 on one fixture section per case; then the `run` command, which launches a browser itself."""
from __future__ import annotations

import json

import pytest

from test_ui_contracts import ENGINES, FIXTURES, _failed, _page, browsers, uc  # noqa: F401  (browsers is a fixture)

SIZES = list(uc.ALL_VIEWPORTS)
CONTRAST = FIXTURES / "contrast-cases.html"
TAP = FIXTURES / "tap-target-cases.html"


# ═══ · colours ════════════════════════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("text,want", [
    ("rgb(0, 0, 0)", (0, 0, 0, 1.0)),
    ("rgba(255, 128, 1, 0.5)", (255, 128, 1, 0.5)),
    ("RGB(1 2 3)", (1, 2, 3, 1.0)),
    ("rgb(1 2 3 / 0.25)", (1, 2, 3, 0.25)),
    ("rgb(1 2 3 / 25%)", (1, 2, 3, 0.25)),
    ("  rgba(1.5, 2.5, 3.5, .5)  ", (1.5, 2.5, 3.5, 0.5)),
    ("color(srgb 1 0.5 0)", (255, 127.5, 0, 1.0)),
    ("color(srgb 0 0 1 / 0.5)", (0, 0, 255, 0.5)),
    ("rgb(255, 255, 255)", (255, 255, 255, 1.0)),
    ("rgba(0, 0, 0, 0)", (0, 0, 0, 0.0)),
])
def test_parse_color_reads_srgb_forms(text, want):
    assert uc.parse_color(text) == want


@pytest.mark.parametrize("text", [
    "lab(50% 40 59)", "oklch(0.5 0.2 30)", "color(display-p3 1 0 0)", "transparent", "red", "", "rgb(1, 2)", "rgb(1, 2, 3, 4, 5)",
    "rgb(256, 0, 0)", "rgb(-1, 0, 0)", "rgba(0, 0, 0, 1.5)", "rgba(0, 0, 0, 150%)", "color(srgb 1.2 0 0)", "color(srgb 0 0 0 / 2)",
    "xrgb(1, 2, 3)", "rgb(1, 2, 3)x", None, 5, ["rgb(1, 2, 3)"],
])
def test_parse_color_refuses_everything_else(text):
    assert uc.parse_color(text) is None


def test_large_text_is_18pt_or_14pt_bold_in_css_px():
    assert (uc.LARGE_PX, uc.LARGE_BOLD_PX) == (24.0, 14 * 96 / 72) and uc.LARGE_BOLD_PX == 18.666666666666668   # exactly 18pt and 14pt
    assert uc.is_large(24, 400) and uc.is_large(24.01, 100) and not uc.is_large(23.99, 400)
    assert uc.is_large(14 * 96 / 72, 700) and uc.is_large(30, 900) and not uc.is_large(18.66, 700)             # 18.66px is a hair under 14pt
    assert uc.is_large(18.6667, 700) and uc.is_large(18.666666, 700) and uc.is_large(23.9995, 400)           # what engines print for 14pt and 18pt
    lowest, lowest_bold = uc.LARGE_PX - uc.FONT_SIZE_ROUNDING_PX, uc.LARGE_BOLD_PX - uc.FONT_SIZE_ROUNDING_PX
    assert uc.is_large(lowest, 400) and uc.is_large(lowest_bold, 700) and not uc.is_large(lowest - 1e-9, 400) and not uc.is_large(lowest_bold - 1e-9, 700)
    assert not uc.is_large(18.665, 700) and not uc.is_large(23.99, 400) and not uc.is_large(23.9985, 400)    # but not a hundredth less
    assert not uc.is_large(14 * 96 / 72, 699) and not uc.is_large(16, 700) and not uc.is_large(14 * 96 / 72, 400)


def _px(top, below=(0.0, 0.0, 0.0, 0.0)):
    return uc._over(top, below)


def test_flatten_composites_text_over_each_background_layer():
    white = ((255, 255, 255, 1.0), 1.0, False)
    clear = ((0, 0, 0, 0.0), 1.0, False)
    # opaque text on white; text alpha; a translucent layer over white; a transparent layer adds nothing
    assert uc._flatten((0, 0, 0, 1.0), [white]) == ((0, 0, 0), (255, 255, 255))
    assert uc._flatten((0, 0, 0, 1.0), [white, clear]) == ((0, 0, 0), (255, 255, 255))
    assert uc._flatten((0, 0, 0, 0.5), [white]) == ((127.5, 127.5, 127.5), (255, 255, 255))
    assert uc._flatten((255, 255, 255, 1.0), [white, ((0, 0, 0, 0.5), 1.0, False)]) == ((255, 255, 255), (127.5, 127.5, 127.5))
    # no layer is opaque: the canvas is white
    assert uc._flatten((0, 0, 0, 1.0), [clear]) == ((0, 0, 0), (255, 255, 255))
    assert uc._flatten((0, 0, 0, 0.0), [clear]) == ((255, 255, 255), (255, 255, 255))


def test_flatten_blends_each_group_at_its_own_opacity():
    black, white, clear = (0, 0, 0, 1.0), ((255, 255, 255, 1.0), 1.0, False), ((0, 0, 0, 0.0), 1.0, False)
    # an element at opacity .5 with its own black background and white text on a white page: the group is half transparent
    assert uc._flatten((255, 255, 255, 1.0), [white, (black, 0.5, False)]) == ((255, 255, 255), (127.5, 127.5, 127.5))
    # opacity on a transparent parent fades the whole child group the same way
    ink, ground = uc._flatten((51, 51, 51, 1.0), [white, (clear[0], 0.35, False), clear])
    assert ink == pytest.approx((183.6,) * 3) and ground == (255, 255, 255)
    # nested groups blend one after the other: a red group at .5 holding a blue group at .5, on white (a product of alphas
    # would give .25 blue + .375 red + .375 white instead)
    _ink, ground = uc._flatten((0, 0, 0, 0.0), [white, ((255, 0, 0, 1.0), 0.5, False), ((0, 0, 255, 1.0), 0.5, False)])
    assert ground == pytest.approx(tuple(0.5 * (0.5 * b + 0.5 * r) + 0.5 * w for r, b, w in zip((255, 0, 0), (0, 0, 255), (255, 255, 255))))
    assert ground == pytest.approx((191.25, 127.5, 191.25))


def test_flatten_keeps_text_and_background_on_one_canvas():
    ink, ground = uc._flatten((10, 20, 30, 1.0), [((200, 100, 50, 1.0), 1.0, False)])
    assert (ink, ground) == ((10, 20, 30), (200, 100, 50))


# ═══ · judge_contrast ═════════════════════════════════════════════════════════════════════════════════════

def _text(color="rgb(34, 34, 34)", bg="rgb(255, 255, 255)", size=16.0, weight=400, **changes):
    item = {"path": "p#t", "text": "文字", "color": color, "size": size, "weight": weight, "compositing": False, "backdrop": None,
            "dark_canvas": False, "chain": [{"bg": bg, "image": False, "opacity": 1.0}]}
    item.update(changes)
    return item


def _verdicts(checks):
    return {name: ok for name, ok, _detail in checks}


def test_contrast_is_judged_per_text_size_class():
    items = [_text(), _text(color="rgb(153, 153, 153)", path="p#low"), _text(color="rgb(138, 138, 138)", size=24.0, path="h1#big"),
             _text(color="rgb(187, 187, 187)", size=24.0, path="h1#bigger")]
    checks, not_checked, counts = uc.judge_contrast(items)
    assert [name for name, _ok, _detail in checks] == ["contrast_normal", "contrast_large", "contrast_observed"] and not_checked == {}
    assert _verdicts(checks) == {"contrast_normal": False, "contrast_large": False, "contrast_observed": True}
    assert checks[0][2] == '2 judged, 1 below 4.5:1: p#low "文字" 2.84:1 (#999999 on #ffffff)'
    assert checks[1][2] == '2 judged, 1 below 3:1: h1#bigger "文字" 1.91:1 (#bbbbbb on #ffffff)'
    checks, _, _ = uc.judge_contrast(items[:1] + items[2:3])
    assert _verdicts(checks) == {"contrast_normal": True, "contrast_large": True, "contrast_observed": True}
    assert [detail for _n, _o, detail in checks] == ["1 judged, 0 below 4.5:1", "1 judged, 0 below 3:1", "2 judged of 2 text element(s)"]


def test_contrast_threshold_is_inclusive_and_configurable():
    item = _text(color="rgb(118, 118, 118)")                         # #767676 on white is 4.54:1
    ratio = uc._overlay().contrast_ratio((118, 118, 118), (255, 255, 255))
    assert 4.54 < ratio < 4.55
    assert _verdicts(uc.judge_contrast([item])[0])["contrast_normal"] is True
    assert _verdicts(uc.judge_contrast([item], normal=ratio)[0])["contrast_normal"] is True
    assert _verdicts(uc.judge_contrast([item], normal=ratio + 1e-9)[0])["contrast_normal"] is False
    large = _text(color="rgb(118, 118, 118)", size=30.0)
    assert _verdicts(uc.judge_contrast([large], large=ratio + 1e-9)[0])["contrast_large"] is False
    assert uc.judge_contrast([item], normal=7)[0][0][2].startswith("1 judged, 1 below 7:1: ")
    assert uc.judge_contrast([item], normal=4.5)[0][0][2] == "1 judged, 0 below 4.5:1"
    assert _verdicts(uc.judge_contrast([_text(color="rgb(119, 119, 119)")])[0])["contrast_normal"] is False   # #777777: 4.48:1


def test_contrast_names_few_offenders_and_counts_the_rest():
    items = [_text(color="rgb(153, 153, 153)", path=f"p#{i}") for i in range(7)]
    (normal, _large, _observed), _, _ = uc.judge_contrast(items)
    one = ' "文字" 2.84:1 (#999999 on #ffffff)'
    assert normal[2] == "7 judged, 7 below 4.5:1: " + "; ".join(f"p#{i}{one}" for i in range(5)) + "; +2 more"
    (normal, _large, _observed), _, _ = uc.judge_contrast(items[:5])
    assert normal[2].endswith(f"p#4{one}")


@pytest.mark.parametrize("changes,reason", [
    ({"compositing": True}, "compositing"),
    ({"backdrop": "media"}, "backdrop_media"),
    ({"backdrop": "painted"}, "backdrop_painted"),
    ({"backdrop": "unknown"}, "backdrop_unknown"),
    ({"chain": [{"bg": "rgb(255, 255, 255)", "image": True, "opacity": 1.0}]}, "background_image"),
    ({"chain": [{"bg": "rgba(0, 0, 0, 0)", "image": False, "opacity": 1.0}], "dark_canvas": True}, "canvas_color_scheme"),
    ({"chain": [{"bg": "rgba(0, 0, 0, 0.5)", "image": False, "opacity": 1.0}], "dark_canvas": True}, "canvas_color_scheme"),
    ({"chain": [{"bg": "rgb(255, 255, 255)", "image": False, "opacity": 0.5}], "dark_canvas": True}, "canvas_color_scheme"),
    ({"chain": [{"bg": "lab(50% 40 59)", "image": False, "opacity": 1.0}]}, "color_format"),
    ({"color": "oklch(0.5 0.2 30)"}, "color_format"),
    ({"color": "color(display-p3 1 0 0)"}, "color_format"),
])
def test_contrast_that_styles_cannot_decide_is_not_checked(changes, reason):
    checks, not_checked, counts = uc.judge_contrast([_text(**changes)])
    assert list(not_checked) == [reason]
    assert not_checked[reason] == '1 text element(s), e.g. p#t "文字"'
    assert [detail for _n, _o, detail in checks] == ["0 judged, 0 below 4.5:1", "0 judged, 0 below 3:1", "0 judged of 1 text element(s)"]
    assert _verdicts(checks)["contrast_observed"] is False


def test_an_opaque_layer_covers_what_is_beneath_it_but_a_translucent_one_does_not():
    solid, clear = {"bg": "rgb(255, 255, 255)", "image": False, "opacity": 1.0}, {"bg": "rgba(0, 0, 0, 0)", "image": False, "opacity": 1.0}
    image, dark = {"bg": "rgba(0, 0, 0, 0)", "image": True, "opacity": 1.0}, {"dark_canvas": True}
    fade = lambda layer, opacity: dict(layer, opacity=opacity)           # noqa: E731

    def reasons(*chain, **changes):
        return set(uc.judge_contrast([_text(chain=list(chain), **changes)])[1])

    # a card over a gradient, or over the dark canvas, is decided
    assert reasons(image, solid, clear) == set() and reasons(clear, solid, clear, **dark) == set() and reasons(image, solid, **dark) == set()
    # an image on or above the text's own layer is not covered; neither is one under a card that is itself faded
    assert reasons(solid, image) == {"background_image"} and reasons(solid, image, **dark) == {"background_image"}
    assert reasons(image, fade(solid, 0.9)) == {"background_image"} and reasons(image, fade(solid, 0.9), **dark) == {"canvas_color_scheme"}
    assert reasons(image, solid, fade(clear, 0.9)) == set()                      # a faded group inside the card changes nothing under it
    assert reasons(fade(clear, 0.9), image, solid) == set()                      # the card covers the image; the fading is outside both
    assert reasons(image, fade(clear, 0.9), solid) == {"background_image"}
    assert reasons(image, solid, dict(solid, image=True)) == {"background_image"}   # a card with its own image covers nothing
    assert reasons(fade(solid, 0.9), clear, **dark) == {"canvas_color_scheme"} and reasons(solid, fade(solid, 0.5), **dark) == set()
    assert reasons(clear, dict(solid, bg="rgba(255, 255, 255, 0.5)")) == set()   # translucent over white canvas is known
    assert reasons(dict(solid, bg="rgba(255, 255, 255, 0.5)"), **dark) == {"canvas_color_scheme"}


def test_contrast_groups_what_it_could_not_check_by_reason():
    items = [_text(compositing=True, path="a"), _text(compositing=True, path="b"), _text(backdrop="media", path="c"), _text()]
    checks, not_checked, counts = uc.judge_contrast(items)
    assert not_checked == {"compositing": '2 text element(s), e.g. a "文字"', "backdrop_media": '1 text element(s), e.g. c "文字"'}
    assert checks[0][2] == "1 judged, 0 below 4.5:1"
    assert uc.judge_contrast([_text(compositing=True, backdrop="media", color="oklch(1 0 0)")])[1].keys() == {"color_format"}
    assert uc.judge_contrast([_text(compositing=True, backdrop="media")])[1].keys() == {"compositing"}


def test_inactive_text_is_counted_and_never_judged_or_listed():
    gone = {"path": "button#off", "text": "無効", "skip": True}
    checks, not_checked, counts = uc.judge_contrast([_text(), gone, dict(gone, path="button#off2")])
    assert checks == [("contrast_normal", True, "1 judged, 0 below 4.5:1"), ("contrast_large", True, "0 judged, 0 below 3:1"),
                      ("contrast_observed", True, "1 judged of 3 text element(s); 2 inactive (exempt)")] and not_checked == {}
    assert counts == {"total": 3, "observed": 1, "skipped": 2, "unchecked": 0}
    only = uc.judge_contrast([gone])[0]                       # nothing left to judge is not a pass
    assert only[2] == ("contrast_observed", False, "0 judged of 1 text element(s); 1 inactive (exempt)")
    assert uc.judge_contrast([_text(skip=None, unevaluated=None)])[0][-1] == ("contrast_observed", True, "1 judged of 1 text element(s)")   # the keys may be there, empty


def test_text_that_styles_cannot_read_is_listed_by_what_it_is():
    items = [_text(), {"path": "input#a", "text": "薄い", "unevaluated": "placeholder"}, {"path": "p#b", "text": "★", "unevaluated": "generated_content"},
             {"path": "p#c", "text": "☆", "unevaluated": "generated_content"}]
    checks, not_checked, counts = uc.judge_contrast(items)
    assert not_checked == {"placeholder": '1 text element(s), e.g. input#a "薄い"', "generated_content": '2 text element(s), e.g. p#b "★"'}
    assert checks[-1] == ("contrast_observed", True, "1 judged of 4 text element(s)") and all(ok for _n, ok, _d in checks)
    assert counts == {"total": 4, "observed": 1, "skipped": 0, "unchecked": 3}


def test_contrast_requires_at_least_one_judged_element():
    assert uc.judge_contrast([]) == ([("contrast_normal", True, "0 judged, 0 below 4.5:1"), ("contrast_large", True, "0 judged, 0 below 3:1"),
                                     ("contrast_observed", False, "0 judged of 0 text element(s)")], {},
                                     {"total": 0, "observed": 0, "skipped": 0, "unchecked": 0})
    for item in (_text(), _text(size=24)):
        assert all(_verdicts(uc.judge_contrast([item])[0]).values())


# ═══ · judge_tap_targets ══════════════════════════════════════════════════════════════════════════════════

def _target(width=44, height=44, **changes):
    item = {"path": "button#b", "name": "保存", "boxes": [[width, height]], "inline": False, "skip": None, "hidden": [], "overflow": None}
    item.update(changes)
    return item


def _tap(items, minimum=40, width=320):
    return {name: (ok, detail) for name, ok, detail in uc.judge_tap_targets(items, width, minimum)[0]}


def test_tap_target_size_needs_both_directions():
    assert uc.judge_tap_targets([], 320) == ([
        ("tap_target_size", True, "0 targets: 0 judged, 0 inline in text (exempt), 0 skipped; 0 smaller than 40px"),
        ("tap_target_visible", True, "0 judged, 0 focusable but not perceivable"),
        ("tap_target_reachable", True, "0 judged, 0 cross the right edge of the 320px viewport"),
        ("tap_target_observed", False, "0 judged of 0 target(s)")], {"total": 0, "observed": 0, "skipped": 0, "unchecked": 0})
    assert uc.judge_tap_targets([_target(), _target(skip="disabled")], 320)[1] == {
        "total": 2, "observed": 1, "skipped": 1, "unchecked": 0}
    assert _tap([_target(40, 40)])["tap_target_size"][0] is True
    for box in ((39, 44), (44, 39), (0, 0), (0, 44), (44, 0), (30, 30)):
        ok, detail = _tap([_target(*box)])["tap_target_size"]
        assert ok is False and detail == ("1 targets: 1 judged, 0 inline in text (exempt), 0 skipped; "
                                          f'1 smaller than 40px: button#b "保存" {box[0]}x{box[1]}'), box
    assert _tap([_target(30, 30)], minimum=30)["tap_target_size"][0] is True
    assert _tap([_target(30, 30)], minimum=31)["tap_target_size"][0] is False


def test_tap_target_size_allows_half_a_pixel_of_layout_rounding():
    assert _tap([_target(39.5, 40)])["tap_target_size"][0] is True and _tap([_target(40, 39.5)])["tap_target_size"][0] is True
    assert _tap([_target(39.49, 40)])["tap_target_size"][0] is False and _tap([_target(40, 39.49)])["tap_target_size"][0] is False
    assert _tap([_target(44, 44)], minimum=44)["tap_target_size"][0] is True


def test_a_label_that_activates_the_control_counts_as_its_target():
    assert _tap([_target(boxes=[[13, 13], [120, 48]])])["tap_target_size"][0] is True
    assert _tap([_target(boxes=[[13, 13], [120, 30]])])["tap_target_size"][0] is False
    assert _tap([_target(boxes=[[13, 13], [30, 48]])])["tap_target_size"][0] is False
    assert _tap([_target(boxes=[[44, 44], [1, 1]])])["tap_target_size"][0] is True
    assert 'button#b "保存" 13x13' in _tap([_target(boxes=[[13, 13], [120, 30]])])["tap_target_size"][1]


def test_inline_targets_in_text_are_exempt_unless_they_have_no_size():
    small = _target(30, 18, inline=True)
    assert _tap([small])["tap_target_size"] == (True, "1 targets: 0 judged, 1 inline in text (exempt), 0 skipped; 0 smaller than 40px")
    assert _tap([_target(0, 0, inline=True)])["tap_target_size"][0] is False
    assert _tap([_target(30, 0, inline=True)])["tap_target_size"][0] is False
    assert _tap([_target(0, 18, inline=True)])["tap_target_size"][0] is False
    assert _tap([_target(1, 1, inline=True)])["tap_target_size"][0] is True and _tap([_target(0.5, 0.5, inline=True)])["tap_target_size"][0] is True
    assert _tap([_target(30, 18)])["tap_target_size"][0] is False
    assert _tap([small])["tap_target_observed"] == (True, "1 judged of 1 target(s)")
    assert _tap([small])["tap_target_visible"][1].startswith("1 judged")        # an exempt target must still be perceivable


def test_targets_that_are_not_rendered_are_counted_not_judged():
    items = [_target(), _target(1, 1, skip="not_rendered"), _target(1, 1, skip="disabled", hidden=["opacity"], overflow=5), _target(1, 1, skip="inert"),
             _target(1, 1, skip="not_rendered")]
    result = _tap(items)
    assert result["tap_target_size"] == (True, "5 targets: 1 judged, 0 inline in text (exempt), 4 skipped (not_rendered 2, disabled 1, inert 1); 0 smaller than 40px")
    assert result["tap_target_visible"] == (True, "1 judged, 0 focusable but not perceivable")
    assert result["tap_target_reachable"] == (True, "1 judged, 0 cross the right edge of the 320px viewport")
    assert result["tap_target_observed"] == (True, "1 judged of 5 target(s)")
    assert _tap(items[1:])["tap_target_observed"] == (False, "0 judged of 4 target(s)")


def test_targets_that_are_there_but_cannot_be_seen_or_tapped_fail():
    items = [_target(hidden=["opacity"], path="button#a"), _target(hidden=["clipped", "aria_hidden"], path="a#b"), _target()]
    ok, detail = _tap(items)["tap_target_visible"]
    assert ok is False
    assert detail == '3 judged, 2 focusable but not perceivable: button#a "保存" (opacity); a#b "保存" (clipped, aria_hidden)'
    assert _tap(items)["tap_target_size"][0] is True and _tap(items)["tap_target_reachable"][0] is True


def test_targets_across_the_right_edge_fail_with_how_far():
    ok, detail = _tap([_target(overflow=212.5)], width=320)["tap_target_reachable"]
    assert ok is False and detail == '1 judged, 1 cross the right edge of the 320px viewport: button#b "保存" by 212.5px'
    assert _tap([_target(overflow=0)])["tap_target_reachable"][0] is False       # 0 is a number: the flag is "not None"
    assert _tap([_target()], width=1440.5)["tap_target_reachable"][1] == "1 judged, 0 cross the right edge of the 1440.5px viewport"


def test_tap_target_details_name_five_offenders_then_the_count():
    items = [_target(10, 10, path=f"b#{i}") for i in range(8)]
    one = ' "保存" 10x10'
    assert _tap(items)["tap_target_size"][1] == (
        "8 targets: 8 judged, 0 inline in text (exempt), 0 skipped; 8 smaller than 40px: "
        + "; ".join(f"b#{i}{one}" for i in range(5)) + "; +3 more")
    assert _tap(items[:5])["tap_target_size"][1].endswith("b#4" + one)


# ═══ · plan options, viewports, CLI ═══════════════════════════════════════════════════════════════════

def test_quality_options_are_validated():
    assert uc._quality_option({}, "min", 40, 1, 200) == 40 and uc._quality_option({"min": 44.5}, "min", 40, 1, 200) == 44.5
    assert uc._quality_option({"min": 1}, "min", 40, 1, 200) == 1 and uc._quality_option({"min": 200}, "min", 40, 1, 200) == 200
    for bad in (0.99, 200.01, -1, True, False, "40", None, [40], float("nan"), float("inf")):
        with pytest.raises(ValueError, match="min must be a number from 1 to 200"):
            uc._quality_option({"min": bad}, "min", 40, 1, 200)
    assert uc._quality_selectors({}, exclude=None) == {"exclude": None}
    assert uc._quality_selectors({"exclude": ".skip"}, exclude=None, selector="a") == {"exclude": ".skip", "selector": "a"}
    for bad in ("", "  ", 5, ["a"], False):
        with pytest.raises(ValueError, match="exclude must be a CSS selector"):
            uc._quality_selectors({"exclude": bad}, exclude=None)
        with pytest.raises(ValueError, match="selector must be a CSS selector"):
            uc._quality_selectors({"selector": bad}, selector="a")


def test_a_bad_option_is_a_failed_error_check():
    from test_ui_contracts import _Page
    for entry, message in (({"contract": "contrast", "normal": 0}, "normal must be a number from 1 to 21"),
                           ({"contract": "contrast", "large": 22}, "large must be a number from 1 to 21"),
                           ({"contract": "contrast", "exclude": ""}, "exclude must be a CSS selector"),
                           ({"contract": "tap_target", "min": "big"}, "min must be a number from 1 to 200"),
                           ({"contract": "tap_target", "selector": 3}, "selector must be a CSS selector"),
                           ({"contract": "tap_target", "exclude": 3}, "exclude must be a CSS selector")):
        record = uc.check(_Page(), entry, touch=False)
        assert record["status"] == "fail" and record["checks"] == [{"name": "error", "ok": False, "detail": f"ValueError: {message}"}]


def test_narrow_viewport_is_for_the_quality_contracts():
    assert list(uc.ALL_VIEWPORTS) == ["320x568", "390x844", "1440x900"] and uc.QUALITY == ("contrast", "tap_target")
    assert uc.NARROW_VIEWPORTS == {"320x568": {"viewport": {"width": 320, "height": 568}, "is_mobile": True, "has_touch": True}}
    assert uc.context_options("320x568", "webkit") == {"viewport": {"width": 320, "height": 568}, "is_mobile": True, "has_touch": True}
    assert uc.context_options("320x568", "firefox") == {"viewport": {"width": 320, "height": 568}, "has_touch": True}
    uc.context_options("320x568", "firefox")["viewport"]["width"] = 1
    assert uc.NARROW_VIEWPORTS["320x568"]["viewport"]["width"] == 320
    assert set(uc.VIEWPORTS) == {"390x844", "1440x900"}                      # the five older contracts keep their two sizes
    for contract in ("contrast", "tap_target"):
        assert uc.required_viewports(contract) == ["320x568", "390x844", "1440x900"]
    for contract in ("dialog", "drawer", "disclosure", "tabs", "gesture"):
        assert uc.required_viewports(contract) == ["390x844", "1440x900"]
    assert set(uc.CONTRACTS) == {"dialog", "drawer", "disclosure", "tabs", "gesture", "contrast", "tap_target", "input_readiness", "signs"}


def _quality_record(contract="contrast", size=(390, 844), **changes):
    names = {"contrast": ("scope_present", "contrast_normal", "contrast_large", "contrast_observed"),
             "tap_target": ("scope_present", "tap_target_size", "tap_target_visible", "tap_target_reachable", "tap_target_observed")}
    record = {"schema": "ui-contract/1", "contract": contract, "name": "css:#sample", "browser": "chromium",
              "viewport": {"width": size[0], "height": size[1]}, "status": "pass", "checks": [{"name": n, "ok": True} for n in names[contract]],
              "url": "https://example.test/page", "plan": uc._quality_plan({"scope": "css:#sample"}, contract),
              "counts": {"total": 1, "observed": 1, "skipped": 0, "unchecked": 0}}
    record.update(changes)
    return record


@pytest.mark.parametrize("contract", ["contrast", "tap_target"])
def test_quality_pass_requires_observation_evidence(contract):
    record = _quality_record(contract=contract)
    assert uc.validate(record) == "pass"
    for name in ("scope_present", f"{contract}_observed"):
        with pytest.raises(uc.InputError, match="^a passing quality record must include each required check exactly once$"):
            uc.validate(dict(record, checks=[c for c in record["checks"] if c["name"] != name]))
    with pytest.raises(uc.InputError, match="^a passing quality record must include each required check exactly once$"):
        uc.validate(dict(record, checks=record["checks"] + [record["checks"][-1]]))
    record["checks"][-1]["ok"] = False
    with pytest.raises(uc.InputError, match="does not follow"):
        uc.validate(record)
    with pytest.raises(uc.InputError, match="observation counts"):
        uc.validate(dict(record, status="fail"))
    record["counts"] = {"total": 1, "observed": 0, "skipped": 1, "unchecked": 0}
    assert uc.validate(dict(record, status="fail")) == "fail"


def test_check_viewports_asks_the_quality_contracts_for_320(tmp_path, capsys):
    from test_ui_contracts import _cli
    records = [_quality_record(size=(390, 844)), _quality_record(size=(1440, 900))]
    code, out, _ = _cli(tmp_path, capsys, records, "--viewports")
    assert code == 1 and out.splitlines()[-1] == "missing contrast css:#sample chromium 320x568"
    code, out, _ = _cli(tmp_path, capsys, records + [_quality_record(size=(320, 568))], "--viewports")
    assert code == 0 and "missing" not in out
    older = [_record_of("dialog", (390, 844)), _record_of("dialog", (1440, 900))]
    code, out, _ = _cli(tmp_path, capsys, older, "--viewports")
    assert code == 0 and "missing" not in out


@pytest.mark.parametrize("contract", ["contrast", "tap_target"])
def test_quality_viewports_cannot_mix_page_or_effective_plan(tmp_path, capsys, contract):
    from test_ui_contracts import _cli
    sizes = [(320, 568), (390, 844), (1440, 900)]
    records = [_quality_record(contract, size) for size in sizes]
    assert _cli(tmp_path, capsys, list(reversed(records)), "--viewports")[0] == 0
    different_page = [*records[:2], dict(records[2], url="https://example.test/other")]
    assert _cli(tmp_path, capsys, different_page, "--viewports")[0] == 1
    option = "normal" if contract == "contrast" else "min"
    other_plan = dict(records[2]["plan"], **{option: 7.0 if contract == "contrast" else 44.0})
    assert _cli(tmp_path, capsys, [*records[:2], dict(records[2], plan=other_plan)], "--viewports")[0] == 1
    assert _cli(tmp_path, capsys, [*records, records[0]], "--viewports")[0] == 1
    for key in ("plan", "url", "counts"):
        missing = {k: v for k, v in records[0].items() if k != key}
        assert _cli(tmp_path, capsys, missing)[0] == 2
    for counts in ({"total": 0, "observed": 0, "skipped": 0, "unchecked": 0},
                   {"total": 2, "observed": 1, "skipped": 0, "unchecked": 0},
                   {"total": 1, "observed": True, "skipped": 0, "unchecked": 0}):
        assert _cli(tmp_path, capsys, dict(records[0], counts=counts))[0] == 2
    unsupported = dict(records[0], status="unsupported", checks=[], unsupported={"reason": "unobserved"})
    del unsupported["counts"]
    assert _cli(tmp_path, capsys, unsupported)[0] == 1


@pytest.mark.parametrize("contract", ["contrast", "tap_target"])
def test_quality_scope_defaults_to_body_and_must_be_a_locator(contract):
    for entry in ({}, {"scope": ""}, {"scope": None}):
        assert uc._quality_plan(entry, contract)["scope"] == "css:body"
    assert uc._quality_plan({"scope": "css:#main"}, contract)["scope"] == "css:#main"
    for bad in (5, ["css:p"], {"a": 1}, "  ", True):
        with pytest.raises(ValueError, match="^scope must be a locator$"):
            uc._quality_plan({"scope": bad}, contract)


@pytest.mark.parametrize("contract", ["contrast", "tap_target"])
def test_quality_pass_names_what_is_wrong_with_its_identity(contract):
    record = _quality_record(contract)
    for plan in (None, "plan", {}, dict(record["plan"], scope="  "), dict(record["plan"], extra=1),
                 {k: v for k, v in record["plan"].items() if k != "exclude"}):
        with pytest.raises(uc.InputError, match="^a passing quality record must contain its effective plan$") as caught:
            uc.validate(dict(record, plan=plan))
        assert isinstance(caught.value.__cause__, ValueError)
    for key in ("url", "name", "browser"):
        for bad in (None, "", "  ", 5):
            with pytest.raises(uc.InputError, match="^a passing quality record must identify its page, name and browser$"):
                uc.validate(dict(record, **{key: bad}))
    for bad in (None, "plan", 5):                                       # whatever the plan holds, it is the receipt's identity
        with pytest.raises(uc.InputError, match="^a passing quality record must contain its effective plan$") as caught:
            uc.validate(dict(record, plan=bad))
        assert str(caught.value.__cause__) == "incomplete plan"


@pytest.mark.parametrize("contract", ["contrast", "tap_target"])
def test_quality_counts_are_checked_even_without_an_observation_check(contract):
    failing = _quality_record(contract, status="fail", checks=[{"name": f"{contract}_size", "ok": False}])
    assert failing["counts"]
    with pytest.raises(uc.InputError, match="^quality observation counts do not follow from its checks$"):
        uc.validate(failing)                                            # counts claim an observation that no check reports
    del failing["counts"]
    assert uc.validate(failing) == "fail"                               # a failure before observation has no counts
    observed = _quality_record(contract)
    for counts in (None, [], "x", {"total": 1}):
        with pytest.raises(uc.InputError, match="^quality observation counts do not follow from its checks$"):
            uc.validate(dict(observed, counts=counts))


def _write(tmp_path, capsys, records, *args):
    from test_ui_contracts import _cli
    return _cli(tmp_path, capsys, records, *args)


def test_check_without_viewports_does_not_match_sizes(tmp_path, capsys):
    twice = [_quality_record(size=(390, 844)), _quality_record(size=(390, 844))]
    code, out, _ = _write(tmp_path, capsys, twice)
    assert code == 0 and "duplicate" not in out and "missing" not in out


def test_check_viewports_names_a_duplicate_and_fails(tmp_path, capsys):
    sizes = [(320, 568), (390, 844), (1440, 900)]
    code, out, _ = _write(tmp_path, capsys, [_quality_record(size=s) for s in sizes] + [_quality_record(size=(390, 844))], "--viewports")
    assert code == 1 and out.splitlines()[-1] == "pass contrast css:#sample chromium 390x844"
    assert "duplicate contrast css:#sample chromium 390x844" in out.splitlines()
    assert "missing" not in out


def test_check_viewports_only_counts_passing_quality_records(tmp_path, capsys):
    sizes = [(320, 568), (390, 844), (1440, 900)]
    passing = [_quality_record(size=s) for s in sizes]
    failing = _quality_record(size=(390, 844), status="fail", checks=[{"name": "contrast_normal", "ok": False}])
    del failing["counts"]
    code, out, _ = _write(tmp_path, capsys, [*passing, failing], "--viewports")
    assert code == 1 and "duplicate" not in out and "missing" not in out   # the failure is its own finding, not a repeated size
    code, out, _ = _write(tmp_path, capsys, [failing], "--viewports")
    assert code == 1 and "missing" not in out                              # a failed quality run does not claim a viewport
    code, out, _ = _write(tmp_path, capsys, [_record_of("dialog", (390, 844))] * 2, "--viewports")
    assert code == 1 and out.splitlines()[-1] == "missing dialog #open chromium 1440x900"
    failed_dialog = dict(_record_of("dialog", (390, 844)), status="fail", checks=[{"name": "opens", "ok": False}])
    code, out, _ = _write(tmp_path, capsys, [failed_dialog], "--viewports")
    assert code == 1 and out.splitlines()[-1] == "missing dialog #open chromium 1440x900"


@pytest.mark.parametrize("contract", ["contrast", "tap_target"])
def test_check_viewports_groups_by_plan_content_not_key_order(tmp_path, capsys, contract):
    sizes = [(320, 568), (390, 844), (1440, 900)]
    records = [_quality_record(contract, size) for size in sizes]
    records[1]["plan"] = dict(reversed(list(records[1]["plan"].items())))
    code, out, _ = _write(tmp_path, capsys, records, "--viewports")
    assert code == 0 and "missing" not in out and "duplicate" not in out
    records[2]["plan"]["scope"] = "css:#あ"                                # a different plan is a different receipt, whatever its spelling
    code, out, _ = _write(tmp_path, capsys, records, "--viewports")
    assert code == 1 and out.count("missing") == 2


def _record_of(contract, size):
    return {"schema": "ui-contract/1", "contract": contract, "name": "#open", "browser": "chromium",
            "viewport": {"width": size[0], "height": size[1]}, "status": "pass", "checks": [{"name": "opens", "ok": True}]}


def test_check_lists_what_failed_and_what_was_not_checked(tmp_path, capsys):
    from test_ui_contracts import _cli
    record = _quality_record(status="fail", checks=[{"name": "contrast_normal", "ok": False}, {"name": "contrast_large", "ok": True}],
                             not_checked={"background_image": "1 text element(s)", "iframe": "1 frame(s) are not entered"})
    del record["counts"]  # a failure before observation has no counts
    code, out, _ = _cli(tmp_path, capsys, record)
    assert code == 1 and out == "fail contrast css:#sample chromium 390x844 (contrast_normal; not checked: background_image, iframe)\n"


# ═══ · page-side evidence in real browsers ════════════════════════════════════════════════════════════════

def _record(page, contract, scope, **options):
    record = uc.check(page, {"contract": contract, "scope": f"css:#{scope}", **options}, touch=True)
    assert uc.validate(json.loads(json.dumps(record))) == record["status"]
    return record


CONTRAST_CASES = {            # section id → (failed checks, not_checked keys, judged normal, judged large)
    "ok-plain": (set(), set(), 1, 0), "ok-large": (set(), set(), 0, 1), "ok-edge": (set(), set(), 1, 0),
    "ok-bold-large": (set(), set(), 0, 1), "ok-card": (set(), set(), 1, 0), "ok-opacity": (set(), set(), 1, 0),
    "ok-form": (set(), set(), 3, 0), "ok-hidden": (set(), set(), 1, 0),
    "low": ({"contrast_normal"}, set(), 1, 0), "edge": ({"contrast_normal"}, set(), 1, 0),
    "large-low": ({"contrast_large"}, set(), 0, 1), "bold-low": ({"contrast_normal", "contrast_large"}, set(), 1, 1),
    "alpha": ({"contrast_normal"}, set(), 1, 0), "faded": ({"contrast_normal"}, set(), 1, 0),
    "dark-on-dark": ({"contrast_normal"}, set(), 1, 0), "nested": ({"contrast_normal"}, set(), 1, 0),
    "input-low": ({"contrast_normal"}, set(), 1, 0),
    "ok-inactive": (set(), set(), 2, 0), "inactive-legend": ({"contrast_normal"}, set(), 2, 0), "inert-judged": ({"contrast_normal"}, set(), 1, 0),
    "lg-14pt": ({"contrast_normal"}, set(), 1, 1), "listbox": ({"contrast_normal"}, set(), 2, 0), "placeholder": (set(), {"placeholder"}, 2, 0),
    "generated": (set(), {"generated_content"}, 3, 0), "marker": (set(), {"marker"}, 3, 0), "marker-content": (set(), {"marker"}, 8, 0),
    "marker-alone": (set(), {"marker"}, 2, 0), "marker-not-item": (set(), set(), 2, 0),
    "first-letter": (set(), {"first_letter", "first_line"}, 2, 0), "svg-text": (set(), {"svg_text"}, 1, 0), "file-input": (set(), {"file_input"}, 1, 0), "thin": ({"contrast_normal"}, set(), 2, 0), "fill": ({"contrast_normal"}, set(), 1, 0),
    "long": ({"contrast_normal"}, set(), 1, 0), "ok-covered": (set(), set(), 1, 0), "ok-translucent-card": (set(), set(), 1, 0),
    "ok-margin-overlap": (set(), set(), 1, 0),
    "backdrop": (set(), {"compositing"}, 0, 0), "media-types": (set(), {"backdrop_media", "iframe"}, 0, 0),
    "lift-kinds": (set(), {"backdrop_painted"}, 0, 0), "painted-kinds": (set(), {"backdrop_painted"}, 2, 0),
    "stack-order": (set(), {"backdrop_media"}, 0, 0), "center-narrow": (set(), {"backdrop_media"}, 0, 0),
    "gradient": (set(), {"background_image"}, 0, 0), "media": (set(), {"backdrop_media"}, 0, 0),
    "painted": (set(), {"backdrop_painted"}, 0, 0), "filter": (set(), {"compositing"}, 0, 0), "blend": (set(), {"compositing"}, 0, 0),
    "shadow": (set(), {"shadow_dom"}, 0, 0), "frame": (set(), {"iframe"}, 0, 0),
    "host": (set(), {"shadow_dom"}, 0, 0), "frame > iframe": (set(), {"iframe"}, 0, 0),
    "format": (set(), {"color_format"}, 0, 0),
}


@pytest.mark.browser
@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("browser_name", ENGINES)
def test_contrast_contract_on_fragments(browsers, browser_name, size):
    context, page = _page(browsers, browser_name, size)
    try:
        page.goto(CONTRAST.as_uri())
        for scope, (failed, not_checked, normal, large) in CONTRAST_CASES.items():
            record = _record(page, "contrast", scope)
            assert [c["name"] for c in record["checks"]] == ["scope_present", "contrast_normal", "contrast_large", "contrast_observed"], scope
            failed = failed | ({"contrast_observed"} if normal + large == 0 else set())
            assert _failed(record) == failed and set(record.get("not_checked", {})) == not_checked, (scope, record)
            assert record["status"] == ("fail" if failed else "pass") and record["name"] == f"css:#{scope}", scope
            assert record["checks"][1]["detail"].startswith(f"{normal} judged,") and record["checks"][2]["detail"].startswith(f"{large} judged,"), scope
            assert record["viewport"] == uc.ALL_VIEWPORTS[size]["viewport"] and record["browser"] == browser_name
            assert record["plan"] == {"contract": "contrast", "scope": f"css:#{scope}", "normal": 4.5, "large": 3.0, "exclude": None}
            assert record["counts"]["observed"] == normal + large
        low = _record(page, "contrast", "low")["checks"][1]["detail"]
        assert low == '1 judged, 1 below 4.5:1: section#low > p "薄い文字（#999、2.85:1）" 2.84:1 (#999999 on #ffffff)'
        assert _record(page, "contrast", "nested")["checks"][1]["detail"].endswith('3.97:1 (#ffffff on #808080)')
        # inactive controls are exempt and counted; the first legend of a disabled fieldset, and inert text, are not inactive
        assert _record(page, "contrast", "ok-inactive")["checks"][3] == {"name": "contrast_observed", "ok": True, "detail": "2 judged of 9 text element(s); 7 inactive (exempt)"}
        assert _record(page, "contrast", "inactive-legend")["checks"][3]["detail"] == "2 judged of 5 text element(s); 3 inactive (exempt)"
        assert _record(page, "contrast", "inert-judged")["checks"][3]["detail"] == "1 judged of 1 text element(s)"
        # text that styles cannot tell is listed with what it is, never passed
        for scope, key, want in (
                ("placeholder", "placeholder", '2 text element(s), e.g. section#placeholder > input.ph "0123456789012345678901234567890123456789"'),
                ("generated", "generated_content", '2 text element(s), e.g. section#generated > p.g "::before "★ ""'),
                ("marker", "marker", '1 text element(s), e.g. section#marker > ul.mk > li "disc"'),
                ("marker-content", "marker", '3 text element(s), e.g. section#marker-content > ul > li.none ""X""'),
                ("marker-alone", "marker", '3 text element(s), e.g. section#marker-alone > ul > li.x ""XXXXXX ""'),
                ("first-letter", "first_letter", '1 text element(s), e.g. section#first-letter > p.fl "先頭の一字だけ薄い文"'),
                ("first-letter", "first_line", '1 text element(s), e.g. section#first-letter > p.fn "一行目だけ薄い文。"'),
                ("svg-text", "svg_text", '1 text element(s), e.g. section#svg-text > svg > text "SVG の文字"'),
                ("file-input", "file_input", '1 text element(s), e.g. section#file-input > input "file input"')):
            assert _record(page, "contrast", scope)["not_checked"][key] == want, (scope, key)
        # Engines can change which properties ::first-letter accepts. When the
        # vendor-only fill stays at the inherited value, the ordinary text is judged.
        normal_ink, first_ink = page.locator("#first-fill .fx").evaluate("""el => [
            getComputedStyle(el).webkitTextFillColor,
            getComputedStyle(el, '::first-letter').webkitTextFillColor,
        ]""")
        assert first_ink in (normal_ink, "rgb(238, 238, 238)")
        fill = _record(page, "contrast", "first-fill")
        if first_ink != normal_ink:
            assert fill["not_checked"] == {
                "first_letter": '1 text element(s), e.g. section#first-fill > p.fx "塗りだけ薄い先頭の一字"',
            }
        else:
            assert not fill.get("not_checked") and fill["status"] == "pass", fill
            assert fill["counts"]["observed"] == 1, fill
        assert _record(page, "contrast", "lg-14pt")["checks"][2]["detail"] == "1 judged, 0 below 3:1"          # 14pt bold is large
        assert _record(page, "contrast", "long")["checks"][1]["detail"].split('"')[1] == "0123456789" * 4          # 40 characters of the text
        assert _record(page, "contrast", "thin")["checks"][1]["detail"].startswith("2 judged, 2 below 4.5:1: ")
        for scope, key, count in (("media-types", "backdrop_media", 6), ("lift-kinds", "backdrop_painted", 4), ("painted-kinds", "backdrop_painted", 2)):
            assert _record(page, "contrast", scope)["not_checked"][key].startswith(f"{count} text element(s)"), scope
        for scope in ("gradient", "media", "painted", "filter", "blend", "format"):
            assert "section#" + scope in _record(page, "contrast", scope)["not_checked"][next(iter(CONTRAST_CASES[scope][1]))]
        assert _record(page, "contrast", "shadow")["not_checked"]["shadow_dom"] == "1 open shadow root(s) are not entered (closed ones cannot be seen)"
        assert _record(page, "contrast", "frame")["not_checked"]["iframe"] == "1 frame(s) are not entered"
        # thresholds, exclusion and the default scope (the whole page)
        assert _failed(_record(page, "contrast", "edge", normal=4.4)) == set() and _failed(_record(page, "contrast", "ok-edge", normal=4.6)) == {"contrast_normal"}
        assert _failed(_record(page, "contrast", "large-low", large=1.9)) == set() and _failed(_record(page, "contrast", "ok-large", large=3.5)) == {"contrast_large"}
        assert _failed(_record(page, "contrast", "low", exclude="p")) == {"contrast_observed"} and _failed(_record(page, "contrast", "low", exclude="#nothing")) == {"contrast_normal"}
        assert _failed(_record(page, "contrast", "low", exclude="section")) == {"contrast_observed"}                  # the scope itself can be excluded
        whole = uc.check(page, {"contract": "contrast"}, touch=True)
        assert whole["name"] == "contrast" and whole["status"] == "fail" and set(whole["not_checked"]) >= {
            "background_image", "backdrop_media", "backdrop_painted", "compositing", "color_format", "shadow_dom", "iframe"}
        missing = uc.check(page, {"contract": "contrast", "scope": "css:#nope"}, touch=True)
        assert missing["status"] == "fail" and missing["checks"] == [{"name": "scope_present", "ok": False, "detail": "css:#nope is missing"}]
        assert uc.check(page, {"contract": "contrast", "scope": "css:#nope"}, touch=True)["name"] == "css:#nope"
        bad = uc.check(page, {"contract": "contrast", "scope": "css:#low", "exclude": "p["}, touch=True)
        assert bad["status"] == "fail" and bad["checks"][-1]["name"] == "error"
    finally:
        context.close()


@pytest.mark.browser
@pytest.mark.parametrize("browser_name", ENGINES)
def test_contrast_reads_the_canvas_and_the_overlap_of_positioned_text(browsers, browser_name):
    context, page = _page(browsers, browser_name, "390x844")
    try:
        page.set_content("<!doctype html><meta name=viewport content='width=device-width,initial-scale=1'><body style='margin:0;color:#222'>"
                         "<p id=bare>透明な背景の文字</p><div id=card style='background:#fff'><p id=inside>白いカードの中の文字</p></div></body>")
        page.emulate_media(color_scheme="dark")
        page.evaluate("document.documentElement.style.colorScheme = 'light dark'")
        assert set(_record(page, "contrast", "bare")["not_checked"]) == {"canvas_color_scheme"}      # transparent all the way up: the canvas is dark
        assert "not_checked" not in _record(page, "contrast", "inside") and _record(page, "contrast", "inside")["status"] == "pass"
        page.emulate_media(color_scheme="light")
        assert "not_checked" not in _record(page, "contrast", "bare")                  # "light dark" is light under a light scheme
        page.evaluate("document.documentElement.style.colorScheme = 'dark'")
        assert set(_record(page, "contrast", "bare")["not_checked"]) == {"canvas_color_scheme"}      # dark only: dark in any scheme
        page.evaluate("document.documentElement.style.colorScheme = 'light'")
        assert "not_checked" not in _record(page, "contrast", "bare")
        # text that sits over other content is checked where it is painted: far below the fold too, and the scroll comes back
        page.set_content("<!doctype html><meta name=viewport content='width=device-width,initial-scale=1'><body style='margin:0'>"
                         "<div style='height:2000px'></div><div id=far style='position:relative;height:60px'>"
                         "<img alt='' width=200 height=60 src='data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7'>"
                         "<p style='position:absolute;left:8px;top:8px;margin:0;color:#222'>下の画像の上の文字</p></div>"
                         "<div id=plain style='position:relative;background:#fff'><p style='position:relative;top:2px;margin:0;color:#222'>相対位置の文字</p></div></body>")
        page.evaluate("window.scrollTo(0, 123)")
        before = page.evaluate("[scrollX, scrollY]")
        assert set(_record(page, "contrast", "far")["not_checked"]) == {"backdrop_media"}
        assert page.evaluate("[scrollX, scrollY]") == before
        record = _record(page, "contrast", "plain")                                  # lifted, but nothing painted under it
        assert record["status"] == "pass" and "not_checked" not in record
        # text that no scrolling brings to the viewport (fixed below it) has nothing to hit at its middle: it cannot be checked
        page.set_content("<!doctype html><meta name=viewport content='width=device-width,initial-scale=1'><body style='margin:0'>"
                         "<p id=gone style='position:fixed;top:2000px;margin:0;color:#222'>画面の外に固定した文字</p></body>")
        assert set(_record(page, "contrast", "gone")["not_checked"]) == {"backdrop_unknown"}
    finally:
        context.close()


TAP_CASES = {                  # section id → (failed checks at every width, targets, skipped by reason)
    "ok-sizes": (set(), 5, {}), "ok-label": (set(), 1, {}), "ok-inline": (set(), 1, {}), "ok-inline-first": (set(), 1, {}),
    "ok-skipped": (set(), 14, {"disabled": 6, "not_rendered": 5, "inert": 1}), "ok-absolute": (set(), 1, {}), "ok-scroller": (set(), 3, {}),
    "small": ({"tap_target_size"}, 2, {}), "zero": ({"tap_target_size"}, 1, {}), "collapsed": ({"tap_target_visible"}, 1, {}),
    "transparent": ({"tap_target_visible"}, 1, {}), "no-pointer": ({"tap_target_visible"}, 1, {}), "aria-hidden": ({"tap_target_visible"}, 1, {}),
    "sr-only": ({"tap_target_size", "tap_target_visible"}, 1, {}), "offscreen-left": ({"tap_target_visible"}, 1, {}),
    "off-canvas": ({"tap_target_visible"}, 1, {}), "roles": ({"tap_target_size"}, 24, {"not_rendered": 1}),
    "inline-alone": ({"tap_target_size"}, 1, {}), "inline-block": ({"tap_target_size"}, 1, {}), "names": (set(), 5, {}),
    "clip-x": ({"tap_target_visible"}, 1, {}), "clip-overflow": ({"tap_target_visible"}, 1, {}), "adjacent": ({"tap_target_visible"}, 5, {}),
    "ok-custom-controls": (set(), 4, {}), "custom-no-label": ({"tap_target_visible"}, 1, {}), "custom-hidden-label": ({"tap_target_visible"}, 1, {}),
    "custom-aria-hidden": ({"tap_target_visible"}, 1, {}), "custom-empty-label": ({"tap_target_visible"}, 1, {}),
    "clip-fixed": ({"tap_target_visible"}, 1, {}), "clip-path": ({"tap_target_visible"}, 3, {}),
    "shadow": (set(), 0, {}), "frame": (set(), 0, {}),
    "host": (set(), 0, {}), "frame > iframe": (set(), 0, {}),
}
HIDDEN = {"custom-no-label": "opacity", "custom-hidden-label": "opacity", "custom-aria-hidden": "aria_hidden", "custom-empty-label": "opacity", "collapsed": "clipped", "transparent": "opacity", "no-pointer": "pointer_events", "aria-hidden": "aria_hidden",
          "sr-only": "clipped", "offscreen-left": "offscreen", "off-canvas": "offscreen"}


@pytest.mark.browser
@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("browser_name", ENGINES)
def test_tap_target_contract_on_fragments(browsers, browser_name, size):
    context, page = _page(browsers, browser_name, size)
    try:
        page.goto(TAP.as_uri())
        width = uc.ALL_VIEWPORTS[size]["viewport"]["width"]
        for scope, (failed, targets, skipped) in TAP_CASES.items():
            record = _record(page, "tap_target", scope)
            assert [c["name"] for c in record["checks"]] == ["scope_present", "tap_target_size", "tap_target_visible", "tap_target_reachable", "tap_target_observed"], scope
            failed = failed | ({"tap_target_observed"} if targets == sum(skipped.values()) else set())
            assert _failed(record) == failed, (scope, record)
            assert record["checks"][1]["detail"].startswith(f"{targets} targets: "), (scope, record)
            assert f", {sum(skipped.values())} skipped{' (' + ', '.join(f'{k} {v}' for k, v in skipped.items()) + ')' if skipped else ''};" in record["checks"][1]["detail"], scope
            assert record["viewport"] == uc.ALL_VIEWPORTS[size]["viewport"] and record["name"] == f"css:#{scope}"
            assert record["counts"]["observed"] == targets - sum(skipped.values())
            if scope in HIDDEN:
                assert f"({HIDDEN[scope]}" in record["checks"][2]["detail"] or f", {HIDDEN[scope]}" in record["checks"][2]["detail"], (scope, record)
            if scope in ("shadow", "frame", "host", "frame > iframe"):
                assert set(record["not_checked"]) == {"shadow_dom" if scope in ("shadow", "host") else "iframe"}
            else:
                assert "not_checked" not in record, scope
        # a button 520px wide crosses the edge of a narrow viewport (#413), not of a wide one
        overflow = _record(page, "tap_target", "overflow")
        assert _failed(overflow) == ({"tap_target_reachable"} if width < 520 else set())
        if width < 520:
            assert overflow["checks"][3]["detail"] == (f'1 judged, 1 cross the right edge of the {width}px viewport: '
                                                       f'section#overflow > button "幅 520px のボタン" by {520 + 12 - width}px')
        # a hidden input is judged through its visible label, but a focusable aria-hidden one stays a failure, and the label's own reach counts
        assert _record(page, "tap_target", "custom-aria-hidden")["checks"][2]["detail"].endswith("(aria_hidden)")
        custom = _record(page, "tap_target", "custom-overflow")
        assert _failed(custom) == ({"tap_target_reachable"} if width < 520 else set())
        if width < 520:
            assert custom["checks"][3]["detail"].endswith(f'input#co1 "幅 520px の label" by {520 + 12 - width}px')
        thin = _record(page, "tap_target", "custom-thin", min=1)          # a label of 1px is no target, one of 2px is
        assert _failed(thin) == {"tap_target_visible"} and thin["checks"][2]["detail"] == (
            '4 judged, 2 focusable but not perceivable: input#ct1 "a" (opacity); input#ct2 "b" (opacity)')
        aria = _record(page, "tap_target", "custom-aria-overflow")         # the input's own reach counts while it stays aria-hidden
        assert _failed(aria) == ({"tap_target_visible", "tap_target_reachable"} if width < 600 else {"tap_target_visible"})
        assert _record(page, "tap_target", "ok-custom-controls")["checks"][1]["detail"].startswith("4 targets: 4 judged, ")
        assert _record(page, "tap_target", "zero")["checks"][1]["detail"].endswith('section#zero > button "ゼロ" 0x0')
        assert _record(page, "tap_target", "small")["checks"][1]["detail"].endswith('button "小" 30x30; section#small > a.blk "低い" 60x24')
        assert _record(page, "tap_target", "ok-inline")["checks"][1]["detail"] == (
            "1 targets: 0 judged, 1 inline in text (exempt), 0 skipped; 0 smaller than 40px")
        # the default selector finds each native control and each role it lists, and not a link without href or a plain div
        names = [item["name"] for item in page.locator("#roles").evaluate(uc._TAP, {"selector": uc.TAP_SELECTOR})["items"]]
        assert names == ["a", "", "b", "", "on", "s", "", "summary", "e1", "e2"] + [f"r{i}" for i in range(1, 15)]
        # a control is named by its aria-label, else its text, value or title, and the name is cut at 30 characters
        assert [item["name"] for item in page.locator("#names").evaluate(uc._TAP, {"selector": uc.TAP_SELECTOR})["items"]] == [
            "ラベル", "題名", "値", "0123456789" * 3, "ラベルの文字"]
        # the 4 exact edges of a clipping box, and the inside
        assert _record(page, "tap_target", "adjacent")["checks"][2]["detail"].startswith("5 judged, 4 focusable but not perceivable: ")
        assert "(clipped)" in _record(page, "tap_target", "clip-path")["checks"][2]["detail"]
        assert _record(page, "tap_target", "clip-path")["checks"][2]["detail"].startswith("3 judged, 2 focusable")
        # options: the size, the selector, the exclusion and the whole page
        assert _failed(_record(page, "tap_target", "small", min=30)) == {"tap_target_size"}          # 60x24 is still low
        assert _failed(_record(page, "tap_target", "small", min=24)) == set()
        assert _failed(_record(page, "tap_target", "zero", min=1)) == {"tap_target_size"}
        assert _failed(_record(page, "tap_target", "ok-sizes", min=48)) == {"tap_target_size"}
        assert _failed(_record(page, "tap_target", "ok-sizes", min=44)) == set()
        assert _failed(_record(page, "tap_target", "small", selector="a")) == {"tap_target_size"}
        assert "1 targets: 1 judged" in _record(page, "tap_target", "small", selector="a")["checks"][1]["detail"]
        assert _failed(_record(page, "tap_target", "small", selector="input")) == {"tap_target_observed"}
        assert _failed(_record(page, "tap_target", "small", exclude="button")) == {"tap_target_size"}
        assert _failed(_record(page, "tap_target", "small", exclude="section")) == {"tap_target_observed"}
        assert _failed(_record(page, "tap_target", "transparent", exclude="button")) == {"tap_target_observed"}
        whole = uc.check(page, {"contract": "tap_target"}, touch=True)
        assert whole["name"] == "tap_target" and whole["status"] == "fail" and set(whole["not_checked"]) == {"shadow_dom", "iframe"}
        missing = uc.check(page, {"contract": "tap_target", "scope": "css:#nope"}, touch=True)
        assert missing["checks"] == [{"name": "scope_present", "ok": False, "detail": "css:#nope is missing"}]
        assert uc.check(page, {"contract": "tap_target", "scope": "css:#small", "selector": "a["}, touch=True)["checks"][-1]["name"] == "error"
        # the scope may itself be the target, and a target beyond the page's top or left edge is hidden too
        page.set_content("<!doctype html><meta name=viewport content='width=device-width,initial-scale=1'><body><button id=self style='width:20px;height:20px'>x</button>"
                         "<button id=up style='position:absolute;top:-500px;left:10px;width:50px;height:50px'>y</button></body>")
        assert _failed(_record(page, "tap_target", "self")) == {"tap_target_size"}
        assert _failed(_record(page, "tap_target", "up")) == {"tap_target_visible"}
    finally:
        context.close()


@pytest.mark.browser
def test_tap_target_page_scroll_does_not_hide_targets_above_the_fold(browsers):
    context, page = _page(browsers, "chromium", "390x844")
    try:
        page.set_content("<!doctype html><meta name=viewport content='width=device-width,initial-scale=1'><body style='margin:0'>"
                         "<button id=top style='height:60px;width:100%'>top</button><div style='height:3000px'></div>"
                         "<button id=low style='height:60px;width:100%'>low</button></body>")
        page.evaluate("window.scrollTo(0, 2000)")
        record = uc.check(page, {"contract": "tap_target", "scope": "css:body"}, touch=True)
        assert record["status"] == "pass", record
    finally:
        context.close()


GIF = "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"
HEAD = "<!doctype html><meta name=viewport content='width=device-width,initial-scale=1'>"


@pytest.mark.browser
@pytest.mark.parametrize("browser_name", ENGINES)
def test_contrast_uses_page_coordinates_and_looks_at_the_middle_of_the_text(browsers, browser_name):
    context, page = _page(browsers, browser_name, "1440x900")
    try:
        def not_checked(scope):
            return set(_record(page, "contrast", scope).get("not_checked", {}))

        # the middle of the text decides: here only the middle is over the image, and also when the text is scrolled to first
        narrow = (f"<div id=n style='position:relative;width:100px;height:60px'><img alt='' style='position:absolute;left:45px;top:25px' width=10 height=10 src='{GIF}'>"
                  "<p style='position:absolute;left:0;top:0;width:100px;height:60px;margin:0;color:#222'>中央</p></div>")
        page.set_content(f"{HEAD}<body style='margin:0'><div style='height:2000px'></div>{narrow}</body>")
        assert not_checked("n") == {"backdrop_media"} and page.evaluate("scrollY") == 0
        page.set_content(f"{HEAD}<body style='margin:0'>{narrow}</body>")                      # in the viewport already: nothing is scrolled
        assert not_checked("n") == {"backdrop_media"} and page.evaluate("scrollY") == 0
        # a text that is exactly at the edge of the viewport is scrolled to, and so is one scrolled past on either axis
        over = lambda box, extra="": (f"<img alt='' style='position:absolute;{box}' src='{GIF}' width=200 height=40>"
                                      f"<p style='position:absolute;{box};margin:0;color:#222;{extra}'>字</p>")
        page.set_content(f"{HEAD}<body style='margin:0'><div style='width:3000px;height:3000px'></div>"
                         + "<div id=ex>" + over("left:calc(100vw - 100px);top:100px;width:200px;height:40px") + "</div>"
                         + "<div id=ey>" + over("left:100px;top:calc(100vh - 20px);width:200px;height:40px") + "</div>"
                         + "<div id=ew>" + over("left:100px;top:200px;width:200px;height:40px") + "</div></body>")
        for scope in ("ex", "ey"):
            assert not_checked(scope) == {"backdrop_media"}, scope
        for position in ((500, 0), (0, 500), (500, 500)):
            page.evaluate("([x, y]) => window.scrollTo(x, y)", position)
            assert not_checked("ew") == {"backdrop_media"} and page.evaluate("[scrollX, scrollY]") == list(position), position
        # text above or left of the viewport after a scroll is still on the page, so it is judged
        page.set_content(f"{HEAD}<body style='margin:0'><div style='width:3000px;height:3000px'>"
                         "<p id=lx style='margin:400px 0 0 50px;width:100px;color:#eee'>左</p><p id=ly style='margin:-300px 0 0 400px;width:100px;color:#eee'>上</p></div></body>")
        page.evaluate("window.scrollTo(200, 300)")
        assert [_failed(_record(page, "contrast", scope)) for scope in ("lx", "ly")] == [{"contrast_normal"}] * 2
        # A box 1px inside the page is observed; at 0 no text is judged.
        # An empty observation is not a successful contrast test.
        page.set_content(f"{HEAD}<body style='margin:0;color:#eee'><p id=r1 style='margin:0 0 0 -99px;width:100px;height:20px'>右</p>"
                         "<p id=r0 style='margin:0 0 0 -100px;width:100px;height:20px'>零</p></body>")
        assert _failed(_record(page, "contrast", "r1")) == {"contrast_normal"}
        assert _failed(_record(page, "contrast", "r0")) == {"contrast_observed"}
        for id_, up, want in (("b1", 19, {"contrast_normal"}), ("b0", 20, {"contrast_observed"})):
            page.set_content(f"{HEAD}<body style='margin:0;color:#eee'><p id={id_} style='margin:-{up}px 0 0;height:20px'>下</p></body>")
            assert _failed(_record(page, "contrast", id_)) == want, id_
    finally:
        context.close()


@pytest.mark.browser
@pytest.mark.parametrize("browser_name", ENGINES)
def test_tap_target_edges_of_the_page_and_the_scroll_position(browsers, browser_name):
    context, page = _page(browsers, browser_name, "1440x900")
    try:
        box = "position:absolute;width:44px;height:44px;padding:0;"
        page.set_content(f"{HEAD}<body style='margin:0'>"
                         f"<button id=r0 style='{box}left:-44px;top:10px'>a</button><button id=r1 style='{box}left:-43px;top:10px'>b</button>"
                         f"<button id=b0 style='{box}left:10px;top:-44px'>c</button><button id=b1 style='{box}left:10px;top:-43px'>d</button>"
                         f"<button id=lw style='{box}left:100%;top:10px'>e</button><button id=lw1 style='{box}left:calc(100% - 1px);top:10px'>f</button>"
                         f"<button id=t1 style='{box}left:0;top:100px;width:calc(100% + 1px)'>g</button>"
                         f"<button id=t2 style='{box}left:0;top:160px;width:calc(100% + 2px)'>h</button></body>")
        assert [_failed(_record(page, "tap_target", i)) for i in ("r0", "r1", "b0", "b1", "lw", "t1")] == [{"tap_target_visible"}, set()] * 2 + [{"tap_target_visible"}, set()]
        assert _record(page, "tap_target", "lw1")["checks"][3]["detail"].endswith("by 43px")
        assert _record(page, "tap_target", "t2")["checks"][3]["detail"].endswith("by 2px")
        # a scrolled page: the same targets, in page coordinates
        page.set_content(f"{HEAD}<body style='margin:0'><div style='width:3000px;height:3000px'></div>"
                         f"<button id=ax style='{box}left:50px;top:400px'>a</button><button id=ay style='{box}left:400px;top:100px'>b</button>"
                         f"<button id=big style='{box}left:100px;top:600px;width:1500px'>c</button><button id=edge style='{box}left:100%;top:700px'>d</button></body>")
        page.evaluate("window.scrollTo(200, 300)")
        assert [_failed(_record(page, "tap_target", i)) for i in ("ax", "ay")] == [set(), set()]
        assert _record(page, "tap_target", "big")["checks"][3]["detail"].endswith("by 160px")
        assert _failed(_record(page, "tap_target", "edge")) == {"tap_target_visible"}          # its left edge is the page's right edge, scrolled or not
    finally:
        context.close()


@pytest.mark.browser
def test_evidence_names_an_element_by_its_last_three_levels_or_its_id(browsers):
    context, page = _page(browsers, "chromium", "390x844")
    try:
        page.set_content(f"{HEAD}<style>button{{padding:0;border:0}}</style><body style='margin:0'><button id=top style='width:10px;height:10px'>a</button>"
                         "<div><div><div><button class=k style='width:10px;height:10px'>b</button></div></div></div></body>")
        detail = _record(page, "tap_target", "top")["checks"][1]["detail"]
        assert detail.endswith('smaller than 40px: button#top "a" 10x10')
        page.set_content(f"{HEAD}<style>button{{padding:0;border:0}}</style><body style='margin:0'><button style='width:10px;height:10px'>a</button>"
                         "<div><div><div><button class=k style='width:10px;height:10px'>b</button></div></div></div></body>")
        detail = uc.check(page, {"contract": "tap_target"}, touch=True)["checks"][1]["detail"]
        assert detail.endswith('smaller than 40px: html > body > button "a" 10x10; div > div > button.k "b" 10x10'), detail
    finally:
        context.close()


def test_judge_input_readiness_checks_labels_placeholders_and_defaults():
    assert "input_readiness" in uc.CONTRACTS
    checks, counts = uc.judge_input_readiness([
        {"path": "input#song-bpm", "tag": "input", "type": "number", "skip": None,
         "has_label": True, "has_placeholder": False, "has_default": True, "needs_hint": False},
        {"path": "textarea#notes", "tag": "textarea", "type": "textarea", "skip": None,
         "has_label": True, "has_placeholder": True, "has_default": False, "needs_hint": True},
        {"path": "input#hidden", "tag": "input", "type": "text", "skip": "not_rendered",
         "has_label": False, "has_placeholder": False, "has_default": False, "needs_hint": True},
    ])
    assert all(ok for _name, ok, _detail in checks)
    assert counts == {"total": 3, "observed": 2, "skipped": 1, "unchecked": 0}

    bad_checks, _ = uc.judge_input_readiness([
        {"path": "input#anon", "tag": "input", "type": "text", "skip": None,
         "has_label": False, "has_placeholder": False, "has_default": False, "needs_hint": True},
    ])
    by_name = {name: ok for name, ok, _detail in bad_checks}
    assert by_name == {"input_labelled": False, "input_hint_present": False, "input_readiness_observed": True}


@pytest.mark.browser
@pytest.mark.parametrize("markup,expected", [
    ('<label for="notes">Notes</label><textarea id="notes" placeholder="Example"></textarea>', set()),
    ('<span id="name">Notes</span><textarea aria-labelledby="missing name" placeholder="Example"></textarea>', set()),
    ('<textarea placeholder="Example"></textarea>', {"input_labelled"}),
    ('<textarea aria-labelledby="missing" placeholder="Example"></textarea>', {"input_labelled"}),
    ('<span id="empty"> </span><textarea aria-labelledby="empty" placeholder="Example"></textarea>', {"input_labelled"}),
    ('<label>Notes<textarea id="notes">Prefilled</textarea></label>', {"input_hint_present"}),
    ('<label><textarea placeholder="Example">Draft without a label</textarea></label>', {"input_labelled"}),
    ('<input hidden><div inert><textarea></textarea></div><textarea aria-label="Notes" placeholder="Example"></textarea>', set()),
])
def test_input_readiness_chromium(browsers, markup, expected):
    context, page = _page(browsers, "chromium", "390x844")
    try:
        page.set_content(markup)
        plan = {"contract": "input_readiness"}
        assert _failed(uc.check(page, plan)) == expected
        if "Prefilled" in markup:
            page.locator("#notes").fill("")
            assert _failed(uc.check(page, plan)) == expected
    finally:
        context.close()


def test_judge_requires_label_and_empty_hint_independently():
    base = {"path": "textarea", "tag": "textarea", "type": "textarea",
            "skip": None, "needs_hint": True}
    for attrs, failed in [
        ({"has_label": False, "has_placeholder": True, "has_default": False}, {"input_labelled"}),
        ({"has_label": True, "has_placeholder": False, "has_default": True}, {"input_hint_present"}),
    ]:
        checks, _ = uc.judge_input_readiness([{**base, **attrs}])
        assert {name for name, ok, _ in checks if not ok} == failed


@pytest.mark.browser
@pytest.mark.parametrize("browser_name", ENGINES)
def test_locale_observation_retains_document_language(browsers, browser_name):
    from btklib.lang_leak import observe_locale_items

    context, page = _page(browsers, browser_name, "320x568")
    try:
        for declaration, observed in ((' lang="ja"', "ja"), ("", "")):
            page.set_content(f'<html{declaration}><button>未翻訳</button></html>')
            items = observe_locale_items(page)
            assert [(item["kind"], item["text"]) for item in items] == [("document_lang", observed)]
        page.set_content('<html lang="en-GB"><button>Continue</button><span lang="ja">日本語</span></html>')
        assert [(item["kind"], item["text"]) for item in observe_locale_items(page)] == [
            ("document_lang", "en-GB"), ("text", "Continue")]
        page.set_content('<html lang="en"><body></body></html>')
        assert [(item["kind"], item["text"]) for item in observe_locale_items(page)] == [("document_lang", "en")]
    finally:
        context.close()


@pytest.mark.browser
@pytest.mark.parametrize("browser_name", ENGINES)
@pytest.mark.parametrize("viewport", ["320x568", "1280x800"])
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_locale_observation_handoff_to_blueprobe(browsers, browser_name, viewport, theme):
    import os
    from pathlib import Path
    from examples.replay_dom_with_blueprobe import load_blueprobe
    from btklib.lang_leak import observe_locale_items

    checkout = os.environ.get("BTK_BLUEPROBE_ROOT")
    if not checkout:
        pytest.skip("requires the explicitly supplied trusted BlueProbe checkout")
    blueprobe, _ = load_blueprobe(Path(checkout) / "blueprobe.py")
    options = uc.context_options("320x568" if viewport == "320x568" else "1440x900", browser_name)
    width, height = map(int, viewport.split("x"))
    options.update(viewport={"width": width, "height": height}, color_scheme=theme)
    context = browsers(browser_name).new_context(**options)
    try:
        page = context.new_page()
        assert page.viewport_size == {"width": width, "height": height}
        assert page.evaluate("matchMedia('(prefers-color-scheme: dark)').matches") == (theme == "dark")
        page.set_content('<html lang="en"><button aria-label="閉じる">Close</button>'
                         '<p>未翻訳</p><span lang="ja">日本語</span><p hidden>非表示</p></html>')
        items = observe_locale_items(page)
        # Reuse one observation for independent conditions and allow patterns.
        findings = blueprobe.locale.filter_items(items)
        assert {(f["kind"], f["text"]) for f in findings} == {("text", "未翻訳"), ("attr", "閉じる")}
        assert blueprobe.locale.filter_items(items, allow_patterns=(r"^未翻訳$", r"^閉じる$")) == []
        page.evaluate("document.documentElement.lang = 'ja'")
        items = observe_locale_items(page)
        assert [(f["kind"], f["text"]) for f in blueprobe.locale.filter_items(items, allow_patterns=(r".*",))] == [
            ("document_lang", "ja")]
    finally:
        context.close()


# ═══ · read_signs / judge_signs: a control goes back to the name its builder wrote (TaxOntOy's emoji signs) ═══

def _signs():
    from btklib import emoji_signs
    from btklib.json_structure import parse_toon
    return emoji_signs, emoji_signs.table(parse_toon)


def test_every_sign_goes_from_its_name_to_a_control_and_back():
    """🪧 name → what a control shows (emoji, words or both, ja or en) → the same name: the table is read both ways."""
    signs, table = _signs()
    count = 0
    for area, names in table["signs"].items():
        for short in names:
            name, sign = f"{area}.{short}", signs.sign(f"{area}.{short}", table)
            for lang in ("ja", "en"):
                words = signs.show(name, table, "words", lang)
                controls = [{"path": "a", "text": signs.show(name, table), "name": words},                     # an icon button with its accessible name
                            {"path": "b", "text": signs.show(name, table, "both", lang), "name": signs.show(name, table, "both", lang)},          # emoji and words shown
                            {"path": "c", "text": signs.show(name, table, "both", lang), "name": words},
                            {"path": "d", "text": words, "name": words}]
                assert [row["sign"] for row in uc.read_signs(controls, table, area)] == [name] * 4, name
                assert [row["sign"] for row in uc.read_signs(controls, table)] == [name] * 4, name
                assert _verdicts(uc.judge_signs(controls, table)[0]) == {"sign_agrees": True, "sign_observed": True}
            assert sign["emoji"] and sign["word"] and sign["en"]
            count += 1
    assert count >= 30 and signs.confusable(table) == {}      # an emoji in several areas has one keeper; the others have their own icon
    assert signs.keeper("🔥", table) == "world.fire" and not signs.keeps_emoji("switch.warm", table) and signs.icon("switch.warm", table)["schema"] == signs.PATH


_SIGN_HEADER = ('<header><details open><summary aria-label="オン・オフ" title="オン・オフ">🔘</summary>'
                '<label>🔤 <input type="checkbox" role="switch" aria-label="テキスト風"></label>'
                '<label><svg width="24" height="24"></svg> <input type="checkbox" role="switch" aria-label="unregistered"></label></details>'
                '<button aria-label="全体設定">⚙️</button><a href="#x">🔗 関連リンク</a><button hidden aria-label="熱波">🔥</button></header>')


@pytest.mark.browser
@pytest.mark.parametrize("markup,plan,expected,observed", [
    (_SIGN_HEADER + "<main><button>保存する</button></main>", {"contract": "signs"}, set(), 4),                    # 🔘 🔤 ⚙️ 🔗; the unregistered picture, the hidden button and 保存する are not judged
    (_SIGN_HEADER, {"contract": "signs", "area": "header", "scope": "css:header"}, set(), 3),                      # in the header's own area 🔤 is nobody's
    (_SIGN_HEADER + "<main><button>保存する</button></main>", {"contract": "signs", "scope": "css:main"}, {"sign_observed"}, 0),   # no sign shown: not a pass
    (_SIGN_HEADER + '<main><h2><a href="#x">📋 顔の項目と選べるもの</a></h2><button aria-label="熱波">🔥</button></main>', {"contract": "signs"}, set(), 6),   # a title and a button of their emoji's kind
    (_SIGN_HEADER + '<main><button aria-label="体重">⚖️</button><button>🧭 ぐるぐる</button></main>', {"contract": "signs"}, {"sign_agrees"}, 6),   # one emoji, another meaning
    (_SIGN_HEADER, {"contract": "signs", "area": "nowhere"}, {"error"}, None),
])
def test_signs_chromium(browsers, markup, plan, expected, observed):
    """🪧 A real page's controls are read back to TaxOntOy's emoji signs: what each shows and what it is called."""
    context, page = _page(browsers, "chromium", "390x844")
    try:
        page.set_content(markup)
        record = uc.check(page, plan)
        assert _failed(record) == expected, record
        if observed is not None:
            assert record["counts"]["observed"] == observed and record["plan"]["selector"] == uc.SIGN_SELECTOR
        if expected == {"sign_agrees"}:
            detail = next(c["detail"] for c in record["checks"] if c["name"] == "sign_agrees")
            assert 'button "⚖️" named "体重" (face: tool.judge, quantity.weight, chemistry.equilibrium)' in detail and '"🧭 ぐるぐる"' in detail
            assert "4 the sign, 0 of its kind, 2 with another meaning" in detail
    finally:
        context.close()


def test_an_emoji_reused_for_other_words_is_named_not_passed():
    """🧬 Nothing is excepted: a control is its sign, a title is of its emoji's kind, and only another meaning fails."""
    signs, table = _signs()
    controls = [{"path": "header>details[2]>summary", "text": "🔘", "name": "オン・オフ"},     # same: the sign, by its emoji and its name
                {"path": "label[2]", "text": "🔥", "name": "Warm up ahead"},                    # same: what it is called settles which 🔥
                {"path": "h2", "text": "📋 顔の項目と選べるもの", "name": ""},                  # kin: a title of 📋's kind (a list)
                {"path": "button[3]", "text": "🎛", "name": "メロディ の音色"},                  # kin: the word is in its accessible name
                {"path": "h3", "text": "⚖️ 体重", "name": ""},                                  # other: ⚖️ is judging here
                {"path": "button[4]", "text": "🧭", "name": "ぐるぐる"},                        # other: neither a sign's words nor its kind's
                {"path": "button[5]", "text": "保存", "name": "保存"},                          # none: no emoji
                {"path": "p", "text": "🦖 恐竜", "name": ""}]                                   # none: an emoji no sign has
    read = uc.read_signs(controls, table)
    assert [row["verdict"] for row in read] == ["same", "same", "kin", "kin", "other", "other", "none", "none"]
    assert [row["sign"] for row in read] == ["header.switches", "switch.warm", None, None, None, None, None, None]
    assert [(row["kind"], row["cue"]) for row in read[2:4]] == [("kind.list", "項目"), ("kind.control", "音色")]
    assert [row["emoji"] for row in read] == ["🔘", "🔥", "📋", "🎛", "⚖️", "🧭", "", ""]
    checks, counts = uc.judge_signs(controls, table)
    assert _verdicts(checks) == {"sign_agrees": False, "sign_observed": True}
    detail = dict((name, text) for name, _ok, text in checks)["sign_agrees"]
    assert "6 control(s) show a sign: 2 the sign, 2 of its kind, 2 with another meaning" in detail
    assert 'h3 "⚖️ 体重" named "" (face: tool.judge, quantity.weight, chemistry.equilibrium)' in detail
    assert 'button[4] "🧭" named "ぐるぐる" (face: world.radar, switch.si, error.clue)' in detail
    assert counts == {"total": 8, "observed": 6, "skipped": 2, "unchecked": 0}
    assert _verdicts(uc.judge_signs(controls[:4], table)[0]) == {"sign_agrees": True, "sign_observed": True}            # signs and their kin pass together
    assert _verdicts(uc.judge_signs(controls[5:6], table, "switch")[0]) == {"sign_agrees": False, "sign_observed": True}   # in one area it is one sign's
    assert _verdicts(uc.judge_signs(controls[6:], table)[0]) == {"sign_agrees": True, "sign_observed": False}           # no sign shown is never a pass
    assert _verdicts(uc.judge_signs([], table)[0]) == {"sign_agrees": True, "sign_observed": False}


@pytest.mark.parametrize("lang", ["ja", "en"])
def test_sign_words_and_accessible_name_are_independent(lang):
    signs, table = _signs()
    for area, entries in table["signs"].items():
        for short in entries:
            key = f"{area}.{short}"
            words = signs.show(key, table, "words", lang)
            # A known different name (including aliases) and a missing/emoji-only name are not successful evidence.
            wrong = signs.show("action.close" if key == "action.run" else "action.run", table, "words", lang)
            for face in signs.LABELS:
                text = signs.show(key, table, face, lang)
                for said in (wrong, "", signs.show(key, table)):
                    row = uc.read_signs([{"text": text, "name": said}], table)[0]
                    assert row["verdict"] == "other" and row["sign"] is None, (key, face, said, row)
    for text in ("実行", "Run", "再生", "PLAY", "計算", "calculate"):
        row = uc.read_signs([{"text": text, "name": text}], table)[0]
        assert (row["sign"], row["emoji"]) == ("action.run", "")
    for text, name in (("📋 一覧", "unrelated"), ("実行", "閉じる"), ("Run", "Close"), ("unregistered", "Run"), ("", "Run")):
        assert _verdicts(uc.judge_signs([{"text": text, "name": name}], table)[0]) == {
            "sign_agrees": False, "sign_observed": True}


@pytest.mark.browser
@pytest.mark.parametrize("browser_name", ENGINES)
@pytest.mark.parametrize("size", ["320x568", "1440x900"])
@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("lang", ["ja", "en"])
def test_sign_faces_and_accessible_names_on_rendered_page(browsers, browser_name, size, theme, lang):
    signs, table = _signs()
    context, page = _page(browsers, browser_name, size)
    try:
        page.emulate_media(color_scheme=theme)
        word = signs.show("action.run", table, "words", lang)
        wrong = signs.show("action.close", table, "words", lang)
        glyph = signs.show("action.run", table)
        icons = (FIXTURES / "sign-icons.html").read_text()
        page.set_content(f"""<html lang="{lang}"><meta name="viewport" content="width=device-width,initial-scale=1">
        <style>body{{color-scheme:{theme};background:Canvas;color:CanvasText}} button,label{{display:block;min-height:40px}} [hidden]{{display:none}}</style>
        <span id="said" hidden>{word}</span><button id="emoji" aria-label="{word}">{glyph}</button>
        <button id="words">{word}</button><button id="both">{glyph} {word}</button>
        <button id="reference" aria-label="{wrong}" aria-labelledby="said">{glyph}</button>
        <button id="excluded" hidden aria-label="{wrong}">{glyph}</button>
        {icons}</html>""")
        # PSWB-generated switch markup: the field speaks, the aria-hidden SVG supplies the independent face.
        for key in ("tool.judge", "quantity.weight", "chemistry.equilibrium", "switch.warm"):
            field = page.locator(f'[data-chrome-switch="{key.replace(".", "-")}"]')
            field.evaluate("(el, name) => el.setAttribute('aria-label', name)", signs.show(key, table, "words", lang))
            assert field.aria_snapshot().startswith('- switch "')
        assert page.evaluate("matchMedia('(prefers-color-scheme: dark)').matches") == (theme == "dark")
        assert page.evaluate("document.documentElement.clientWidth") == int(size.split("x")[0])
        plan = {"contract": "signs"}
        result = uc.check(page, plan)
        assert _failed(result) == set(), result
        assert result["counts"] == {"total": 8, "observed": 8, "skipped": 0, "unchecked": 0}
        for selector, js in (
            ("#emoji", "(el, wrong) => el.setAttribute('aria-label', wrong)"),
            ("#words", "(el, wrong) => el.setAttribute('aria-label', wrong)"),
            ("#both", "(el, wrong) => el.setAttribute('aria-label', wrong)"),
            ("#reference", "(el, wrong) => el.removeAttribute('aria-labelledby')"),
            ('[data-chrome-switch="quantity-weight"]', "(el, wrong) => el.setAttribute('aria-label', wrong)"),
        ):
            loc = page.locator(selector)
            before = loc.get_attribute("aria-label")
            ref = loc.get_attribute("aria-labelledby")
            loc.evaluate(js, wrong)
            result = uc.check(page, plan)
            assert _failed(result) == {"sign_agrees"}, (selector, result)
            assert result["counts"]["observed"] == 8
            loc.evaluate("(el, attrs) => {for (const [k,v] of Object.entries(attrs)) v===null?el.removeAttribute(k):el.setAttribute(k,v)}",
                         {"aria-label": before, "aria-labelledby": ref})
        cell = page.locator('label:has([data-chrome-switch="quantity-weight"]) rect').first
        original = cell.get_attribute("fill")
        cell.evaluate("el => el.setAttribute('fill','#ff00ff')")
        assert _failed(uc.check(page, plan)) == {"sign_agrees"}
        cell.evaluate("(el, fill) => el.setAttribute('fill',fill)", original)
        cell.evaluate("el => el.setAttribute('x', '99')")
        assert _failed(uc.check(page, plan)) == {"sign_agrees"}
        cell.evaluate("el => el.remove()")
        assert _failed(uc.check(page, plan)) == {"sign_agrees"}
        # Restore the fixture before testing an independent outline mutation.
        weight = page.locator('label:has([data-chrome-switch="quantity-weight"])')
        weight.evaluate("(el, markup) => {const doc=new DOMParser().parseFromString(markup,'text/html'); el.querySelector('svg').replaceWith(doc.querySelector('label:has([data-chrome-switch=quantity-weight]) svg'));}", icons)
        assert _failed(uc.check(page, plan)) == set()
        svg = weight.locator("svg")
        svg.evaluate("el => el.style.display='none'")
        assert _failed(uc.check(page, plan)) == {"sign_agrees"}
        svg.evaluate("el => el.style.removeProperty('display')")
        assert _failed(uc.check(page, plan)) == set()
        path = page.locator('label:has([data-chrome-switch="switch-warm"]) path')
        original = path.get_attribute("d")
        path.evaluate("el => el.setAttribute('d','M0 0L8 8Z')")
        assert _failed(uc.check(page, plan)) == {"sign_agrees"}
        path.evaluate("(el, value) => el.setAttribute('d',value)", original)
        field = page.locator('[data-chrome-switch="quantity-weight"]')
        saved_name, saved_title = field.get_attribute("aria-label"), field.get_attribute("title")
        field.evaluate("el => {el.removeAttribute('aria-label'); el.removeAttribute('title');}")
        assert _failed(uc.check(page, plan)) == {"sign_agrees"}
        field.evaluate("(el, values) => {el.setAttribute('aria-label',values[0]); el.setAttribute('title',values[1]);}", [saved_name, saved_title])
        page.locator("#emoji").evaluate("el => el.removeAttribute('aria-label')")
        assert _failed(uc.check(page, plan)) == {"sign_agrees"}
        page.locator("#emoji").evaluate("(el, word) => el.setAttribute('aria-label', word)", word)
        assert _failed(uc.check(page, plan)) == set()
    finally:
        context.close()


@pytest.mark.browser
@pytest.mark.parametrize("browser_name", ENGINES)
def test_sign_native_summary_name_is_observed_or_explicitly_unchecked(browsers, browser_name):
    """Never promote a native role omitted from ARIA snapshots to semantic agreement."""
    context, page = _page(browsers, browser_name, "390x844")
    try:
        page.set_content('<details open><summary aria-label="オン・オフ">🔘</summary></details>')
        plan = {"contract": "signs"}
        record = uc.check(page, plan)
        if record.get("not_checked", {}).get("summary_name"):
            assert browser_name != "chromium", record
            assert _failed(record) == {"sign_observed"}, record
            assert record["counts"] == {"total": 1, "observed": 0, "skipped": 0, "unchecked": 1}
        else:
            assert _failed(record) == set(), record
            assert record["counts"] == {"total": 1, "observed": 1, "skipped": 0, "unchecked": 0}
            page.locator("summary").evaluate("el => el.setAttribute('aria-label','実行')")
            assert _failed(uc.check(page, plan)) == {"sign_agrees"}
    finally:
        context.close()


def test_sign_unchecked_name_is_not_positive_or_negative_evidence():
    _, table = _signs()
    unchecked = {"text": "🔘", "name": "", "name_unchecked": True}
    checks, counts = uc.judge_signs([unchecked], table)
    assert _verdicts(checks) == {"sign_agrees": True, "sign_observed": False}
    assert counts == {"total": 1, "observed": 0, "skipped": 0, "unchecked": 1}
    checks, counts = uc.judge_signs([unchecked, {"text": "実行", "name": "実行"}], table)
    assert _verdicts(checks) == {"sign_agrees": True, "sign_observed": True}
    assert counts == {"total": 2, "observed": 1, "skipped": 0, "unchecked": 1}
