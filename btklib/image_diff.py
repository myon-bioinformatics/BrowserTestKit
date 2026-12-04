#!/usr/bin/env python3
"""Compare two images (files or zip members) and print one line: size, changed pixels, bbox, max delta.

Needs Python >=3.11 and the vendored pillow_min module (stdlib only). Optional --clip X,Y,W,H in CSS px,
scaled by image width / --viewport-width (screenshots taken at devicePixelRatio != 1).
Source forms: PATH or ZIP::member. Exit 0 = identical (within --tolerance), 1 = differs, 2 = input error.

``--compose OUT.svg`` writes a still side-by-side (left / right) with the same-position labels
(default 前 / 後); it does not print the numeric diff. Label text is set with ``--left-label`` and
``--right-label``. This is not a multi-environment sheet, not a 2x2 grid, and not a numeric diff.
"""
from __future__ import annotations

import argparse, html, importlib.util, io, math, os, sys, unicodedata, zipfile
from pathlib import Path


MAX_INPUT_BYTES = 64 * 1024 * 1024
_PILLOW_MIN = Path(__file__).resolve().parent.parent / "vendor" / "pillow_min" / "pillow_min.py"
_IMAGE_BACKEND = None


def _installed_backend_path():
    """Locate wheel data via RECORD, including virtualenv and --prefix installs."""
    from importlib.metadata import PackageNotFoundError, distribution

    try:
        installed = distribution("browser-test-kit-tools")
    except PackageNotFoundError:
        return _PILLOW_MIN
    for entry in installed.files or ():
        if entry.as_posix().endswith("share/browser-test-kit/pillow_min/pillow_min.py"):
            candidate = Path(installed.locate_file(entry))
            if candidate.is_file():
                return candidate
    # pip --target relocates the data directory alongside the top-level modules.
    target = Path(__file__).resolve().parent.parent / "share/browser-test-kit/pillow_min/pillow_min.py"
    return target if target.is_file() else _PILLOW_MIN


if not _PILLOW_MIN.is_file():
    _PILLOW_MIN = _installed_backend_path()


def finite_positive(value: str) -> float:
    try:
        number = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError('value must be numeric') from None
    if not math.isfinite(number) or number <= 0:
        raise argparse.ArgumentTypeError('value must be finite and positive')
    return number


def _require_image_backend():
    global _IMAGE_BACKEND
    if sys.version_info < (3, 11):
        print("image_diff: Python >=3.11 is required for image features", file=sys.stderr)
        raise SystemExit(2)
    if _IMAGE_BACKEND is not None:
        return _IMAGE_BACKEND
    if not _PILLOW_MIN.is_file():
        print(
            "image_diff: vendored pillow_min.py is missing (see vendor.lock.json)",
            file=sys.stderr,
        )
        raise SystemExit(2)
    spec = importlib.util.spec_from_file_location("pillow_min", _PILLOW_MIN)
    if spec is None or spec.loader is None:
        print("image_diff: failed to load vendored pillow_min.py", file=sys.stderr)
        raise SystemExit(2)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    _IMAGE_BACKEND = module
    return module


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
    backend = _require_image_backend()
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
    backend = _require_image_backend()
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("a")
    parser.add_argument("b")
    parser.add_argument("--clip", type=parse_clip, metavar="X,Y,W,H")
    parser.add_argument("--viewport-width", type=finite_positive)
    parser.add_argument("--tolerance", type=int, default=0)
    parser.add_argument("--compose", metavar="OUT.svg", help="write a labeled left-right still (no numeric diff)")
    parser.add_argument("--left-label", default="前", help="label on the left image (default 前)")
    parser.add_argument("--right-label", default="後", help="label on the right image (default 後)")
    parser.add_argument("--label-at", default="top-left", choices=LABEL_POSITIONS,
                        help="the same corner on both panels (default top-left)")
    args = parser.parse_args(argv)

    if not 0 <= args.tolerance <= 255:
        print("image_diff: tolerance must be between 0 and 255", file=sys.stderr)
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
