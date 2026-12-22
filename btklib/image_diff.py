#!/usr/bin/env python3
"""Compare two images (files or zip members) and print one line: size, changed pixels, bbox, max delta.

Needs Python >=3.12 and the vendored pillow_min module (stdlib only). Optional --clip X,Y,W,H in CSS px,
scaled by image width / --viewport-width (screenshots taken at devicePixelRatio != 1).
Source forms: PATH or ZIP::member. Exit 0 = identical (within --tolerance), 1 = differs, 2 = input error.

``--compose OUT.svg`` writes a still side-by-side (left / right) with the same-position labels
(default 前 / 後); it does not print the numeric diff. Label text is set with ``--left-label`` and
``--right-label``. This is not a multi-environment sheet, not a 2x2 grid, and not a numeric diff.
"""
# Keep runtime annotations: the frozen dataclass is also loaded by path
# without registering a module name in the existing CLI isolation check.

import argparse, html, io, math, os, sys, unicodedata, zipfile
from dataclasses import dataclass
from pathlib import Path


MAX_INPUT_BYTES = 64 * 1024 * 1024
# Direct script invocations are also supported by the existing CLI.
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from btklib.image_backend import load_backend


def finite_positive(value: str) -> float:
    try:
        number = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError('value must be numeric') from None
    if not math.isfinite(number) or number <= 0:
        raise argparse.ArgumentTypeError('value must be finite and positive')
    return number


def parse_clip(value: str) -> tuple[float, float, float, float]:
    parts = value.split(",")
    if len(parts) != 4:
        raise argparse.ArgumentTypeError("clip must be X,Y,W,H (four comma-separated values)")
    try:
        x, y, w, h = (float(part.strip()) for part in parts)
    except ValueError:
        raise argparse.ArgumentTypeError("clip values must be numeric") from None
    if not all(math.isfinite(v) for v in (x, y, w, h)):
        raise argparse.ArgumentTypeError('clip values must be finite')
    if w <= 0 or h <= 0:
        raise argparse.ArgumentTypeError("clip width and height must be positive")
    return x, y, w, h


def load(spec: str):
    backend = load_backend()
    Image = backend.Image

    if "::" in spec:
        archive_path, member = spec.split("::", 1)
        if not member:
            raise ValueError(f"zip member path is empty in {spec!r}")
        with zipfile.ZipFile(archive_path) as archive:
            info = archive.getinfo(member)
            if info.file_size > MAX_INPUT_BYTES:
                raise ValueError('image input exceeds size limit')
            with archive.open(info) as stream:
                data = stream.read(MAX_INPUT_BYTES + 1)
            if len(data) > MAX_INPUT_BYTES:
                raise ValueError('image input exceeds size limit')
            return Image.open(io.BytesIO(data)).convert('RGBA')
    if os.path.getsize(spec) > MAX_INPUT_BYTES:
        raise ValueError('image input exceeds size limit')
    with open(spec, 'rb') as stream:
        data = stream.read(MAX_INPUT_BYTES + 1)
    if len(data) > MAX_INPUT_BYTES:
        raise ValueError('image input exceeds size limit')
    return Image.open(io.BytesIO(data)).convert('RGBA')


def scaled_clip_box(
    clip: tuple[float, float, float, float],
    image_width: int,
    image_height: int,
    viewport_width: float | None,
) -> tuple[int, int, int, int]:
    x, y, w, h = clip
    scale = image_width / viewport_width if viewport_width is not None else 1.0
    values = (scale, x * scale, y * scale, (x + w) * scale, (y + h) * scale)
    if not all(math.isfinite(value) for value in values):
        raise ValueError('clip coordinates must remain finite after scaling')
    left = round(x * scale)
    top = round(y * scale)
    right = round((x + w) * scale)
    bottom = round((y + h) * scale)
    if left < 0 or top < 0 or right > image_width or bottom > image_height:
        raise ValueError("clip rectangle is outside image bounds")
    if right <= left or bottom <= top:
        raise ValueError("clip rectangle has zero area after scaling")
    return left, top, right, bottom


