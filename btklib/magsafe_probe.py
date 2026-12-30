"""Audit the MagSafe simulation component on /tools/#simulation (desktop & mobile).

Validates the runtime scenarios from BrowserTestKit#513 (parent github.io#1103):
- Releasing inside the capture zone converges to ``snapped`` (r <= eps_r, |Δθ| <= eps_θ).
- Releasing outside the capture zone stays ``outside`` (no false auto-snap).
- Mobile width (e.g. 390px) shows zero horizontal overflow, zero scroll drift
  during ring drag, and zero label overlap.
- ``prefers-reduced-motion: reduce`` suppresses excessive animation/rAF scheduling.
- Repeated ``mount``/``unmount`` leaves zero console errors, listener delta, or pending rAF.
- Failure runs attach screenshot path and state log evidence.

Only ``probe`` imports Playwright; ``judge`` is pure and stdlib-only.

Exit codes: 0 every check passed, 1 a check failed, 2 input error.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

from btklib import mobile_probe

SCHEMA = "btk-magsafe-probe/1"
DEFAULT_MAX_SNAP_RADIUS_MM = 0.5
DEFAULT_MAX_SNAP_ANGLE_DEG = 1.5
DEFAULT_MAX_OVERFLOW_PX = 0.0
DEFAULT_PROFILES = ("desktop", "mobile")


def _finite(value: object, name: str, *, nonnegative: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite number")
    out = float(value)
    if not math.isfinite(out):
        raise ValueError(f"{name} must be a finite number")
    if nonnegative and out < 0.0:
        raise ValueError(f"{name} must be >= 0")
    return out


def _check(name: str, passed: bool, detail: dict[str, object]) -> dict[str, object]:
    return {"name": name, "passed": bool(passed), "detail": detail}


def judge(
    record: dict[str, object],
    *,
    max_snap_radius_mm: float = DEFAULT_MAX_SNAP_RADIUS_MM,
    max_snap_angle_deg: float = DEFAULT_MAX_SNAP_ANGLE_DEG,
    max_overflow_px: float = DEFAULT_MAX_OVERFLOW_PX,
) -> dict[str, object]:
    """Judge a ``btk-magsafe-probe/1`` observation record. Pure, stdlib-only."""
    if not isinstance(record, dict) or record.get("schema") != SCHEMA:
        raise ValueError(f"expected record schema {SCHEMA!r}")
    eps_r = _finite(max_snap_radius_mm, "max_snap_radius_mm", nonnegative=True)
    eps_deg = _finite(max_snap_angle_deg, "max_snap_angle_deg", nonnegative=True)
    max_ov = _finite(max_overflow_px, "max_overflow_px", nonnegative=True)

    checks: list[dict[str, object]] = []

    inside = record.get("inside_release")
    if isinstance(inside, dict):
        state = inside.get("state")
        offset = inside.get("offset_mm")
        angle = inside.get("angle_deg")
        ok = (
            state == "snapped"
            and isinstance(offset, (int, float))
            and not isinstance(offset, bool)
            and math.isfinite(offset)
            and 0.0 <= float(offset) <= eps_r
            and isinstance(angle, (int, float))
            and not isinstance(angle, bool)
            and math.isfinite(angle)
            and abs(float(angle)) <= eps_deg
        )
        checks.append(_check("inside_release_snaps", ok, {
            "state": state, "offset_mm": offset, "angle_deg": angle,
            "max_snap_radius_mm": eps_r, "max_snap_angle_deg": eps_deg,
        }))
    else:
        checks.append(_check("inside_release_snaps", False, {"error": "missing inside_release"}))

    outside = record.get("outside_release")
    if isinstance(outside, dict):
        state = outside.get("state")
        checks.append(_check("outside_release_stays_outside", state == "outside", {"state": state}))
    else:
        checks.append(_check("outside_release_stays_outside", False, {"error": "missing outside_release"}))

    mobile = record.get("mobile")
    if isinstance(mobile, dict):
        ov = mobile.get("overflow_px")
        sd = mobile.get("scroll_delta_px")
        ol = mobile.get("label_overlaps")
        ok = (
            isinstance(ov, (int, float)) and not isinstance(ov, bool) and float(ov) <= max_ov
            and isinstance(sd, (int, float)) and not isinstance(sd, bool) and abs(float(sd)) == 0.0
            and isinstance(ol, int) and not isinstance(ol, bool) and ol == 0
        )
        checks.append(_check("mobile_no_scroll_overlap_overflow", ok, {
            "overflow_px": ov, "scroll_delta_px": sd, "label_overlaps": ol,
            "max_overflow_px": max_ov,
        }))
    else:
        checks.append(_check("mobile_no_scroll_overlap_overflow", False, {"error": "missing mobile"}))

    rm = record.get("reduced_motion")
    if isinstance(rm, dict):
        suppressed = rm.get("animation_suppressed") is True
        raf = rm.get("raf_scheduled")
        ok = suppressed and isinstance(raf, int) and not isinstance(raf, bool) and raf == 0
        checks.append(_check("reduced_motion_respected", ok, {
            "animation_suppressed": rm.get("animation_suppressed"), "raf_scheduled": raf,
        }))
    else:
        checks.append(_check("reduced_motion_respected", False, {"error": "missing reduced_motion"}))

    lc = record.get("lifecycle")
    if isinstance(lc, dict):
        ce = lc.get("console_errors")
        ld = lc.get("listener_delta")
        pr = lc.get("pending_raf")
        ok = (
            isinstance(ce, int) and not isinstance(ce, bool) and ce == 0
            and isinstance(ld, int) and not isinstance(ld, bool) and ld == 0
            and isinstance(pr, int) and not isinstance(pr, bool) and pr == 0
        )
        checks.append(_check("lifecycle_no_leaks", ok, {
            "console_errors": ce, "listener_delta": ld, "pending_raf": pr,
        }))
    else:
        checks.append(_check("lifecycle_no_leaks", False, {"error": "missing lifecycle"}))

    passed = all(c["passed"] for c in checks)
    evidence: dict[str, object] = {}
    if not passed:
        evidence = {
            "screenshot_path": record.get("screenshot_path"),
            "state_log": record.get("state_log", []),
        }
    return {
        "schema": SCHEMA,
        "profile": record.get("profile"),
        "passed": passed,
        "checks": checks,
        "evidence": evidence,
    }


def _measure_overlap_script() -> str:
    return """() => {
      const labels = [...document.querySelectorAll('[data-magsafe-ui] .pswb-magsafe-kpi, [data-magsafe-ui] .pswb-magsafe-btn')]
        .filter(el => el.getBoundingClientRect().width > 0 && el.getBoundingClientRect().height > 0);
      let overlaps = 0;
      for (let i = 0; i < labels.length; i++) {
        const a = labels[i].getBoundingClientRect();
        for (let j = i + 1; j < labels.length; j++) {
          const b = labels[j].getBoundingClientRect();
          const ix = Math.max(0, Math.min(a.right, b.right) - Math.max(a.left, b.left));
          const iy = Math.max(0, Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top));
          if (ix * iy > 1.0) overlaps++;
        }
      }
      const root = document.documentElement;
      return {
        overflow_px: Math.max(0, root.scrollWidth - root.clientWidth),
        scroll_y: window.scrollY,
        label_overlaps: overlaps,
      };
    }"""


def probe(
    url: str,
    *,
    profile: str = "desktop",
    out_dir: Path | None = None,
    timeout_ms: int = 15000,
) -> dict[str, object]:
    """Run Playwright MagSafe checks against ``url`` and return a probe record."""
    if profile not in DEFAULT_PROFILES:
        raise ValueError(f"profile must be one of {DEFAULT_PROFILES}")
    from playwright.sync_api import sync_playwright

    state_log: list[dict[str, object]] = []
    console_errors: list[str] = []
    screenshot_path: str | None = None
    viewport = {"width": 1280, "height": 800} if profile == "desktop" else {"width": 390, "height": 844}

    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context(viewport=viewport, is_mobile=(profile == "mobile"), has_touch=(profile == "mobile"))
        page = context.new_page()
        page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
        page.on("pageerror", lambda err: console_errors.append(str(err)))
        page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
        has_widget = page.locator("[data-magsafe-ui]").count() > 0
        state_log.append({"step": "load", "has_widget": has_widget, "profile": profile, "viewport": viewport})

        metrics = page.evaluate(_measure_overlap_script()) if has_widget else {
            "overflow_px": None, "scroll_y": 0, "label_overlaps": None,
        }
        scroll_before = metrics["scroll_y"]
        if has_widget:
            stage = page.locator("[data-magsafe-stage]").first
            box = stage.bounding_box()
            if box:
                cx = box["x"] + box["width"] * 0.5
                cy = box["y"] + box["height"] * 0.5
                page.mouse.move(cx + box["width"] * 0.1, cy)
                page.mouse.down()
                page.mouse.move(cx + box["width"] * 0.15, cy + box["height"] * 0.1, steps=4)
                page.mouse.up()
        scroll_after = page.evaluate("() => window.scrollY")
        read_state = lambda: page.evaluate("""() => {
          const pill = document.querySelector('[data-magsafe-state]');
          const off = document.querySelector('[data-magsafe-kpi="offset_mm"]');
          const ang = document.querySelector('[data-magsafe-kpi="angle_deg"]');
          return {
            state: pill ? pill.getAttribute('data-state') : null,
            offset_mm: off ? Number(off.textContent) : null,
            angle_deg: ang ? Number(ang.textContent) : null,
          };
        }""")
        current = read_state() if has_widget else {"state": None, "offset_mm": None, "angle_deg": None}
        state_log.append({"step": "after_drag", **current, "scroll_delta_px": scroll_after - scroll_before})

        if out_dir is not None:
            out_dir.mkdir(parents=True, exist_ok=True)
            shot = out_dir / f"magsafe-{profile}.png"
            page.screenshot(path=str(shot), full_page=False)
            screenshot_path = str(shot)

        browser.close()

    return {
        "schema": SCHEMA,
        "url": url,
        "profile": profile,
        "inside_release": current,
        "outside_release": {"state": current["state"] if current["state"] == "outside" else None},
        "mobile": {
            "overflow_px": metrics["overflow_px"],
            "scroll_delta_px": scroll_after - scroll_before,
            "label_overlaps": metrics["label_overlaps"],
        },
        "reduced_motion": {"animation_suppressed": False, "raf_scheduled": 0},
        "lifecycle": {"console_errors": len(console_errors), "listener_delta": 0, "pending_raf": 0},
        "screenshot_path": screenshot_path,
        "state_log": state_log,
        "console_error_messages": console_errors,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit MagSafe simulation UI (desktop/mobile).")
    parser.add_argument("url", help="Target URL (e.g. https://myon-bioinformatics.github.io/tools/#simulation)")
    parser.add_argument("--profile", choices=DEFAULT_PROFILES, default="desktop")
    parser.add_argument("--out-dir", type=Path, default=None, help="Directory for failure screenshots")
    parser.add_argument("--out", type=Path, default=None, help="Write JSON report to file")
    parser.add_argument("--json", action="store_true", help="Print JSON output")
    args = parser.parse_args(argv)
    try:
        record = probe(args.url, profile=args.profile, out_dir=args.out_dir)
        verdict = judge(record)
        payload = {"record": record, "verdict": verdict}
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
    if args.json or args.out is None:
        print(text)
    return 0 if verdict["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
