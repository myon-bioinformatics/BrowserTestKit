"""Probe pages in an iOS-Safari-like mobile profile where the memory APIs are absent.

Safari has no ``navigator.deviceMemory`` and no ``performance.memory``; Chromium
does, so a page that reads them unguarded only breaks on the phone. This probe
opens each target in Playwright's iPhone 13 profile (WebKit by default, the
closest engine to Mobile Safari; emulation, not a real device) after an init
script has shadowed both APIs with ``undefined`` -- before any page script
runs -- and records whether the page still offers a way forward: no uncaught
error, no horizontal overflow, at least one visible enabled control (the
fallback route), dropdowns (``<select>``) inside the viewport, and any
``--expect`` wording present. Visible error-like text is recorded verbatim
(capped) so the wording can be reviewed, not judged here.

    python -m btklib.mobile_probe https://example.org/ --expect キーワード検索
    python -m btklib.mobile_probe URL1 URL2 URL3 --select-top-tolerance 8 --json --out tour.json

Touring several pages (the workshops) also records each page's first visible
dropdown position; optionally select a common control using ``--select-anchor``
to compare like with like in viewport coordinates. ``--select-top-tolerance PX`` fails the tour when the
spread of those tops across pages exceeds PX (dropdown placement drift).
Without it the spread is only reported. One record per target
(``btk-mobile-probe/1``); a target that fails to load is a failed record, not
an aborted tour. Only probing needs Playwright; ``judge`` and
``compare_tours`` are pure and stdlib-only.

Exit codes: 0 every target passed (and the tour spread, when gated), 1 a
target or the spread failed, 2 input error (bad target, no Playwright, the
browser would not launch).
"""
from __future__ import annotations

import argparse, json, sys, urllib.parse
from pathlib import Path

SCHEMA = "btk-mobile-probe/1"
DEVICE = "iPhone 13"
BROWSERS = ("chromium", "firefox", "webkit")
MAX_MOBILE_WIDTH = 430          # iPhone-class CSS widths; wider means the profile did not apply
OVERFLOW_TOLERANCE_PX = 1       # layout rounding, as in ui_contracts' tap_target
LISTED = 5                      # error texts / offenders named in a record

# Runs before every page script (context init script). Shadowing with undefined
# is what Safari presents: the property reads as undefined, guarded code takes
# its fallback, unguarded code throws where the probe can see it.
MEMORY_ABSENT_SCRIPT = """
Object.defineProperty(navigator, 'deviceMemory', {value: undefined, configurable: true});
Object.defineProperty(performance, 'memory', {value: undefined, configurable: true});
"""

_OBSERVE = """(anchorSelector) => {
  const visible = (el) => el.checkVisibility({visibilityProperty: true})
    && el.getBoundingClientRect().width > 0 && el.getBoundingClientRect().height > 0;
  const round = (v) => Math.round(v * 100) / 100;
  const controls = [...document.querySelectorAll(
    'a[href], button, input:not([type=hidden]), select, textarea, summary, [role=button]')].filter(visible);
  const usable = controls.filter((el) => !el.disabled && el.getAttribute('aria-disabled') !== 'true'
    && !el.closest('[inert]'));
  const selectNodes = [...document.querySelectorAll('select')].filter(visible);
  const bounds = el => {
    const r = el.getBoundingClientRect();
    return {top: round(r.top + scrollY), viewport_top: round(r.top),
            left: round(r.left), right: round(r.right),
            width: round(r.width), height: round(r.height), disabled: !!el.disabled};
  };
  const selects = selectNodes.map(el => {
    const row = bounds(el);
    if (row.left < -1 || row.right > innerWidth + 1) {
      const offsets = [];
      for (let parent = el.parentElement; parent; parent = parent.parentElement)
        offsets.push([parent, parent.scrollLeft, parent.scrollTop]);
      const x = scrollX, y = scrollY;
      try {
        el.scrollIntoView({block:'center', inline:'center', behavior:'instant'});
        const r = el.getBoundingClientRect();
        const hit = document.elementFromPoint((r.left+r.right)/2, (r.top+r.bottom)/2);
        row.after_scroll = {...bounds(el), center_hit: hit === el || el.contains(hit),
          within_viewport: r.top >= -1 && r.bottom <= innerHeight+1};
      } finally {
        for (const [parent,left,top] of offsets) parent.scrollTo({left,top,behavior:'instant'});
        window.scrollTo({left:x,top:y,behavior:'instant'});
        row.restored = scrollX === x && scrollY === y &&
          offsets.every(([parent,left,top])=>parent.scrollLeft===left && parent.scrollTop===top);
      }
    }
    return row;
  });
  const anchor = anchorSelector ? selectNodes.filter(el => el.matches(anchorSelector)).map(bounds) : [];
  const errorLike = /エラー|error|できません|未対応|unsupported|使えません/i;
  const errors = [...document.querySelectorAll('[role=alert], [class*=error], [id*=error], p, li, div, span')]
    .filter((el) => visible(el) && el.children.length === 0 && errorLike.test(el.textContent || ''))
    .slice(0, 5).map((el) => (el.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 160));
  const root = document.documentElement;
  return {
    viewport: {width: innerWidth, height: innerHeight},
    device_memory: typeof navigator.deviceMemory,
    performance_memory: typeof performance.memory,
    overflow_px: Math.max(0, root.scrollWidth - root.clientWidth),
    controls: controls.length, usable_controls: usable.length,
    selects, anchor, error_texts: errors,
    title: document.title,
    text: (document.body ? document.body.innerText : '').replace(/\\s+/g, ' ').trim(),
  };
}"""


