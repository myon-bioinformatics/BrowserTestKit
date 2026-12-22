#!/usr/bin/env python3
"""Overlay a ruler, set squares, a compass and a protractor on a live page, and trace a color region.

Geometry stays in CSS pixels. Instruments report lengths, angles and radii;
they do not decide whether a layout passes. Color trace flood-fills a connected
region of one screenshot color (optional channel tolerance) and reports the
pixel bbox. Missing or zero-area boxes leave IoU unset.

Stdlib-only overlay and math; PNG loading uses the locked pillow_min backend::

    python -S -m btklib.measure_tools reading --kind ruler --x 10 --y 20 --length 160 --angle 0
    python -S -m btklib.measure_tools html fixtures/index.html --out /tmp/measure.html
    python -S -m btklib.measure_tools trace shot.png --at 40,80 --tolerance 8
    python -m btklib.measure_tools open fixtures/measure_regions.html --size 800x600 --place ruler --dump

``open`` injects the overlay into Chromium so the instruments sit on the actual
page. ``html`` writes a same-origin lab page with a live iframe. ``pdf`` prints
that lab through Chromium. Exit codes: 0 OK; 2 usage or input error.
"""
from __future__ import annotations

import argparse, base64, html, json, math, os, subprocess, sys, tempfile, time, urllib.parse, urllib.request
from pathlib import Path

import btk
from btklib.image_diff import load as load_image
from btklib.platform_adapter import rectangle_agreement

SCHEMA = "btk-measure-tools/1"
PACKAGE = Path(__file__).resolve().parent
OVERLAY_JS = PACKAGE / "measure_tools.js"
SQUARE_VARIANTS = ("45", "30")
TOOL_KINDS = ("ruler", "square", "compass", "protractor")


def overlay_source() -> str:
    return OVERLAY_JS.read_text(encoding="utf-8")


def _finite(name, value):
    if type(value) is bool or type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number")
    return float(value)


def _point(name, x, y):
    return {"x": _finite(f"{name}.x", x), "y": _finite(f"{name}.y", y)}


def distance(a, b) -> float:
    return math.hypot(_finite("b.x", b["x"]) - _finite("a.x", a["x"]),
                      _finite("b.y", b["y"]) - _finite("a.y", a["y"]))


def ruler_reading(*, x, y, length, angle=0.0) -> dict:
    length = _finite("length", length)
    if length <= 0:
        raise ValueError("ruler length must be positive")
    angle = _finite("angle", angle)
    origin = _point("origin", x, y)
    rad = math.radians(angle)
    end = {"x": origin["x"] + length * math.cos(rad), "y": origin["y"] + length * math.sin(rad)}
    return {"kind": "ruler", "length": length, "dx": end["x"] - origin["x"], "dy": end["y"] - origin["y"],
            "angle": angle, "from": origin, "to": end}


def square_reading(*, x, y, leg, angle=0.0, variant="45") -> dict:
    if variant not in SQUARE_VARIANTS:
        raise ValueError("square variant must be 45 or 30")
    leg = _finite("leg", leg)
    if leg <= 0:
        raise ValueError("set-square leg must be positive")
    origin = _point("origin", x, y)
    other = leg * math.sqrt(3) if variant == "30" else leg
    hyp = leg * 2 if variant == "30" else leg * math.sqrt(2)
    return {"kind": "square", "variant": variant, "leg": leg, "other_leg": other, "hypotenuse": hyp,
            "angle": _finite("angle", angle), "origin": origin}


def compass_reading(*, cx, cy, radius) -> dict:
    radius = _finite("radius", radius)
    if radius <= 0:
        raise ValueError("compass radius must be positive")
    return {"kind": "compass", "radius": radius, "diameter": radius * 2,
            "circumference": 2 * math.pi * radius, "center": _point("center", cx, cy)}


def _along(x, y, radius, degrees):
    rad = math.radians(degrees)
    return {"x": x + radius * math.cos(rad), "y": y + radius * math.sin(rad)}


def protractor_reading(*, x, y, radius, angle=0.0, sweep=90.0) -> dict:
    """Semicircle protractor. Sweep opens from the baseline toward the arc.

    Baseline angle 0 points right. A positive ruler angle turns clockwise on the
    page; the protractor arc opens the other way, so angle 0 and sweep 90 put
    the ray straight up.
    """
    radius = _finite("radius", radius)
    if radius <= 0:
        raise ValueError("protractor radius must be positive")
    angle = math.fmod(_finite("angle", angle), 360.0)
    angle = angle - 360 if angle > 180 else angle + 360 if angle < -180 else angle
    sweep = _finite("sweep", sweep)
    if sweep <= 0 or sweep > 180:
        raise ValueError("protractor sweep must be greater than 0 and at most 180")
    vertex = _point("vertex", x, y)
    return {"kind": "protractor", "radius": radius, "angle": angle, "sweep": sweep,
            "vertex": vertex, "baseline": _along(vertex["x"], vertex["y"], radius, angle),
            "ray": _along(vertex["x"], vertex["y"], radius, angle - sweep)}


