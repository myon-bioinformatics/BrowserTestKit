#!/usr/bin/env python3
"""Element annotation overlay, DOM highlight CSS, and TAP element assertions.

Absorbs patterns from SeleniumBase (highlight overlays), Callstack agent-device
& Midscene (bounding box target annotations and coordinate maps), and Poku/PuppetSharp
(TAP assertion formatting and element digests).

Stdlib-only; runs under ``python -S``::

    python -S -m btklib.element_overlay --file dom.json --format svg --out overlay.svg
    python -S -m btklib.element_overlay --file dom.json --find "submit" --format tap
    python -c "from btklib import element_overlay; print(element_overlay.build_highlight_css(['#submit-btn']))"
    python -S -m btklib.element_overlay --file dom.json --format svg --shape ellipse --label-field name --spotlight

🔲 Marks for slides and README GIFs: ``mark_svg(marks, viewport)`` draws ``rect`` / ``ellipse`` / ``triangle`` around a box or an
``arrow`` at it, with an optional callout ``label`` (Meiryo), a number badge and a ``spotlight`` that dims everything else.
A label's look is ``label_style``: ``pill`` (default, opaque), ``band`` (a caption strip outside the viewport),
``cushion`` (a semi-transparent seat), or ``outline`` (white letters with a dark edge).
``btklib/evidence_gif.py``'s 🔲 frame step and ``--format svg --shape`` here draw with this one function.

Exit codes: 0 OK; 1 assertion failure or no search match; 2 usage or input error.
"""
from __future__ import annotations

import argparse, html, json, math, random, re, sys, unicodedata
from decimal import Decimal, localcontext, ROUND_HALF_UP
from typing import Any, Dict, List, NamedTuple, Optional, Union

SCHEMA = "btk-element-overlay/1"


def _finite_number(value: Any) -> bool:
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _round_coordinate(value: float) -> float:
    # Match the Node twin's binary64 operations, including ties toward +infinity.
    if abs(value) >= 2 ** 52:
        return value  # Already integral; avoid overflowing the scale operation.
    return math.floor(value * 100 + 0.5) / 100


def _svg_number(value: float) -> str:
    """Round-trip binary64 text shared with Node's toExponential(16)."""
    value = float(value)
    if not math.isfinite(value):
        raise ValueError("SVG numbers must be finite")
    if value.is_integer():
        return str(int(value))  # Also normalizes negative zero.
    with localcontext() as context:
        context.rounding = ROUND_HALF_UP
        mantissa, exponent = format(Decimal.from_float(value), ".16e").split("e")
    return mantissa.rstrip("0").rstrip(".") + "e" + str(int(exponent))


def _extract_element_list(data: Any) -> List[Dict[str, Any]]:
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    if isinstance(data, dict):
        if "elements" in data and isinstance(data["elements"], list):
            return [item for item in data["elements"] if isinstance(item, dict)]
        if "items" in data and isinstance(data["items"], list):
            return [item for item in data["items"] if isinstance(item, dict)]
        # Single element dictionary
        if any(k in data for k in ("x", "y", "width", "w", "height", "h", "selector", "id")):
            return [data]
    return []


def _parse_viewport(viewport: Any) -> Optional[Dict[str, float]]:
    if isinstance(viewport, dict):
        w = viewport.get("width", viewport.get("w"))
        h = viewport.get("height", viewport.get("h"))
        if _finite_number(w) and _finite_number(h) and w > 0 and h > 0:
            return {"width": float(w), "height": float(h)}
    elif isinstance(viewport, str):
        match = re.match(r"^([0-9]+(?:\.[0-9]+)?)x([0-9]+(?:\.[0-9]+)?)$", viewport.strip(" \t\n\r\v\f"), re.IGNORECASE)
        if match:
            w, h = float(match.group(1)), float(match.group(2))
            if _finite_number(w) and _finite_number(h) and w > 0 and h > 0:
                return {"width": w, "height": h}
    return None