def page_url(target: str) -> str:
    """An http(s)/file URL as-is, or an existing local path as a file URL; anything else is an input error."""
    parts = urllib.parse.urlsplit(target)
    if parts.scheme in ("http", "https", "file"):
        return target
    if parts.scheme:
        raise ValueError(f"unsupported target scheme: {parts.scheme}://")
    path = Path(target)
    if not path.is_file():
        raise ValueError(f"no such file: {target}")
    return path.resolve().as_uri()


def context_options(devices: dict, browser_name: str) -> dict:
    """new_context kwargs for the iPhone profile. Firefox rejects is_mobile, so it keeps size, touch and UA only."""
    if DEVICE not in devices:
        raise ValueError(f"Playwright has no {DEVICE!r} device descriptor")
    options = dict(devices[DEVICE])
    options.pop("default_browser_type", None)
    if browser_name == "firefox":
        options.pop("is_mobile", None)  # DEVICE_DESCRIPTOR_CROSS_ENGINE
    return options


def judge(record: dict) -> list[dict]:
    """One observed record → checks. Pure: the page is not needed."""
    checks = []

    def ok(name, passed, detail=""):
        item = {"name": name, "ok": bool(passed)}
        if detail:
            item["detail"] = detail
        checks.append(item)
        return bool(passed)

    if record.get("load_error"):
        ok("loads", False, record["load_error"])
        return checks
    if record.get("http_status") is not None:
        ok("http_ok", record["http_status"] < 400, f"HTTP {record['http_status']}")
    ok("memory_apis_absent",
       record["device_memory"] == "undefined" and record["performance_memory"] == "undefined",
       f"navigator.deviceMemory={record['device_memory']}, performance.memory={record['performance_memory']}")
    width = record["viewport"]["width"]
    ok("mobile_viewport", 0 < width <= MAX_MOBILE_WIDTH, f"innerWidth={width}")
    ok("no_page_errors", not record["page_errors"],
       "; ".join(record["page_errors"][:LISTED]) if record["page_errors"] else "")
    ok("no_horizontal_overflow", record["overflow_px"] <= OVERFLOW_TOLERANCE_PX,
       f"overflow {record['overflow_px']}px")
    ok("fallback_usable", record["usable_controls"] > 0,
       f"{record['usable_controls']} visible enabled control(s) of {record['controls']}")
    def reachable(s):
        if s["left"] >= -OVERFLOW_TOLERANCE_PX and s["right"] <= width + OVERFLOW_TOLERANCE_PX:
            return True
        after = s.get("after_scroll", {})
        return (s.get("restored") is True and after.get("center_hit") is True
                and after.get("within_viewport") is True
                and after.get("left", -2) >= -OVERFLOW_TOLERANCE_PX
                and after.get("right", width + 2) <= width + OVERFLOW_TOLERANCE_PX)
    clipped = [s for s in record["selects"] if not reachable(s)]
    ok("selects_reachable", not clipped,
       f"{len(record['selects'])} visible select(s)" + (f", {len(clipped)} clipped by the viewport" if clipped else ""))
    if record.get("select_anchor"):
        anchor = record.get("anchor", [])
        ok("select_anchor", len(anchor) == 1, f"{len(anchor)} visible matches for {record['select_anchor']!r}")
    missing = [text for text, found in record.get("expect", {}).items() if not found]
    if record.get("expect"):
        ok("expect_text", not missing, "missing: " + ", ".join(missing) if missing else "")
    return checks


def compare_tours(records: list[dict]) -> dict:
    """Dropdown placement across a tour: first visible select top/left per page and their spread. Pure."""
    tops, lefts = {}, {}
    for record in records:
        if record.get("selects"):
            tops[record["url"]] = record["selects"][0]["top"]
            lefts[record["url"]] = record["selects"][0]["left"]
    spread = (lambda values: round(max(values) - min(values), 2) if len(values) > 1 else 0.0)
    result = {"select_tops": tops, "select_lefts": lefts,
              "top_spread_px": spread(list(tops.values())), "left_spread_px": spread(list(lefts.values()))}
    if any(record.get("select_anchor") for record in records):
        matches = {r["url"]: r["anchor"][0] for r in records if len(r.get("anchor", [])) == 1}
        anchor_tops = {url: row["viewport_top"] for url, row in matches.items()}
        anchor_lefts = {url: row["left"] for url, row in matches.items()}
        result.update(anchor_tops=anchor_tops, anchor_lefts=anchor_lefts,
                      anchor_top_spread_px=spread(list(anchor_tops.values())),
                      anchor_left_spread_px=spread(list(anchor_lefts.values())),
                      anchor_complete=len(matches) == len(records))
    return result


