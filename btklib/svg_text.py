"""Observe SVG text size and solid paint without changing the document.

The caller identifies an opaque CSS ancestor or declared SVG rect and chooses acceptance
thresholds. Computed styles are paint evidence, not a raster/occlusion test;
use ``platform_adapter.layout_checkpoint`` for overlap and clipping. This
module does not infer labels, matrix relationships, or expected text.
"""

from __future__ import annotations

import math
import re

from btklib.element_overlay import contrast_ratio, source_over
from btklib.platform_adapter import _finite_box, _finite_number, contains_box


_OBSERVE = r"""(elements, {backgroundSelector, backgroundKind}) => {
  const svg = 'http://www.w3.org/2000/svg';
  const measure = (element, textNode = null) => {
    const style = getComputedStyle(element);
    // A direct inline text run has the parent's paint and transform, but
    // its own browser-observed screen geometry. Do not modify the SVG.
    const range = textNode ? document.createRange() : null;
    if (range) range.selectNodeContents(textNode);
    const box = range ? range.getBoundingClientRect() : element.getBoundingClientRect();
    const unsupported = [];
    let background = null;
    if (backgroundKind === 'svg_rect') {
      const root = element.ownerSVGElement;
      const matches = root ? [...root.querySelectorAll(backgroundSelector)] : [];
      if (matches.length === 1 && matches[0].namespaceURI === svg &&
          matches[0].localName === 'rect' && matches[0].parentElement === root) {
        background = matches[0];
        if (!(background.compareDocumentPosition(element) & Node.DOCUMENT_POSITION_FOLLOWING))
          unsupported.push('background_rect_not_before_text');
      } else if (matches.length) {
        unsupported.push('background_rect_not_unique_direct_child');
      }
    } else {
      background = element.parentElement?.closest(backgroundSelector);
    }
    const isText = element.namespaceURI === svg && ['text', 'tspan'].includes(element.localName);
    const children = textNode ? [] : [...element.children];
    const spans = children.filter(child => child.namespaceURI === svg && child.localName === 'tspan');
    const nodes = textNode ? [] : [...element.childNodes];
    const direct = nodes.filter(child => child.nodeType === Node.TEXT_NODE && child.textContent.trim());
    const mixed = spans.length > 0 && direct.length > 0;
    // Keep the older positioned-line/mixed case unsupported. An inline
    // tspan run has no independent coordinate list, text length or children.
    const inline = mixed && children.length === spans.length && spans.every(child =>
      !child.children.length && !['x','y','dx','dy','rotate','textLength','lengthAdjust'].some(
        attr => child.hasAttribute(attr)));
    if (!isText) unsupported.push('not_svg_text');
    if (children.length !== spans.length || (mixed && !inline))
      unsupported.push('mixed_or_unsupported_text');
    const runs = inline ? nodes.filter(child => spans.includes(child) || direct.includes(child))
      .map(child => direct.includes(child) ? measure(element, child) : measure(child))
      : spans.map(child => measure(child));
    if (!background) unsupported.push('missing_background');
    const backgroundStyle = background ? getComputedStyle(background) : null;
    const backgroundBox = background ? background.getBoundingClientRect() : null;
    // SVG graphics nodes can expose a computed CSS background-color and a
    // positive screen box without painting a CSS background (e.g. g or an
    // inner SVG viewport). Only CSS-layout SVG boxes paint this surface.
    const parent = background?.parentElement;
    const cssBackgroundBox = !background || backgroundKind !== 'css_ancestor' ||
      background.namespaceURI !== svg || background.localName === 'foreignObject' ||
      (background.localName === 'svg' &&
        (!parent || parent.namespaceURI !== svg || parent.localName === 'foreignObject'));
    if (!cssBackgroundBox) unsupported.push('css_background_not_svg_paint');
    let backgroundVisible = !!background && cssBackgroundBox && backgroundStyle.visibility === 'visible' &&
      !['none', 'contents'].includes(backgroundStyle.display) &&
      backgroundBox.width > 0 && backgroundBox.height > 0;
    if (background && typeof background.checkVisibility === 'function')
      backgroundVisible &&= background.checkVisibility({opacityProperty:true, visibilityProperty:true, contentVisibilityAuto:true});
    if (background && !backgroundVisible) unsupported.push('background_not_painted');
    if (background && backgroundKind === 'svg_rect') {
      const m = background.getScreenCTM();
      if (!m || m.is2D === false || m.b !== 0 || m.c !== 0 || !m.a || !m.d)
        unsupported.push('background_rect_non_axis_aligned');
      const rounded = ['rx', 'ry'].some(key => {
        const value = backgroundStyle.getPropertyValue(key).trim() || background.getAttribute(key) || '0';
        return !/^(?:auto|0(?:\.0+)?(?:px|%)?)$/.test(value);
      });
      if (rounded) unsupported.push('background_rect_rounded');
      if (Number(backgroundStyle.opacity) !== 1 || Number(backgroundStyle.fillOpacity) !== 1)
        unsupported.push('background_rect_nonopaque');
      if (backgroundStyle.stroke !== 'none' && parseFloat(backgroundStyle.strokeWidth) > 0 &&
          Number(backgroundStyle.strokeOpacity) > 0)
        unsupported.push('background_rect_stroke');
      if (['filter', 'backdropFilter', 'maskImage', 'clipPath'].some(key =>
          backgroundStyle[key] && backgroundStyle[key] !== 'none') ||
          backgroundStyle.mixBlendMode !== 'normal' || backgroundStyle.backgroundImage !== 'none')
        unsupported.push('background_rect_complex_compositing');
    }
    let opacity = 1, visible = style.visibility === 'visible';
    for (let ancestor = element; ancestor; ancestor = ancestor.parentElement) {
      const s = getComputedStyle(ancestor), alpha = Number(s.opacity);
      if (ancestor.hasAttribute('textLength')) unsupported.push('text_length_adjustment');
      if (ancestor.namespaceURI === svg && ancestor.localName === 'textPath') unsupported.push('text_path');
      visible &&= s.display !== 'none' && alpha > 0 && s.contentVisibility !== 'hidden';
      const atOrAboveBackground = background && ancestor.contains(background);
      if (atOrAboveBackground) {
        if (alpha !== 1) unsupported.push('background_group_opacity');
      } else {
        opacity *= alpha;
        if (!['transparent', 'rgba(0, 0, 0, 0)'].includes(s.backgroundColor))
          unsupported.push('intermediate_background');
      }
      if ((!atOrAboveBackground || ancestor === background) && s.backgroundImage !== 'none')
        unsupported.push('background_image');
      if (['filter', 'backdropFilter', 'maskImage', 'clipPath'].some(key => s[key] && s[key] !== 'none') ||
          s.mixBlendMode !== 'normal') unsupported.push('complex_compositing');
      if (s.transform.startsWith('matrix3d(')) unsupported.push('non_affine_transform');
    }
    if (typeof element.checkVisibility === 'function')
      visible &&= element.checkVisibility({opacityProperty:true, visibilityProperty:true, contentVisibilityAuto:true});
    if (style.stroke !== 'none' && parseFloat(style.strokeWidth) > 0 && Number(style.strokeOpacity) > 0)
      unsupported.push('stroke');
    if (style.textShadow !== 'none') unsupported.push('text_shadow');
    const matrix = isText ? element.getScreenCTM() : null;
    return {label:textNode ? textNode.textContent : element.textContent, box:box.toJSON(), font_size:parseFloat(style.fontSize),
      matrix:matrix ? [matrix.a, matrix.b, matrix.c, matrix.d] : null,
      // The existing advance threshold is only positivity. A direct Range
      // has no independent SVG getComputedTextLength; use its screen extent.
      geometry_kind:range ? 'text_range' : 'svg_text',
      advance:range ? Math.max(box.width, box.height) : isText ? element.getComputedTextLength() : null, visible,
      fill:style.fill, fill_opacity:Number(style.fillOpacity), opacity,
      background_kind:backgroundKind,
      background:backgroundStyle ? (backgroundKind === 'svg_rect' ? backgroundStyle.fill : backgroundStyle.backgroundColor) : null,
      background_visible:backgroundVisible, background_box:backgroundBox ? backgroundBox.toJSON() : null,
      unsupported:[...new Set(unsupported)], line_count:runs.length, lines:runs};
  };
  return elements.map(element => measure(element));
}"""

