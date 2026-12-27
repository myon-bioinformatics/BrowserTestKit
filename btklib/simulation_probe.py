"""Audit the simulation workshop (/tools/#simulation): fields, design modes, mobile width.

Issue #432 asks for mechanical detection, not eyeballs: every field category
opens without a stuck ``Loading...`` or an uncaught error, the three workshop
design modes inside ``⚙`` really switch, category buttons keep one height
when they wrap, parameter rows are not cramped together, and the workshop's
font / header / dock do not drift from the home page's. This probe clicks
through the categories and the design modes in Playwright (iPhone 13 profile
by default, reusing ``mobile_probe``'s context; ``--profile desktop`` for a
1280px window), records one ``btk-simulation-probe/1`` record, and judges it
with pure functions so CI can test the judging on fixtures and synthetic
records without depending on the deployed site.

    python -m btklib.simulation_probe 'https://myon-bioinformatics.github.io/tools/#simulation' \\
        --home https://myon-bioinformatics.github.io/ --json --out simulation.json

The five field names verified last in #432 are the default ``--category``
expectations; the total category count (7) is checked from the discovered
category buttons (``[data-category]`` when present, otherwise buttons whose
text names a known field). Design-mode labels default to the ``⚙`` menu's
A/B/C wording. Only probing needs Playwright; ``judge``, ``compare_chrome``
and ``min_param_gap`` are pure and stdlib-only.

Exit codes: 0 every check passed, 1 a check failed, 2 input error.
"""
from __future__ import annotations

import argparse, json, sys
from pathlib import Path

from btklib import mobile_probe

SCHEMA = "btk-simulation-probe/1"
BROWSERS = mobile_probe.BROWSERS
# The five fields #432 lists as unverified; the other two are counted, not named.
DEFAULT_CATEGORIES = ("化学", "生命・医療", "地球・環境", "情報・流れ", "確率・統計")
DEFAULT_MODES = ("A · 標準アイコン・条件先", "B · テキスト・観測先", "C · 操作卓（数値・並列表示）")
EXPECTED_CATEGORY_COUNT = 7
HEIGHT_TOLERANCE_PX = 2.0       # wrapped category buttons: one row height, rounding aside
MIN_PARAM_GAP_PX = 4.0          # parameter rows closer than this read as cramped (余白詰まり)
CHROME_TOLERANCE_PX = 2.0       # header/dock height drift vs the home page
LISTED = 5

_OBSERVE = """(known) => {
  const visible = (el) => el.checkVisibility({visibilityProperty: true})
    && el.getBoundingClientRect().width > 0 && el.getBoundingClientRect().height > 0;
  const round = (v) => Math.round(v * 100) / 100;
  const rect = (el) => { const r = el.getBoundingClientRect();
    return {top: round(r.top + scrollY), left: round(r.left), right: round(r.right),
            bottom: round(r.bottom + scrollY), width: round(r.width), height: round(r.height)}; };
  const text = (el) => (el.textContent || '').replace(/\\s+/g, ' ').trim();
  let buttons = [...document.querySelectorAll('[data-category]')].filter(visible);
  const tagged = buttons.length > 0;
  if (!tagged) buttons = [...document.querySelectorAll('button')].filter(visible)
    .filter((el) => known.some((name) => text(el).includes(name)));
  const categories = buttons.map((el) => ({name: el.dataset.category || text(el),
                                           text: text(el), ...rect(el)}));
  const params = [...document.querySelectorAll(
      '[data-param], label:has(> input), label:has(> select), label:has(> textarea)')].filter(visible)
    .slice(0, 40).map((el) => ({label: text(el).slice(0, 60), ...rect(el)}));
  const chromeOf = (el) => el && visible(el) ? {...rect(el),
      font_family: getComputedStyle(el).fontFamily, font_size: getComputedStyle(el).fontSize} : null;
  const header = chromeOf(document.querySelector('header, [role=banner]'));
  const dock = chromeOf(document.querySelector('[data-dock], nav, footer'));
  const bodyStyle = getComputedStyle(document.body);
  const headings = [...document.querySelectorAll('h1, h2, h3')].filter(visible).map(text).slice(0, 12);
  const root = document.documentElement;
  return {
    viewport: {width: innerWidth, height: innerHeight},
    overflow_px: Math.max(0, root.scrollWidth - root.clientWidth),
    categories, categories_tagged: tagged, params, headings,
    loading: /Loading\\.\\.\\./.test(document.body ? document.body.innerText : ''),
    chrome: {font_family: bodyStyle.fontFamily, font_size: bodyStyle.fontSize, header, dock},
    signature: [document.body.className, ...headings,
                ...categories.map((c) => c.text)].join(' | '),
  };
}"""


