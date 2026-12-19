#!/usr/bin/env python3
"""Inscribe an ellipse in a measured box and probe the four side contacts.

The ellipse is centred on the box centroid. A square box gives a circle.
Each side of the box touches the circumference at one midpoint. Those four
points are probed at integer CSS pixels just inside the edge. Corners are
outside the inscribed ellipse and are not the acceptance points.

Geometry is reported separately from the hit result. A pass requires all
four side probes to hit the target. Missing or zero-area boxes stay unset.

    python -S -m btklib.ellipse_sides geom --box 40,40,160,100
    python -m btklib.ellipse_sides check fixtures/ellipse_sides.html --selector '#open'

Exit codes: 0 pass or geometry only; 1 a side miss; 2 usage or input error.
"""
from __future__ import annotations

import argparse, json, math, os, subprocess, sys
from pathlib import Path

import btk
from btklib.measure_tools import _launch_flags, _no_sandbox, _null_serve, _page_href, _target_url, _wait_devtools
from btklib.platform_adapter import _positive_box

SCHEMA = "btk-ellipse-sides/1"
SIDES = ("left", "right", "top", "bottom")


def parse_box(text: str) -> dict:
    parts = text.split(",")
    if len(parts) != 4:
        raise ValueError("box must be X,Y,W,H")
    values = [float(part) for part in parts]
    if not all(math.isfinite(value) for value in values):
        raise ValueError("box values must be finite")
    return {"x": values[0], "y": values[1], "width": values[2], "height": values[3]}


def ellipse_value(cx, cy, rx, ry, x, y) -> float:
    return ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2


def inscribed(box: dict, *, tolerance: float = 1e-6) -> dict:
    """Return the ellipse inscribed in ``box`` and the four side contact points."""
    if not math.isfinite(tolerance) or tolerance < 0:
        raise ValueError("tolerance must be finite and nonnegative")
    if not _positive_box(box):
        return {"status": "unobserved", "box": box, "center": None, "rx": None, "ry": None,
                "kind": None, "contacts": None, "corners_outside": None}
    cx = box["x"] + box["width"] / 2
    cy = box["y"] + box["height"] / 2
    rx = box["width"] / 2
    ry = box["height"] / 2
    contacts = {
        "left": {"x": box["x"], "y": cy},
        "right": {"x": box["x"] + box["width"], "y": cy},
        "top": {"x": cx, "y": box["y"]},
        "bottom": {"x": cx, "y": box["y"] + box["height"]},
    }
    side_values = {side: ellipse_value(cx, cy, rx, ry, point["x"], point["y"]) for side, point in contacts.items()}
    corners = (
        (box["x"], box["y"]),
        (box["x"] + box["width"], box["y"]),
        (box["x"], box["y"] + box["height"]),
        (box["x"] + box["width"], box["y"] + box["height"]),
    )
    return {
        "status": "observed",
        "box": box,
        "center": {"x": cx, "y": cy},
        "rx": rx,
        "ry": ry,
        "kind": "circle" if abs(rx - ry) <= tolerance else "ellipse",
        "contacts": contacts,
        "side_values": side_values,
        "sides_touch": all(abs(value - 1) <= tolerance for value in side_values.values()),
        "corners_outside": all(ellipse_value(cx, cy, rx, ry, x, y) > 1 + tolerance for x, y in corners),
    }


def probe_points(geometry: dict, *, inset: float = 1) -> dict:
    """Integer probe points inset from each side contact toward the centre."""
    if not math.isfinite(inset) or inset < 0:
        raise ValueError("inset must be finite and nonnegative")
    if geometry.get("status") != "observed":
        return {side: None for side in SIDES}
    box = geometry["box"]
    if box["width"] <= 2 * inset or box["height"] <= 2 * inset:
        raise ValueError("box is too small for the probe inset")
    contacts = geometry["contacts"]
    moved = {
        "left": (contacts["left"]["x"] + inset, contacts["left"]["y"]),
        "right": (contacts["right"]["x"] - inset, contacts["right"]["y"]),
        "top": (contacts["top"]["x"], contacts["top"]["y"] + inset),
        "bottom": (contacts["bottom"]["x"], contacts["bottom"]["y"] - inset),
    }
    return {side: {"x": math.floor(x), "y": math.floor(y)} for side, (x, y) in moved.items()}