def annotate_elements(
    elements: Any,
    options: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    """Calculate target coordinates, index badges [1], [2], and bounds for elements."""
    opts = options or {}
    raw_list = _extract_element_list(elements)
    viewport = _parse_viewport(opts.get("viewport"))

    query = str(opts.get("find") or "").strip().lower()

    items: List[Dict[str, Any]] = []
    index = 1

    for raw in raw_list:
        x = raw.get("x", raw.get("left"))
        y = raw.get("y", raw.get("top"))
        w = raw.get("width", raw.get("w"))
        h = raw.get("height", raw.get("h"))

        # Skip elements missing numeric position or non-positive dimensions
        if not all(_finite_number(value) for value in (x, y, w, h)):
            continue

        fx, fy, fw, fh = float(x), float(y), float(w), float(h)
        if fw <= 0 or fh <= 0:
            continue

        name = str(raw.get("name") or raw.get("label") or raw.get("text") or raw.get("innerText") or "").strip()
        role = str(raw.get("role") or "").strip()
        selector = str(raw.get("selector") or (f"#{raw['id']}" if raw.get("id") else "")).strip()

        if query:
            searchable = f"{name} {role} {selector}".lower()
            if query not in searchable:
                continue

        if not all(math.isfinite(value) for value in (fx + fw, fy + fh, fx + fw / 2, fy + fh / 2)):
            continue
        cx = _round_coordinate(fx + fw / 2.0)
        cy = _round_coordinate(fy + fh / 2.0)

        clipped = False
        if viewport:
            vw, vh = viewport["width"], viewport["height"]
            if fx < 0 or fy < 0 or (fx + fw) > vw or (fy + fh) > vh:
                clipped = True

        items.append({
            "index": index,
            "label": str(index),
            "name": name,
            "role": role,
            "selector": selector,
            "x": _round_coordinate(fx),
            "y": _round_coordinate(fy),
            "width": _round_coordinate(fw),
            "height": _round_coordinate(fh),
            "cx": cx,
            "cy": cy,
            "clipped": clipped,
        })
        index += 1

    return {
        "schema": SCHEMA,
        "count": len(items),
        "viewport": viewport,
        "items": items,
    }


def build_highlight_css(
    selectors_or_elements: Any,
    color: str = "#ff0055",
    outline_width: Union[int, float] = 2
) -> str:
    """Generate CSS rules to highlight elements in the DOM before taking a screenshot."""
    raw_list = selectors_or_elements if isinstance(selectors_or_elements, list) else [selectors_or_elements]
    selectors: List[str] = []

    for item in raw_list:
        if isinstance(item, str):
            s = item.strip()
            if s:
                selectors.append(s)
        elif isinstance(item, dict):
            sel = item.get("selector") or (f"#{item['id']}" if item.get("id") else "")
            if sel:
                selectors.append(str(sel).strip())

    if not selectors:
        return ""

    joined = ", ".join(selectors)
    w = f"{outline_width}px" if isinstance(outline_width, (int, float)) else str(outline_width)
    return (
        f"{joined} {{\n"
        f"  outline: {w} solid {color} !important;\n"
        f"  outline-offset: 2px !important;\n"
        f"  box-shadow: 0 0 8px {color} !important;\n"
        f"  transition: outline 0.2s ease-in-out !important;\n"
        f"}}"
    )


# ---- 🔲 marks: one drawer for evidence_gif's frame step and the svg overlay ----------------------------------------------

MARK_SHAPES = ("rect", "ellipse", "triangle", "arrow")
MARK_KEYS = ("shape", "color", "width", "pad", "label", "number", "spotlight")
# label_style is a mark_svg / CLI option only. evidence_gif's frame step allows MARK_KEYS;
# a band SVG is taller than the viewport, and draw_frame pins it at top:0, which would
# shift the marks down and paint the strip over the page.
MARK_FONT = "Meiryo, 'Hiragino Sans', 'Noto Sans CJK JP', 'Yu Gothic', sans-serif"
MARK_TEXT = 16                       # px: label and badge text
MARK_LABEL_STYLES = ("pill", "band", "cushion", "outline")
LABEL_INSET = 8
LABEL_HEIGHT = MARK_TEXT + 2 * LABEL_INSET
LABEL_LINE_HEIGHT = 20
EDGE_MARGIN = 12                     # px: the least room a label (and evidence_gif's capture overlay) keeps from the viewport's edges
CUSHION_FILL = "#000000"
CUSHION_OPACITY = 0.7
BAND_FILL = "#111111"
OUTLINE_FILL = "#ffffff"
OUTLINE_STROKE = "#111111"
OUTLINE_WIDTH = 3


def _hex_rgb(color: str) -> tuple[float, float, float]:
    body = color[1:]
    if len(body) == 3:
        body = "".join(ch * 2 for ch in body)
    return tuple(int(body[i:i + 2], 16) for i in (0, 2, 4))


def _srgb_linear(channel: float) -> float:
    value = channel / 255.0
    return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4


def luminance(rgb: tuple[float, float, float]) -> float:
    return 0.2126 * _srgb_linear(rgb[0]) + 0.7152 * _srgb_linear(rgb[1]) + 0.0722 * _srgb_linear(rgb[2])


def contrast_ratio(first: tuple[float, float, float], second: tuple[float, float, float]) -> float:
    lighter, darker = luminance(first), luminance(second)
    if darker > lighter:
        lighter, darker = darker, lighter
    return (lighter + 0.05) / (darker + 0.05)


def source_over(src: tuple[float, float, float], opacity: float, dst: tuple[float, float, float]) -> tuple[float, float, float]:
    """sRGB source-over: the colour after painting ``src`` at ``opacity`` onto ``dst`` (channels 0-255)."""
    return tuple(s * opacity + d * (1.0 - opacity) for s, d in zip(src, dst))


def label_ink_and_ground(style: str, background: tuple[float, float, float], *, color: str = "#e53935") -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """Ink and the ground it is read against after compositing onto ``background`` (sRGB 0-255)."""
    if style not in MARK_LABEL_STYLES:
        raise ValueError("a label style is pill, band, cushion, or outline")
    if style == "cushion":
        return ((255.0, 255.0, 255.0), source_over(_hex_rgb(CUSHION_FILL), CUSHION_OPACITY, background))
    if style == "outline":
        return (_hex_rgb(OUTLINE_FILL), _hex_rgb(OUTLINE_STROKE))
    if style == "band":
        return ((255.0, 255.0, 255.0), _hex_rgb(BAND_FILL))
    return ((255.0, 255.0, 255.0), _hex_rgb(color))


def check_mark(value: Dict[str, Any]) -> Dict[str, Any]:
    """Defaults and limits for one mark's look (``box`` and other keys are the caller's): raises ValueError."""
    mark = {"shape": value.get("shape", "rect"), "color": str(value.get("color", "#e53935")), "width": value.get("width", 4),
            "pad": value.get("pad", 8), "label": value.get("label"), "number": value.get("number"), "spotlight": value.get("spotlight", False)}
    colour = mark["color"]
    style = value.get("label_style", "pill")
    if (mark["shape"] not in MARK_SHAPES or not isinstance(mark["width"], int) or not 1 <= mark["width"] <= 32
            or not isinstance(mark["pad"], int) or not 0 <= mark["pad"] <= 64
            or len(colour) not in (4, 7) or colour[0] != "#" or any(c not in "0123456789abcdefABCDEF" for c in colour[1:])
            or type(mark["spotlight"]) is not bool
            or style not in MARK_LABEL_STYLES
            or not (mark["label"] is None or isinstance(mark["label"], str) and 0 < len(mark["label"]) <= 80)
            or not (mark["number"] is None or type(mark["number"]) is int and 0 <= mark["number"] <= 99)):
        raise ValueError(f"a mark: shape {' / '.join(MARK_SHAPES)}, color #rgb or #rrggbb, width 1-32, pad 0-64, "
                         f"label 1-80 characters, number 0-99, spotlight true/false, "
                         f"label_style {' / '.join(MARK_LABEL_STYLES)}: {value!r}")
    if "label_style" in value:
        mark["label_style"] = style
    return mark


def _cluster_width(cluster: str) -> float:
    """Estimate the cluster's advance, allowing for unjoined emoji fallback glyphs."""
    if "\u20e3" in cluster and cluster[0] in "0123456789#*":
        return MARK_TEXT * 1.3
    width = 0.0
    for char in cluster:
        code = ord(char)
        if unicodedata.category(char) in ("Mn", "Me", "Cf"):
            continue
        if 0x2600 <= code <= 0x27BF or 0x1F000 <= code <= 0x1FAFF:
            width += MARK_TEXT * 1.3
        elif char in "MmWw":
            width += MARK_TEXT * 1.15
        elif not char.isascii() and unicodedata.east_asian_width(char) in ("A", "N"):
            width += MARK_TEXT * 1.1
        elif char in "Iilj.,':;" or char.isascii() and char.isspace():
            width += MARK_TEXT * 0.5
        elif "a" <= char <= "z" or "0" <= char <= "9":
            width += MARK_TEXT * 0.75
        elif "A" <= char <= "Z":
            width += MARK_TEXT * 0.9
        else:
            width += MARK_TEXT
    return width


def _label_clusters(label: str) -> list[str]:
    """Keep combining marks, emoji sequences, and regional-indicator pairs together at wraps."""
    def regional_indicator(char: str) -> bool:
        return "\U0001f1e6" <= char <= "\U0001f1ff"

    clusters: list[str] = []
    for char in label:
        previous = clusters[-1] if clusters else ""
        if previous and (
            unicodedata.category(char) in ("Mn", "Mc", "Me", "Cf")
            or "\U0001f3fb" <= char <= "\U0001f3ff"
            or previous.endswith("\u200d")
            or len(previous) == 1 and regional_indicator(previous) and regional_indicator(char)
        ):
            clusters[-1] += char
        else:
            clusters.append(char)
    return clusters


class _LabelLayout(NamedTuple):
    lines: list[str]
    width: float
    height: float
    scale: float


def _layout_label(label: str, max_width: float, max_height: float = math.inf) -> _LabelLayout:
    """Wrap within the available space, scaling only if a cluster or the block cannot fit."""
    clusters = [(cluster, _cluster_width(cluster)) for cluster in _label_clusters(label)]
    padding = 2 * LABEL_INSET
    scale = min(1, max_width / (max(width for _, width in clusters) + padding))
    line_limit = max_width / scale - padding
    lines, line = [], ""
    line_width = widest = 0.0
    for cluster, width in clusters:
        if line and line_width + width > line_limit:
            lines.append(line)
            widest = max(widest, line_width)
            line, line_width = "", 0.0
        line += cluster
        line_width += width
    lines.append(line)
    natural_width = max(widest, line_width) + padding
    natural_height = LABEL_HEIGHT + (len(lines) - 1) * LABEL_LINE_HEIGHT
    scale = min(scale, max_height / natural_height)
    return _LabelLayout(lines, min(max_width, natural_width * scale),
                        min(max_height, natural_height * scale), scale)


def _label_text(layout: _LabelLayout, x: float, y: float, ink: str) -> str:
    num = _svg_number
    scale = layout.scale
    left = num(x + LABEL_INSET * scale)
    baseline = y + 22 * scale
    font = (f'font-family="{MARK_FONT}" font-size="{num(MARK_TEXT * scale)}" font-weight="bold" '
            'xml:space="preserve"')
    if len(layout.lines) == 1:
        content = html.escape(layout.lines[0])
    else:
        content = "".join(f'<tspan x="{left}" y="{num(baseline + i * LABEL_LINE_HEIGHT * scale)}">'
                          f'{html.escape(line)}</tspan>' for i, line in enumerate(layout.lines))
    return f'<text x="{left}" y="{num(baseline)}" {font} {ink}>{content}</text>'


def _overlaps(a: tuple, b: tuple, slack: float = 0) -> bool:
    return (min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]) > slack
            and min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]) > slack)