def min_param_gap(params: list[dict]) -> float | None:
    """Smallest gap between neighbouring parameter rows (vertical or same-row horizontal). Pure."""
    ordered = sorted(params, key=lambda p: (p["top"], p["left"]))
    gaps = []
    for prev, nxt in zip(ordered, ordered[1:]):
        if nxt["top"] - prev["top"] > 4:            # next row down
            gaps.append(nxt["top"] - prev["bottom"])
        elif nxt["left"] >= prev["right"]:          # same row, to the right
            gaps.append(nxt["left"] - prev["right"])
    return round(min(gaps), 2) if gaps else None


def compare_chrome(home: dict, page: dict, tolerance_px: float = CHROME_TOLERANCE_PX) -> list[str]:
    """Font / header / dock drift between the home page and the workshop. Pure; [] means no drift."""
    diffs = []
    if home["font_family"] != page["font_family"]:
        diffs.append(f"font-family home={home['font_family']!r} page={page['font_family']!r}")
    if home["font_size"] != page["font_size"]:
        diffs.append(f"font-size home={home['font_size']} page={page['font_size']}")
    for part in ("header", "dock"):
        mine, theirs = home.get(part), page.get(part)
        if bool(mine) != bool(theirs):
            diffs.append(f"{part} present on {'home only' if mine else 'page only'}")
        elif mine and abs(mine["height"] - theirs["height"]) > tolerance_px:
            diffs.append(f"{part} height home={mine['height']}px page={theirs['height']}px")
    return diffs


def judge(record: dict, *, height_tolerance_px: float = HEIGHT_TOLERANCE_PX,
          min_gap_px: float = MIN_PARAM_GAP_PX) -> list[dict]:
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
    if record.get("profile") == "mobile":
        width = record["viewport"]["width"]
        ok("mobile_viewport", 0 < width <= mobile_probe.MAX_MOBILE_WIDTH, f"innerWidth={width}")
    ok("no_page_errors", not record["page_errors"],
       "; ".join(record["page_errors"][:LISTED]) if record["page_errors"] else "")
    ok("no_horizontal_overflow", record["overflow_px"] <= mobile_probe.OVERFLOW_TOLERANCE_PX,
       f"overflow {record['overflow_px']}px")

    categories = record["categories"]
    expected = record.get("expected_categories", [])
    missing = [name for name in expected
               if not any(name in c["name"] or name in c["text"] for c in categories)]
    ok("categories_present", not missing,
       "missing: " + ", ".join(missing) if missing else f"{len(categories)} category button(s)")
    count = record.get("expected_category_count")
    if count:
        ok("category_count", len(categories) >= count,
           f"{len(categories)} discovered, expected at least {count}"
           + ("" if record.get("categories_tagged") else " (untagged buttons: known fields only)"))
    heights = [c["height"] for c in categories]
    spread = round(max(heights) - min(heights), 2) if heights else 0.0
    ok("category_button_heights_uniform", spread <= height_tolerance_px,
       f"height spread {spread}px over {len(heights)} button(s)")

    for name, seen in record.get("category_views", {}).items():
        ok(f"category_opens:{name}", seen["found"] and not seen["loading"]
           and seen["overflow_px"] <= mobile_probe.OVERFLOW_TOLERANCE_PX,
           "not found" if not seen["found"] else
           "Loading... stuck" if seen["loading"] else f"overflow {seen['overflow_px']}px")
        gap = min_param_gap(seen["params"])
        if gap is not None:
            ok(f"param_rows_not_cramped:{name}", gap >= min_gap_px,
               f"min parameter gap {gap}px over {len(seen['params'])} row(s)")
        clipped = [p for p in seen["params"]
                   if p["right"] > record["viewport"]["width"] + mobile_probe.OVERFLOW_TOLERANCE_PX]
        if seen["params"]:
            ok(f"param_rows_in_viewport:{name}", not clipped,
               f"{len(clipped)} of {len(seen['params'])} row(s) clipped")

    modes = record.get("design_modes", {})
    for label, seen in modes.items():
        ok(f"design_mode_switches:{label}", seen["found"]
           and seen["overflow_px"] <= mobile_probe.OVERFLOW_TOLERANCE_PX,
           "not found in ⚙ menu" if not seen["found"] else f"overflow {seen['overflow_px']}px")
    signatures = [seen["signature"] for seen in modes.values() if seen["found"]]
    if len(signatures) > 1:
        ok("design_modes_differ", len(set(signatures)) == len(signatures),
           f"{len(set(signatures))} distinct layout signature(s) over {len(signatures)} mode(s)")

    if record.get("home_chrome"):
        diffs = compare_chrome(record["home_chrome"], record["chrome"])
        ok("chrome_matches_home", not diffs, "; ".join(diffs[:LISTED]))
    return checks