_RGB = re.compile(r"rgba?\((\d+(?:\.\d+)?),\s*(\d+(?:\.\d+)?),\s*(\d+(?:\.\d+)?)(?:,\s*(\d+(?:\.\d+)?))?\)")


def _thresholds(minimum_css_px, minimum_contrast):
    if not _finite_number(minimum_css_px) or minimum_css_px <= 0:
        raise ValueError("minimum_css_px must be positive and finite")
    if not _finite_number(minimum_contrast) or not 1 <= minimum_contrast <= 21:
        raise ValueError("minimum_contrast must be between 1 and 21")


def _rgba(value):
    match = _RGB.fullmatch(value) if isinstance(value, str) else None
    if not match:
        return None
    channels = tuple(float(part) if part is not None else 1.0 for part in match.groups())
    return channels if all(0 <= part <= 255 for part in channels[:3]) and 0 <= channels[3] <= 1 else None


def _scale(matrix):
    """Minimum singular scale of a 2D affine transform, including shear."""
    if not isinstance(matrix, list) or len(matrix) != 4 or not all(map(_finite_number, matrix)):
        return None
    norm = max(map(abs, matrix))
    if not norm:
        return 0.0
    a, b, c, d = (value / norm for value in matrix)
    largest = (math.hypot(a + d, b - c) + math.hypot(a - d, b + c)) / 2
    return norm * abs(a * d - b * c) / largest


