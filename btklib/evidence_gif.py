#!/usr/bin/env python3
"""Record browser evidence as one looping GIF for a README: each shot is a page x viewport (x steps), captioned in Meiryo.

    uv run --group pages python -m btklib.evidence_gif docs/evidence/browser.gif --serve . \\
        --shot "🏠 Top|/index.html|1280x800" --shot "📱 Top|/index.html|392x848"
    uv run --group pages python -m btklib.evidence_gif docs/evidence/browser.gif --serve . --plan shots.json --force
    uv run --group pages python -m btklib.evidence_gif runs/browser.gif --serve . --plan shots.json --git-commit --timestamp   # runs/browser-288cbed-20261113T021500Z.gif

📘 In any repository with a guide, one line, nothing checked out or built by hand (the Pages workflow's guide, a tour of its tabs
or the last receipt's plan, Chromium fetched on a first run):

    uvx --from git+https://github.com/myon-bioinformatics/BrowserTestKit evidence-gif docs/evidence/browser.gif --guide --force

⬇️ From a shell, what is missing comes by itself: without Playwright or PySaiyanWeBoo the same run starts again under
``uv run --with`` both, each link assembled, not written down (link): github.com/<owner>/<module> for the owner this kit came
from (or the recorded repository's) when that repository exists, else the PyPI name.

A shot is ``label|url|WIDTHxHEIGHT`` or, in a ``--plan`` (📜 TOON or JSON), ``{"label", "url", "viewport", "steps", "hold", "allow"}``. A step is
``{"click": sel}``, ``{"fill": [sel, text]}``, ``{"select": [sel, value]}``, ``{"press": key}``, ``{"scroll": y}``, ``{"wait": ms}``,
``{"eval": js}`` (each adds a frame showing what it did), and steps that shape the GIF itself. 🔲 A click / fill / select
frame marks its target by itself with the 🔲 default (a red rect, where the element is after the step; nothing when it is gone or
hidden), so every plan shows where each step landed without writing a ``frame``; ``--no-mark-actions`` records without it.

* 🔲 ``{"frame": sel}`` or ``{"frame": {"selector": sel, "shape": "rect", "color": "#e53935", "width": 4, "pad": 8, "keep": false}}``
  — one frame with the element marked by a coloured shape (``rect`` / ``ellipse`` / ``triangle`` around it, ``arrow``
  pointing at it; the same shape names as Ironmate's layers), so the viewer sees where the next step lands. The mark is
  an overlay that takes no clicks; it goes when the next step starts, or with ``keep`` stays until the next 🔲 / the shot's end.
  A mark also takes ``label`` (a callout), ``number`` (a badge) and ``spotlight`` (dim the rest); a list draws up to 8 marks at
  once, numbered. element_overlay.mark_svg() draws them (the same marks as ``element_overlay.py --format svg --shape``).

* ``{"layout": ["#menu", "#door"]}`` checks each target at six points on every animation frame for 250 ms.
  The JSON records the first geometry, frame number and elapsed time for each distinct failure. The GIF
  marks those recorded points or rectangles on the checkpoint screenshot, including failures that have cleared.
  ``{"layout": {"selectors": ["#menu", "#door"], "targets": ["#menu"], "duration_ms": 350}}`` chooses
  the observation window and hit-test targets (defaults to all selectors; [] checks geometry only).
  A paused animation-frame stream times out as an incomplete check. GIF marks show historical positions,
  not a screenshot of the failed frame; the receipt records the observed frame gaps.

* 👆 ``{"pointer": sel}`` or ``{"pointer": {"selector": sel, "preset": "callout", "label": "保存する"}}`` points at
  the visible centre of the element for one GIF frame. PySaiyanWeBoo draws the ``arrow`` (default), ``finger`` or
  ``callout`` when composing the GIF. The source PNG stays clean.
  Add ``"action": "hover" | "click" | "tap"`` to perform native locator input and mark the observed trusted
  event instead of the estimated centre. The receipt keeps event coordinates, input type and computed cursor.
  Before contact the annotation is an arrow; a real hover defaults to ``auto`` (a callout with the observed CSS cursor),
  click/tap to finger. ``auto`` requires an action. Missing or invalidated observations never get a contact marker.

* 🎬 ``{"overlay": {"seed": 7, "label": "Demo", "grid": [{"caption": "📱", "viewport": "390x844"}, {"caption": "🖥️ dark", "viewport": "1440x900",
  "color_scheme": "dark"}]}}`` shows (or updates) PySaiyanWeBoo's capture overlay over the page — ● LIVE, step n/m and the time since
  the page loaded, the detection result (a click / fill / select / 🔲 / 🔍 / clipped ⏺ step that finds its element: found, or
  missing when it fails), the 🎲 seed and a 2x2 grid of the ``grid`` views, each shot here in its own context (``url``, ``eval``
  for a theme, ``color_scheme``) — and keeps it up to date after every step; ``{"overlay": "hide"}`` hides it. It is its own sandboxed
  document (``capture_overlay_document``), driven only through its ``ui-capture`` event; clicks go through it, nothing moves, and
  every 📸 still is taken with it hidden; a link or a reload mounts it again on the new page as it was (shown or hidden), and on a
  phone a page without a viewport meta still gets its phone layout; 🧭 it takes the first corner clear of the 🔲 marks and labels, 12px off the edges. ``detection`` / ``live`` / ``label`` override what the runner would show.
* ⏺ ``{"record": {"every": 200, "for": 2000, "clip": sel}}`` — frames every ``every`` ms for ``for`` ms (an animation, a
  transition); delays are the measured ones. With ``clip`` only that element's box is captured and laid on the last full
  screenshot, so a spinner costs its own few hundred bytes on the socket instead of the whole page.
* 🔍 ``{"zoom": sel}`` or ``{"zoom": {"selector": sel, "ms": 900, "steps": 6, "hold": 1200, "pad": 16, "scale": 2}}`` — the
  view eases onto the element (outlined) in ``steps`` frames over ``ms``, then holds; all of it is drawn from one capture.

For a served (``/``) shot every request leaving 127.0.0.1 is refused and listed under ``external`` (not a failure: the
evidence must not depend on the network); ``--map PREFIX=DIR`` answers a URL prefix (a pinned CDN asset) from a local
directory instead; ``"allow": ["text"]`` names page errors a fixture raises on purpose.

📦 Where the bytes go: Playwright takes each screenshot (PNG) in any engine (``--browser chromium|firefox|webkit``); a
screenshot byte-identical to the previous one is not sent again (the hash decides), and each shot's screenshots go to the
encoder page in one call per 4 MiB. That page is PySaiyanWeBoo's ``pswlib.gif.gif_recorder_document()``: the browser itself decodes,
fits, zooms and captions them on a canvas, and ``gif.js`` keeps only changed rectangles, picks one global palette, writes
delta frames and LZW — the GIF crosses the socket once, pixels never come back. Captions are drawn by the browser in Meiryo
(Japanese fallbacks), so no font file is bundled.

🎚️ Limits: ``--width/--height`` (canvas under a 32 px caption, multiples of 8 px), ``--colors`` (palette, ≤ 255),
``--max-bytes`` (e.g. ``800K``: fewer colours, then fewer ⏺ frames, until it fits; over budget is reported, not fatal),
``--max-frames`` (⏺ frames are cut first), ``--hold`` / ``--last-hold`` (ms per frame / on the last frame). GIF delays are
centiseconds, at least 2 (browsers stretch 0–1 cs to 10 cs), rounded on the real timeline so the total stays true.

📘 ``--guide [PAGE]`` builds the guide the repository's Pages workflow publishes (PySaiyanWeBoo's ``guide_inputs`` +
``guide_site``: the same page, assets, features and folder; the repository from ``git remote``) in a temporary folder and serves
it. 🧾 Without ``--shot`` / ``--plan`` the plan is the one in ``<out>.json`` (the last receipt), else, with ``--guide``, every tab
of the guide at 1280x800 and the first at 392x848. ⬇️ ``--executable auto`` runs ``playwright install <browser>`` when no
browser is on disk.

Next to the GIF a receipt ``<name>.json`` records every shot's status, page errors and ``generator`` (the page's
``<meta name="generator">``), the encoder's report, what crossed the socket (``transfer``), the browser, and the plan itself
under ``plan`` — ``--plan <name>.json`` re-records the same GIF (the receipt is the recipe).

Exit codes: 0 every shot loaded without a page error or HTTP error; 1 some shot failed (the GIF is still written, ⛔ in its
caption, so the failure can be seen); 2 usage. Needs Playwright and PySaiyanWeBoo (``pysaiyanweboo``) (this repository's ``pages``
group); no Pillow, no image library.
"""
from __future__ import annotations

import argparse
import base64
import contextlib
import datetime
import hashlib
import importlib.metadata
import importlib.util
import json
import mimetypes
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

CAPTION = 32
PACKAGE = Path(__file__).resolve().parent
from btklib import element_overlay as overlay, input_hud, platform_adapter
from btklib.json_structure import parse_json_or_toon  # 📜 Ironmate's reader: a plan is TOON or JSON (a receipt)
from btklib.vendor_sources import cli_args
import btk

SCHEMA = "btk-evidence-gif/2"
STEP_KEYS = ("click", "fill", "select", "press", "scroll", "wait", "eval", "record", "zoom", "frame", "overlay", "pointer", "layout")
ACTION_MARKS = ("click", "fill", "select")  # 🔲 steps whose frame marks its own target (mark_action)
FRAME_MARK = "data-btk-frame"         # the overlay's attribute: what clear_frame removes
CAPTURE_FRAME = "btk-capture"         # 🎬 the name of the iframe that holds PySaiyanWeBoo's capture overlay
DETECTIONS = ("waiting", "found", "missing")
FOUND_STEPS = ("click", "fill", "select", "frame", "zoom", "pointer")
POINTER_ICONS = {"arrow": "↖", "finger": "👆", "callout": "💬"}
ENGINES = ("chromium", "firefox", "webkit")
BATCH_BYTES = 4 << 20                 # base64 per call to the encoder page: one shot is usually one call
MIN_EVERY = 20                        # ms: a GIF frame cannot be shorter (2 cs) without browsers stretching it
NEEDS = ("playwright", "pysaiyanweboo")     # ⬇️ what a GIF imports; a shell run lacking one fetches them (fetch_command, link)
PSWB_HINT = ("needs PySaiyanWeBoo (pysaiyanweboo): run with `uv run --group pages` here, or install "
               "'pysaiyanweboo @ git+https://github.com/myon-bioinformatics/PySaiyanWeBoo@<commit>'")