def tool_reading(tool: dict) -> dict:
    kind = tool.get("kind") or tool.get("tool")
    if kind == "ruler":
        return ruler_reading(x=tool["x"], y=tool["y"], length=tool["length"], angle=tool.get("angle", 0.0))
    if kind == "square":
        return square_reading(x=tool["x"], y=tool["y"], leg=tool["leg"], angle=tool.get("angle", 0.0),
                              variant=str(tool.get("variant") or tool.get("square") or "45"))
    if kind == "compass":
        return compass_reading(cx=tool.get("cx", tool.get("x")), cy=tool.get("cy", tool.get("y")),
                               radius=tool["radius"])
    if kind == "protractor":
        return protractor_reading(x=tool.get("x", tool.get("cx")), y=tool.get("y", tool.get("cy")),
                                  radius=tool["radius"], angle=tool.get("angle", 0.0),
                                  sweep=tool.get("sweep", 90.0))
    raise ValueError("tool kind must be ruler, square, compass or protractor")


def _rgba_bytes(image) -> tuple[int, int, bytes]:
    width, height = image.size
    data = image.tobytes()
    if width < 1 or height < 1 or len(data) != width * height * 4:
        raise ValueError("expected a nonempty RGBA image")
    return width, height, data


def flood_region(image, x, y, *, tolerance=0) -> dict:
    """4-connected pixels whose max channel delta from the seed is <= tolerance."""
    width, height, data = _rgba_bytes(image)
    if type(x) is bool or type(y) is bool or type(x) is not int or type(y) is not int:
        raise ValueError("seed coordinates must be integers")
    if not (0 <= x < width and 0 <= y < height):
        raise ValueError("seed is outside the image")
    if type(tolerance) is bool or type(tolerance) is not int or not 0 <= tolerance <= 255:
        raise ValueError("tolerance must be an integer from 0 to 255")
    seed_i = (y * width + x) * 4
    seed = data[seed_i:seed_i + 4]
    seen = bytearray(width * height)
    stack = [y * width + x]
    seen[stack[0]] = 1
    min_x = max_x = x
    min_y = max_y = y
    area = 0
    while stack:
        idx = stack.pop()
        px, py = idx % width, idx // width
        area += 1
        if px < min_x:
            min_x = px
        if py < min_y:
            min_y = py
        if px > max_x:
            max_x = px
        if py > max_y:
            max_y = py
        for nx, ny in ((px - 1, py), (px + 1, py), (px, py - 1), (px, py + 1)):
            if nx < 0 or ny < 0 or nx >= width or ny >= height:
                continue
            n = ny * width + nx
            if seen[n]:
                continue
            i = n * 4
            if max(abs(data[i + c] - seed[c]) for c in range(4)) > tolerance:
                continue
            seen[n] = 1
            stack.append(n)
    box = {"x": float(min_x), "y": float(min_y), "width": float(max_x - min_x + 1), "height": float(max_y - min_y + 1)}
    return {"schema": SCHEMA, "seed": {"x": x, "y": y, "color": list(seed)}, "tolerance": tolerance,
            "area": area, "box": box, "image": {"width": width, "height": height}}


def compare_region(trace: dict, target) -> dict:
    """IoU of a traced bbox against a target box; missing or zero-area stays unset."""
    agreement = rectangle_agreement(target, None if trace is None else trace.get("box"))
    return {"schema": SCHEMA, "agreement": agreement}


def parse_box(text: str) -> dict:
    parts = text.split(",")
    if len(parts) != 4:
        raise ValueError("box must be X,Y,W,H")
    x, y, w, h = (_finite(name, float(part)) for name, part in zip(("x", "y", "width", "height"), parts))
    return {"x": x, "y": y, "width": w, "height": h}


def parse_size(text: str) -> tuple[int, int]:
    raw = text.lower().replace(" ", "")
    if "x" not in raw:
        raise ValueError("size must be WxH")
    w, h = raw.split("x", 1)
    width, height = int(w), int(h)
    if width < 1 or height < 1:
        raise ValueError("size must be positive")
    return width, height