def _click_text(page, label: str, selectors: str, timeout_ms: int) -> bool:
    try:
        page.locator(selectors).filter(has_text=label).first.click(timeout=timeout_ms)
        return True
    except Exception:
        return False


def probe(target: str, *, home: str | None = None, categories=DEFAULT_CATEGORIES,
          modes=DEFAULT_MODES, expected_category_count: int = EXPECTED_CATEGORY_COUNT,
          profile: str = "mobile", browser_name: str = "webkit",
          timeout_ms: int = 30000, settle_ms: int = 500) -> dict:
    """Open the workshop, click each field and design mode, and judge the record."""
    if browser_name not in BROWSERS:
        raise ValueError(f"browser must be one of {BROWSERS}")
    if profile not in ("mobile", "desktop"):
        raise ValueError("profile must be 'mobile' or 'desktop'")
    url = mobile_probe.page_url(target)                 # input errors before any browser launches
    home_url = mobile_probe.page_url(home) if home else None
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise ValueError("Playwright is not installed; probing needs it (judge does not)") from exc
    record = {"schema": SCHEMA, "url": url, "browser": browser_name, "profile": profile,
              "device": mobile_probe.DEVICE if profile == "mobile" else "1280x800",
              "emulation": profile == "mobile", "real_device": False,
              "expected_categories": list(categories),
              "expected_category_count": expected_category_count}
    click_ms = min(timeout_ms, 5000)
    with sync_playwright() as pw:
        browser = getattr(pw, browser_name).launch()
        try:
            options = (mobile_probe.context_options(pw.devices, browser_name) if profile == "mobile"
                       else {"viewport": {"width": 1280, "height": 800}})
            context = browser.new_context(**options)
            page = context.new_page()
            page_errors: list[str] = []
            page.on("pageerror", lambda exc: page_errors.append(str(exc)[:300]))
            try:
                response = page.goto(url, wait_until="load", timeout=timeout_ms)
                record["http_status"] = response.status if response else None
                if settle_ms:
                    page.wait_for_timeout(settle_ms)
                record.update(page.evaluate(_OBSERVE, list(categories)))
                record["category_views"] = {}
                for name in categories:
                    found = _click_text(page, name, "[data-category], button", click_ms)
                    if found and settle_ms:
                        page.wait_for_timeout(settle_ms)
                    seen = page.evaluate(_OBSERVE, list(categories)) if found else None
                    record["category_views"][name] = {
                        "found": found,
                        "loading": seen["loading"] if seen else False,
                        "overflow_px": seen["overflow_px"] if seen else 0,
                        "params": seen["params"] if seen else [],
                        "headings": seen["headings"] if seen else []}
                record["design_modes"] = {}
                for label in modes:
                    _click_text(page, "⚙", "button, summary, [role=button]", click_ms)
                    found = _click_text(page, label,
                                        "button, label, [role=radio], [role=option], [role=menuitem]",
                                        click_ms)
                    if found and settle_ms:
                        page.wait_for_timeout(settle_ms)
                    seen = page.evaluate(_OBSERVE, list(categories)) if found else None
                    record["design_modes"][label] = {
                        "found": found,
                        "overflow_px": seen["overflow_px"] if seen else 0,
                        "signature": seen["signature"] if seen else ""}
                if home_url:
                    home_page = context.new_page()
                    try:
                        home_page.goto(home_url, wait_until="load", timeout=timeout_ms)
                        if settle_ms:
                            home_page.wait_for_timeout(settle_ms)
                        record["home_chrome"] = home_page.evaluate(
                            _OBSERVE, list(categories))["chrome"]
                    finally:
                        home_page.close()
            except Exception as exc:                    # a stuck page is a failed record, not a crash
                record.setdefault("load_error", f"{type(exc).__name__}: {str(exc).splitlines()[0][:300]}")
            record["page_errors"] = page_errors
        finally:
            browser.close()
    record["checks"] = judge(record)
    record["status"] = "pass" if all(c["ok"] for c in record["checks"]) else "fail"
    return record