def compare(image_a, image_b, clip=None, viewport_width=None, tolerance=0):
    backend = load_backend()
    ImageChops = backend.ImageChops

    if image_a.size != image_b.size:
        return {
            "size_a": image_a.size,
            "size_b": image_b.size,
            "same_size": False,
            "differs": True,
        }
    work_a, work_b = image_a, image_b
    if clip is not None:
        box = scaled_clip_box(clip, image_a.width, image_a.height, viewport_width)
        work_a, work_b = image_a.crop(box), image_b.crop(box)
    diff = ImageChops.difference(work_a, work_b)
    bands = diff.split()
    max_band = bands[0]
    for band in bands[1:]:
        max_band = ImageChops.lighter(max_band, band)
    mask = max_band.point(lambda value: 255 if value > tolerance else 0, mode="L")
    changed = mask.histogram()[255]
    total = mask.width * mask.height
    return {
        "size": work_a.size,
        "changed": changed,
        "ratio": round(changed / total, 6) if total else 0,
        "bbox": mask.getbbox(),
        "max_delta": max(high for _low, high in diff.getextrema()),
        "same_size": True,
        "differs": changed > 0,
    }


def format_result(result: dict) -> str:
    return " ".join(f"{key}={value}" for key, value in result.items())


def _rgb_luma(raw: bytes, pixel: int) -> float:
    # Encoded RGB intensity, not WCAG linear-light luminance.
    off = 4 * pixel
    return (0.2126 * raw[off] + 0.7152 * raw[off + 1] + 0.0722 * raw[off + 2]) / 255.0



def dark_foreground_overlap(reference, candidate, *, threshold=128, clip=None, viewport_width=None):
    """Measure only dark marks against white (including composited transparency).

    The threshold is encoded-RGB intensity in 0..255 (strictly less is dark).
    A missing reference, missing candidate or different size cannot establish
    fidelity. Coordinates are in the compared crop; no image-sized masks are
    allocated. The existing exact/RGBA compare remains a separate observation.
    """
    if type(threshold) is not int or not 1 <= threshold <= 255:
        raise ValueError("dark threshold must be an integer in 1..255")
    result = {"size_a": reference.size, "size_b": candidate.size, "same_size": reference.size == candidate.size,
              "threshold": threshold, "status": "size_mismatch", "reference_pixels": None,
              "candidate_pixels": None, "intersection_pixels": None, "union_pixels": None,
              "iou": None, "reference_coverage": None, "candidate_coverage": None,
              "reference_bbox": None, "candidate_bbox": None}
    if not result["same_size"]:
        return result
    width, height = reference.size
    if any(type(v) is not int or v <= 0 for v in (width, height)):
        raise ValueError("image dimensions must be positive integers")
    if clip is not None:
        box = scaled_clip_box(clip, width, height, viewport_width)
        reference, candidate = reference.crop(box), candidate.crop(box)
        width, height = reference.size
    a, b = (im.convert("RGBA").tobytes() if im.mode != "RGBA" else im.tobytes()
            for im in (reference, candidate))
    if any(not isinstance(raw, bytes) or len(raw) != width * height * 4 for raw in (a, b)):
        raise ValueError("RGBA data length does not match image dimensions")
    same = a == b
    cutoff = threshold / 255

    def dark(raw, pixel):
        k = pixel * 4
        alpha = raw[k + 3]
        if alpha == 0:
            return False  # Transparent marks on white are invisible.
        r, g, blue = raw[k:k + 3]
        # A grayscale pixel needs no weighted channel computation.
        value = r / 255 if r == g == blue else _rgb_luma(raw, pixel)
        if alpha != 255:
            value = value * (alpha / 255) + (1 - alpha / 255)
        return value < cutoff

    counts = [0, 0]
    bounds = [[width, height, 0, 0], [width, height, 0, 0]]
    intersect = 0
    for pixel in range(width * height):
        first = dark(a, pixel)
        k = pixel * 4
        second = first if same or a[k:k + 4] == b[k:k + 4] else dark(b, pixel)
        if not first and not second:
            continue  # Shared white background has no bearing on either denominator.
        intersect += first and second
        y, x = divmod(pixel, width)
        for index, marked in enumerate((first, second)):
            if marked:
                counts[index] += 1
                rect = bounds[index]
                rect[0], rect[1] = min(rect[0], x), min(rect[1], y)
                rect[2], rect[3] = max(rect[2], x + 1), max(rect[3], y + 1)
    ref, cand = counts
    union = ref + cand - intersect
    return {**result, "size": (width, height),
            "status": "observed" if ref and cand else ("both_empty" if not union else
                                                     "reference_empty" if not ref else "candidate_empty"),
            "reference_pixels": ref, "candidate_pixels": cand, "intersection_pixels": intersect,
            "union_pixels": union, "iou": intersect / union if union else None,
            "reference_coverage": intersect / ref if ref else None,
            "candidate_coverage": intersect / cand if cand else None,
            "reference_bbox": tuple(bounds[0]) if ref else None,
            "candidate_bbox": tuple(bounds[1]) if cand else None}