def parse_at(text: str) -> tuple[int, int]:
    parts = text.split(",")
    if len(parts) != 2:
        raise ValueError("point must be X,Y")
    return int(parts[0]), int(parts[1])


def render_lab_html(*, page_url: str, width: int, height: int, shot_data_url: str | None = None) -> str:
    overlay = overlay_source().replace("</", "<\\/")
    shot = "null" if not shot_data_url else json.dumps(shot_data_url)
    safe_url = html.escape(page_url, quote=True)
    return (
        "<!DOCTYPE html>\n<html lang=\"ja\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        "<title>BrowserTestKit measure tools</title>"
        "<style>html,body{margin:0;height:100%;background:#111}iframe{border:0;width:100%;height:100%;display:block}</style>"
        "</head><body>"
        f"<iframe id=\"btk-measure-page\" src=\"{safe_url}\" width=\"{int(width)}\" height=\"{int(height)}\"></iframe>"
        f"<script>{overlay}</script>"
        f"<script>window.__btkMeasureReady = {shot} && window.__btkMeasure.setShot({shot});</script>"
        "</body></html>\n"
    )


def _target_url(target: str, serve_root: Path | None):
    if urllib.parse.urlparse(target).scheme in {"http", "https", "file", "data", "about"}:
        return target, None
    path = Path(target)
    if not path.exists():
        raise FileNotFoundError(f"target not found: {target}")
    root = serve_root or (path.parent if path.is_file() else path)
    return path, root.resolve()


def _page_href(page, base: str | None) -> str:
    if isinstance(page, str):
        return page
    if base:
        name = page.name if page.is_file() else "index.html"
        return f"{base}/{name}"
    target = page if page.is_file() else page / "index.html"
    return target.resolve().as_uri()


def write_lab(target: str, out: Path, *, width=800, height=600, shot: Path | None = None) -> dict:
    page, _root = _target_url(target, None)
    shot_url = None
    if shot is not None:
        data = Path(shot).read_bytes()
        shot_url = "data:image/png;base64," + base64.b64encode(data).decode("ascii")
    page_url = _page_href(page, None)
    html_text = render_lab_html(page_url=page_url, width=width, height=height, shot_data_url=shot_url)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html_text, encoding="utf-8")
    return {"schema": SCHEMA, "path": str(out.resolve()), "page": page_url, "viewport": {"width": width, "height": height}}


def _no_sandbox() -> bool:
    return os.environ.get("BTK_CHROMIUM_NO_SANDBOX") == "1"


def _launch_flags(*, headed: bool, width: int, height: int, no_sandbox: bool) -> list[str]:
    chrome_h = height + (120 if headed else 0)
    flags = ["--no-first-run", "--no-default-browser-check", "--disable-background-networking", "--disable-sync",
             f"--window-size={width},{chrome_h}", "--remote-debugging-port=0"]
    if not headed:
        flags[0:0] = ["--headless=new", "--disable-gpu"]
    if no_sandbox or _no_sandbox():
        flags.append("--no-sandbox")
    return flags


def _wait_devtools(profile_dir: str, proc, timeout_s: float) -> str:
    port_file = Path(profile_dir) / "DevToolsActivePort"
    deadline = time.monotonic() + min(timeout_s, 15.0)
    port = None
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"chromium exited early ({proc.returncode})")
        if port_file.is_file():
            lines = port_file.read_text(encoding="utf-8", errors="replace").splitlines()
            if lines and lines[0].strip().isdigit():
                port = int(lines[0].strip())
                break
        time.sleep(0.05)
    if port is None:
        raise RuntimeError("timed out waiting for Chromium DevToolsActivePort")
    ws_url = None
    while time.monotonic() < deadline and ws_url is None:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=2.0) as resp:
                targets = json.loads(resp.read().decode("utf-8"))
            for item in targets:
                if item.get("type") == "page" and item.get("webSocketDebuggerUrl"):
                    ws_url = item["webSocketDebuggerUrl"]
                    break
        except OSError:
            pass
        if ws_url is None:
            time.sleep(0.05)
    if ws_url is None:
        raise RuntimeError("no page target found on Chromium DevTools endpoint")
    return ws_url


def _png_data_url(client) -> str:
    raw = base64.b64decode(client.call("Page.captureScreenshot", {"format": "png"})["data"], validate=True)
    return "data:image/png;base64," + base64.b64encode(raw).decode("ascii")