def probe(targets, *, browser_name: str = "webkit", expect=(), timeout_ms: int = 30000,
          settle_ms: int = 500, select_anchor: str | None = None) -> list[dict]:
    """Open every target in the memory-absent iPhone profile; one judged record each, in order."""
    if browser_name not in BROWSERS:
        raise ValueError(f"browser must be one of {BROWSERS}")
    urls = [page_url(target) for target in targets]     # input errors before any browser launches
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise ValueError("Playwright is not installed; probing needs it (judge/compare_tours do not)") from exc
    records = []
    with sync_playwright() as pw:
        browser = getattr(pw, browser_name).launch()
        try:
            context = browser.new_context(**context_options(pw.devices, browser_name))
            context.add_init_script(MEMORY_ABSENT_SCRIPT)
            for url in urls:
                record = {"schema": SCHEMA, "url": url, "browser": browser_name, "device": DEVICE,
                          "emulation": True, "real_device": False, "select_anchor": select_anchor}
                page = context.new_page()
                page_errors, console_errors = [], []
                page.on("pageerror", lambda exc: page_errors.append(str(exc)[:300]))
                page.on("console", lambda msg: console_errors.append(msg.text[:300]) if msg.type == "error" else None)
                try:
                    response = page.goto(url, wait_until="load", timeout=timeout_ms)
                    record["http_status"] = response.status if response else None
                    if settle_ms:
                        page.wait_for_timeout(settle_ms)   # let an async fallback render before judging
                    observed = page.evaluate(_OBSERVE, select_anchor)
                    text = observed.pop("text")
                    record.update(observed)
                    record["expect"] = {wanted: wanted in text for wanted in expect}
                except Exception as exc:                    # one stuck page must not abort the tour
                    record["load_error"] = f"{type(exc).__name__}: {str(exc).splitlines()[0][:300]}"
                record["page_errors"] = page_errors
                record["console_errors"] = console_errors[:LISTED]
                record["checks"] = judge(record)
                record["status"] = "pass" if all(c["ok"] for c in record["checks"]) else "fail"
                records.append(record)
                page.close()
        finally:
            browser.close()
    return records


def summary_line(record: dict) -> str:
    if record.get("load_error"):
        return f"fail {record['url']} load_error={record['load_error']}"
    failed = ",".join(c["name"] for c in record["checks"] if not c["ok"]) or "-"
    return (f"{record['status']:4} {record['url']} {record['browser']}/{record['device']} "
            f"viewport={record['viewport']['width']}x{record['viewport']['height']} "
            f"overflow={record['overflow_px']}px controls={record['usable_controls']}/{record['controls']} "
            f"selects={len(record['selects'])} page_errors={len(record['page_errors'])} failed={failed}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("targets", nargs="+", help="URLs or local HTML files to tour")
    parser.add_argument("--browser", choices=BROWSERS, default="webkit",
                        help="engine for the iPhone profile (default webkit, closest to Mobile Safari)")
    parser.add_argument("--expect", action="append", default=[],
                        help="wording that must be visible on every target (repeatable)")
    parser.add_argument("--select-anchor", help="CSS selector for one shared visible select per target (viewport coordinates)")
    parser.add_argument("--select-top-tolerance", type=float, default=None, metavar="PX",
                        help="fail when selected anchor (or first-dropdown) tops spread more than PX")
    parser.add_argument("--timeout-ms", type=int, default=30000)
    parser.add_argument("--settle-ms", type=int, default=500, help="wait after load for an async fallback")
    parser.add_argument("--json", action="store_true", help="print the records as JSON")
    parser.add_argument("--out", help="also write the records (and tour comparison) as JSON here")
    args = parser.parse_args(argv)
    try:
        records = probe(args.targets, browser_name=args.browser, expect=args.expect,
                        timeout_ms=args.timeout_ms, settle_ms=args.settle_ms, select_anchor=args.select_anchor)
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    tour = compare_tours(records)
    spread = tour.get("anchor_top_spread_px", tour["top_spread_px"])
    spread_ok = (args.select_top_tolerance is None or spread <= args.select_top_tolerance) and tour.get("anchor_complete", True)
    document = {"schema": SCHEMA, "records": records, "tour": tour}
    if args.out:
        Path(args.out).write_text(json.dumps(document, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    if args.json:
        print(json.dumps(document, ensure_ascii=False, indent=1))
    else:
        for record in records:
            print(summary_line(record))
        if len(records) > 1:
            print(f"tour: first-select top spread {tour['top_spread_px']}px, "
                  f"left spread {tour['left_spread_px']}px over {len(tour['select_tops'])} page(s) with a select")
            if args.select_anchor:
                print(f"tour: anchor {args.select_anchor!r} viewport top spread {tour['anchor_top_spread_px']}px, "
                      f"left spread {tour['anchor_left_spread_px']}px over {len(tour['anchor_tops'])}/{len(records)} page(s)")
    return 0 if spread_ok and all(r["status"] == "pass" for r in records) else 1


if __name__ == "__main__":
    sys.exit(main())
