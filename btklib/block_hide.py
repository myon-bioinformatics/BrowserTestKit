#!/usr/bin/env python3
"""Temporarily hide HTML blocks on a live page and report remaining geometry.

Hiding is observational: overlaps, duplicate text and covered controls are
recorded with the viewport. A hide/show delta does not decide acceptance.

    python -S -m btklib.block_hide --help
    python -m btklib.block_hide scan fixtures/block_hide.html --size 800x600
    python -m btklib.block_hide open fixtures/block_hide.html --headed --hold

Exit codes: 0 OK; 2 usage or input error.
"""
from __future__ import annotations

import argparse, json, os, subprocess, sys, time
from pathlib import Path

import btk
from btklib.element_overlay import overlay_collisions
from btklib.measure_tools import _launch_flags, _no_sandbox, _null_serve, _page_href, _target_url, _wait_devtools
from btklib.platform_adapter import rectangle_agreement

SCHEMA = "btk-block-hide/1"
PACKAGE = Path(__file__).resolve().parent
OVERLAY_JS = PACKAGE / "block_hide.js"
HIDE_MODES = ("layout", "paint")


def overlay_source() -> str:
    return OVERLAY_JS.read_text(encoding="utf-8")


def _positive_box(box) -> bool:
    return (isinstance(box, dict)
            and all(type(box.get(k)) in (int, float) for k in ("x", "y", "width", "height"))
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
    args = parser.parse_args(argv)
    try:
        width, height = parse_size(args.size)
        if args.command == "scan":
            result = scan_page(args.target, width=width, height=height, mode=args.mode, hide_id=args.hide)
        else:
            hold = args.hold or args.headed
            timeout = args.hold_s if args.hold_s > 0 else (3600 if hold else 30)
            result = open_page(args.target, width=width, height=height, headed=args.headed, hold=hold,
                               timeout_s=timeout, hide_id=args.hide, mode=args.mode)
            if args.out is not None:
                args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except (OSError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
