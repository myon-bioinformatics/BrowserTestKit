#!/usr/bin/env python3
"""Temporarily hide or add HTML tags on a live page and judge the display.

Hide and add are temporary. ``scan`` stays observational: overlaps, duplicate
text and covered controls are recorded with the viewport. ``check`` applies a
declared case — watched selectors, coordinate source, tolerance, overlap slack
and allowed pairs — then restores the page. A ratio alone does not prove
clickability.

    python -S -m btklib.block_hide --help
    python -m btklib.block_hide scan fixtures/block_hide.html --size 800x600
    python -m btklib.block_hide open fixtures/block_hide.html --headed --hold
    python -m btklib.block_hide check fixtures/block_hide.html --hide '#cover' --watch '#save'

Exit codes: 0 OK or check passed; 1 check failed; 2 usage or input error.
"""
from __future__ import annotations

import argparse, json, math, os, re, subprocess, sys, time
from pathlib import Path

import btk
from btklib.element_overlay import overlay_collisions
from btklib.measure_tools import _launch_flags, _no_sandbox, _null_serve, _page_href, _target_url, _wait_devtools
from btklib.platform_adapter import rectangle_agreement

SCHEMA = "btk-block-hide/1"
PACKAGE = Path(__file__).resolve().parent
OVERLAY_JS = PACKAGE / "block_hide.js"
HIDE_MODES = ("layout", "paint")
TAG_NAME = re.compile(r"^[a-z][a-z0-9-]{0,31}$")
DEFAULT_TOLERANCE = 0.5
DEFAULT_SLACK = 0.5


def overlay_source() -> str:
    return OVERLAY_JS.read_text(encoding="utf-8")


def _positive_box(box) -> bool:
    return (isinstance(box, dict)
            and all(type(box.get(k)) in (int, float) and math.isfinite(box[k]) for k in ("x", "y", "width", "height"))
            and box["width"] > 0 and box["height"] > 0)


def annotate(observation: dict, *, slack: float = 0.5) -> dict:
    """Add overlap, duplicate-text and covered-control findings to a page observation."""
    if slack < 0:
        raise ValueError("slack must be nonnegative")
    blocks = observation.get("blocks") or []
    visible = []
    skipped = []
    for block in blocks:
        box = block.get("box")
        if block.get("visible") and _positive_box(box):
            visible.append(block)
        elif not block.get("hidden"):
            skipped.append({"id": block.get("id"), "reason": "missing_or_zero_area"})
    pairs = []
    contained = []
    parent_of = {block["id"]: block.get("parent") for block in blocks}

    def related(a, b):
        walk = a
        while walk:
            if walk == b:
                return True
            walk = parent_of.get(walk)
        walk = b
        while walk:
            if walk == a:
                return True
            walk = parent_of.get(walk)
        return False

    for i, first in enumerate(visible):
        for second in visible[i + 1:]:
            if related(first["id"], second["id"]):
                contained.append({"ids": [first["id"], second["id"]], "labels": [first.get("label"), second.get("label")]})
                continue
            agreement = rectangle_agreement(first["box"], second["box"])
            inter_w = min(first["box"]["x"] + first["box"]["width"], second["box"]["x"] + second["box"]["width"]) - max(first["box"]["x"], second["box"]["x"])
            inter_h = min(first["box"]["y"] + first["box"]["height"], second["box"]["y"] + second["box"]["height"]) - max(first["box"]["y"], second["box"]["y"])
            if inter_w > slack and inter_h > slack:
                pairs.append({
                    "ids": [first["id"], second["id"]],
                    "labels": [first.get("label"), second.get("label")],
                    "iou": agreement["iou"],
                    "first_coverage": agreement["reference_coverage"],
                    "second_coverage": agreement["candidate_coverage"],
                    "overlap": {"x": max(first["box"]["x"], second["box"]["x"]),
                                "y": max(first["box"]["y"], second["box"]["y"]),
                                "width": inter_w, "height": inter_h},
                })
    texts = {}
    for block in visible:
        text = " ".join((block.get("text") or "").split())
        if len(text) >= 4:
            texts.setdefault(text, []).append(block["id"])
    duplicates = [{"text": text, "ids": ids} for text, ids in texts.items() if len(ids) > 1]
    covered = [control for control in observation.get("controls") or [] if not control.get("hit")]
    top = [block for block in visible if not block.get("parent")]
    group = [(block.get("label") or block.get("id") or "?",
              [block["box"]["x"], block["box"]["y"], block["box"]["width"], block["box"]["height"], False])
             for block in top]
    findings, _marks = overlay_collisions([group], slack=slack) if group else ([], [])
    return {**observation, "schema": SCHEMA, "overlaps": pairs, "overlap_findings": findings,
            "contained": contained, "duplicates": duplicates, "covered_controls": covered, "unset_boxes": skipped}