def _luma_source(image):
    if isinstance(image, LumaWave):
        width, height = image.size
        return width, height, image.samples.__getitem__
    rgba = image.convert("RGBA") if getattr(image, "mode", None) != "RGBA" else image
    width, height = rgba.size
    if any(type(n) is not int or n <= 0 for n in (width, height)):
        raise ValueError("image dimensions must be positive integers")
    raw = rgba.tobytes()
    if not isinstance(raw, bytes) or len(raw) != width * height * 4:
        raise ValueError("RGBA data length does not match image dimensions")
    return width, height, lambda pixel: _rgb_luma(raw, pixel)


@dataclass(frozen=True, slots=True, init=False)
class LumaWave:
    """Immutable row-major encoded-RGB intensity snapshot for repeated projections.

    Retain dimensions and unrounded samples; alpha is ignored, as in the
    existing projection contract. Not WCAG luminance or exact image identity.
    Construct once to share an image among sensors; for a single scanline,
    passing the image directly avoids calculating unsampled pixels.
    """

    size: tuple[int, int]
    samples: tuple[float, ...]

    def __init__(self, image):
        width, height, sample = _luma_source(image)
        object.__setattr__(self, "size", (width, height))
        object.__setattr__(self, "samples", tuple(sample(i) for i in range(width * height)))


def scanline_wave(image, *, axis: str = "x", index: int | None = None) -> list[float]:
    """Extract a row or column from an image or shared LumaWave snapshot."""
    if axis not in ("x", "y"):
        raise ValueError("axis must be 'x' or 'y'")
    width, height, sample = _luma_source(image)
    limit = height if axis == "x" else width
    if index is None:
        pos = limit // 2
    else:
        if type(index) is not int or not 0 <= index < limit:
            raise ValueError(f"index must be an int in 0..{limit - 1}")
        pos = index
    indices = (range(pos * width, (pos + 1) * width) if axis == "x"
               else range(pos, width * height, width))
    return [round(sample(i), 9) for i in indices]


def region_projection_waves(
    image,
    *,
    clip: tuple[int, int, int, int] | None = None,
    bins: int | None = 32,
) -> dict[str, list[float]]:
    """Summarize an image or shared LumaWave region along x and y."""
    width, height, sample = _luma_source(image)
    if clip is None:
        left, top, right, bottom = 0, 0, width, height
    else:
        if not isinstance(clip, (tuple, list)) or len(clip) != 4 or any(type(v) is not int for v in clip):
            raise ValueError("clip must be a 4-tuple of integers (x, y, w, h)")
        cx, cy, cw, ch = clip
        if cx < 0 or cy < 0 or cw <= 0 or ch <= 0 or cx + cw > width or cy + ch > height:
            raise ValueError("clip region is out of image bounds")
        left, top, right, bottom = cx, cy, cx + cw, cy + ch

    rw, rh = right - left, bottom - top
    if bins is not None and (type(bins) is not int or not 2 <= bins <= 512):
        raise ValueError("bins must be None or an integer in 2..512")

    col_means = [0.0] * rw
    row_means = [0.0] * rh
    for ry in range(rh):
        y = top + ry
        row_acc = 0.0
        base = y * width + left
        for rx in range(rw):
            lum = sample(base + rx)
            row_acc += lum
            col_means[rx] += lum
        row_means[ry] = row_acc / rw
    col_means = [v / rh for v in col_means]

    def _rebin(values: list[float], target: int | None) -> list[float]:
        if target is None or target == len(values):
            return [round(v, 9) for v in values]
        n = len(values)
        out: list[float] = []
        for b in range(target):
            start = (b * n) / target
            end = ((b + 1) * n) / target
            i0, i1 = int(math.floor(start)), int(math.ceil(end))
            acc = 0.0
            weight = 0.0
            for idx in range(i0, min(i1, n)):
                overlap = min(end, idx + 1.0) - max(start, float(idx))
                if overlap > 0.0:
                    acc += values[idx] * overlap
                    weight += overlap
            out.append(round(acc / weight if weight > 0.0 else 0.0, 9))
        return out

    return {"x": _rebin(col_means, bins), "y": _rebin(row_means, bins)}