def overlay_collisions(groups, *, slack: float = 1) -> tuple[list[str], list]:
    """Report intersecting flow siblings and the exact two boxes per finding.

    Groups are sequences of (label, [x, y, width, height, fixed]) entries.
    Labels are display text, not identifiers. Only compare members of the same
    group, in input order; both intersection dimensions must exceed slack.
    The original boxes are returned for drawing, without deduplication.
    """
    if not _finite_number(slack) or slack < 0:
        raise ValueError("collision slack must be finite and nonnegative")
    said, marks = [], []
    for group in groups:
        for label, box in group:
            if (not isinstance(label, str) or not isinstance(box, (list, tuple))
                    or len(box) != 5 or not all(_finite_number(v) for v in box[:4])
                    or box[2] <= 0 or box[3] <= 0 or type(box[4]) is not bool
                    or not _finite_number(box[0] + box[2])
                    or not _finite_number(box[1] + box[3])):
                raise ValueError("expected positive finite flow sibling box")
        for i, (a, first) in enumerate(group):
            for b, second in group[i + 1:]:
                if _overlaps(first, second, slack):
                    said.append(f"💥 ぶつかる {a} × {b}")
                    marks.extend([[first, True], [second, True]])
    return said, marks


def _place_band_labels(items: list[tuple[str, float]], vw: float) -> tuple[list[tuple[_LabelLayout, float, float]], float]:
    """Pack labels in mark-x order, adding rows and growing the strip if necessary."""
    left = min(EDGE_MARGIN, vw / 4)
    right = vw - left
    rows: list[list[tuple[_LabelLayout, float]]] = [[]]
    remaining = right - left
    for label, x in sorted(items, key=lambda item: item[1]):
        layout = _layout_label(label, right - left)
        if rows[-1] and layout.width > remaining:
            rows.append([])
            remaining = right - left
        rows[-1].append((layout, x))
        remaining -= layout.width

    placed = []
    height = 0.0
    for row in rows:
        row_height = max(layout.height for layout, _ in row)
        positions = []
        edge = left
        for layout, x in row:
            x = max(min(max(x, left), right - layout.width), edge)
            positions.append(x)
            edge = x + layout.width
        if edge > right:
            edge = right
            for i in reversed(range(len(row))):
                positions[i] = edge = min(positions[i], edge - row[i][0].width)
        for (layout, _), x in zip(row, positions):
            placed.append((layout, x, height + (row_height - layout.height) / 2))
        height += row_height
    return placed, height