def _session(target: str, *, width: int, height: int, headed: bool, timeout_s: float):
    resolved = btk.resolve_chromium()
    page, root = _target_url(target, None)
    server = btk.serve_static(root) if root is not None else None
    return resolved, page, root, server


def run_page(target: str, action, *, width=800, height=600, headed=False, timeout_s=30.0):
    resolved, page, root, server = _session(target, width=width, height=height, headed=headed, timeout_s=timeout_s)
    with (server or _null_serve()) as base:
        url = _page_href(page, base)
        with btk._chromium_profile() as profile_dir:
            cmd = [resolved["path"], f"--user-data-dir={profile_dir}", *_launch_flags(
                headed=headed, width=width, height=height, no_sandbox=_no_sandbox())]
            cmd.append(url if headed else "about:blank")
            proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    start_new_session=os.name == "posix")
            client = None
            try:
                ws_url = _wait_devtools(profile_dir, proc, timeout_s)
                client = btk._CdpLiteClient(ws_url, timeout_s=timeout_s)
                if not headed:
                    btk._cdp_viewport(client, width, height)
                btk._cdp_navigate(client, url, timeout_s=timeout_s)
                btk._cdp_eval(client, overlay_source())
                return action(client, proc, url, resolved)
            finally:
                if client is not None:
                    client.close()
                btk._stop_chromium(proc)


def observe(client) -> dict:
    return annotate(btk._cdp_eval(client, "window.__btkBlocks.observe()"))


def hide(client, block_id: str, *, mode="layout") -> dict:
    if mode not in HIDE_MODES:
        raise ValueError("mode must be layout or paint")
    btk._cdp_eval(client, f"window.__btkBlocks.setMode({json.dumps(mode)})")
    return annotate(btk._cdp_eval(client, f"window.__btkBlocks.hide({json.dumps(block_id)}, {json.dumps(mode)})"))


def restore(client) -> dict:
    return annotate(btk._cdp_eval(client, "window.__btkBlocks.restoreAll()"))


def hide_selector(client, selector: str, *, mode="layout", all_matches=False) -> dict:
    if mode not in HIDE_MODES:
        raise ValueError("mode must be layout or paint")
    if not isinstance(selector, str) or not selector.strip():
        raise ValueError("selector must be a non-empty string")
    return btk._cdp_eval(
        client,
        "window.__btkBlocks.hideSelector("
        f"{json.dumps(selector)}, {json.dumps(mode)}, {json.dumps(bool(all_matches))})",
    )


def add_tag(client, tag: str, *, parent: str | None = None, text: str | None = None, box: dict | None = None) -> dict:
    if not isinstance(tag, str) or not TAG_NAME.fullmatch(tag):
        raise ValueError("tag must be a lowercase HTML tag name")
    spec = {"tag": tag}
    if parent:
        spec["parent"] = parent
    if text:
        spec["text"] = text
    if box is not None:
        spec["box"] = box
    return btk._cdp_eval(client, f"window.__btkBlocks.addTag({json.dumps(spec)})")


def measure(client, selectors) -> list:
    names = list(selectors)
    if not names or not all(isinstance(item, str) and item.strip() for item in names):
        raise ValueError("measure needs one or more selectors")
    return btk._cdp_eval(client, f"window.__btkBlocks.measure({json.dumps(names)})")


def mark_boxes(client, rows) -> list:
    return btk._cdp_eval(client, f"window.__btkBlocks.markBoxes({json.dumps(list(rows))})")


def parse_box(text: str) -> dict:
    parts = text.split(",")
    if len(parts) != 4:
        raise ValueError("box must be x,y,width,height")
    try:
        values = [float(part) for part in parts]
    except ValueError as exc:
        raise ValueError("box must be x,y,width,height") from exc
    if not all(math.isfinite(value) for value in values) or values[2] <= 0 or values[3] <= 0:
        raise ValueError("box needs finite coordinates and positive width and height")
    return {"x": values[0], "y": values[1], "width": values[2], "height": values[3]}