def parse_viewport(text: str) -> tuple[int, int]:
    width, sep, height = text.lower().partition("x")
    if not sep or not width.isdigit() or not height.isdigit() or int(width) < 1 or int(height) < 1:
        raise ValueError(f"viewport must be WIDTHxHEIGHT: {text!r}")
    return int(width), int(height)


def parse_shot(text: str) -> dict:
    parts = text.split("|")
    if len(parts) != 3 or not parts[1]:
        raise ValueError(f"shot must be 'label|url|WIDTHxHEIGHT': {text!r}")
    return {"label": parts[0], "url": parts[1], "viewport": parts[2]}


def check_plan(shots: list, *, hold: int = 1200) -> list[dict]:
    """Shots with their viewport parsed; raises ValueError on anything this tool would not run."""
    if not shots:
        raise ValueError("no shots (use --shot, --plan or --guide)")
    checked = []
    for shot in shots:
        if not isinstance(shot, dict) or not isinstance(shot.get("url"), str) or not shot["url"]:
            raise ValueError(f"shot needs a url: {shot!r}")
        steps = [check_step(step) for step in shot.get("steps", [])]
        checked.append({"label": str(shot.get("label", shot["url"])), "url": shot["url"],
                        "viewport": parse_viewport(str(shot.get("viewport", "1280x800"))), "steps": steps,
                        "hold": int(shot.get("hold", hold)), "allow": [str(a) for a in shot.get("allow", [])]})
    return checked


def check_step(step) -> dict:
    """One step, with ⏺ record / 🔍 zoom options filled in and bounded; raises ValueError otherwise."""
    if not isinstance(step, dict) or len(step) != 1 or next(iter(step)) not in STEP_KEYS:
        raise ValueError(f"step must be one of {', '.join(STEP_KEYS)}: {step!r}")
    kind, value = next(iter(step.items()))
    if kind == "layout":
        platform_adapter.layout_options(value)
        return step
    if kind == "record":
        value = {} if value is None else value
        if not isinstance(value, dict) or set(value) - {"every", "for", "clip"}:
            raise ValueError(f"record takes every, for and clip: {step!r}")
        every, span = int(value.get("every", 200)), int(value.get("for", 2000))
        if every < MIN_EVERY or not 0 < span <= 60000 or (value.get("clip") is not None and not isinstance(value["clip"], str)):
            raise ValueError(f"record: every >= {MIN_EVERY} ms, 0 < for <= 60000 ms, clip a selector: {step!r}")
        return {"record": {"every": every, "for": span, "clip": value.get("clip")}}
    if kind == "zoom":
        value = {"selector": value} if isinstance(value, str) else value
        if not isinstance(value, dict) or not isinstance(value.get("selector"), str) or set(value) - {"selector", "ms", "steps", "hold", "pad", "scale"}:
            raise ValueError(f"zoom takes a selector (and ms, steps, hold, pad, scale): {step!r}")
        zoom = {"selector": value["selector"], "ms": int(value.get("ms", 900)), "steps": int(value.get("steps", 6)),
                "hold": int(value.get("hold", 1200)), "pad": int(value.get("pad", 16)), "scale": float(value.get("scale", 2))}
        if not (1 <= zoom["steps"] <= 30 and 0 <= zoom["ms"] <= 10000 and 0 <= zoom["hold"] <= 60000 and 1 <= zoom["scale"] <= 8):
            raise ValueError(f"zoom: 1-30 steps, ms <= 10000, hold <= 60000, scale 1-8: {step!r}")
        return {"zoom": zoom}
    if kind == "frame":
        items = value if isinstance(value, list) else [value]
        if not 1 <= len(items) <= 8:
            raise ValueError(f"frame takes 1-8 marks: {step!r}")
        marks = []
        for item in items:
            item = {"selector": item} if isinstance(item, str) else item
            if not isinstance(item, dict) or not isinstance(item.get("selector"), str) or set(item) - {"selector", "keep", *overlay.MARK_KEYS}:
                raise ValueError(f"a frame mark takes a selector (and keep, {', '.join(overlay.MARK_KEYS)}): {step!r}")
            if type(item.get("keep", False)) is not bool:
                raise ValueError(f"frame: keep true/false: {step!r}")
            marks.append({"selector": item["selector"], **overlay.check_mark(item), "keep": item.get("keep", False)})
        if len(marks) > 1:                                             # several marks: ① ② … unless a number is given
            for index, mark in enumerate(marks, 1):
                mark["number"] = index if mark["number"] is None else mark["number"]
        return {"frame": {"marks": marks, "keep": any(m.pop("keep") for m in marks)}}
    if kind == "overlay":
        return {"overlay": check_overlay(value, step)}
    if kind == "pointer":
        value = {"selector": value} if isinstance(value, str) else value
        if not isinstance(value, dict) or set(value) - {"selector", "preset", "label", "action"}:
            raise ValueError(f"pointer takes a selector, preset, callout label and optional action: {step!r}")
        action = value.get("action")
        if "action" in value and action not in ("hover", "click", "tap"):
            raise ValueError(f"pointer: action is hover, click or tap: {step!r}")
        selector, preset = value.get("selector"), value.get("preset", "auto" if action == "hover" else "finger" if action else "arrow")
        if not isinstance(selector, str) or not selector.strip() or not isinstance(preset, str) or preset not in (*POINTER_ICONS, "auto"):
            raise ValueError(f"pointer: selector must be nonempty and preset is arrow, finger, callout or auto: {step!r}")
        if preset == "auto" and action is None:
            raise ValueError(f"pointer: auto requires an observed action: {step!r}")
        if preset == "callout":
            label = value.get("label")
            if not isinstance(label, str) or not label.strip() or len(label) > 40 or any(
                ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF or c in "\ufffe\uffff" for c in label
            ):
                raise ValueError(f"pointer: callout label must be 1-40 characters of single-line text: {step!r}")
        elif "label" in value:
            raise ValueError(f"pointer: label applies to the callout preset: {step!r}")
        return {"pointer": {**value, "preset": preset}}
    return step


def check_overlay(value, step) -> str | dict:
    """🎬 ``"hide"``, or what to show: ``seed`` (shown on the dial), ``detection`` (else the runner's own: found / missing), ``live``,
    ``label`` and ``grid`` (1-4 views the kit shoots and lays out 2x2: ``caption``, ``viewport``, and ``url``, ``eval``, ``color_scheme``)."""
    if value == "hide":
        return value
    if not isinstance(value, dict) or set(value) - {"seed", "detection", "live", "label", "grid"}:
        raise ValueError(f'overlay is "hide" or takes seed, detection, live, label and grid: {step!r}')
    seed, label, grid = value.get("seed"), value.get("label", "BrowserTestKit"), value.get("grid")
    if seed is not None and (type(seed) is not int or not 0 <= seed <= 2**31 - 1):
        raise ValueError(f"overlay: seed is an integer from 0 to 2147483647: {step!r}")
    if value.get("detection") not in (None, *DETECTIONS) or type(value.get("live", True)) is not bool:
        raise ValueError(f"overlay: detection is one of {', '.join(DETECTIONS)} and live true/false: {step!r}")
    if not isinstance(label, str) or not label.strip():
        raise ValueError(f"overlay: label is some text: {step!r}")
    if grid is not None and (not isinstance(grid, list) or not 1 <= len(grid) <= 4):
        raise ValueError(f"overlay: grid takes 1-4 views: {step!r}")
    views = []
    for item in grid or ():
        if not isinstance(item, dict) or set(item) - {"caption", "viewport", "url", "eval", "color_scheme"} or not isinstance(item.get("caption"), str) \
                or not item["caption"].strip() or not all(isinstance(item.get(k, ""), str) for k in ("url", "eval")) \
                or item.get("color_scheme") not in (None, "light", "dark"):
            raise ValueError(f"overlay: a grid view takes a caption, a viewport (and url, eval, color_scheme light/dark): {step!r}")
        views.append({"caption": item["caption"], "viewport": parse_viewport(str(item.get("viewport", "1280x800"))),
                      "url": item.get("url") or None, "eval": item.get("eval") or None, "color_scheme": item.get("color_scheme")})
    return {"seed": seed, "detection": value.get("detection"), "live": value.get("live", True), "label": label, "grid": views if grid else None}


def clear_frame(page, *, kept: bool = False) -> None:
    """Remove the 🔲 overlay before the next step acts (``kept``: also one drawn with ``keep``)."""
    page.evaluate("([mark, kept]) => document.querySelectorAll(kept ? `[${mark}]` : `[${mark}=once]`).forEach(e => e.remove())", [FRAME_MARK, kept])


def draw_frame(page, frame: dict) -> str:
    """Mark the elements (the first scrolled into view) with element_overlay's marks; returns the step's note."""
    page.locator(frame["marks"][0]["selector"]).first.scroll_into_view_if_needed(timeout=5000)
    marks = []
    for mark in frame["marks"]:
        box = page.locator(mark["selector"]).first.bounding_box()
        if not box:
            raise ValueError(f"frame: {mark['selector']} has no box (hidden?)")
        marks.append({**mark, "box": box})
    clear_frame(page, kept=True)
    draw_marks(page, marks, keep=frame["keep"])
    return "🔲 " + " ".join(m.get("label") or m["selector"] for m in frame["marks"])