def mark_svg(marks: List[Dict[str, Any]], viewport: Union[tuple, list], *, attributes: str = "") -> str:
    """One viewport-sized SVG with every mark: ``{"box": {x, y, width, height}, **check_mark(...)}``.

    Spotlight marks cut holes in one dimming layer. An arrow comes from the first side with room (left, right, above, else
    below). A label takes the first free place (beyond an arrow's tail; else right, below, above, left of the padded box)
    inside the viewport that covers no other mark or label. No ``style`` attribute (a page's ``style-src 'self'`` would
    refuse it): the caller positions the SVG."""
    vw, vh = float(viewport[0]), float(viewport[1])
    num = _svg_number
    mx, my = min(EDGE_MARGIN, vw / 4), min(EDGE_MARGIN, vh / 4)
    padded = [(m["box"]["x"] - m["pad"], m["box"]["y"] - m["pad"], m["box"]["width"] + 2 * m["pad"], m["box"]["height"] + 2 * m["pad"]) for m in marks]
    taken = list(padded)
    layers, holes, band_labels = [], [], []
    for mark, (x, y, w, h) in zip(marks, padded):
        colour, line = mark["color"], mark["width"]
        cx, cy = x + w / 2, y + h / 2
        if mark.get("spotlight"):
            holes.append(f"M{num(x)} {num(y)}h{num(w)}v{num(h)}h{num(-w)}Z")
        stroke = f'fill="none" stroke="{colour}" stroke-width="{line}" stroke-linejoin="round"'
        places = []                                                   # where this mark's label may go, best first
        if mark["shape"] == "ellipse":                                # the ellipse through the padded box's corners
            layers.append(f'<ellipse cx="{num(cx)}" cy="{num(cy)}" rx="{num(w / 2 ** .5)}" ry="{num(h / 2 ** .5)}" {stroke}/>')
        elif mark["shape"] == "triangle":                             # apex one box height above: the box's top edge just fits
            layers.append(f'<polygon points="{num(cx)},{num(y - h)} {num(x - w / 2)},{num(y + h)} {num(x + w + w / 2)},{num(y + h)}" {stroke}/>')
        elif mark["shape"] == "arrow":                                # tip on the box's edge, from the side with room
            head, tail = 4 * line, 64
            room = {"left": x, "right": vw - x - w, "above": y, "below": vh - y - h}
            side = next((s for s in ("left", "right", "above") if room[s] >= tail), "below")
            if side in ("left", "right"):
                sign, tip = (-1, x) if side == "left" else (1, x + w)
                end = tip + sign * tail
                layers.append(f'<line x1="{num(end)}" y1="{num(cy)}" x2="{num(tip + sign * head)}" y2="{num(cy)}" stroke="{colour}" stroke-width="{line}"/>'
                              f'<polygon points="{num(tip)},{num(cy)} {num(tip + sign * head)},{num(cy - head / 2)} {num(tip + sign * head)},{num(cy + head / 2)}" fill="{colour}"/>')
                taken.append((min(end, tip), cy - head / 2, tail, head))
                places.append(lambda lw, lh, end=end, sign=sign: (end - 8 - lw if sign < 0 else end + 8, cy - lh / 2))
            else:
                sign, tip = (-1, y) if side == "above" else (1, y + h)
                end = tip + sign * tail
                layers.append(f'<line x1="{num(cx)}" y1="{num(end)}" x2="{num(cx)}" y2="{num(tip + sign * head)}" stroke="{colour}" stroke-width="{line}"/>'
                              f'<polygon points="{num(cx)},{num(tip)} {num(cx - head / 2)},{num(tip + sign * head)} {num(cx + head / 2)},{num(tip + sign * head)}" fill="{colour}"/>')
                taken.append((cx - head / 2, min(end, tip), head, tail))
                places.append(lambda lw, lh, end=end, sign=sign: (cx - lw / 2, end - 8 - lh if sign < 0 else end + 8))
        else:
            layers.append(f'<rect x="{num(x)}" y="{num(y)}" width="{num(w)}" height="{num(h)}" rx="4" {stroke}/>')
        text = f'font-family="{MARK_FONT}" font-size="{MARK_TEXT}" font-weight="bold" fill="#fff"'
        if mark.get("number") is not None:                            # a badge on the padded box's top-left corner
            reach = 14 + EDGE_MARGIN                                   # the badge's radius off the edges too
            bx, by = min(max(x, reach), vw - reach), min(max(y, reach), vh - reach)
            layers.append(f'<circle cx="{num(bx)}" cy="{num(by)}" r="14" fill="{colour}"/>'
                          f'<text x="{num(bx)}" y="{num(by + 6)}" text-anchor="middle" {text}>{mark["number"]}</text>')
        if mark.get("label"):
            label = mark["label"]
            style = mark.get("label_style", "pill")
            if style == "band":
                band_labels.append((label, x))
            else:
                layout = _layout_label(label, vw - 2 * mx, vh - 2 * my)
                lw, lh = layout.width, layout.height
                places += [lambda lw, lh: (x + w + 8, cy - lh / 2), lambda lw, lh: (x, y + h + 8),
                           lambda lw, lh: (x, y - 8 - lh), lambda lw, lh: (x - 8 - lw, cy - lh / 2)]
                right, bottom = max(mx, vw - mx - lw), max(my, vh - my - lh)
                preferred = [place(lw, lh) for place in places]
                inside = [(lx, ly) for lx, ly in preferred if mx <= lx <= right and my <= ly <= bottom]
                clamped = [(min(max(lx, mx), right), min(max(ly, my), bottom)) for lx, ly in preferred]
                fallback = (min(max(x, mx), right), min(max(y + h + 8, my), bottom))
                free = ((lx, ly) for lx, ly in inside + [fallback] + clamped
                        if not any(_overlaps((lx, ly, lw, lh), other) for other in taken))
                lx, ly = next(free, inside[0] if inside else fallback)
                taken.append((lx, ly, lw, lh))
                ink = 'fill="#fff"'
                if style == "outline":
                    ink = (f'fill="{OUTLINE_FILL}" stroke="{OUTLINE_STROKE}" stroke-width="{num(OUTLINE_WIDTH * layout.scale)}" '
                           'paint-order="stroke fill" stroke-linejoin="round"')
                else:
                    fill = f'fill="{CUSHION_FILL}" fill-opacity="{CUSHION_OPACITY}"' if style == "cushion" else f'fill="{colour}"'
                    layers.append(f'<rect x="{num(lx)}" y="{num(ly)}" width="{num(lw)}" height="{num(lh)}" '
                                  f'rx="{num(LABEL_INSET * layout.scale)}" {fill}/>')
                layers.append(_label_text(layout, lx, ly, ink))
    dim = (f'<path d="M0 0H{num(vw)}V{num(vh)}H0Z{"".join(holes)}" fill="#000" fill-opacity=".48" fill-rule="evenodd"/>' if holes else "")
    if band_labels:
        placed, band_height = _place_band_labels(band_labels, vw)
        band = f'<rect x="0" y="-{num(band_height)}" width="{num(vw)}" height="{num(band_height)}" fill="{BAND_FILL}"/>'
        band += "".join(_label_text(layout, lx, ly - band_height, 'fill="#fff"') for layout, lx, ly in placed)
        return (f'<svg xmlns="http://www.w3.org/2000/svg"{attributes} width="{num(vw)}" height="{num(vh + band_height)}" '
                f'viewBox="0 -{num(band_height)} {num(vw)} {num(vh + band_height)}">{dim}{"".join(layers)}{band}</svg>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg"{attributes} width="{num(vw)}" height="{num(vh)}" '
            f'viewBox="0 0 {num(vw)} {num(vh)}">{dim}{"".join(layers)}</svg>')