def parse_expect(text: str) -> tuple[str, dict]:
    if "=" not in text:
        raise ValueError("expect must be SELECTOR=x,y,width,height")
    selector, box = text.rsplit("=", 1)
    selector = selector.strip()
    if not selector:
        raise ValueError("expect must be SELECTOR=x,y,width,height")
    return selector, parse_box(box)


def _finite_tolerance(value: float, name: str) -> float:
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError(f"{name} must be finite and nonnegative")
    return float(value)


def _pair_key(first: str, second: str) -> tuple[str, str]:
    return tuple(sorted((first, second)))


def _intersection(first: dict, second: dict) -> dict:
    x = max(first["x"], second["x"])
    y = max(first["y"], second["y"])
    return {
        "x": x,
        "y": y,
        "width": max(0.0, min(first["x"] + first["width"], second["x"] + second["width"]) - x),
        "height": max(0.0, min(first["y"] + first["height"], second["y"] + second["height"]) - y),
    }


def judge_display(measured, references, *, tolerance=DEFAULT_TOLERANCE, slack=DEFAULT_SLACK,
                  allow_overlap=(), hidden=None, require_visible=(), coordinate_selectors=None) -> dict:
    """Compare measured boxes with declared references and watched-pair overlap.

    ``hidden`` maps a selector hidden by this case to ``layout`` or ``paint``.
    Predicted or expected coordinates are the references. Missing or zero-area
    boxes leave IoU unset and fail. Pass uses max edge delta against tolerance.
    Overlap uses intersection width and height against slack. Edge contact has
    zero area and does not fail. Rows outside ``coordinate_selectors`` stay in
    the overlap check and skip the coordinate comparison.
    """
    tolerance = _finite_tolerance(tolerance, "tolerance")
    slack = _finite_tolerance(slack, "slack")
    hidden = dict(hidden or {})
    allowed = {_pair_key(first, second) for first, second in allow_overlap}
    by_selector = {}
    for row in measured:
        selector = row.get("selector")
        if not isinstance(selector, str) or not selector or selector in by_selector:
            raise ValueError("measured rows need unique selectors")
        by_selector[selector] = row
    if set(references) - set(by_selector):
        raise ValueError("every reference selector must be measured")
    judged = set(by_selector) if coordinate_selectors is None else set(coordinate_selectors)
    if judged - set(by_selector):
        raise ValueError("every coordinate selector must be measured")
    comparisons = []
    failures = []
    for selector, row in by_selector.items():
        if selector not in judged:
            continue
        reference = references.get(selector)
        agreement = rectangle_agreement(reference, row.get("box"))
        mode = hidden.get(selector)
        item = {
            "selector": selector,
            "source": "hidden" if mode else ("reference" if selector in references else "missing"),
            "reference": reference,
            "measured": row.get("box"),
            "present": bool(row.get("present")),
            "visible": bool(row.get("visible")),
            "iou": agreement["iou"],
            "reference_coverage": agreement["reference_coverage"],
            "candidate_coverage": agreement["candidate_coverage"],
            "max_edge_delta": agreement["max_edge_delta"],
            "status": agreement["status"],
        }
        if mode == "layout":
            item["source"] = "hidden-layout"
            item["iou"] = None
            item["reference_coverage"] = None
            item["candidate_coverage"] = None
            item["max_edge_delta"] = None
            item["status"] = "unobserved"
            if row.get("visible") or _positive_box(row.get("box")):
                failures.append({"selector": selector, "reason": "hidden_layout_still_boxed"})
        elif mode == "paint":
            item["source"] = "hidden-paint"
            if row.get("visible"):
                failures.append({"selector": selector, "reason": "hidden_paint_still_visible"})
            elif agreement["status"] != "observed":
                item["iou"] = None
                item["reference_coverage"] = None
                item["candidate_coverage"] = None
                item["max_edge_delta"] = None
                failures.append({"selector": selector, "reason": "missing_or_zero_area"})
            elif agreement["max_edge_delta"] > tolerance:
                failures.append({"selector": selector, "reason": "coordinate_mismatch",
                                 "max_edge_delta": agreement["max_edge_delta"], "tolerance": tolerance})
        else:
            if not row.get("present") or agreement["status"] != "observed":
                item["iou"] = None
                item["reference_coverage"] = None
                item["candidate_coverage"] = None
                item["max_edge_delta"] = None
                item["status"] = "unobserved"
                failures.append({"selector": selector, "reason": "missing_or_zero_area"})
            elif agreement["max_edge_delta"] > tolerance:
                failures.append({"selector": selector, "reason": "coordinate_mismatch",
                                 "max_edge_delta": agreement["max_edge_delta"], "tolerance": tolerance})
            if selector in require_visible and not row.get("visible"):
                failures.append({"selector": selector, "reason": "not_visible"})
        comparisons.append(item)
    overlaps = []
    visible_rows = [row for row in measured
                    if row.get("selector") not in hidden and row.get("visible") and _positive_box(row.get("box"))]
    for index, first in enumerate(visible_rows):
        for second in visible_rows[index + 1:]:
            overlap = _intersection(first["box"], second["box"])
            if overlap["width"] > slack and overlap["height"] > slack:
                agreement = rectangle_agreement(first["box"], second["box"])
                pair = {
                    "selectors": [first["selector"], second["selector"]],
                    "iou": agreement["iou"],
                    "first_coverage": agreement["reference_coverage"],
                    "second_coverage": agreement["candidate_coverage"],
                    "overlap": overlap,
                    "allowed": _pair_key(first["selector"], second["selector"]) in allowed,
                }
                overlaps.append(pair)
                if not pair["allowed"]:
                    failures.append({"selectors": pair["selectors"], "reason": "overlap",
                                     "overlap": overlap, "slack": slack})
    return {
        "ok": not failures,
        "tolerance": tolerance,
        "slack": slack,
        "comparisons": comparisons,
        "overlaps": overlaps,
        "failures": failures,
    }