def mark_action(page, step: dict) -> bool:
    """🔲 Mark where a click / fill / select landed: its target's box after the step, with the default mark, on this step's frame only.

    False (nothing drawn) for another kind of step, or when the target is gone or hidden afterwards (the click left the page)."""
    kind, value = next(iter(step.items()))
    if kind not in ACTION_MARKS:
        return False
    try:
        target = page.locator(value if kind == "click" else value[0]).first
        box = target.bounding_box(timeout=1000) if target.is_visible() else None
    except Exception:  # noqa: BLE001 - the step itself succeeded; a target that cannot be measured now is simply not marked
        box = None
    if not box:
        return False
    draw_marks(page, [{**overlay.check_mark({}), "box": box}])
    return True


def draw_marks(page, marks, *, keep=False):
    size = page.evaluate("() => [document.documentElement.clientWidth, document.documentElement.clientHeight]")
    svg = overlay.mark_svg(marks, size, attributes=f' {FRAME_MARK}="{"keep" if keep else "once"}"')
    page.evaluate("""svg => { document.documentElement.insertAdjacentHTML('beforeend', svg);
        const mark = document.documentElement.lastElementChild;
        // Keep the test overlay out of the page's box model and hit testing.
        for (const [property, value] of Object.entries({
            position: 'fixed', left: '0', top: '0', right: 'auto', bottom: 'auto',
            'z-index': '2147483647', 'pointer-events': 'none', overflow: 'visible',
            'box-sizing': 'content-box', margin: '0', padding: '0', border: '0'
        })) {
            mark.style.setProperty(property, value, 'important');
        }
        // SVG descendants can override inherited pointer-events (including with !important).
        for (const child of mark.querySelectorAll('*')) {
            child.style.setProperty('pointer-events', 'none', 'important');
        }
        // A site's responsive SVG sizing must not change the screenshot coordinate system.
        for (const axis of ['width', 'height']) {
            mark.style.setProperty(axis, `${mark.getAttribute(axis)}px`, 'important');
            mark.style.setProperty(`min-${axis}`, '0', 'important');
            mark.style.setProperty(`max-${axis}`, 'none', 'important');
        } }""", svg)



def layout_evidence(page, selectors, *, duration_ms=250, reference=None, targets=None, flutter_semantics=False,
                    hit_regions=None):
    """Measure a layout checkpoint and mark its historical geometry for the next screenshot."""
    cleanup_error = None
    try:
        clear_frame(page)
    except Exception as exc:  # A cleanup failure must not discard an obtainable measurement.
        cleanup_error = exc
    check = platform_adapter.layout_checkpoint(
        page, selectors, duration_ms=duration_ms, reference=reference, targets=targets,
        flutter_semantics=flutter_semantics, hit_regions=hit_regions)
    try:
        if cleanup_error is not None:
            raise cleanup_error
        marks = []
        for event in check["events"]:
            boxes = list(event["overlaps"])
            for shift in event["shifts"]:
                boxes.extend([shift["expected"], shift["actual"]])
            for occlusion in event["occlusions"]:
                boxes.extend({"x": p["x"] - 4, "y": p["y"] - 4, "width": 8, "height": 8} for p in occlusion["blocked"])
            if event["reason"].startswith(("outside:", "invisible:", "clipped:")):
                boxes.extend(box for box in event["boxes"] if event["reason"].partition(":")[2] == box["selector"])
            marks.extend({**overlay.check_mark({"pad": 0}), "box": box} for box in boxes)
        if marks:
            draw_marks(page, marks)
        check["annotation"] = "historical_geometry_on_checkpoint_image"
    except Exception as exc:  # the measurement must survive a detached page or failed annotation
        check["annotation"] = "failed"
        check["annotation_error"] = f"{type(exc).__name__}: {exc}".splitlines()[0][:300]
        check["ok"] = False
        check["failed"].append("annotation_failed")
    if check["events"]:
        first = check["events"][0]
        note = f"layout history: {first['reason']} @{first['elapsed_ms']:.0f}ms"
        if len(check["events"]) > 1:
            note += f" +{len(check['events']) - 1}"
    else:
        note = f"layout: pass ({check['frames']} frames)"
    if check["annotation"] == "failed":
        note = "layout: annotation_failed · " + note
    return check, note


class CaptureOverlay:
    """🎬 PySaiyanWeBoo's capture overlay (``capture_overlay_document``) over one shot's page, fed what the runner knows: step n/m (the
    shot's steps other than 🎬), the time since the page loaded, the detection result (a step that finds an element: found, or missing
    when it fails), the plan's seed and the 2x2 views ``shoot`` captures. The page is untouched: the overlay is its own document in a
    sandboxed iframe (scripts only, no same origin: it reads and stores nothing of the page) that lets every click through; it talks
    to it only through PySaiyanWeBoo's ``ui-capture`` event (``bindCapture``). Nothing moves. A page whose Content-Security-Policy
    forbids inline scripts or styles cannot show it (the iframe inherits the policy): the step fails and says so. When the page goes
    to another document (a link, a reload) the iframe goes with the old one: the overlay is mounted again on the new page, with the
    state it had (shown or hidden), before anything is sent to it. On a phone a page without a viewport meta is laid out 980px wide
    and zoomed out; the iframe is then sized to the screen and scaled back up, so the overlay keeps its phone layout. ``place``
    keeps it off the 🔲 marks (each shape, label and badge, cut to the viewport, is an exclusion zone: it takes the first corner
    that covers none) and
    ``element_overlay.EDGE_MARGIN`` px off the viewport's edges, with a placement attribute on its root that only the kit's own
    style below reads."""

    MOUNT = """([name, html]) => new Promise(done => {
        document.querySelector(`iframe[name="${name}"]`)?.remove();
        const frame = Object.assign(document.createElement('iframe'), {name, srcdoc: html, title: 'capture overlay', tabIndex: -1});
        frame.setAttribute('sandbox', 'allow-scripts');
        frame.setAttribute('aria-hidden', 'true');
        const s = Math.min(1, window.visualViewport?.scale || 1);      // < 1: a phone zoomed out over a page with no viewport meta
        Object.assign(frame.style, {position: 'fixed', inset: '0', width: '100%', height: '100%', border: '0', background: 'transparent',
                                    colorScheme: 'normal', pointerEvents: 'none', zIndex: '2147483646'});
        if (s < 1) Object.assign(frame.style, {width: `${Math.round(innerWidth * s)}px`, height: `${Math.round(innerHeight * s)}px`,
                                               transform: `scale(${1 / s})`, transformOrigin: '0 0'});   // the screen's size, scaled back up
        frame.onload = () => done();
        document.documentElement.append(frame); })"""
    SEND = "d => document.querySelector('[data-ui-capture]').dispatchEvent(new CustomEvent('ui-capture', {detail: d}))"
    M = overlay.EDGE_MARGIN
    CLEAR = ("<style>body,.ui-page{background:transparent!important}"          # the kit's placement: corners off the viewport's edges
             f":root[data-btk-place~=top] .ui-capture{{top:{M}px;bottom:auto}}:root[data-btk-place~=bottom] .ui-capture{{top:auto;bottom:{M}px}}"
             f":root[data-btk-place~=left] .ui-capture{{left:{M}px;right:auto}}:root[data-btk-place~=right] .ui-capture{{left:auto;right:{M}px}}"
             f":root[data-btk-place~=wide] .ui-capture{{left:{M}px;right:{M}px}}</style></head>")
    ZONES = """name => { const f = document.querySelector(`iframe[name="${name}"]`), o = f.getBoundingClientRect(), k = o.width / f.clientWidth;
        return [...document.querySelectorAll('svg[data-btk-frame] > :not(path)')].flatMap(e => {   // every 🔲 shape (the mark's rect, ellipse,
            const r = e.getBoundingClientRect(), x = Math.max(r.left, 0), y = Math.max(r.top, 0),     // triangle, arrow), label and badge but the
                  w = Math.min(r.right, innerWidth) - x, h = Math.min(r.bottom, innerHeight) - y;   // spotlight's dimming, cut to the viewport
            return w > 0 && h > 0 ? [[(x - o.x) / k, (y - o.y) / k, w / k, h / k]] : []; }); }"""
    PLACE = """([zones, gap]) => { const root = document.documentElement, box = document.querySelector('[data-ui-capture]');
        const places = box.getBoundingClientRect().width * 2 < innerWidth ? ['top right', 'top left', 'bottom right', 'bottom left']   // a PC's box
                                                                           : ['bottom wide', 'top wide'];   // a sheet as wide as a phone
        let best = null;
        for (const place of places) {
            root.dataset.btkPlace = place;
            const r = box.getBoundingClientRect(), hits = zones.filter(([x, y, w, h]) =>
                r.left < x + w + gap && x - gap < r.right && r.top < y + h + gap && y - gap < r.bottom).length;
            if (!best || hits < best.hits) best = {place, hits, box: [r.x, r.y, r.width, r.height].map(Math.round)};
        }
        root.dataset.btkPlace = best.place;
        return best; }"""

    def __init__(self, page, steps: int, shoot):
        self.page, self.steps, self.shoot = page, max(1, steps), shoot
        self.started, self.done, self.detection, self.live, self.seed = time.monotonic(), 0, "waiting", True, None
        self.frame, self.shown, self.label, self.images, self.maximum, self.remounts = None, False, None, [], 99, 0
        self.placed, self.clashes = None, 0

    def state(self) -> dict:
        return {"step": min(self.done, self.steps), "steps": self.steps, "elapsed": round((time.monotonic() - self.started) * 1000),
                "detection": self.detection, "live": self.live}

    def gone(self) -> bool:
        """The overlay went with a document the page has left (a link, a reload): its iframe is detached."""
        return self.frame.is_detached()

    def send(self, detail: dict) -> None:
        """One ``ui-capture`` event; when the page has moved on (before or while sending) the overlay is mounted again first."""
        if self.gone():
            self.remount()
        try:
            self.frame.evaluate(self.SEND, detail)
        except Exception:
            if not self.gone():
                raise
            self.remount()                                                    # it moved while sending: once more on the new page
            self.frame.evaluate(self.SEND, detail)

    def remount(self) -> None:
        """🎬 The overlay again on the page's new document, with the state it had (the values, the seed). Only a shown one comes back
        by itself; a hidden one stays gone until the next 🎬 shows it, and a ``hide`` sent while the page moves is sent again after."""
        self.page.wait_for_load_state("load")
        self.mount(self.label)
        self.remounts += 1
        self.frame.evaluate(self.SEND, self.values())             # it starts shown: a hidden one is only mounted again when shown

    def values(self) -> dict:
        return {**self.state(), **({"seed": self.seed} if self.seed is not None else {})}

    def apply(self, value) -> str:
        """One 🎬 step: hide, or show with these values (mounting the overlay first when it is new or its label, seed dial or views change)."""
        if value == "hide":
            if self.frame is not None and not self.gone():                    # gone with an old document: nothing left to hide
                self.send({"action": "hide"})
            self.shown = False
            return "🎬 hide"
        self.detection = value["detection"] or self.detection
        self.live = value["live"]
        seeded = self.seed is not None
        self.seed = self.seed if value["seed"] is None else value["seed"]
        if value["grid"] is not None:
            self.images = [self.shoot(view) for view in value["grid"]]
        if self.frame is None or self.gone() or value["grid"] is not None or value["label"] != self.label or seeded != (self.seed is not None) \
                or (self.seed or 0) > self.maximum:
            self.mount(value["label"])
        state = self.state()
        self.send(self.values())
        self.send({"action": "show"})
        self.shown = True
        from pswlib.overlays import capture_elapsed
        return f"🎬 {state['step']}/{state['steps']} · {capture_elapsed(state['elapsed'])} · {state['detection']}"

    def mount(self, label: str) -> None:
        from pswlib.overlays import capture_overlay_document
        state, self.maximum = self.state(), max(99, self.seed or 0)          # the dial reaches the seed (99, else the seed itself)
        html = capture_overlay_document("", title=label, step=state["step"], steps=state["steps"], elapsed_ms=state["elapsed"],
                                             detection=state["detection"], live=self.live, seed=self.seed is not None, maximum=self.maximum,
                                             images=self.images, label=label)
        self.page.evaluate(self.MOUNT, [CAPTURE_FRAME, html.replace("</head>", self.CLEAR, 1)])
        self.frame, self.label = self.page.frame(name=CAPTURE_FRAME), label
        try:
            self.frame.wait_for_selector("[data-ui-capture-bound]", state="attached", timeout=5000)
        except Exception as exc:
            raise RuntimeError("overlay: the capture overlay did not start (a Content-Security-Policy against inline scripts?)") from exc

    def place(self, page) -> None:
        """🧭 A shown overlay in the first corner (the phone's sheet: bottom, else top) clear of every 🔲 mark and label by M px; when none is,
        the one over the fewest, counted in ``clashes``."""
        if not self.shown:
            return
        self.placed = self.frame.evaluate(self.PLACE, [page.evaluate(self.ZONES, CAPTURE_FRAME), self.M])
        self.clashes += self.placed["hits"] > 0

    def after(self, step: dict, ok: bool = True) -> None:
        """What a step tells the overlay: one more step done, and found / missing for a step that looks for an element."""
        kind, value = next(iter(step.items()))
        if kind == "overlay":
            return
        finds = kind in FOUND_STEPS or (kind == "record" and value["clip"] is not None)
        self.done += ok
        self.detection = ("found" if ok else "missing") if finds else self.detection
        if self.shown:
            self.send(self.state())

    def clean(self, page) -> bytes:
        """📸 A screenshot of a shown overlay's page without it: hidden right before, shown again right after."""
        self.send({"action": "hide"})
        try:
            return page.screenshot(type="png")
        finally:
            self.send({"action": "show"})