def _evaluate(observation, minimum_css_px, minimum_contrast, *, expected_background_kind=None):
    result = dict(observation)
    raw_unsupported, raw_lines = result.get("unsupported"), result.get("lines")
    unsupported = (list(raw_unsupported) if isinstance(raw_unsupported, list)
                   and all(isinstance(reason, str) and reason for reason in raw_unsupported)
                   else ["invalid_unsupported_evidence"])
    failed = []
    if not isinstance(raw_lines, list) or not all(isinstance(line, dict) for line in raw_lines):
        unsupported.append("invalid_line_evidence")
        raw_lines = []
    line_count = result.get("line_count")
    if type(line_count) is not int or line_count != len(raw_lines):
        unsupported.append("invalid_line_count_evidence")
    if result.get("background_kind") not in ("css_ancestor", "svg_rect"):
        unsupported.append("invalid_background_kind")
    elif expected_background_kind is not None and result["background_kind"] != expected_background_kind:
        unsupported.append("unexpected_background_kind")
    if result.get("background_visible") is False:
        unsupported.append("background_not_painted")
    elif result.get("background_visible") is not True:
        unsupported.append("background_visibility_unverified")
    if type(result.get("visible")) is not bool:
        unsupported.append("invalid_visibility_evidence")
    lines = [_evaluate(line, minimum_css_px, minimum_contrast) for line in raw_lines]
    scale, size = _scale(result.get("matrix")), result.get("font_size")
    font = size * scale if _finite_number(size) and scale is not None else None
    ratio = alpha = None
    box = result.get("box")
    if not _finite_box(box):
        unsupported.append("invalid_box_evidence")
    if result.get("background_kind") == "svg_rect" and not contains_box(
            result.get("background_box"), box, tolerance=0):
        unsupported.append("background_rect_not_containing_text")
    advance = result.get("advance")
    if not _finite_number(advance):
        unsupported.append("invalid_advance_evidence")
    dimensions = (box.get("width"), box.get("height")) if isinstance(box, dict) else ()
    if any(_finite_number(value) and value <= 0 for value in (advance, *dimensions)):
        failed.append("empty_geometry")
    opacity, fill_opacity = result.get("opacity"), result.get("fill_opacity")
    opacity_valid = _finite_number(opacity) and 0 <= opacity <= 1
    if not opacity_valid or not _finite_number(fill_opacity) or not 0 <= fill_opacity <= 1:
        unsupported.append("invalid_opacity")
    background = _rgba(result.get("background"))
    if background is None or background[3] != 1:
        unsupported.append("opaque_srgb_background_required")
    if lines:
        # A child may override the parent em size, but the parent must still
        # carry a valid measured transform and computed font size.
        if not _finite_number(scale) or not _finite_number(size) or size < 0:
            unsupported.append("invalid_group_transform_evidence")
        # Children may override visibility/fill, but their accumulated
        # compositing opacity cannot exceed that of the containing text group.
        if opacity_valid and any(line["status"] == "pass" and line["opacity"] > opacity
                                 for line in lines):
            unsupported.append("inconsistent_group_opacity")
        # A run cannot switch the requested background mode. A declared SVG
        # rect is the same direct child of the nearest SVG for every run.
        kind = result.get("background_kind")
        if any(line.get("background_kind") != kind for line in lines):
            unsupported.append("inconsistent_group_background")
        if kind == "svg_rect":
            paper = result.get("background_box")
            color = _rgba(result.get("background"))
            if any(_rgba(line.get("background")) != color
                   or not contains_box(paper, line.get("background_box"), tolerance=0)
                   or not contains_box(line.get("background_box"), paper, tolerance=0)
                   for line in lines):
                unsupported.append("inconsistent_group_background")
        # A tspan group or inline mixed run can contain whitespace, but its
        # ordered non-whitespace text must agree with the retained line labels.
        labels = [line.get("label") for line in lines]
        label = result.get("label")
        if (not isinstance(label, str) or not all(isinstance(item, str) for item in labels)
                or re.sub(r"[\s\ufeff]+", "", label) != re.sub(r"[\s\ufeff]+", "", "".join(labels))):
            unsupported.append("inconsistent_line_labels")
        fonts = [line["font_css_px"] for line in lines]
        ratios = [line["contrast_ratio"] for line in lines]
        font = min(fonts) if all(map(_finite_number, fonts)) else None
        ratio = min(ratios) if all(map(_finite_number, ratios)) else None
        if any(line["status"] == "fail" for line in lines):
            failed.append("line_failed")
        if any(line["unsupported"] for line in lines):
            unsupported.append("line_unsupported")
    else:
        label = result.get("label")
        # These zero-width format controls alone cannot supply a visible label.
        if not isinstance(label, str) or not any(
                not char.isspace() and char not in "\u200b\u200c\u200d\u2060\ufeff" for char in label):
            failed.append("blank_label")
        if not _finite_number(font) or font < minimum_css_px:
            failed.append("font_css_px")
        if result.get("visible") is False:
            failed.append("invisible")
        fill = (0.0, 0.0, 0.0, 0.0) if result.get("fill") == "none" else _rgba(result.get("fill"))
        if fill is None:
            unsupported.append("solid_srgb_fill_required")
        if not unsupported:
            alpha = fill[3] * result["fill_opacity"] * result["opacity"]
            ratio = contrast_ratio(source_over(fill[:3], alpha, background[:3]), background[:3])
            if alpha == 0:
                failed.append("unpainted")
            if ratio < minimum_contrast:
                failed.append("contrast_ratio")
    result.update(font_css_px=font, contrast_ratio=ratio, effective_alpha=alpha, lines=lines,
                  failed=failed, unsupported=list(dict.fromkeys(unsupported)),
                  status="fail" if failed else "unsupported" if unsupported else "pass")
    return result