def scan_page(target: str, *, width=800, height=600, mode="layout", hide_id: str | None = None,
              timeout_s=30.0) -> dict:
    if mode not in HIDE_MODES:
        raise ValueError("mode must be layout or paint")

    def action(client, proc, url, resolved):
        baseline = observe(client)
        ids = [hide_id] if hide_id else [block["id"] for block in baseline["blocks"]]
        trials = []
        for block_id in ids:
            hidden = hide(client, block_id, mode=mode)
            restored = restore(client)
            trials.append({
                "id": block_id,
                "hidden": hidden,
                "restored_hidden": restored["hidden"],
                "overlaps_removed": [pair for pair in baseline["overlaps"]
                                     if pair not in hidden["overlaps"]],
                "controls_freed": [control["id"] for control in baseline["covered_controls"]
                                   if control["id"] not in {item["id"] for item in hidden["covered_controls"]}],
            })
        return {"schema": SCHEMA, "url": url, "mode": mode, "chromium": resolved,
                "viewport": baseline["viewport"], "baseline": baseline, "trials": trials}

    return run_page(target, action, width=width, height=height, headed=False, timeout_s=timeout_s)


def open_page(target: str, *, width=800, height=600, headed=False, hold=False, timeout_s=30.0,
              hide_id: str | None = None, mode="layout") -> dict:
    def action(client, proc, url, resolved):
        if hide_id:
            hide(client, hide_id, mode=mode)
        if hold:
            deadline = time.monotonic() + timeout_s if timeout_s else None
            last = observe(client)
            while proc.poll() is None:
                last = observe(client)
                if deadline is not None and time.monotonic() > deadline:
                    break
                time.sleep(0.2)
            snapshot = last
        else:
            snapshot = observe(client)
        snapshot["url"] = url
        snapshot["chromium"] = resolved
        return snapshot

    return run_page(target, action, width=width, height=height, headed=headed, timeout_s=timeout_s)


def _normalize_hides(hide, hide_all, hide_tag):
    hides = []
    for selector in hide or ():
        if not isinstance(selector, str) or not selector.strip():
            raise ValueError("hide selector must be a non-empty string")
        hides.append({"selector": selector.strip(), "all": False})
    for selector in hide_all or ():
        if not isinstance(selector, str) or not selector.strip():
            raise ValueError("hide-all selector must be a non-empty string")
        hides.append({"selector": selector.strip(), "all": True})
    for tag in hide_tag or ():
        if not isinstance(tag, str) or not TAG_NAME.fullmatch(tag):
            raise ValueError("hide-tag must be a lowercase HTML tag name")
        hides.append({"selector": tag, "all": True, "tag": tag})
    return hides