def mark_to_strokes(mark: Dict[str, Any], *, steps: int = 24) -> List[List[tuple[float, float]]]:
    """Convert one mark (box + shape + pad) into pen-plotter polyline strokes."""
    if type(steps) is not int or not 4 <= steps <= 360:
        raise ValueError("steps must be an integer in 4..360")
    box = mark.get("box")
    if not isinstance(box, dict):
        raise ValueError("mark must contain a box dict")
    bx, by, bw, bh = box.get("x"), box.get("y"), box.get("width"), box.get("height")
    if not all(_finite_number(v) for v in (bx, by, bw, bh)) or bw <= 0 or bh <= 0:
        raise ValueError("box coordinates must be finite with positive width and height")
    pad = mark.get("pad", 8)
    if type(pad) is not int or not 0 <= pad <= 64:
        raise ValueError("pad must be an integer in 0..64")
    shape = mark.get("shape", "rect")
    if shape not in MARK_SHAPES:
        raise ValueError(f"shape must be one of {MARK_SHAPES}")

    x, y, w, h = float(bx) - pad, float(by) - pad, float(bw) + 2 * pad, float(bh) + 2 * pad
    cx, cy = x + w / 2.0, y + h / 2.0
    if shape == "ellipse":
        rx, ry = w / math.sqrt(2.0), h / math.sqrt(2.0)
        pts = [(cx + rx * math.cos(2.0 * math.pi * i / steps), cy + ry * math.sin(2.0 * math.pi * i / steps))
               for i in range(steps + 1)]
        return [pts]
    if shape == "triangle":
        return [[(cx, y - h), (x - w / 2.0, y + h), (x + w + w / 2.0, y + h), (cx, y - h)]]
    if shape == "arrow":
        width = mark.get("width", 4)
        line = width if type(width) is int and 1 <= width <= 32 else 4
        head, tail = 4.0 * line, 64.0
        tip = x
        end = tip - tail
        return [
            [(end, cy), (tip - head, cy)],
            [(tip - head, cy - head / 2.0), (tip, cy), (tip - head, cy + head / 2.0)],
        ]
    return [[(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)]]


