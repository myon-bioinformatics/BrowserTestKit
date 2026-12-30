"""Playwright E2E audit for the MagSafe interactive simulation (/tools/#simulation, #513).

Runs five scenarios on desktop (1280x800) and mobile (iPhone 13 / 390x844, with
Safari-style absent memory APIs from ``mobile_probe``) profiles:
  1. capture_zone_snap: drag inside capture zone -> release -> converges to snapped.
  2. outside_zone_no_snap: drag outside capture zone -> release -> stays outside.
  3. mobile_drag_hygiene: zero horizontal overflow, no vertical scroll hijack, no label overlap.
  4. reduced_motion_suppressed: prefers-reduced-motion snaps immediately with ripple suppressed.
  5. mount_unmount_no_leak: 3x unmount/mount leaves 0 active rAF, 0 listener delta, 0 errors.

Only ``probe`` needs Playwright; ``judge`` and ``detect_overlaps`` are pure and stdlib-only.
Exit codes: 0 all checks pass, 1 a check fails, 2 input error.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from btklib import mobile_probe

SCHEMA = "btk-magsafe-probe/1"
OVERFLOW_TOLERANCE_PX = 1.0
SCROLL_TOLERANCE_PX = 1.0
OVERLAP_MIN_AREA_PX2 = 1.0
DEFAULT_SNAP_R_EPS_MM = 0.5
DEFAULT_SNAP_THETA_EPS_DEG = 1.5
DESKTOP_VIEWPORT = {"width": 1280, "height": 800}

_LABEL_RECTS_JS = """() => {
  const visible = (el) => {
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== 'hidden'
      && getComputedStyle(el).display !== 'none';
  };
  const round = (v) => Math.round(v * 100) / 100;
  const sel = 'span[data-magsafe-state], .ms-kpi, .ms-param span, .ms-param output, .ms-btn, .ms-sound';
  return [...document.querySelectorAll(sel)].filter(visible).map((el, idx) => {
    const r = el.getBoundingClientRect();
    return {
      id: el.getAttribute('data-magsafe-kpi') || el.getAttribute('data-magsafe-preset')
          || (el.hasAttribute('data-magsafe-state') ? 'state-pill' : `${el.tagName.toLowerCase()}-${idx}`),
      text: (el.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 40),
      left: round(r.left), top: round(r.top), right: round(r.right), bottom: round(r.bottom),
      width: round(r.width), height: round(r.height),
    };
  });
}"""

_OVERFLOW_JS = """() => Math.round(Math.max(0, document.documentElement.scrollWidth - window.innerWidth) * 100) / 100"""


def detect_overlaps(rects: list[dict], *, min_area: float = OVERLAP_MIN_AREA_PX2) -> list[dict]:
    """Return pairs of rectangles with intersection area strictly greater than ``min_area``.

    Edge contact has zero intersection area and is never flagged as an overlap.
    """
    overlaps: list[dict] = []
    for i in range(len(rects)):
        a = rects[i]
        for j in range(i + 1, len(rects)):
            b = rects[j]
            ix = min(float(a["right"]), float(b["right"])) - max(float(a["left"]), float(b["left"]))
            iy = min(float(a["bottom"]), float(b["bottom"])) - max(float(a["top"]), float(b["top"]))
            if ix <= 0.0 or iy <= 0.0:
                continue
            area = ix * iy
            if area > min_area:
                overlaps.append({
                    "a": a.get("id", str(i)),
                    "b": b.get("id", str(j)),
                    "intersection_area_px2": round(area, 2),
                })
    return overlaps


def judge(
    record: dict,
    *,
    snap_r_eps_mm: float = DEFAULT_SNAP_R_EPS_MM,
    snap_theta_eps_deg: float = DEFAULT_SNAP_THETA_EPS_DEG,
) -> list[dict]:
    """Evaluate a ``btk-magsafe-probe/1`` record purely from its measured fields."""
    if record.get("load_error"):
        return [{"name": "load", "ok": False, "detail": record["load_error"]}]

    checks: list[dict] = []

    snap = record.get("capture_snap") or {}
    snap_ok = (
        snap.get("state") == "snapped"
        and isinstance(snap.get("r_mm"), (int, float))
        and snap["r_mm"] <= snap_r_eps_mm
        and isinstance(snap.get("delta_theta_deg"), (int, float))
        and abs(snap["delta_theta_deg"]) <= snap_theta_eps_deg
    )
    checks.append({
        "name": "capture_zone_snap",
        "ok": bool(snap_ok),
        "detail": f"state={snap.get('state')} r_mm={snap.get('r_mm')} theta={snap.get('delta_theta_deg')}",
    })

    outside = record.get("outside_drop") or {}
    outside_ok = outside.get("state") == "outside" and outside.get("auto_snapped") is False
    checks.append({
        "name": "outside_zone_no_snap",
        "ok": bool(outside_ok),
        "detail": f"state={outside.get('state')} auto_snapped={outside.get('auto_snapped')} r_mm={outside.get('r_mm')}",
    })

    hygiene = record.get("hygiene") or {}
    overflow = hygiene.get("overflow_px")
    scroll_delta = hygiene.get("scroll_delta_y")
    overlaps = hygiene.get("label_overlaps") or []
    hygiene_ok = (
        isinstance(overflow, (int, float)) and overflow <= OVERFLOW_TOLERANCE_PX
        and isinstance(scroll_delta, (int, float)) and abs(scroll_delta) <= SCROLL_TOLERANCE_PX
        and len(overlaps) == 0
    )
    checks.append({
        "name": "mobile_drag_hygiene",
        "ok": bool(hygiene_ok),
        "detail": f"overflow_px={overflow} scroll_delta_y={scroll_delta} overlaps={len(overlaps)}",
    })

    reduced = record.get("reduced_motion") or {}
    raf_frames = reduced.get("raf_frames")
    reduced_ok = (
        reduced.get("state") == "snapped"
        and reduced.get("ripple_suppressed") is True
        and isinstance(raf_frames, int) and raf_frames <= 2
    )
    checks.append({
        "name": "reduced_motion_suppressed",
        "ok": bool(reduced_ok),
        "detail": (
            f"state={reduced.get('state')} ripple_suppressed={reduced.get('ripple_suppressed')} "
            f"raf_frames={raf_frames}"
        ),
    })

    lifecycle = record.get("lifecycle") or {}
    console_errors = lifecycle.get("console_errors") or []
    page_errors = lifecycle.get("page_errors") or []
    lifecycle_ok = (
        isinstance(lifecycle.get("cycles"), int) and lifecycle["cycles"] >= 3
        and lifecycle.get("active_raf_after") == 0
        and lifecycle.get("listener_delta") == 0
        and len(console_errors) == 0
        and len(page_errors) == 0
    )
    checks.append({
        "name": "mount_unmount_no_leak",
        "ok": bool(lifecycle_ok),
        "detail": (
            f"cycles={lifecycle.get('cycles')} active_raf_after={lifecycle.get('active_raf_after')} "
            f"listener_delta={lifecycle.get('listener_delta')} "
            f"console_errors={len(console_errors)} page_errors={len(page_errors)}"
        ),
    })

    return checks


def _drag_to_stage_mm(page, root_id: str, dx_mm: float, dy_mm: float) -> float:
    """Drag on the MagSafe stage from its center to (dx_mm, dy_mm) and return |scrollY delta|."""
    stage = page.locator(f"#{root_id} [data-sim-stage]").first
    stage.scroll_into_view_if_needed()
    box = stage.bounding_box()
    if not box or box["width"] <= 0 or box["height"] <= 0:
        raise RuntimeError("MagSafe stage bounding box is missing or zero-sized")
    cx = box["x"] + box["width"] / 2.0
    cy = box["y"] + box["height"] / 2.0
    # viewBox is -42..42 (width 84 mm); positive y_mm points upward in stage coords.
    tx = cx + (dx_mm / 84.0) * box["width"]
    ty = cy - (dy_mm / 84.0) * box["height"]
    scroll_before = page.evaluate("() => window.scrollY")
    page.mouse.move(cx, cy)
    page.mouse.down()
    page.mouse.move(tx, ty, steps=6)
    page.mouse.up()
    scroll_after = page.evaluate("() => window.scrollY")
    return round(float(scroll_after - scroll_before), 2)


def _new_context(browser, playwright, profile: str):
    if profile == "mobile":
        device = playwright.devices[mobile_probe.DEVICE]
        context = browser.new_context(**device)
        context.add_init_script(mobile_probe.MEMORY_ABSENT_SCRIPT)
        return context
    if profile == "desktop":
        return browser.new_context(viewport=DESKTOP_VIEWPORT)
    raise ValueError(f"unsupported profile: {profile!r}")


def _write_failure_artifacts(page, record: dict, artifact_dir: Path | None, profile: str) -> None:
    if artifact_dir is None:
        return
    artifact_dir.mkdir(parents=True, exist_ok=True)
    shot_path = artifact_dir / f"magsafe-{profile}-failure.png"
    state_path = artifact_dir / f"magsafe-{profile}-state.json"
    try:
        page.screenshot(path=str(shot_path), full_page=True)
        record.setdefault("artifacts", {})["screenshot"] = str(shot_path)
    except Exception as exc:
        record.setdefault("artifacts", {})["screenshot_error"] = str(exc)
    state_path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    record.setdefault("artifacts", {})["state_log"] = str(state_path)


def probe(
    target: str,
    *,
    profile: str = "mobile",
    browser_name: str = "chromium",
    executable_path: str | None = None,
    timeout_ms: int = 30000,
    artifact_dir: str | Path | None = None,
    snap_r_eps_mm: float = DEFAULT_SNAP_R_EPS_MM,
    snap_theta_eps_deg: float = DEFAULT_SNAP_THETA_EPS_DEG,
) -> dict:
    """Execute the 5 MagSafe Playwright scenarios and return a ``btk-magsafe-probe/1`` record."""
    if profile not in ("desktop", "mobile"):
        raise ValueError(f"profile must be 'desktop' or 'mobile', got {profile!r}")
    if browser_name not in mobile_probe.BROWSERS:
        raise ValueError(f"browser must be one of {mobile_probe.BROWSERS}, got {browser_name!r}")

    from playwright.sync_api import sync_playwright

    art_dir = Path(artifact_dir) if artifact_dir else None
    exe = executable_path or os.environ.get("BTK_BROWSER_EXECUTABLE") or None
    record: dict = {
        "schema": SCHEMA,
        "url": target,
        "profile": profile,
        "browser": browser_name,
        "viewport": DESKTOP_VIEWPORT if profile == "desktop" else None,
        "artifacts": {},
    }

    with sync_playwright() as p:
        launcher = getattr(p, browser_name)
        launch_kwargs = {"executable_path": exe} if exe else {}
        browser = launcher.launch(**launch_kwargs)
        try:
            context = _new_context(browser, p, profile)
            page = context.new_page()
            console_errors: list[str] = []
            page_errors: list[str] = []
            page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
            page.on("pageerror", lambda err: page_errors.append(str(err)))

            try:
                page.goto(target, wait_until="load", timeout=timeout_ms)
                page.wait_for_selector("[data-magsafe-root]", timeout=timeout_ms)
                root_id = page.evaluate("() => document.querySelector('[data-magsafe-root]').id")
                record["viewport"] = page.evaluate("() => ({width: window.innerWidth, height: window.innerHeight})")

                # Scenario 1: drag inside capture zone -> release -> snapped
                scroll_a = _drag_to_stage_mm(page, root_id, 9.0, 4.0)
                page.wait_for_function(
                    "(id) => window.PSWMagSafe.getState(id)?.state === 'snapped'",
                    arg=root_id,
                    timeout=timeout_ms,
                )
                record["capture_snap"] = page.evaluate("(id) => window.PSWMagSafe.getState(id)", root_id)

                # Scenario 2: drag outside capture zone -> release -> stays outside
                scroll_b = _drag_to_stage_mm(page, root_id, 28.0, 8.0)
                page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
                outside_state = page.evaluate("(id) => window.PSWMagSafe.getState(id)", root_id)
                record["outside_drop"] = {
                    **outside_state,
                    "auto_snapped": outside_state.get("state") == "snapped",
                }

                # Scenario 3: overflow, scroll hijack, label overlap
                scroll_c = _drag_to_stage_mm(page, root_id, 0.0, 26.0)
                overflow_px = page.evaluate(_OVERFLOW_JS)
                rects = page.evaluate(_LABEL_RECTS_JS)
                overlaps = detect_overlaps(rects)
                scroll_delta = max((scroll_a, scroll_b, scroll_c), key=lambda v: abs(v))
                record["hygiene"] = {
                    "overflow_px": overflow_px,
                    "scroll_delta_y": scroll_delta,
                    "label_overlaps": overlaps,
                    "label_count": len(rects),
                }

                # Scenario 5: 3x unmount / mount lifecycle leak check
                stats_before = page.evaluate("() => window.PSWMagSafe.stats()")
                cycles = 3
                for _ in range(cycles):
                    page.evaluate(
                        "(id) => { const el = document.getElementById(id); window.PSWMagSafe.unmount(el); window.PSWMagSafe.mount(el); }",
                        root_id,
                    )
                stats_after = page.evaluate("() => window.PSWMagSafe.stats()")
                record["lifecycle"] = {
                    "cycles": cycles,
                    "stats_before": stats_before,
                    "stats_after": stats_after,
                    "active_raf_after": stats_after.get("activeRafCount", -1),
                    "listener_delta": int(stats_after.get("listenerCount", 0)) - int(stats_before.get("listenerCount", 0)),
                    "console_errors": console_errors,
                    "page_errors": page_errors,
                }

                # Scenario 4: prefers-reduced-motion: reduce
                reduced_kwargs = dict(p.devices[mobile_probe.DEVICE]) if profile == "mobile" else {"viewport": DESKTOP_VIEWPORT}
                reduced_kwargs["reduced_motion"] = "reduce"
                reduced_ctx = browser.new_context(**reduced_kwargs)
                if profile == "mobile":
                    reduced_ctx.add_init_script(mobile_probe.MEMORY_ABSENT_SCRIPT)
                reduced_page = reduced_ctx.new_page()
                try:
                    reduced_page.goto(target, wait_until="load", timeout=timeout_ms)
                    reduced_page.wait_for_selector("[data-magsafe-root]", timeout=timeout_ms)
                    red_id = reduced_page.evaluate("() => document.querySelector('[data-magsafe-root]').id")
                    _drag_to_stage_mm(reduced_page, red_id, 9.0, 4.0)
                    reduced_page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
                    red_state = reduced_page.evaluate("(id) => window.PSWMagSafe.getState(id)", red_id)
                    record["reduced_motion"] = {
                        **red_state,
                        "ripple_suppressed": bool(red_state.get("rippleSuppressed")),
                        "raf_frames": int(red_state.get("rafFrames", -1)),
                    }
                finally:
                    reduced_ctx.close()

            except Exception as exc:
                record["load_error"] = f"{type(exc).__name__}: {str(exc).splitlines()[0][:300]}"

            record["checks"] = judge(record, snap_r_eps_mm=snap_r_eps_mm, snap_theta_eps_deg=snap_theta_eps_deg)
            record["status"] = "pass" if all(c["ok"] for c in record["checks"]) else "fail"
            if record["status"] == "fail":
                _write_failure_artifacts(page, record, art_dir, profile)
            context.close()
        finally:
            browser.close()
    return record


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("target", help="URL or file:// URL containing a mounted MagSafe widget")
    parser.add_argument("--profile", choices=("desktop", "mobile", "both"), default="both")
    parser.add_argument("--browser", choices=mobile_probe.BROWSERS, default="chromium")
    parser.add_argument("--executable-path", default=None, help="Explicit browser binary/wrapper path")
    parser.add_argument("--artifact-dir", default=None, help="Directory for failure screenshots and state logs")
    parser.add_argument("--timeout-ms", type=int, default=30000)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--out", default=None)
    args = parser.parse_args(argv)

    profiles = ("desktop", "mobile") if args.profile == "both" else (args.profile,)
    try:
        records = [
            probe(
                args.target,
                profile=prof,
                browser_name=args.browser,
                executable_path=args.executable_path,
                timeout_ms=args.timeout_ms,
                artifact_dir=args.artifact_dir,
            )
            for prof in profiles
        ]
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    payload = records[0] if len(records) == 1 else {"schema": SCHEMA, "profiles": records, "status": "pass" if all(r["status"] == "pass" for r in records) else "fail"}
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    if args.json:
        print(text)
    else:
        for r in records:
            failed = ",".join(c["name"] for c in r["checks"] if not c["ok"]) or "-"
            print(f"{r['status']:4} {r['browser']}/{r['profile']} failed={failed}")
    return 0 if all(r["status"] == "pass" for r in records) else 1


if __name__ == "__main__":
    raise SystemExit(main())