def _normalize_adds(add, add_parent, add_text, add_box):
    tags = list(add or ())
    texts = list(add_text or ())
    boxes = list(add_box or ())
    if texts and len(texts) != len(tags):
        raise ValueError("add-text count must match add count")
    if boxes and len(boxes) != len(tags):
        raise ValueError("add-box count must match add count")
    if add_parent is not None and (not isinstance(add_parent, str) or not add_parent.strip()):
        raise ValueError("add-parent must be a non-empty selector")
    adds = []
    for index, tag in enumerate(tags):
        if not isinstance(tag, str) or not TAG_NAME.fullmatch(tag):
            raise ValueError("add tag must be a lowercase HTML tag name")
        item = {"tag": tag, "parent": add_parent.strip() if add_parent else None}
        if texts:
            item["text"] = texts[index]
        if boxes:
            item["box"] = boxes[index] if isinstance(boxes[index], dict) else parse_box(boxes[index])
        adds.append(item)
    return adds


def check_page(target: str, *, width=800, height=600, mode="layout", hide=(), hide_all=(), hide_tag=(),
               add=(), add_parent=None, add_text=(), add_box=(), watch=(), expect=None,
               tolerance=DEFAULT_TOLERANCE, slack=DEFAULT_SLACK, allow_overlap=(),
               headed=False, timeout_s=30.0) -> dict:
    """Hide or add tags, judge watched boxes, draw overlay marks, then restore."""
    if mode not in HIDE_MODES:
        raise ValueError("mode must be layout or paint")
    tolerance = _finite_tolerance(tolerance, "tolerance")
    slack = _finite_tolerance(slack, "slack")
    hides = _normalize_hides(hide, hide_all, hide_tag)
    adds = _normalize_adds(add, add_parent, add_text, add_box)
    if not hides and not adds:
        raise ValueError("check needs at least one hide or add")
    expects = dict(expect or {})
    for selector, box in expects.items():
        if not isinstance(selector, str) or not selector.strip() or not _positive_box(box):
            raise ValueError("expect boxes need a selector and a positive finite box")
    watches = []
    for selector in list(watch or ()) + list(expects):
        if not isinstance(selector, str) or not selector.strip():
            raise ValueError("watch selector must be a non-empty string")
        if selector.strip() not in watches:
            watches.append(selector.strip())
    allowed = []
    for pair in allow_overlap or ():
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise ValueError("allow-overlap needs two selectors")
        first, second = pair
        if not all(isinstance(item, str) and item.strip() for item in (first, second)) or first.strip() == second.strip():
            raise ValueError("allow-overlap needs two distinct selectors")
        allowed.append((first.strip(), second.strip()))

    def action(client, proc, url, resolved):
        coordinate_selectors = watches[:]
        baseline_selectors = coordinate_selectors[:]
        for item in hides:
            if item["selector"] not in baseline_selectors:
                baseline_selectors.append(item["selector"])
            if item["selector"] not in coordinate_selectors:
                coordinate_selectors.append(item["selector"])
        if not baseline_selectors and not adds:
            raise ValueError("check needs a watched selector")
        baseline = measure(client, baseline_selectors) if baseline_selectors else []
        hidden = {}
        mutations = []
        declared = dict(expects)
        for item in hides:
            result = hide_selector(client, item["selector"], mode=mode, all_matches=item["all"])
            mutations.append({"action": "hide", "selector": item["selector"], "all": item["all"],
                              "mode": mode, "ids": result["ids"]})
            hidden[item["selector"]] = mode
        added_selectors = []
        for item in adds:
            result = add_tag(client, item["tag"], parent=item.get("parent"), text=item.get("text"), box=item.get("box"))
            added_selectors.append(result["selector"])
            mutations.append({"action": "add", "tag": item["tag"], "parent": item.get("parent"),
                              "text": item.get("text"), "box": item.get("box"), "selector": result["selector"]})
            if item.get("box") and result["selector"] not in declared:
                declared[result["selector"]] = item["box"]
            if result["selector"] in declared and result["selector"] not in coordinate_selectors:
                coordinate_selectors.append(result["selector"])
        measured_selectors = []
        for selector in coordinate_selectors + added_selectors:
            if selector not in measured_selectors:
                measured_selectors.append(selector)
        if not measured_selectors:
            raise ValueError("check needs a watched selector")
        known = set(measured_selectors)
        for first, second in allowed:
            if first not in known or second not in known:
                raise ValueError("allow-overlap selectors must be watched, hidden, added or expected")
        measured = measure(client, measured_selectors)
        baseline_by = {row["selector"]: row for row in baseline}
        references = {}
        sources = set()
        for selector in coordinate_selectors:
            if selector in declared:
                references[selector] = declared[selector]
                if hidden.get(selector) != "layout":
                    sources.add("expected")
            elif selector in baseline_by and _positive_box(baseline_by[selector].get("box")):
                references[selector] = baseline_by[selector]["box"]
                if hidden.get(selector) != "layout":
                    sources.add("predicted")
        require_visible = [row["selector"] for row in baseline
                           if row.get("visible") and row["selector"] in coordinate_selectors
                           and row["selector"] not in hidden]
        judgment = judge_display(
            measured,
            references,
            tolerance=tolerance,
            slack=slack,
            allow_overlap=allowed,
            hidden=hidden,
            require_visible=require_visible,
            coordinate_selectors=coordinate_selectors,
        )
        for row in measured:
            if row["selector"] in added_selectors and row["selector"] not in declared:
                sources.add("added")
                if not row.get("present") or not _positive_box(row.get("box")):
                    judgment["failures"].append({"selector": row["selector"], "reason": "missing_or_zero_area",
                                                 "iou": None, "max_edge_delta": None})
                elif not row.get("visible"):
                    judgment["failures"].append({"selector": row["selector"], "reason": "not_visible"})
        marks = []
        for item in judgment["comparisons"]:
            if _positive_box(item.get("reference")):
                marks.append({"selector": item["selector"], "kind": "expected", "box": item["reference"]})
            if _positive_box(item.get("measured")):
                marks.append({"selector": item["selector"], "kind": "measured", "box": item["measured"]})
        marked = {item["selector"] for item in marks if item["kind"] == "measured"}
        for row in measured:
            if row["selector"] in added_selectors and row["selector"] not in marked and _positive_box(row.get("box")):
                marks.append({"selector": row["selector"], "kind": "measured", "box": row["box"]})
        mark_boxes(client, marks)
        if headed:
            time.sleep(min(1.5, timeout_s) if timeout_s else 1.5)
        restored_observation = restore(client)
        restore_selectors = [selector for selector in measured_selectors if selector not in added_selectors]
        restored_rows = measure(client, restore_selectors) if restore_selectors else []
        restore_failures = []
        if restored_observation.get("hidden"):
            restore_failures.append({"reason": "hidden_remaining", "ids": restored_observation["hidden"]})
        present_added = measure(client, added_selectors) if added_selectors else []
        for row in present_added:
            if row.get("present"):
                restore_failures.append({"selector": row["selector"], "reason": "added_tag_remaining"})
        restored_by = {row["selector"]: row for row in restored_rows}
        for row in baseline:
            current = restored_by.get(row["selector"])
            agreement = rectangle_agreement(row.get("box"), None if current is None else current.get("box"))
            if row.get("visible"):
                if current is None or not current.get("visible") or agreement["status"] != "observed":
                    restore_failures.append({"selector": row["selector"], "reason": "restore_missing_or_zero_area",
                                             "iou": None, "max_edge_delta": None})
                elif agreement["max_edge_delta"] > tolerance:
                    restore_failures.append({"selector": row["selector"], "reason": "restore_coordinate_mismatch",
                                             "max_edge_delta": agreement["max_edge_delta"], "tolerance": tolerance})
        for item in judgment["comparisons"]:
            if item["selector"] in hidden:
                continue
            item["source"] = "expected" if item["selector"] in declared else "predicted"
        failures = list(judgment["failures"]) + restore_failures
        source = "mixed" if len(sources) > 1 else (next(iter(sources)) if sources else "none")
        return {
            "schema": SCHEMA,
            "command": "check",
            "ok": not failures,
            "url": url,
            "chromium": resolved,
            "viewport": {"width": width, "height": height},
            "mode": mode,
            "tolerance": tolerance,
            "slack": slack,
            "coordinate_source": source,
            "allowed_overlaps": [list(pair) for pair in allowed],
            "mutations": mutations,
            "baseline": baseline,
            "measured": measured,
            "comparisons": judgment["comparisons"],
            "overlaps": judgment["overlaps"],
            "marks": marks,
            "failures": failures,
            "restored": {"ok": not restore_failures, "failures": restore_failures,
                         "hidden": restored_observation.get("hidden")},
        }

    return run_page(target, action, width=width, height=height, headed=headed, timeout_s=timeout_s)