def pen_draw_svg(
    strokes: List[List[tuple[float, float]]],
    viewport: Union[tuple, list],
    *,
    progress: float = 1.0,
    jitter: float = 0.0,
    seed: int = 0,
    color: str = "#e53935",
    width: int = 3,
    show_pen: bool = True,
    attributes: str = "",
) -> str:
    """Render pen-plotter polyline strokes up to ``progress`` in [0, 1] as SVG."""
    if not isinstance(viewport, (tuple, list)) or len(viewport) != 2:
        raise ValueError("viewport must be a 2-tuple (width, height)")
    vw, vh = viewport[0], viewport[1]
    if not _finite_number(vw) or not _finite_number(vh) or vw <= 0 or vh <= 0:
        raise ValueError("viewport dimensions must be finite and positive")
    if not _finite_number(progress) or not 0.0 <= float(progress) <= 1.0:
        raise ValueError("progress must be a finite number in [0, 1]")
    if not _finite_number(jitter) or not 0.0 <= float(jitter) <= 16.0:
        raise ValueError("jitter must be a finite number in [0, 16]")
    if type(seed) is not int:
        raise ValueError("seed must be an integer")
    if type(width) is not int or not 1 <= width <= 32:
        raise ValueError("width must be an integer in 1..32")
    if type(show_pen) is not bool:
        raise ValueError("show_pen must be a bool")
    colour = str(color)
    if len(colour) not in (4, 7) or colour[0] != "#" or any(c not in "0123456789abcdefABCDEF" for c in colour[1:]):
        raise ValueError("color must be #rgb or #rrggbb")
    if not isinstance(strokes, list):
        raise ValueError("strokes must be a list of polylines")

    rng = random.Random(seed)
    jit = float(jitter)
    clean_strokes: List[List[tuple[float, float]]] = []
    for stroke in strokes:
        if not isinstance(stroke, (list, tuple)) or len(stroke) < 2:
            raise ValueError("each stroke must have at least 2 points")
        pts: List[tuple[float, float]] = []
        for pt in stroke:
            if not isinstance(pt, (list, tuple)) or len(pt) != 2 or not _finite_number(pt[0]) or not _finite_number(pt[1]):
                raise ValueError("each point must be a pair of finite numbers")
            px, py = float(pt[0]), float(pt[1])
            if jit > 0.0:
                px += rng.uniform(-jit, jit)
                py += rng.uniform(-jit, jit)
            pts.append((px, py))
        clean_strokes.append(pts)

    total_len = 0.0
    seg_lengths: List[List[float]] = []
    for pts in clean_strokes:
        lens = [math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]) for i in range(len(pts) - 1)]
        seg_lengths.append(lens)
        total_len += sum(lens)

    target = float(progress) * total_len
    drawn = 0.0
    num = _svg_number
    layers: List[str] = []
    pen_pos: Optional[tuple[float, float]] = None
    prev_end: Optional[tuple[float, float]] = None

    for pts, lens in zip(clean_strokes, seg_lengths):
        if drawn >= target and target < total_len:
            break
        if prev_end is not None:
            layers.append(
                f'<line x1="{num(prev_end[0])}" y1="{num(prev_end[1])}" '
                f'x2="{num(pts[0][0])}" y2="{num(pts[0][1])}" '
                f'stroke="{colour}" stroke-width="1" stroke-opacity="0.25" stroke-dasharray="4 4"/>'
            )
        partial: List[tuple[float, float]] = [pts[0]]
        for i, seg_len in enumerate(lens):
            p0, p1 = pts[i], pts[i + 1]
            if drawn + seg_len <= target or target == total_len:
                partial.append(p1)
                drawn += seg_len
                pen_pos = p1
            else:
                rem = max(0.0, target - drawn)
                t = rem / seg_len if seg_len > 0.0 else 0.0
                mid = (p0[0] + (p1[0] - p0[0]) * t, p0[1] + (p1[1] - p0[1]) * t)
                partial.append(mid)
                drawn = target
                pen_pos = mid
                break
        if len(partial) >= 2:
            d = "M" + " L".join(f"{num(px)} {num(py)}" for px, py in partial)
            layers.append(
                f'<path d="{d}" fill="none" stroke="{colour}" stroke-width="{width}" '
                f'stroke-linecap="round" stroke-linejoin="round"/>'
            )
            prev_end = partial[-1]

    if show_pen and pen_pos is not None and 0.0 < float(progress) < 1.0:
        px, py = pen_pos
        layers.append(
            f'<circle cx="{num(px)}" cy="{num(py)}" r="{num(width + 3)}" '
            f'fill="#ffffff" stroke="{colour}" stroke-width="2"/>'
        )

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg"{attributes} '
        f'width="{num(float(vw))}" height="{num(float(vh))}" '
        f'viewBox="0 0 {num(float(vw))} {num(float(vh))}">{"".join(layers)}</svg>'
    )