LABEL_POSITIONS = ("top-left", "top-right", "bottom-left", "bottom-right")
LABEL_TEXT = 16
LABEL_HEIGHT = 32
LABEL_INSET = 8
LABEL_FONT = "Meiryo, 'Hiragino Sans', 'Noto Sans CJK JP', 'Yu Gothic', sans-serif"
LABEL_FILL = "#111111"
LABEL_INK = "#ffffff"


def _label_char_allowed(char: str) -> bool:
    """XML 1.0 Char minus the C0/C1 controls (category Cc), including tab, LF, and CR.

    Allowed: [#x20-#xD7FF] | [#xE000-#xFFFD] | [#x10000-#x10FFFF]. Surrogates, U+FFFE,
    U+FFFF, and every Cc character are refused.
    """
    if unicodedata.category(char) == "Cc":
        return False
    code = ord(char)
    return 0x20 <= code <= 0xD7FF or 0xE000 <= code <= 0xFFFD or 0x10000 <= code <= 0x10FFFF


def check_label(value: str, *, what: str = "label") -> str:
    if (not isinstance(value, str) or not value.strip() or len(value) > 80
            or any(not _label_char_allowed(char) for char in value)):
        raise ValueError(f"{what} is 1 to 80 characters of text, with no control characters or characters outside the XML Char range")
    return value


def check_position(value: str) -> str:
    if value not in LABEL_POSITIONS:
        raise ValueError("a label position is top-left, top-right, bottom-left, or bottom-right")
    return value


def _is_zero_width(char: str) -> bool:
    """Marks and format characters that do not advance: Mn / Me / Cf, ZWJ, and variation selectors."""
    code = ord(char)
    return unicodedata.category(char) in ("Mn", "Me", "Cf") or code == 0x200D or 0xFE00 <= code <= 0xFE0F


def _char_em(char: str) -> float:
    """A safe upper bound in ems: never shorter than the ink.

    Zero-width is 0, halfwidth (East Asian Width H) is 0.6, dingbats and emoji are 1.3,
    and other wide / CJK letters are 1.1. Latin letters use a per-class cap: ``I`` / ``i`` /
    ``l`` / ``j`` and narrow punctuation 0.4, ``-`` / ``/`` 0.42, ``()[]!`` 0.46,
    ``f`` / ``t`` / ``r`` 0.5, ``J`` and quotes, ``* ? _``, backslash, and ``|`` 0.62,
    backtick 0.63, other lowercase 0.72, other uppercase 0.85, digits 0.70,
    ``m`` / ``w`` / ``M`` / ``W`` 1.13, and other symbols 1.1. H is checked before the CJK range.

    CI measures Noto Sans CJK JP. DejaVu Sans Bold and Noto Sans Bold were measured locally.
    """
    if _is_zero_width(char):
        return 0.0
    width = unicodedata.east_asian_width(char)
    code = ord(char)
    if width == "H":
        return 0.6
    if 0x2600 <= code <= 0x27BF or code >= 0x1F000:
        return 1.3
    if width in ("W", "F") or code >= 0x2E80:
        return 1.1
    if char in "mwMW":
        return 1.13
    if char in "ftr":
        return 0.5
    if char in "Iilj.,':;" or unicodedata.category(char) == "Zs":
        return 0.4
    if char in "-/":
        return 0.42
    if char in "()[]!":
        return 0.46
    if "a" <= char <= "z":
        return 0.72
    if char in ("J", '"', "*", "?", "_", "\\", "|"):
        return 0.62
    if char == "`":
        return 0.63
    if "A" <= char <= "Z":
        return 0.85
    if "0" <= char <= "9":
        return 0.70
    return 1.1