def shoot_view(browser, browser_name: str, view: dict, url: str, origin: str | None, maps: list, external: list) -> tuple[str, str]:
    """🎬 One grid view for the capture overlay: the page (``url``: the view's, else the shot's) at the view's viewport and colour scheme,
    after its ``eval`` (a theme, a state), as a JPEG data URL with its caption — what PySaiyanWeBoo's grid takes."""
    w, h = view["viewport"]
    options = {"color_scheme": view["color_scheme"]} if view["color_scheme"] else {}
    context = browser.new_context(viewport={"width": w, "height": h}, has_touch=w < 600, is_mobile=w < 600 and browser_name != "firefox", **options)
    try:
        target = view["url"] or url
        if target.startswith("/"):
            context.route(lambda u: not is_local(u), route_handler(maps, external))
        page = context.new_page()
        page.set_default_timeout(10000)
        page.goto(resolve(target, origin), wait_until="load")
        page.wait_for_timeout(300)
        if view["eval"]:
            page.evaluate(view["eval"])
        jpeg = page.screenshot(type="jpeg", quality=70)
    finally:
        context.close()
    return "data:image/jpeg;base64," + base64.b64encode(jpeg).decode("ascii"), view["caption"]


def parse_bytes(text: str | int | None) -> int | None:
    """``800K`` / ``2M`` / ``900000`` → bytes; None or 0 → no budget."""
    if text in (None, "", 0, "0"):
        return None
    raw = str(text).strip().upper()
    scale = {"K": 1024, "M": 1024 * 1024}.get(raw[-1:], 1)
    number = raw[:-1] if scale > 1 else raw
    if not number.replace(".", "", 1).isdigit() or float(number) <= 0:
        raise ValueError(f"--max-bytes must be a size like 800K or 2M: {text!r}")
    return int(float(number) * scale)


@contextlib.contextmanager
def guide(page: str = "", root: Path | str = "."):
    """📘 ``(site, url)``: the guide the Pages workflow publishes, built by PySaiyanWeBoo in a temporary folder that goes afterwards."""
    try:
        from pswlib.guide import guide_inputs, guide_site
        words = guide_inputs(root)
    except (ImportError, AttributeError) as exc:
        raise RuntimeError(PSWB_HINT + " (one with guide_inputs)") from exc
    words["page"] = page or words.get("page") or "docs/guide.page.toon"
    with tempfile.TemporaryDirectory(prefix="btk-guide-") as site:
        guide_site(site=site, root=root, repository=cli_args.remote_repository(root), **words)
        yield Path(site), "/" + (f"{words['dir'].strip('/')}/" if words.get("dir") else "") + "index.html"


def guide_tour(html: str, url: str = "/index.html") -> list[dict]:
    """🧭 The default plan for a guide: every tab of its first tab row at 1280x800, then the first tab at 392x848."""
    tabs = list(dict.fromkeys(re.findall(r'<label class="ui-tab" for="(ui-tabs-[\w-]+)">(.*?)</label>', html, re.S)))
    row = tabs[0][0].rpartition("-")[0] if tabs else None
    tabs = [(at, re.sub(r"<[^>]+>", "", name).strip() or at) for at, name in tabs if at.rpartition("-")[0] == row]
    shots = [{"label": f"🖥️ {name}", "url": url, "viewport": "1280x800", "steps": [{"click": f"label[for='{at}']"}, {"scroll": 360}]}
             for at, name in tabs] or [{"label": "🖥️ 📘", "url": url, "viewport": "1280x800"}]
    shots.append({"label": f"📱 {tabs[0][1] if tabs else '📘'}", "url": url, "viewport": "392x848"})
    if 'class="ui-door-foot"' in html:                                         # 🦶 <footer> (or the older <div>): matched by its class
        for shot in shots:
            shot.setdefault("steps", []).append({"layout": [".ui-door-foot select", ".ui-door-foot [data-page-size]"]})
    return shots


def is_local(url: str) -> bool:
    return url.startswith(("http://127.0.0.1", "http://localhost", "data:", "blob:", "about:")) or not url


def parse_map(text: str) -> tuple[str, Path]:
    prefix, sep, directory = text.partition("=")
    if not sep or not prefix.startswith(("http://", "https://")) or not Path(directory).is_dir():
        raise ValueError(f"--map must be URL_PREFIX=DIR with an existing DIR: {text!r}")
    return prefix.rstrip("/") + "/", Path(directory).resolve()


def answer_mapped(route, maps: list[tuple[str, Path]], external: list[str]) -> None:
    """A mapped URL from its local file (404 if missing or outside DIR); any other non-local URL is refused and listed."""
    url = route.request.url
    for prefix, directory in maps:
        if url.startswith(prefix):
            target = (directory / url[len(prefix):].split("?", 1)[0].split("#", 1)[0]).resolve()
            if target.is_relative_to(directory) and target.is_file():
                route.fulfill(status=200, body=target.read_bytes(),
                              content_type=mimetypes.guess_type(target.name)[0] or "application/octet-stream")
            else:
                route.fulfill(status=404, body=b"")
            return
    external.append(url[:200])
    route.abort()


def route_handler(maps: list[tuple[str, Path]], external: list[str]):
    """One-argument route handler bound to this shot's lists (Playwright passes the request too to two-argument ones)."""
    return lambda route: answer_mapped(route, maps, external)


def resolve(url: str, origin: str | None) -> str:
    if url.startswith("/"):
        if origin is None:
            raise ValueError(f"{url!r} needs --serve DIR")
        return origin + url
    return url


def run_step(page, step: dict) -> str:
    """Do one interaction step and wait for it to settle; returns its caption note (⏺ / 🔍 are captured by capture_step)."""
    kind, value = next(iter(step.items()))
    if kind == "frame":
        return draw_frame(page, value)
    if kind == "click":
        page.click(value)
    elif kind == "fill":
        page.fill(value[0], value[1])
    elif kind == "select":
        page.select_option(value[0], value[1])
    elif kind == "press":
        page.keyboard.press(value)
    elif kind == "scroll":
        page.evaluate("y => window.scrollTo(0, y)", value)
    elif kind == "eval":
        page.evaluate(value)
    page.wait_for_timeout(int(value) if kind == "wait" else 400)
    if kind == "select":
        return f"select {value[0]} → {value[1]}"
    if kind == "eval":
        return "eval ⚙️"                                       # the script itself is in the plan, not the caption
    return f"fill {value[0]}" if kind == "fill" else f"{kind} {value}"