def render_svg_overlay(
    annotation_data: Any,
    options: Optional[Dict[str, Any]] = None
) -> str:
    """Render an SVG string with element bounding boxes, center markers, and target index badges."""
    opts = options or {}
    if opts.get("shape"):                                             # 🔲 the marks evidence_gif draws, one per element
        data = annotate_elements(annotation_data, opts) if isinstance(annotation_data, (list, dict)) and "schema" not in annotation_data else annotation_data
        items = data.get("items", []) if isinstance(data, dict) else []
        view = data.get("viewport") if isinstance(data, dict) and data.get("viewport") else {"width": 800.0, "height": 600.0}
        look = check_mark({"shape": opts["shape"], "color": opts.get("color", "#e53935"), "spotlight": bool(opts.get("spotlight")),
                           "label_style": opts.get("label_style", "pill")})
        field = opts.get("label_field")
        marks = [{**look, "box": item, "number": item["index"] if len(items) > 1 else None,
                  "label": (str(item.get(field) or "")[:80] or None) if field else None} for item in items]
        return mark_svg(marks, (float(opts.get("width", view["width"])), float(opts.get("height", view["height"]))))
    data = annotate_elements(annotation_data, opts) if isinstance(annotation_data, (list, dict)) and "schema" not in annotation_data else annotation_data
    items = data.get("items", []) if isinstance(data, dict) else []

    vw, vh = 800.0, 600.0
    if isinstance(data, dict) and data.get("viewport"):
        vw = float(data["viewport"]["width"])
        vh = float(data["viewport"]["height"])
    elif items:
        max_x = max((item["x"] + item["width"] for item in items), default=780.0)
        max_y = max((item["y"] + item["height"] for item in items), default=580.0)
        vw = max(800.0, max_x + 20.0)
        vh = max(600.0, max_y + 20.0)

    width = float(opts.get("width", vw))
    height = float(opts.get("height", vh))
    color = str(opts.get("color", opts.get("stroke_color", "#ff0055"))).strip()
    bg_opacity = float(opts.get("fill_opacity", 0.15))

    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {_svg_number(width)} {_svg_number(height)}" width="{_svg_number(width)}" height="{_svg_number(height)}">',
        f'  <style>.btk-badge {{ font-family: Meiryo, メイリオ, sans-serif; font-size: 12px; font-weight: bold; fill: #ffffff; }}</style>',
    ]

    for item in items:
        x, y, w, h = item["x"], item["y"], item["width"], item["height"]
        cx, cy = item["cx"], item["cy"]
        idx = item["index"]
        name = item.get("name") or item.get("role") or f"Target {idx}"

        # Bounding box
        lines.append(f'  <rect x="{_svg_number(x)}" y="{_svg_number(y)}" width="{_svg_number(w)}" height="{_svg_number(h)}" fill="{color}" fill-opacity="{_svg_number(bg_opacity)}" stroke="{color}" stroke-width="2" rx="3" />')
        # Center dot
        lines.append(f'  <circle cx="{_svg_number(cx)}" cy="{_svg_number(cy)}" r="3" fill="{color}" />')
        # Badge background
        badge_w = max(20.0, 10.0 + len(str(idx)) * 8.0)
        badge_x = max(0.0, x)
        badge_y = max(0.0, y - 18.0) if y >= 18.0 else y
        lines.append(f'  <rect x="{_svg_number(badge_x)}" y="{_svg_number(badge_y)}" width="{_svg_number(badge_w)}" height="16" fill="{color}" rx="3" />')
        lines.append(f'  <text x="{_svg_number(badge_x + 5)}" y="{_svg_number(badge_y + 12)}" class="btk-badge">{idx}</text>')

    lines.append('</svg>')
    return "\n".join(lines)