def open_session(target: str, *, width=800, height=600, headed=False, timeout_s=30.0,
                 places=None, traces=None, dump=False, hold=False, out: Path | None = None) -> dict:
    """Inject the overlay into Chromium and optionally place instruments."""
    resolved = btk.resolve_chromium()
    page, root = _target_url(target, None)
    server = btk.serve_static(root) if root is not None else None
    with (server or _null_serve()) as base:
        url = _page_href(page, base)
        with btk._chromium_profile() as profile_dir:
            cmd = [resolved["path"], f"--user-data-dir={profile_dir}", *_launch_flags(
                headed=headed, width=width, height=height, no_sandbox=_no_sandbox())]
            if not headed:
                cmd.append("about:blank")
            else:
                cmd.append(url)
            proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    start_new_session=os.name == "posix")
            client = None
            try:
                ws_url = _wait_devtools(profile_dir, proc, timeout_s)
                client = btk._CdpLiteClient(ws_url, timeout_s=timeout_s)
                if not headed:
                    btk._cdp_viewport(client, width, height)
                btk._cdp_navigate(client, url, timeout_s=timeout_s)
                shot = _png_data_url(client)
                btk._cdp_eval(client, overlay_source())
                btk._cdp_eval(client, f"window.__btkMeasure.setShot({json.dumps(shot)})")
                for spec in places or ():
                    btk._cdp_eval(client, f"window.__btkMeasure.place({json.dumps(spec)})")
                for spec in traces or ():
                    btk._cdp_eval(client, "window.__btkMeasure.traceColor({x}, {y}, {tol})".format(
                        x=int(spec["x"]), y=int(spec["y"]), tol=int(spec.get("tolerance", 0))))
                if dump or not hold:
                    snapshot = btk._cdp_eval(client, "window.__btkMeasure.snapshot()")
                else:
                    snapshot = _hold(client, proc, timeout_s=timeout_s)
                view = snapshot.get("viewport") if isinstance(snapshot, dict) else None
                if not (isinstance(view, dict) and view.get("width") and view.get("height")):
                    view = {"width": width, "height": height}
                snapshot = _normalize_snapshot(snapshot, url=url, viewport=(view["width"], view["height"]), resolved=resolved)
                if out is not None:
                    Path(out).write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                return snapshot
            finally:
                if client is not None:
                    client.close()
                btk._stop_chromium(proc)


class _null_serve:
    def __enter__(self):
        return None

    def __exit__(self, *exc):
        return False


def _hold(client, proc, *, timeout_s: float) -> dict:
    deadline = time.monotonic() + timeout_s if timeout_s else None
    last = btk._cdp_eval(client, "window.__btkMeasure.snapshot()")
    printed = False
    while proc.poll() is None:
        last = btk._cdp_eval(client, "window.__btkMeasure.snapshot()")
        if last.get("done") and not printed:
            print(json.dumps(last, ensure_ascii=False), flush=True)
            printed = True
        if deadline is not None and time.monotonic() > deadline:
            return last
        time.sleep(0.2)
    return last


def _normalize_snapshot(snapshot, *, url, viewport, resolved) -> dict:
    if not isinstance(snapshot, dict):
        raise RuntimeError("overlay snapshot was not an object")
    tools = []
    for tool in snapshot.get("tools") or []:
        reading = tool_reading(tool)
        tools.append({**{k: tool[k] for k in tool if k != "reading"}, "reading": reading})
    traces = snapshot.get("traces") or []
    return {"schema": SCHEMA, "url": url, "viewport": {"width": viewport[0], "height": viewport[1]},
            "chromium": resolved, "opacity": snapshot.get("opacity"), "tools": tools, "traces": traces,
            "done": bool(snapshot.get("done"))}