def point_at(page, pointer: dict) -> tuple[str, dict]:
    """Resolve the visible part of the target to PSWB's fractions of the screenshot."""
    selector = pointer["selector"]
    target = page.locator(selector).first
    target.scroll_into_view_if_needed(timeout=5000)
    position = target.evaluate("""el => {
        const r = el.getBoundingClientRect(), v = window.visualViewport;
        const x = v?.offsetLeft ?? 0, y = v?.offsetTop ?? 0;
        const w = v?.width ?? innerWidth, h = v?.height ?? innerHeight;
        const left = Math.max(r.left, x), right = Math.min(r.right, x + w);
        const top = Math.max(r.top, y), bottom = Math.min(r.bottom, y + h);
        if (right <= left || bottom <= top) return null;
        return {x: ((left + right) / 2 - x) / w, y: ((top + bottom) / 2 - y) / h};
    }""")
    if position is None:
        raise ValueError(f"pointer: {selector} has no visible area")
    asset = {key: value for key, value in pointer.items() if key != "selector"}
    caption = f"{POINTER_ICONS[asset['preset']]} {selector}"
    return caption, {**asset, **position}


# The existing pointer preset is a composition-only annotation. An action opts
# into real locator input and an observation of trusted events, not a forced
# coordinate press (interaction.press is the separate canvas/semantics API).
_POINTER_OBSERVER = """(el, action) => {
    const controller = new AbortController();
    const events = [];
    const types = action === 'hover' ? ['pointermove']
        : action === 'tap' ? ['pointerdown', 'pointerup', 'click'] : ['pointerdown', 'click'];
    let pressedTarget;
    const collect = e => {
        if (!e.isTrusted || !e.composedPath().includes(el)) return;
        const v = window.visualViewport;
        const x = v?.offsetLeft ?? 0, y = v?.offsetTop ?? 0;
        const w = v?.width ?? innerWidth, h = v?.height ?? innerHeight;
        const fx = (e.clientX - x) / w, fy = (e.clientY - y) / h;
        const target = e.composedPath()[0];
        if (e.type === 'pointerdown') pressedTarget = target;
        if (events.length >= 16) events.shift();
        events.push({event: e.type, input: e.pointerType || null,
            ...(action === 'tap' ? {pointer_id: e.pointerId, same_target: target === pressedTarget} : {}),
            client: {x: e.clientX, y: e.clientY}, buttons: e.buttons,
            cursor: target instanceof Element ? getComputedStyle(target).cursor : null,
            target: target instanceof Element ? target.tagName.toLowerCase() : null,
            viewport: {x, y, width: w, height: h},
            position: fx >= 0 && fx < 1 && fy >= 0 && fy < 1 ? {x: fx, y: fy} : null});
    };
    for (const type of types) window.addEventListener(type, collect,
        {capture: true, passive: true, signal: controller.signal});
    return {finish: () => { controller.abort(); return events; }};
}"""


def observed_pointer_asset(pointer: dict, event: dict) -> dict:
    """Resolve BTK's automatic contact marker using PSWB's existing callout.

    CSS cursor images can include arbitrary URLs; only the fallback keyword
    is displayed, never the image URL or a claim to reproduce its OS glyph.
    """
    asset = {k: v for k, v in pointer.items() if k not in ("selector", "action")}
    if asset["preset"] == "auto":
        keyword = input_hud.cursor_keyword(event.get("cursor"))
        asset = {"preset": "callout", "label": f"{pointer['action']}: {keyword}"}
    return {**asset, **event["position"]}


def observe_pointer(page, pointer: dict) -> tuple[str, dict | None, dict]:
    """Perform native locator input; mark only an observed event in the same document.

    The GIF marker is historical input position, not a successful UI assertion.
    No DOM/CSS mutation or synthetic event is used. Navigation is explicit
    unobserved evidence; the old coordinate must not be painted onto a new page.
    """
    action, selector = pointer["action"], pointer["selector"]
    target = page.locator(selector).first
    record = {"action": action, "selector": selector, "events": [], "status": "not_observed"}
    changed = False

    def navigated(frame):
        nonlocal changed
        if frame == page.main_frame:
            changed = True

    page.on("framenavigated", navigated)
    observer = None
    try:
        observer = target.evaluate_handle(_POINTER_OBSERVER, action)
        getattr(target, action)()
        page.wait_for_timeout(400)
        if changed:
            record["status"] = "document_changed"
        else:
            record["events"] = observer.evaluate("o => o.finish()")
            event = input_hud.pointer_event(action, record["events"])
            if event:
                current = page.evaluate("""() => { const v = visualViewport;
                    return {x: v?.offsetLeft ?? 0, y: v?.offsetTop ?? 0,
                        width: v?.width ?? innerWidth, height: v?.height ?? innerHeight}; }""")
                if event["viewport"] == current:
                    record["status"] = "observed"
                    asset = observed_pointer_asset(pointer, event)
                    record["marker"] = asset
                    return f"{POINTER_ICONS[asset['preset']]} {action} {selector}", asset, record
                record["status"] = "viewport_changed"
        return f"{action} {selector} ({record['status']})", None, record
    finally:
        page.remove_listener("framenavigated", navigated)
        # The shot context is closed on any action failure; cleanup must not
        # replace the original exception or a navigation's diagnostic.
        if observer is not None:
            with contextlib.suppress(Exception):
                observer.evaluate("o => o.finish()")
            with contextlib.suppress(Exception):
                observer.dispose()


def console_error(msg, errors: list, external: list) -> None:
    """A console error, with the resource URL Chromium attaches; a refused external request was already listed."""
    if msg.type != "error":
        return
    where = (msg.location or {}).get("url", "")
    if msg.text.startswith("Failed to load resource") and not is_local(where):
        if where not in external:
            external.append(where[:200])
        return
    errors.append(f"console: {msg.text}" + (f" @ {where}" if where else "")[:300])


def page_generator(page) -> str | None:
    """``<meta name="generator">`` of the page just loaded (PySaiyanWeBoo writes ``web_ui <commit>``), so the
    receipt says which generator drew what the GIF shows; None when the page has none."""
    with contextlib.suppress(Exception):
        content = page.evaluate("() => document.querySelector('meta[name=generator]')?.content ?? null")
        return content[:120] if isinstance(content, str) else None
    return None


class Captures:
    """One shot's screenshots, held until the shot ends (the caption shows the final ✅/⛔), sent without repeats."""

    def __init__(self, transfer: dict, last: list):
        self.items: list[dict] = []
        self.transfer = transfer
        self.last = last                      # [hash of the last full screenshot sent], shared across shots

    def full(self, page, width: int, note: str, delay: int, group: int = 0, **extra) -> bytes:
        png = page.screenshot(type="png")
        self.transfer["screenshots"] += 1
        self.transfer["png_bytes"] += len(png)
        digest = hashlib.sha256(png).digest()
        item = {"note": note, "delay": delay, "group": group, "cssWidth": width, **extra}
        if digest == self.last[0]:
            self.transfer["identical"] += 1  # the encoder page still has it: send nothing
        else:
            item["png"] = png
            self.last[0] = digest
        self.items.append(item)
        return png

    def patch(self, page, box: dict, note: str, delay: int, group: int) -> None:
        png = page.screenshot(type="png", clip=box)
        self.transfer["screenshots"] += 1
        self.transfer["png_bytes"] += len(png)
        self.transfer["patches"] += 1
        self.items.append({"note": note, "delay": delay, "group": group, "patch": {"png": png, "x": box["x"], "y": box["y"]}})