_PROBE_JS = r"""([selector, points]) => {
  const el = document.querySelector(selector);
  if (!el) return {missing: true};
  const r = el.getBoundingClientRect();
  const hits = {};
  for (const [side, point] of Object.entries(points)) {
    const stack = document.elementsFromPoint(point.x, point.y);
    const top = stack[0] || null;
    hits[side] = {
      point,
      hit: Boolean(top && (top === el || el.contains(top))),
      blocker: top && !(top === el || el.contains(top)) ? (top.id ? '#' + top.id : top.tagName.toLowerCase()) : null,
    };
  }
  return {missing: false, box: {x: r.x, y: r.y, width: r.width, height: r.height}, hits};
}"""


def check_page(target: str, selector: str, *, width=800, height=600, inset=1, timeout_s=30.0) -> dict:
    resolved = btk.resolve_chromium()
    page, root = _target_url(target, None)
    server = btk.serve_static(root) if root is not None else None
    with (server or _null_serve()) as base:
        url = _page_href(page, base)
        with btk._chromium_profile() as profile_dir:
            cmd = [resolved["path"], f"--user-data-dir={profile_dir}",
                   *_launch_flags(headed=False, width=width, height=height, no_sandbox=_no_sandbox()),
                   "about:blank"]
            proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    start_new_session=os.name == "posix")
            client = None
            try:
                client = btk._CdpLiteClient(_wait_devtools(profile_dir, proc, timeout_s), timeout_s=timeout_s)
                btk._cdp_viewport(client, width, height)
                btk._cdp_navigate(client, url, timeout_s=timeout_s)
                measured = btk._cdp_eval(client, f"(() => {{ const el = document.querySelector({json.dumps(selector)}); if (!el) return null; const r = el.getBoundingClientRect(); return {{x:r.x,y:r.y,width:r.width,height:r.height}}; }})()")
                geometry = inscribed(measured or {"x": 0, "y": 0, "width": 0, "height": 0})
                if measured is None or geometry["status"] != "observed":
                    return {"schema": SCHEMA, "url": url, "selector": selector, "status": "unobserved",
                            "geometry": geometry, "hits": None, "pass": False,
                            "viewport": {"width": width, "height": height}, "chromium": resolved}
                points = probe_points(geometry, inset=inset)
                probed = btk._cdp_eval(client, f"({_PROBE_JS})({json.dumps([selector, points])})")
                hits = probed["hits"]
                passed = geometry["sides_touch"] and all(hits[side]["hit"] for side in SIDES)
                return {"schema": SCHEMA, "url": url, "selector": selector,
                        "status": "pass" if passed else "fail",
                        "geometry": geometry, "inset": inset, "hits": hits, "pass": passed,
                        "viewport": {"width": width, "height": height}, "chromium": resolved,
                        "failing": [side for side in SIDES if not hits[side]["hit"]]}
            finally:
                if client is not None:
                    client.close()
                btk._stop_chromium(proc)


def parse_size(text: str) -> tuple[int, int]:
    raw = text.lower().replace(" ", "")
    width, height = (int(part) for part in raw.split("x", 1))
    if width < 1 or height < 1:
        raise ValueError("size must be positive")
    return width, height


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    geom = sub.add_parser("geom", help="compute the inscribed ellipse and four side contacts")
    geom.add_argument("--box", required=True, help="X,Y,W,H in CSS pixels")
    check = sub.add_parser("check", help="measure the target in Chromium and probe the four side contacts")
    check.add_argument("target")
    check.add_argument("--selector", required=True)
    check.add_argument("--size", default="800x600")
    check.add_argument("--inset", type=float, default=1)
    args = parser.parse_args(argv)
    try:
        if args.command == "geom":
            print(json.dumps({"schema": SCHEMA, "geometry": inscribed(parse_box(args.box))}, ensure_ascii=False))
            return 0
        width, height = parse_size(args.size)
        result = check_page(args.target, args.selector, width=width, height=height, inset=args.inset)
        print(json.dumps(result, ensure_ascii=False))
        if result["status"] == "unobserved":
            return 2
        return 0 if result["pass"] else 1
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