def assert_elements(
    elements: Any,
    conditions: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    """Poku-style zero-dependency TAP element assertions."""
    conds = conditions or {}
    ann = annotate_elements(elements, conds)
    items = ann["items"]

    min_count = int(conds.get("min_count", conds.get("assert_min_count", 1)))
    required_role = str(conds.get("assert_role", conds.get("role", ""))).strip().lower()
    required_find = str(conds.get("find", "")).strip().lower()

    assertions = []

    # Check 1: min_count
    c1_ok = len(items) >= min_count
    assertions.append({
        "ok": c1_ok,
        "description": f"element count ({len(items)}) >= min_count ({min_count})"
    })

    # Check 2: required_role if specified
    if required_role:
        found_role = any(item.get("role", "").lower() == required_role for item in items)
        assertions.append({
            "ok": found_role,
            "description": f"at least one element has role '{required_role}'"
        })

    # Check 3: search query match if specified
    if required_find:
        found_match = len(items) > 0
        assertions.append({
            "ok": found_match,
            "description": f"found elements matching search query '{required_find}'"
        })

    passed = sum(1 for a in assertions if a["ok"])
    total = len(assertions)
    all_ok = (passed == total)

    tap_lines = ["TAP version 13", f"1..{total}"]
    for idx, a in enumerate(assertions, 1):
        status = "ok" if a["ok"] else "not ok"
        tap_lines.append(f"{status} {idx} - {a['description']}")

    return {
        "ok": all_ok,
        "total": total,
        "passed": passed,
        "failed": total - passed,
        "count": len(items),
        "items": items,
        "tap": "\n".join(tap_lines) + "\n"
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--file", help="JSON file containing elements or DOM capture (default: stdin)")
    parser.add_argument("--format", choices=["json", "svg", "tap", "css"], default="json", help="Output format")
    parser.add_argument("--find", help="Filter elements by label, name, role, or selector")
    parser.add_argument("--assert-role", help="Assert presence of element with given role")
    parser.add_argument("--assert-min-count", type=int, default=1, help="Assert minimum element count")
    parser.add_argument("--viewport", help="Viewport dimensions WxH in CSS px (e.g. 1280x720)")
    parser.add_argument("--color", default="#ff0055", help="Color for CSS highlight or SVG overlay")
    parser.add_argument("--shape", choices=MARK_SHAPES, help="svg: 🔲 marks (evidence_gif's shapes) instead of boxes and dots")
    parser.add_argument("--label-field", help="svg --shape: callout text from this element field (name, role, selector, ...)")
    parser.add_argument("--spotlight", action="store_true", help="svg --shape: dim everything outside the marks")
    parser.add_argument("--label-style", choices=MARK_LABEL_STYLES, default="pill",
                        help="svg --shape: callout look (default pill)")
    parser.add_argument("--out", help="Write output to file instead of stdout")
    args = parser.parse_args(argv)

    try:
        if args.file and args.file != "-":
            with open(args.file, "r", encoding="utf-8") as f:
                content = json.load(f)
        else:
            if sys.stdin.isatty():
                content = []
            else:
                raw_in = sys.stdin.read().strip()
                content = json.loads(raw_in) if raw_in else []
    except Exception as err:
        print(f"element_overlay: error reading input: {err}", file=sys.stderr)
        return 2

    options = {
        "find": args.find,
        "assert_role": args.assert_role,
        "assert_min_count": args.assert_min_count,
        "viewport": args.viewport,
        "color": args.color,
        "shape": args.shape,
        "label_field": args.label_field,
        "spotlight": args.spotlight,
        "label_style": args.label_style,
    }

    if args.format == "css":
        output_text = build_highlight_css(content, color=args.color)
        exit_code = 0
    elif args.format == "svg":
        output_text = render_svg_overlay(content, options)
        exit_code = 0
    elif args.format == "tap":
        assert_res = assert_elements(content, options)
        output_text = assert_res["tap"]
        exit_code = 0 if assert_res["ok"] else 1
    else:  # json
        if args.assert_role or args.find or args.assert_min_count > 1:
            res = assert_elements(content, options)
            output_text = json.dumps(res, indent=2)
            exit_code = 0 if res["ok"] else 1
        else:
            ann = annotate_elements(content, options)
            output_text = json.dumps(ann, indent=2)
            exit_code = 0 if ann["count"] > 0 or not args.find else 1

    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(output_text)
            if not output_text.endswith("\n"):
                f.write("\n")
    else:
        sys.stdout.write(output_text)
        if not output_text.endswith("\n"):
            sys.stdout.write("\n")

    return exit_code


if __name__ == "__main__":
    sys.exit(main())