def evaluate_svg_text(observation, *, minimum_css_px, minimum_contrast):
    """Evaluate one raw observation; retain nested line and unsupported evidence."""
    _thresholds(minimum_css_px, minimum_contrast)
    return _evaluate(observation, minimum_css_px, minimum_contrast)


def observe_svg_text(locator, *, background_selector, minimum_css_px, minimum_contrast,
                     background_kind="css_ancestor"):
    """Read selected SVG text/tspan nodes through a synchronous Playwright locator.

    Pure tspan groups and unpositioned inline mixed text/tspan runs retain
    ordered observations and report their minimum font size and contrast.
    Direct runs use Range rectangles and positive screen extent, not a separate
    SVG text advance. Positioned mixed runs remain unsupported. Leaves containing only whitespace and selected zero-width format
    controls fail even with positive advance. This is not glyph coverage.
    Unsupported paint/compositing never passes. ``font_css_px`` is a
    conservative transformed em size, not glyph height or a legibility score.
    For background_kind="svg_rect", the selector must identify a single
    preceding, axis-aligned, unrounded, opaque direct rect child of the nearest
    SVG containing the text box. This checks the declared surface only; other
    paint layers, overlap, clipping and occlusion need separate layout evidence.
    CSS ancestor backgrounds require a CSS-layout surface, not an internal
    SVG graphics node with a computed but unpainted background-color. Use
    svg_rect for a declared SVG paint surface. CSS ancestor containment remains
    with layout checks. Returned
    observations must use the requested background kind.
    """
    _thresholds(minimum_css_px, minimum_contrast)
    if not isinstance(background_selector, str) or not background_selector.strip():
        raise ValueError("background_selector must identify an opaque background")
    if background_kind not in ("css_ancestor", "svg_rect"):
        raise ValueError("background_kind must be css_ancestor or svg_rect")
    items = [_evaluate(item, minimum_css_px, minimum_contrast,
                       expected_background_kind=background_kind)
             for item in locator.evaluate_all(_OBSERVE, {
                 "backgroundSelector": background_selector, "backgroundKind": background_kind})]
    status = "fail" if not items or any(item["status"] == "fail" for item in items) else (
        "unsupported" if any(item["status"] == "unsupported" for item in items) else "pass")
    return {"status": status, "count": len(items), "background_kind": background_kind,
            "minimum_css_px": minimum_css_px,
            "minimum_contrast": minimum_contrast, "items": items}