def _text_width(text: str) -> float:
    """Estimated width of ``text`` at LABEL_TEXT px. The estimate is never short of the ink.

    Emoji sequences use the widest case: each non-zero-width emoji letter counts as one
    emoji (skin tone, flags, and ZWJ groups are not collapsed). A keycap cluster
    (``[0-9#*]`` plus U+20E3) is one emoji wide.
    """
    total, length = 0.0, len(text)
    for index, char in enumerate(text):
        if _is_zero_width(char):
            continue
        em = _char_em(char)
        look = index + 1
        while look < length and _is_zero_width(text[look]):
            if text[look] == "\u20e3":
                em = 1.3
                break
            look += 1
        total += LABEL_TEXT * em
    return total


def _panel_label_box(panel_x: int, panel_y: int, panel_w: int, panel_h: int, text: str, position: str) -> tuple[float, float, float, float]:
    lw, lh = _text_width(text) + 16, float(LABEL_HEIGHT)
    if panel_w <= 0 or panel_h <= 0:
        raise ValueError("a panel must have a positive size")
    if lw > panel_w or lh > panel_h:
        raise ValueError("the label does not fit the panel")
    if "left" in position:
        lx = panel_x + LABEL_INSET
    else:
        lx = panel_x + panel_w - LABEL_INSET - lw
    if "top" in position:
        ly = panel_y + LABEL_INSET
    else:
        ly = panel_y + panel_h - LABEL_INSET - lh
    lx = min(max(lx, float(panel_x)), float(panel_x + panel_w - lw))
    ly = min(max(ly, float(panel_y)), float(panel_y + panel_h - lh))
    return lx, ly, lw, lh


def _svg_number(value: float) -> str:
    if value == int(value):
        return str(int(value))
    return format(value, ".17g")


def _label_svg(text: str, x: float, y: float, w: float, h: float) -> str:
    num = _svg_number
    ink = f'font-family="{LABEL_FONT}" font-size="{LABEL_TEXT}" font-weight="bold" fill="{LABEL_INK}"'
    return (f'<rect x="{num(x)}" y="{num(y)}" width="{num(w)}" height="{num(h)}" rx="8" fill="{LABEL_FILL}"/>'
            f'<text x="{num(x + w / 2)}" y="{num(y + 22)}" text-anchor="middle" {ink}>{html.escape(text)}</text>')


def side_by_side_svg(image_a, image_b, *, left_label: str = "前", right_label: str = "後",
                     position: str = "top-left") -> str:
    """One still SVG: image A on the left, image B on the right, the same-position labels on each panel.

    Images stay 1:1 (no scaling). A shorter panel is top-aligned. The numeric pixel diff is a separate function.
    """
    left_label = check_label(left_label, what="left-label")
    right_label = check_label(right_label, what="right-label")
    position = check_position(position)
    wa, ha = image_a.size
    wb, hb = image_b.size
    if wa <= 0 or ha <= 0 or wb <= 0 or hb <= 0:
        raise ValueError("both images must have a positive size")
    width, height = wa + wb, max(ha, hb)
    href_a = image_a.to_base64(data_uri=True)
    href_b = image_b.to_base64(data_uri=True)
    box_a = _panel_label_box(0, 0, wa, ha, left_label, position)
    box_b = _panel_label_box(wa, 0, wb, hb, right_label, position)
    num = _svg_number
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{num(width)}" height="{num(height)}" '
        f'viewBox="0 0 {num(width)} {num(height)}">'
        f'<image href="{href_a}" x="0" y="0" width="{num(wa)}" height="{num(ha)}"/>'
        f'<image href="{href_b}" x="{num(wa)}" y="0" width="{num(wb)}" height="{num(hb)}"/>'
        f'{_label_svg(left_label, *box_a)}{_label_svg(right_label, *box_b)}</svg>'
    )