def capture_step(page, step: dict, captures: Captures, width: int, hold: int, budget: list, group: int) -> str:
    """⏺ record or 🔍 zoom: the frames this step adds, within the shared frame budget; returns the step's note."""
    kind, value = next(iter(step.items()))
    if kind == "zoom":
        target = page.locator(value["selector"]).first
        target.scroll_into_view_if_needed(timeout=5000)
        box = target.bounding_box()
        if not box:
            raise ValueError(f"zoom: {value['selector']} has no box (hidden?)")
        note = f"🔍 {value['selector']}"
        captures.full(page, width, note, value["hold"], zoom={"x": box["x"], "y": box["y"], "w": box["width"], "h": box["height"]},
                      steps=value["steps"], ms=value["ms"], hold=value["hold"], pad=value["pad"], maxScale=value["scale"])
        return note                                                     # its frames are in static_frames already
    every, span, clip = value["every"], value["for"], value["clip"]
    planned = max(1, min(span // every, budget[0] + 1))               # the first frame is in static_frames already
    box = None
    if clip:
        box = page.locator(clip).first.bounding_box()
        if not box:
            raise ValueError(f"record: {clip} has no box (hidden?)")
        box = {k: round(box[k]) for k in ("x", "y", "width", "height")}
    note = "⏺ " + (clip or "") + f" {every} ms"
    captures.full(page, width, f"{note} 1/{planned}", every, group)    # the base every patch is laid on
    start = previous = time.monotonic()
    for index in range(2, planned + 1):
        wait = start + (index - 1) * every / 1000 - time.monotonic()
        if wait > 0:
            page.wait_for_timeout(wait * 1000)
        now = time.monotonic()
        captures.items[-1]["delay"] = max(MIN_EVERY, round((now - previous) * 1000))   # what the viewer waited, measured
        previous = now
        if box:
            captures.patch(page, box, f"{note} {index}/{planned}", every, group)
        else:
            captures.full(page, width, f"{note} {index}/{planned}", every, group)
    captures.items[-1]["delay"] = max(captures.items[-1]["delay"], hold)
    budget[0] -= planned - 1
    return f"{note} ×{planned}"


def send(kernel, items: list[dict], transfer: dict) -> None:
    """Captioned items to the encoder page, base64, in calls of at most BATCH_BYTES."""
    batch, size = [], 0
    for item in items:
        wire = dict(item)
        for key in ("png",):
            if key in wire:
                wire[key] = base64.b64encode(wire[key]).decode("ascii")
                size += len(wire[key])
        if "patch" in wire:
            wire["patch"] = {**wire["patch"], "png": base64.b64encode(wire["patch"]["png"]).decode("ascii")}
            size += len(wire["patch"]["png"])
        batch.append(wire)
        if size >= BATCH_BYTES:
            kernel.evaluate("items => rec.add(items)", batch)
            transfer["calls"] += 1
            transfer["sent_bytes"] += size
            batch, size = [], 0
    if batch:
        kernel.evaluate("items => rec.add(items)", batch)
        transfer["calls"] += 1
        transfer["sent_bytes"] += size


def slug(text: str, limit: int = 32) -> str:
    """A file-name part that still says what it is: letters and digits of any script, the rest (emoji, marks, /) as one dash."""
    return re.sub(r"[\W_]+", "-", text).strip("-").lower()[:limit].strip("-") or "x"


def still_stem(shot: int, label: str, viewport: tuple[int, int], number: int, what: str) -> str:
    """``01-top-1280x800-02-save``: shot number and label, viewport, the still's number in the shot (00 = the page as loaded)
    and what is marked, so a name read alone says where it came from (at most 64 characters, PySaiyanWeBoo's name-part limit)."""
    return f"{shot:02d}-{slug(label, 24)}-{viewport[0]}x{viewport[1]}-{number:02d}-{slug(what, 16)}"


def frame_what(frame: dict) -> str:
    return " ".join(m.get("label") or m["selector"] for m in frame["marks"])


def output_names(out: Path, shots: list[dict], *, stills: Path | None = None, stills_prefix: str = "", stills_suffix: str = "",
                 run_details: tuple = (), force: bool = False, now=None) -> tuple[Path, dict]:
    """🏷️ Every name this run writes, decided before the browser starts: ``(gif, {(shot, number): still})``.

    Uses ``btklib.gif_recorder.gif_targets``: ``run_details`` (``timestamp`` / ``git-commit``, in the order
    given) are appended to the GIF's stem and to every still (one time and commit for the whole run), and an existing file is
    refused unless ``force``."""
    from btklib.gif_recorder import gif_targets

    stems = {}
    for index, shot in enumerate(shots, 1):
        frames = [frame_what(step["frame"]) if "frame" in step else "layout"
                  for step in shot["steps"] if "frame" in step or "layout" in step]
        for number, what in enumerate(["page", *frames]):
            stems[(index, number)] = still_stem(index, shot["label"], shot["viewport"], number, what)
    now = now or datetime.datetime.now(datetime.timezone.utc)                # one time for the GIF and every still
    gif = gif_targets(out.parent, [out.stem], run_details=run_details, force=force, now=now, ext=out.suffix or ".gif")[out.stem]
    if stills is None:
        return gif, {}
    named = gif_targets(stills, list(stems.values()), prefix=stills_prefix, suffix=stills_suffix, run_details=run_details,
                        force=force, now=now, ext=".png")
    return gif, {key: named[stem] for key, stem in stems.items()}


def seal_stills(directory: Path, written: list[dict], engine: str, sha: str | None, *, ok: bool) -> dict:
    """📸 The stills as a capture bundle ``btk.py check-capture-evidence`` reads: ``evidence-<engine>.json`` next to them, ``project`` = the
    engine, ``stage`` complete only when every shot passed and ``sha`` (``--sha``) is a full commit; then checked here by that validator.

    ``python -S btk.py check-capture-evidence DIR --pattern 'evidence-*.json' --expect chromium --captures A.png,B.png --sha SHA``"""
    kit = btk
    name = f"evidence-{engine}.json"
    target = directory / name
    target.unlink(missing_ok=True)                                     # an old complete receipt must not cover this run
    directory.mkdir(parents=True, exist_ok=True)
    captures = [{key: still[key] for key in ("file", "bytes", "sha256", "width", "height")} for still in written]
    full = isinstance(sha, str) and re.fullmatch(r"[0-9a-f]{40}", sha) is not None
    receipt = {"stage": "complete" if ok and full and captures else "failed", "project": engine, "sha": sha,
               "generator": "BrowserTestKit evidence_gif --stills", "captures": captures}
    if not full:
        receipt["error"] = "--sha is not a full lowercase commit: the stills are not a checkable bundle"
    elif not ok:
        receipt["error"] = "a shot failed: failed bundles cannot cover success"
    target.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if receipt["stage"] == "complete":
        passed, _, problems = kit.check_capture_evidence(directory, name, [engine], [c["file"] for c in captures], sha)
        if not passed:                                                 # never leave a complete receipt the validator rejects
            receipt.update(stage="failed", error="; ".join(problems))
            target.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"receipt": name, "stage": receipt["stage"], **({"error": receipt["error"]} if "error" in receipt else {})}


def static_frames(shots: list[dict]) -> int:
    """Frames every shot needs whatever happens: the page, each step, each zoom's steps (⏺ frames come out of the rest)."""
    return sum(1 + sum(next(iter(s.values()))["steps"] if "zoom" in s else 1 for s in shot["steps"]) for shot in shots)


def check_canvas(width: int, height: int) -> None:
    """Validate the GIF canvas (including its caption) without changing the test viewport."""
    if (type(width) is not int or type(height) is not int or width <= 0 or height <= 0
            or width % 8 or height % 8 or width > 65535 or height + CAPTION > 65535):
        raise ValueError("--width/--height must be positive multiples of 8; GIF dimensions including the caption must be <= 65535")


def record(out: Path, shots: list[dict], *, serve_dir: Path | None = None, width: int = 720, height: int = 480,
           sha: str | None = None, plan: list | None = None, maps: list[tuple[str, Path]] | None = None,
           browser_name: str = "chromium", colors: int = 255, max_bytes: int | None = None, max_frames: int = 300,
           last_hold: int = 2000, stills: Path | None = None, stills_prefix: str = "", stills_suffix: str = "",
           executable: str = "auto", still_paths: dict | None = None, show_input_hud: bool = False, mark_actions: bool = True) -> dict:
    """Run every shot in ``browser_name``, write ``out`` (GIF) and ``out.with_suffix('.json')`` (receipt); returns the receipt.

    📸 ``stills``: also write the page as loaded, every 🔲 frame and each layout checkpoint as a PNG there (``still_paths`` from
    output_names; computed here when not given), sealed as a
    capture bundle (seal_stills) that ``btk.py check-capture-evidence`` validates.
    🪶 Without PySaiyanWeBoo (a nano environment) only the stills and the receipt are written, and ``stills`` is required.
    🧭 ``executable``: ``auto`` launches Playwright's build, or one already on disk when that revision is missing (btk.find_browser);
    ``bundled`` only Playwright's; a path that browser."""
    check_canvas(width, height)
    needs_pointer = any("pointer" in step for shot in shots for step in shot["steps"])
    try:
        import pswlib.gif as giflib
        from pswlib.shared import installed_commit
    except ImportError as exc:
        if needs_pointer:
            raise RuntimeError(PSWB_HINT + "; pointer steps need its GIF encoder") from exc
        if stills is None:
            raise RuntimeError(PSWB_HINT + "; without it, --stills DIR records PNG stills only") from exc
        if any("overlay" in step for shot in shots for step in shot["steps"]):
            raise RuntimeError(PSWB_HINT + "; the 🎬 overlay steps show its capture overlay") from exc
        giflib = None
    from playwright.sync_api import sync_playwright
    if browser_name not in ENGINES:
        raise ValueError(f"--browser must be one of {', '.join(ENGINES)}")
    written: list[dict] = []
    if stills is not None and still_paths is None:
        out, still_paths = output_names(out, shots, stills=stills, stills_prefix=stills_prefix, stills_suffix=stills_suffix, force=True)
    results = []
    transfer = {"screenshots": 0, "png_bytes": 0, "identical": 0, "patches": 0, "calls": 0, "sent_bytes": 0, "gif_bytes": 0}
    budget = [max(0, max_frames - static_frames(shots))]               # frames ⏺ steps may still take
    last = [b""]
    started = time.monotonic()
    with btk.serve_static(serve_dir) as origin, sync_playwright() as pw:
        engine = getattr(pw, browser_name)
        if executable == "auto":
            found = btk.find_browser(browser_name, engine.executable_path)
            if found["source"] == "missing":                               # ⬇️ a first run: Playwright's own build, once
                print(f"⬇️ playwright install {browser_name}", file=sys.stderr)
                if subprocess.run([sys.executable, "-m", "playwright", "install", browser_name]).returncode:
                    raise RuntimeError(f"playwright install {browser_name} failed; give --executable PATH")
                found = {"source": "installed", "path": None}
        elif executable == "bundled":
            found = {"source": "playwright", "path": None}
        else:
            found = {"source": "given", "path": str(Path(executable))}
        browser = engine.launch(**({"executable_path": found["path"]} if found["path"] else {}))
        try:
            kernel = None
            if giflib is not None:
                kernel = browser.new_context().new_page()                # its own context: no routes, no network
                kernel.set_content(giflib.gif_recorder_document())
                if needs_pointer and not kernel.evaluate("() => typeof window.UiGif?.pointerAsset === 'function'"):
                    raise RuntimeError("pointer steps need a PySaiyanWeBoo version with GIF pointer support (#304)")
                kernel.evaluate("o => { window.rec = new UiGif.Recorder(o); }", {"width": width, "height": height, "caption": CAPTION})
            total = len(shots)
            for index, shot in enumerate(shots, 1):
                w, h = shot["viewport"]
                context = browser.new_context(viewport={"width": w, "height": h}, has_touch=w < 600, is_mobile=w < 600 and browser_name != "firefox")
                page = context.new_page()
                page.set_default_timeout(10000)            # a missing selector fails the shot in 10 s, not Playwright's 30 s
                layouts = []
                pointer_actions = []
                errors: list[str] = []
                external: list[str] = []
                generator = None
                if shot["url"].startswith("/"):
                    context.route(lambda u: not is_local(u), route_handler(maps or [], external))
                page.on("pageerror", lambda exc, errs=errors: errs.append(f"pageerror: {exc}"[:300]))
                page.on("console", lambda msg, errs=errors, ext=external: console_error(msg, errs, ext))
                captures, done = Captures(transfer, last), []
                show = CaptureOverlay(page, sum("overlay" not in step for step in shot["steps"]),
                                      lambda view, url=shot["url"], ext=external: shoot_view(browser, browser_name, view, url, origin, maps or [], ext))
                step = {"wait": 0}

                def keep_still(png: bytes, what: str, shot=index) -> None:
                    if stills is None:
                        return
                    stills.mkdir(parents=True, exist_ok=True)
                    number = sum(1 for x in written if x["shot"] == shot)
                    target = still_paths[(shot, number)]
                    target.write_bytes(png)
                    name = target.name
                    width, height = btk.png_dimensions(png)
                    written.append({"file": name, "shot": shot, "what": what, "bytes": len(png), "sha256": hashlib.sha256(png).hexdigest(),
                                    "width": width, "height": height})

                previous_pointer = None

                def reset_pointer(frame):
                    nonlocal previous_pointer
                    if frame == page.main_frame:
                        previous_pointer = None

                if show_input_hud:
                    page.on("framenavigated", reset_pointer)

                def mount_hud(step_dict: dict, *, group_num: int, note: str = "", ok: bool | None = True,
                              pointer_record: dict | None = None, layout_check: dict | None = None) -> None:
                    nonlocal previous_pointer
                    if not show_input_hud:
                        return
                    hud_state = input_hud.state_from_gif_step(
                        step_dict, index=group_num, total=len(shot["steps"]),
                        note=note, ok=ok, pointer_record=pointer_record, layout_check=layout_check,
                        previous_pointer=previous_pointer,
                    )
                    previous_pointer = pointer_record if ok else None
                    input_hud.mount_observed_hud(page, hud_state)

                def clean_still(what: str, png: bytes) -> None:
                    if stills is None:
                        return
                    if show_input_hud:
                        page.evaluate(input_hud.hud_unmount_js())
                    clean_png = show.clean(page) if show.shown else (page.screenshot() if show_input_hud else png)
                    keep_still(clean_png, what)

                try:
                    response = page.goto(resolve(shot["url"], origin), wait_until="load")
                    if response is not None and response.status >= 400:
                        errors.append(f"http {response.status}")
                    page.wait_for_timeout(600)
                    generator = page_generator(page)
                    keep_still(captures.full(page, w, "", shot["hold"]), "page")
                    show.started = time.monotonic()                    # 🎬 the overlay's clock starts with the loaded page
                    for group, step in enumerate(shot["steps"], 1):
                        if "layout" not in step:                       # layout_evidence preserves its measurement if cleanup fails
                            clear_frame(page)                          # a 🔲 mark shows on its own frame only (unless keep)
                        if "record" in step or "zoom" in step:
                            # The capture happens inside capture_step. Clear prior contact before the first image.
                            mount_hud(step, group_num=group, ok=None)
                            done.append(capture_step(page, step, captures, w, shot["hold"], budget, group + 1000 * index))
                            show.after(step)
                            show.place(page)
                        elif "layout" in step:
                            options = platform_adapter.layout_options(step["layout"])
                            check, note = layout_evidence(page, **options)
                            layouts.append({"step": group, **check})
                            done.append(note)
                            show.after(step)
                            show.place(page)
                            mount_hud(step, group_num=group, note=note, ok=check["ok"], layout_check=check)
                            png = captures.full(page, w, note, shot["hold"], layout=True)
                            clean_still("layout", png)
                        elif "overlay" in step:
                            done.append(show.apply(step["overlay"]))
                            show.place(page)
                            mount_hud(step, group_num=group, note=done[-1])
                            captures.full(page, w, done[-1], shot["hold"])
                        else:
                            extra = {}
                            observed = None
                            if "pointer" in step and "action" in step["pointer"]:
                                note, asset, observed = observe_pointer(page, step["pointer"])
                                pointer_actions.append({"step": group, **observed})
                                if asset is not None:
                                    extra["pointer"] = asset
                            elif "pointer" in step:
                                note, extra["pointer"] = point_at(page, step["pointer"])
                            else:
                                note = run_step(page, step)
                                if mark_actions:
                                    mark_action(page, step)             # 🔲 where the step landed, on its own frame
                            done.append(note)
                            step_ok = not ("pointer" in step and "action" in step["pointer"] and "pointer" not in extra)
                            show.after(step, ok=step_ok)
                            show.place(page)                           # 🧭 off this step's 🔲 labels
                            mount_hud(step, group_num=group, note=note, ok=step_ok, pointer_record=observed)
                            png = captures.full(page, w, note, shot["hold"], **extra)
                            if stills is not None and "frame" in step:  # 📸 only capture a clean still when requested
                                clean_still(frame_what(step["frame"]), png)
                except Exception as exc:  # noqa: BLE001 - the failure is the evidence; keep recording the other shots
                    errors.append(f"{type(exc).__name__}: {exc}".splitlines()[0][:300])
                    with contextlib.suppress(Exception):
                        show.after(step, ok=False)                     # 🎬 a step that did not find its element: missing
                    with contextlib.suppress(Exception):
                        # Keep the browser diagnostic in the receipt, out of the small HUD badge.
                        mount_hud(step, group_num=len(done) + 1, note=type(exc).__name__, ok=False)
                    with contextlib.suppress(Exception):
                        captures.full(page, w, "⛔", shot["hold"])
                finally:
                    allowed = [e for e in errors if any(a in e for a in shot["allow"])]
                    errors = [e for e in errors if e not in allowed]
                    errors.extend(f"layout step {row['step']}: {reason}" for row in layouts for reason in row["failed"])
                    completed = {row["step"] for row in layouts}
                    for number, planned in enumerate(shot["steps"], 1):
                        if "layout" in planned and number not in completed:
                            options = platform_adapter.layout_options(planned["layout"])
                            layouts.append({"step": number, "ok": False, "complete": False, "frames": 0,
                                            "failed": ["not_run"], **options})
                            errors.append(f"layout step {number}: not_run")
                    # Missing input evidence cannot be waived by the page-error allowlist.
                    completed_pointers = {row["step"] for row in pointer_actions}
                    for number, planned in enumerate(shot["steps"], 1):
                        value = planned.get("pointer")
                        if value and "action" in value and number not in completed_pointers:
                            pointer_actions.append({"step": number, "action": value["action"],
                                                    "selector": value["selector"], "events": [], "status": "not_completed"})
                    errors.extend(f"pointer step {row['step']}: {row['status']}"
                                  for row in pointer_actions if row["status"] != "observed")
                    ok = not errors
                    for item in captures.items:
                        note = item.pop("note")
                        if item.pop("layout", False):
                            # Lead with the diagnosis so a long shot label cannot truncate it.
                            item["caption"] = f"{'✅' if ok else '⛔'} {note} · {index}/{total} {shot['label']} · {w}×{h}"
                        else:
                            item["caption"] = f"{'✅' if ok else '⛔'} {index}/{total} {shot['label']} · {w}×{h}" + (f" · {note}" if note else "")
                        item["ok"] = ok
                    if index == total and captures.items:
                        captures.items[-1]["delay"] = max(captures.items[-1]["delay"], last_hold)
                    if captures.items and kernel is not None:
                        send(kernel, captures.items, transfer)
                    context.close()
                results.append({"label": shot["label"], "url": shot["url"], "viewport": f"{w}x{h}", "steps": done,
                                "status": "pass" if ok else "fail", "errors": errors, "allowed": allowed,
                                **({"layout_checks": layouts} if layouts else {}),
                                **({"pointer_actions": pointer_actions} if pointer_actions else {}),
                                "external": sorted(set(external)), "generator": generator,
                                "overlay": {**show.state(), "remounts": show.remounts, "place": show.placed and show.placed["place"],
                                            "clashes": show.clashes} if show.frame is not None else None})   # 🎬 what it showed last
            captured = time.monotonic()
            encoded = None
            if kernel is not None:
                encoded = kernel.evaluate("o => rec.encodeBase64(o)", {"colors": colors, "maxBytes": max_bytes or 0,
                                                                         "comment": f"BrowserTestKit evidence_gif {sha or ''}".strip()})
            version = browser.version
        finally:
            browser.close()
    out.parent.mkdir(parents=True, exist_ok=True)
    if encoded is not None:
        data = base64.b64decode(encoded["gif"])
        transfer["gif_bytes"] = len(data)
        report = encoded["report"]
        report["capture_s"] = round(captured - started, 1)
        out.write_bytes(data)
        gif = {"gif": out.name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(), "frames": report["frames"]}
        encoder = {"module": "PySaiyanWeBoo gif.js", "web_ui": installed_commit() or "checkout", **report}   # "web_ui": the key fleet records read
    else:                                                              # 🪶 no PySaiyanWeBoo: the stills are the evidence
        gif = {"gif": None, "bytes": 0, "sha256": None, "frames": 0}
        encoder = {"module": None, "skipped": "PySaiyanWeBoo is not installed: stills only",
                   "colors": 0, "overBudget": False, "capture_s": round(captured - started, 1)}
    bundle = seal_stills(stills, written, browser_name, sha, ok=all(r["status"] == "pass" for r in results)) if stills is not None else None
    receipt = {"schema": SCHEMA, **gif, "canvas": f"{width}x{height + CAPTION}", "browser": f"{browser_name} {version}",
               "executable": found, "recorded": datetime.date.today().isoformat(), "commit": sha,
               "stills": {"dir": str(stills) if stills is not None else None, "files": written, **(bundle or {})},
               "encoder": encoder,
               "limits": {"colors": colors, "max_bytes": max_bytes, "max_frames": max_frames, "last_hold_ms": last_hold},
               "transfer": transfer, "mapped": [prefix for prefix, _ in maps or []],
               "summary": {"pass": sum(r["status"] == "pass" for r in results), "fail": sum(r["status"] == "fail" for r in results)},
               "shots": results, "plan": plan if plan is not None else []}
    out.with_suffix(".json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return receipt


def link(module: str, root: Path | str = ".") -> str:
    """⬇️ What uv fetches for ``module``: cli_args.github_links' ``git`` link of ``<owner>/<module>`` (GitHub ignores case) for the
    first owner — where this kit was installed from, its checkout's origin, the recorded repository's — that has such a
    repository (cli_args.ls_remote), else ``module`` itself (PyPI)."""
    owners = []
    with contextlib.suppress(Exception):
        source = json.loads(importlib.metadata.distribution("browsertestkit").read_text("direct_url.json"))["url"]
        owners += re.findall(r"github\.com[/:]([^/]+)/", source)
    owners += [found.partition("/")[0] for found in (cli_args.remote_repository(PACKAGE), cli_args.remote_repository(root)) if found]
    for owner in dict.fromkeys(owners):
        if cli_args.ls_remote(f"{owner}/{module}"):
            return cli_args.github_links(f"{owner}/{module}")["git"]
    return module


def fetch_command(args: argparse.Namespace, argv: list[str]) -> list[str] | None:
    """⬇️ The uv command that runs this again with NEEDS added, when a GIF needs one that is missing; None when nothing is
    (🪶 --stills needs only Playwright), uv is absent, or this run is already that one (``-X btk-fetched``)."""
    missing = []
    for module in NEEDS:
        try:
            found = importlib.util.find_spec(module)
        except ValueError:                                               # sys.modules[module] is None
            found = None
        if found is None:
            missing.append(module)
    if not missing or (args.stills and missing == ["pysaiyanweboo"]) or "btk-fetched" in sys._xoptions or not shutil.which("uv"):
        return None
    return ["uv", "run", "--no-project", *(part for module in NEEDS for part in ("--with", link(module))),
            "python", "-X", "btk-fetched", "-c",
            "import sys; sys.path.insert(0, sys.argv.pop(1)); from btklib.evidence_gif import main; raise SystemExit(main())",
            str(PACKAGE.parent), *argv]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter,
                                     epilog=__doc__.split("\n\n", 1)[1])
    parser.suggest_on_error = True  # 🤔 argparse 3.14+: "maybe you meant" for --browser; older Pythons ignore it
    parser.add_argument("out", type=Path, help="GIF to write; the receipt goes next to it as .json")
    parser.add_argument("--shot", action="append", default=[], metavar="LABEL|URL|WxH", help="one shot (repeatable)")
    parser.add_argument("--plan", type=Path, help="📜 TOON or JSON list of shots (with steps); a receipt is one. 🧾 Without --shot/--plan: <out>.json's plan")
    parser.add_argument("--serve", type=Path, metavar="DIR", help="serve DIR on 127.0.0.1 for URLs starting with /")
    parser.add_argument("--guide", nargs="?", const="", metavar="PAGE",
                        help="📘 build and serve the guide the Pages workflow publishes (PAGE: its spec when not the workflow's); no plan: a tour of its tabs")
    parser.add_argument("--map", action="append", default=[], metavar="PREFIX=DIR",
                        help="answer URLs under PREFIX from DIR (a pinned CDN asset served locally; repeatable)")
    parser.add_argument("--width", type=int, default=720, help="canvas width in px (default 720)")
    parser.add_argument("--height", type=int, default=480, help="canvas height in px below the caption (default 480)")
    parser.add_argument("--sha", help="tested commit, recorded in the receipt")
    parser.add_argument("--browser", choices=ENGINES, default="chromium", help="engine that takes the screenshots and encodes (default chromium)")
    parser.add_argument("--colors", type=int, default=255, help="palette size, 2-255 (default 255)")
    parser.add_argument("--max-bytes", help="GIF size budget such as 800K or 2M: fewer colours, then fewer ⏺ frames")
    parser.add_argument("--max-frames", type=int, default=300, help="frame cap; ⏺ record steps get what the other frames leave (default 300)")
    parser.add_argument("--hold", type=int, default=1200, help="ms each frame stays (default 1200; a shot's \"hold\" wins)")
    parser.add_argument("--stills", type=Path, metavar="DIR", help="📸 also write the page, every 🔲 frame and layout checkpoint as PNG here "
                        "(the only output when PySaiyanWeBoo is not installed)")
    parser.add_argument("--stills-prefix", default="", help="📸 text before every still's name, e.g. a run or a repository")
    parser.add_argument("--stills-suffix", default="", help="📸 text after every still's name, before .png, e.g. -dark")
    parser.add_argument("--timestamp", action="append_const", const="timestamp", dest="run_details", default=[],
                        help="🏷️ add when this run started (UTC, -20261113T021500Z) to the GIF's and every still's name, so each run keeps its files")
    parser.add_argument("--git-commit", action="append_const", const="git-commit", dest="run_details",
                        help="🏷️ add the current directory's git commit (-288cbed, -288cbed-dirty); run details follow the order given")
    parser.add_argument("--force", action="store_true", help="🏷️ replace an existing GIF or still (otherwise refused, as PySaiyanWeBoo's recorder does)")
    parser.add_argument("--executable", default="auto", metavar="auto|bundled|PATH",
                        help="🧭 auto (default): Playwright's browser, or one already on disk when its revision is missing; "
                             "bundled: Playwright's only; PATH: that browser")
    parser.add_argument("--last-hold", type=int, default=2000, help="ms the last frame stays before the loop restarts (default 2000)")
    parser.add_argument("--no-mark-actions", action="store_true", help="🔲 do not mark the target of each click / fill / select on its frame")
    parser.add_argument("--input-hud", action="store_true", help="⌨️ mount the test-only input & state HUD on each shot step")
    args = parser.parse_args(argv)
    if argv is None and (command := fetch_command(args, sys.argv[1:])):     # ⬇️ a shell run: fetch what is missing, once
        print("⬇️ " + " · ".join(command[4:4 + 2 * len(NEEDS):2]), file=sys.stderr)
        return subprocess.run(command).returncode
    with contextlib.ExitStack() as stack:
        return _run(parser, args, stack)


def _run(parser: argparse.ArgumentParser, args: argparse.Namespace, stack: contextlib.ExitStack) -> int:
    try:
        raw = [parse_shot(s) for s in args.shot]
        if args.plan:
            loaded = parse_json_or_toon(args.plan.read_text(encoding="utf-8"))
            raw += loaded["plan"] if isinstance(loaded, dict) else loaded     # a receipt is also a plan
        tour = None
        if args.guide is not None:
            if args.serve is not None:
                raise ValueError("--guide serves the guide it builds: drop --serve")
            args.serve, url = stack.enter_context(guide(args.guide))
            tour = guide_tour((args.serve / url.lstrip("/")).read_text(encoding="utf-8"), url)
        last = args.out.with_suffix(".json")
        if not raw and last.is_file():                                    # 🧾 the last receipt is the recipe
            loaded = json.loads(last.read_text(encoding="utf-8"))
            raw = (loaded.get("plan") if isinstance(loaded, dict) else loaded) or []
            print(f"🧾 {last} × {len(raw)}")
        shots = check_plan(raw or tour or [], hold=args.hold)
        raw = raw or tour
        maps = [parse_map(m) for m in args.map]
        max_bytes = parse_bytes(args.max_bytes)
        check_canvas(args.width, args.height)
        if args.serve is not None and not args.serve.is_dir():
            raise ValueError(f"--serve is not a directory: {args.serve}")
        if not 2 <= args.colors <= 255 or args.max_frames < len(shots):
            raise ValueError("--colors 2-255, --max-frames at least one per shot")
        out, still_paths = output_names(args.out, shots, stills=args.stills, stills_prefix=args.stills_prefix, stills_suffix=args.stills_suffix,
                                        run_details=tuple(dict.fromkeys(args.run_details)), force=args.force)
    except (ValueError, OSError, RuntimeError, argparse.ArgumentTypeError) as exc:
        parser.exit(2, f"⛔ {exc}\n")
    try:
        receipt = record(out, shots, serve_dir=args.serve, width=args.width, height=args.height, sha=args.sha, plan=raw, maps=maps,
                         browser_name=args.browser, colors=args.colors, max_bytes=max_bytes, max_frames=args.max_frames, last_hold=args.last_hold,
                         stills=args.stills, stills_prefix=args.stills_prefix, stills_suffix=args.stills_suffix, executable=args.executable,
                         still_paths=still_paths, show_input_hud=args.input_hud, mark_actions=not args.no_mark_actions)
    except RuntimeError as exc:
        parser.exit(2, f"⛔ {exc}\n")
    for shot in receipt["shots"]:
        print(f"{'✅' if shot['status'] == 'pass' else '⛔'} {shot['label']} {shot['viewport']}"
              + (f" 🌐 {len(shot['external'])}" if shot["external"] else "") + "".join(f"\n   ⚠️ {e}" for e in shot["errors"]))
    s, e, x = receipt["summary"], receipt["encoder"], receipt["transfer"]
    if receipt["stills"]["files"]:
        bundle = receipt["stills"]
        print(f"📸 {bundle['dir']} × {len(bundle['files'])} 🧾 {bundle['receipt']} {'✅' if bundle['stage'] == 'complete' else '⚠️'} {bundle['stage']}"
              + (f" ({bundle['error']})" if "error" in bundle else ""))
    if receipt["executable"]["path"]:
        print(f"🧭 {receipt['executable']['source']} {receipt['executable']['path']}")
    if receipt["gif"] is None:
        print(f"🪶 {e['skipped']} ✅ {s['pass']} ⛔ {s['fail']}")
        return 1 if s["fail"] else 0
    print(f"🎞️ {out} 🖼️ {receipt['frames']} 📦 {receipt['bytes'] // 1024} KiB 🎨 {e['colors']} ✅ {s['pass']} ⛔ {s['fail']}"
          + (" ⚠️ over --max-bytes" if e["overBudget"] else ""))
    print(f"🔌 📸 {x['screenshots']} ({x['png_bytes'] // 1024} KiB) ♻️ {x['identical']} ✂️ {x['patches']} 📤 {x['sent_bytes'] // 1024} KiB / {x['calls']} calls 📥 {x['gif_bytes'] // 1024} KiB")
    return 1 if s["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