def _parse_places(values) -> list[dict]:
    places = []
    for raw in values or ():
        if raw in TOOL_KINDS:
            spec = {"kind": raw}
            if raw == "ruler":
                spec.update(x=40, y=80, length=160, angle=0)
            elif raw == "square":
                spec.update(x=80, y=140, leg=96, angle=0, variant="45")
            elif raw == "compass":
                spec.update(cx=200, cy=200, radius=48)
            else:
                spec.update(x=160, y=260, radius=72, angle=0, sweep=60)
            places.append(spec)
            continue
        spec = json.loads(raw)
        if not isinstance(spec, dict):
            raise ValueError("place JSON must be an object")
        tool_reading(spec)
        places.append(spec)
    return places


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    reading = sub.add_parser("reading", help="compute one instrument reading in CSS pixels")
    reading.add_argument("--kind", required=True, choices=TOOL_KINDS)
    reading.add_argument("--x", type=float, default=0)
    reading.add_argument("--y", type=float, default=0)
    reading.add_argument("--cx", type=float)
    reading.add_argument("--cy", type=float)
    reading.add_argument("--length", type=float, default=160)
    reading.add_argument("--leg", type=float, default=96)
    reading.add_argument("--radius", type=float, default=48)
    reading.add_argument("--angle", type=float, default=0)
    reading.add_argument("--sweep", type=float, default=90)
    reading.add_argument("--variant", choices=SQUARE_VARIANTS, default="45")

    html_cmd = sub.add_parser("html", help="write a lab page that overlays instruments on a live iframe")
    html_cmd.add_argument("target")
    html_cmd.add_argument("--out", type=Path, required=True)
    html_cmd.add_argument("--size", default="800x600")
    html_cmd.add_argument("--shot", type=Path, help="optional PNG used for color tracing")

    trace = sub.add_parser("trace", help="flood-fill one screenshot color from a seed pixel")
    trace.add_argument("image")
    trace.add_argument("--at", required=True, help="seed X,Y in image pixels")
    trace.add_argument("--tolerance", type=int, default=0)
    trace.add_argument("--target-box", help="optional X,Y,W,H box to compare with IoU")

    opener = sub.add_parser("open", help="inject instruments onto the live page in Chromium")
    opener.add_argument("target")
    opener.add_argument("--size", default="800x600")
    opener.add_argument("--headed", action="store_true")
    opener.add_argument("--place", action="append", help="ruler|square|compass|protractor or a JSON tool object")
    opener.add_argument("--dump", action="store_true", help="print the snapshot and exit")
    opener.add_argument("--hold", action="store_true", help="keep the browser open until 記録 or close")
    opener.add_argument("--hold-s", type=float, default=0, help="optional hold timeout in seconds; 0 waits")
    opener.add_argument("--out", type=Path)

    pdf = sub.add_parser("pdf", help="print the overlay lab page with Chromium")
    pdf.add_argument("target")
    pdf.add_argument("--out", type=Path, required=True)
    pdf.add_argument("--size", default="800x600")
    pdf.add_argument("--shot", type=Path)

    args = parser.parse_args(argv)
    try:
        if args.command == "reading":
            if args.kind == "ruler":
                result = ruler_reading(x=args.x, y=args.y, length=args.length, angle=args.angle)
            elif args.kind == "square":
                result = square_reading(x=args.x, y=args.y, leg=args.leg, angle=args.angle, variant=args.variant)
            elif args.kind == "compass":
                result = compass_reading(cx=args.cx if args.cx is not None else args.x,
                                         cy=args.cy if args.cy is not None else args.y, radius=args.radius)
            else:
                result = protractor_reading(x=args.x, y=args.y, radius=args.radius, angle=args.angle, sweep=args.sweep)
            print(json.dumps({"schema": SCHEMA, "reading": result}, ensure_ascii=False))
            return 0
        if args.command == "html":
            width, height = parse_size(args.size)
            print(json.dumps(write_lab(args.target, args.out, width=width, height=height, shot=args.shot), ensure_ascii=False))
            return 0
        if args.command == "trace":
            image = load_image(args.image)
            x, y = parse_at(args.at)
            result = flood_region(image, x, y, tolerance=args.tolerance)
            if args.target_box:
                result["agreement"] = compare_region(result, parse_box(args.target_box))["agreement"]
            print(json.dumps(result, ensure_ascii=False))
            return 0
        if args.command == "open":
            width, height = parse_size(args.size)
            hold = args.hold or args.headed
            timeout = args.hold_s if args.hold_s > 0 else (3600 if hold else 30)
            snapshot = open_session(args.target, width=width, height=height, headed=args.headed,
                                    timeout_s=timeout, places=_parse_places(args.place),
                                    dump=args.dump or not hold, hold=hold, out=args.out)
            print(json.dumps(snapshot, ensure_ascii=False))
            return 0
        width, height = parse_size(args.size)
        with tempfile.TemporaryDirectory() as tmp:
            lab = Path(tmp) / "measure.html"
            page, root = _target_url(args.target, None)
            with (btk.serve_static(root) if root is not None else _null_serve()) as base:
                page_url = _page_href(page, base)
                shot_url = None
                if args.shot is not None:
                    shot_url = "data:image/png;base64," + base64.b64encode(args.shot.read_bytes()).decode("ascii")
                lab.write_text(render_lab_html(page_url=page_url, width=width, height=height, shot_data_url=shot_url),
                               encoding="utf-8")
                info = btk.chrome_pdf(str(lab), out=args.out)
            print(json.dumps({"schema": SCHEMA, "pdf": info}, ensure_ascii=False))
            return 0
    except (OSError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