def summary_line(record: dict) -> str:
    if record.get("load_error"):
        return f"fail {record['url']} load_error={record['load_error']}"
    failed = ",".join(c["name"] for c in record["checks"] if not c["ok"]) or "-"
    return (f"{record['status']:4} {record['url']} {record['browser']}/{record['profile']} "
            f"viewport={record['viewport']['width']}x{record['viewport']['height']} "
            f"overflow={record['overflow_px']}px categories={len(record['categories'])} "
            f"modes={sum(m['found'] for m in record['design_modes'].values())}/{len(record['design_modes'])} "
            f"page_errors={len(record['page_errors'])} failed={failed}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("target", help="workshop URL or local HTML file")
    parser.add_argument("--home", help="home page URL/file for font/header/dock comparison")
    parser.add_argument("--category", action="append", default=None,
                        help="field name that must open (repeatable; default: the five from #432)")
    parser.add_argument("--mode", action="append", default=None,
                        help="design-mode label in the ⚙ menu (repeatable; default: A/B/C)")
    parser.add_argument("--expect-category-count", type=int, default=EXPECTED_CATEGORY_COUNT)
    parser.add_argument("--profile", choices=("mobile", "desktop"), default="mobile")
    parser.add_argument("--browser", choices=BROWSERS, default="webkit")
    parser.add_argument("--timeout-ms", type=int, default=30000)
    parser.add_argument("--settle-ms", type=int, default=500, help="wait after load/clicks for rendering")
    parser.add_argument("--json", action="store_true", help="print the record as JSON")
    parser.add_argument("--out", help="also write the record as JSON here")
    args = parser.parse_args(argv)
    try:
        record = probe(args.target, home=args.home,
                       categories=tuple(args.category) if args.category else DEFAULT_CATEGORIES,
                       modes=tuple(args.mode) if args.mode else DEFAULT_MODES,
                       expected_category_count=args.expect_category_count,
                       profile=args.profile, browser_name=args.browser,
                       timeout_ms=args.timeout_ms, settle_ms=args.settle_ms)
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.out:
        Path(args.out).write_text(json.dumps(record, ensure_ascii=False, indent=1) + "\n",
                                  encoding="utf-8")
    print(json.dumps(record, ensure_ascii=False, indent=1) if args.json else summary_line(record))
    return 0 if record["status"] == "pass" else 1


if __name__ == "__main__":
    sys.exit(main())