def overlay_svg(image_a, image_b) -> str:
    """Aligned 1:1 preview images; the candidate is rendered at 50% opacity."""
    if image_a.size != image_b.size or min(image_a.size) <= 0:
        raise ValueError("overlay requires equal positive image dimensions")
    width, height = map(_svg_number, image_a.size)
    first = image_a.to_base64(data_uri=True)
    second = image_b.to_base64(data_uri=True)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
            f'viewBox="0 0 {width} {height}">'
            f'<image href="{first}" width="{width}" height="{height}"/>'
            f'<image href="{second}" width="{width}" height="{height}" opacity="0.5"/></svg>')


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("a")
    parser.add_argument("b")
    parser.add_argument("--clip", type=parse_clip, metavar="X,Y,W,H")
    parser.add_argument("--viewport-width", type=finite_positive)
    parser.add_argument("--tolerance", type=int, default=0)
    parser.add_argument("--dark-threshold", type=int, metavar="N", help="compare dark foreground against white (1..255)")
    parser.add_argument("--min-iou", type=float, metavar="RATIO", help="required dark foreground IoU (default 1)")
    parser.add_argument("--compose", metavar="OUT.svg", help="write a labeled left-right still (no numeric diff)")
    parser.add_argument("--left-label", default="前", help="label on the left image (default 前)")
    parser.add_argument("--right-label", default="後", help="label on the right image (default 後)")
    parser.add_argument("--label-at", default="top-left", choices=LABEL_POSITIONS,
                        help="the same corner on both panels (default top-left)")
    args = parser.parse_args(argv)

    if not 0 <= args.tolerance <= 255:
        print("image_diff: tolerance must be between 0 and 255", file=sys.stderr)
        return 2
    if args.dark_threshold is not None and not 1 <= args.dark_threshold <= 255:
        print("image_diff: dark threshold must be between 1 and 255", file=sys.stderr)
        return 2
    if args.min_iou is not None and (args.dark_threshold is None or not math.isfinite(args.min_iou) or not 0 <= args.min_iou <= 1):
        print("image_diff: min-iou requires dark-threshold and a finite ratio in 0..1", file=sys.stderr)
        return 2
    if args.dark_threshold is not None and (args.compose or args.tolerance != 0):
        print("image_diff: dark-threshold cannot be combined with compose or tolerance", file=sys.stderr)
        return 2
    if args.compose and (args.clip is not None or args.viewport_width is not None or args.tolerance != 0):
        print("image_diff: --compose does not take a clip, viewport width, or tolerance", file=sys.stderr)
        return 2

    try:
        if args.compose:
            svg = side_by_side_svg(
                load(args.a),
                load(args.b),
                left_label=args.left_label,
                right_label=args.right_label,
                position=args.label_at,
            )
            Path(args.compose).write_text(svg, encoding="utf-8", newline="\n")
            return 0
        if args.dark_threshold is not None:
            result = dark_foreground_overlap(load(args.a), load(args.b), threshold=args.dark_threshold,
                                             clip=args.clip, viewport_width=args.viewport_width)
            minimum = 1.0 if args.min_iou is None else args.min_iou
            passed = result["status"] == "observed" and result["iou"] >= minimum
            print(format_result({**result, "minimum_iou": minimum, "passed": passed}))
            return 0 if passed else 1
        result = compare(
            load(args.a),
            load(args.b),
            clip=args.clip,
            viewport_width=args.viewport_width,
            tolerance=args.tolerance,
        )
    except (OSError, KeyError, zipfile.BadZipFile, ValueError) as exc:
        print(f"image_diff: {exc}", file=sys.stderr)
        return 2
    print(format_result(result))
    return 1 if result["differs"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