def parse_size(text: str) -> tuple[int, int]:
    raw = text.lower().replace(" ", "")
    if "x" not in raw:
        raise ValueError("size must be WxH")
    width, height = (int(part) for part in raw.split("x", 1))
    if width < 1 or height < 1:
        raise ValueError("size must be positive")
    return width, height


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    scan = sub.add_parser("scan", help="hide each block in turn and record remaining overlaps")
    scan.add_argument("target")
    scan.add_argument("--size", default="800x600")
    scan.add_argument("--mode", choices=HIDE_MODES, default="layout")
    scan.add_argument("--hide", help="hide only this discovered block id")
    opener = sub.add_parser("open", help="inject the block checklist onto the live page")
    opener.add_argument("target")
    opener.add_argument("--size", default="800x600")
    opener.add_argument("--headed", action="store_true")
    opener.add_argument("--hold", action="store_true")
    opener.add_argument("--hold-s", type=float, default=0)
    opener.add_argument("--hide")
    opener.add_argument("--mode", choices=HIDE_MODES, default="layout")
    opener.add_argument("--out", type=Path)
    checker = sub.add_parser("check", help="hide or add tags, then pass or fail the display")
    checker.add_argument("target")
    checker.add_argument("--size", default="800x600")
    checker.add_argument("--mode", choices=HIDE_MODES, default="layout")
    checker.add_argument("--hide", action="append", default=[], help="hide the first match of this selector")
    checker.add_argument("--hide-all", action="append", default=[], help="hide every match of this selector")
    checker.add_argument("--hide-tag", action="append", default=[], help="hide every element of this tag")
    checker.add_argument("--add", action="append", default=[], help="insert one temporary tag")
    checker.add_argument("--add-parent", help="parent selector for added tags; default body")
    checker.add_argument("--add-text", action="append", default=[], help="text for the added tag at the same index")
    checker.add_argument("--add-box", action="append", default=[], help="viewport box x,y,width,height for the added tag")
    checker.add_argument("--watch", action="append", default=[], help="selector whose box is judged")
    checker.add_argument("--expect", action="append", default=[], help="SELECTOR=x,y,width,height")
    checker.add_argument("--tolerance", type=float, default=DEFAULT_TOLERANCE,
                         help="maximum edge delta in CSS pixels; default 0.5")
    checker.add_argument("--slack", type=float, default=DEFAULT_SLACK,
                         help="overlap intersection must exceed this on both axes; default 0.5")
    checker.add_argument("--allow-overlap", nargs=2, action="append", default=[], metavar=("A", "B"),
                         help="allow this watched pair to overlap")
    checker.add_argument("--headed", action="store_true")
    checker.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    try:
        width, height = parse_size(args.size)
        if args.command == "scan":
            result = scan_page(args.target, width=width, height=height, mode=args.mode, hide_id=args.hide)
            code = 0
        elif args.command == "check":
            expects = dict(parse_expect(item) for item in args.expect)
            result = check_page(
                args.target, width=width, height=height, mode=args.mode,
                hide=args.hide, hide_all=args.hide_all, hide_tag=args.hide_tag,
                add=args.add, add_parent=args.add_parent, add_text=args.add_text, add_box=args.add_box,
                watch=args.watch, expect=expects, tolerance=args.tolerance, slack=args.slack,
                allow_overlap=args.allow_overlap, headed=args.headed,
            )
            if args.out is not None:
                args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            code = 0 if result["ok"] else 1
        else:
            hold = args.hold or args.headed
            timeout = args.hold_s if args.hold_s > 0 else (3600 if hold else 30)
            result = open_page(args.target, width=width, height=height, headed=args.headed, hold=hold,
                               timeout_s=timeout, hide_id=args.hide, mode=args.mode)
            if args.out is not None:
                args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            code = 0
        print(json.dumps(result, ensure_ascii=False))
        return code
    except (OSError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
