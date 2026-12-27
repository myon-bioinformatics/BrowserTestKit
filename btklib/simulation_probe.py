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

The seven field names are the default ``--category`` expectations; every
planned field must be observed after selection. Design-mode labels default to the workshop's
A/B/C wording. Only probing needs Playwright; ``judge``, ``compare_chrome``
and ``min_param_gap`` are pure and stdlib-only.

Exit codes: 0 every check passed, 1 a check failed, 2 input error.
"""
from __future__ import annotations

import argparse, json, math, sys
from pathlib import Path

from btklib import mobile_probe, ui_contracts

SCHEMA = "btk-simulation-probe/1"
BROWSERS = mobile_probe.BROWSERS
# Current published labels, caller-overridable via --category.
DEFAULT_CATEGORIES = ("物理・工学", "化学", "生命・医療", "地球・環境", "情報・流れ", "確率・統計", "資格・学習")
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
  let buttons = [...document.querySelectorAll('[data-category], [data-pick-category]')].filter(visible);
  const tagged = buttons.length > 0;
  if (!tagged) buttons = [...document.querySelectorAll('button')].filter(visible)
    .filter((el) => known.some((name) => text(el).includes(name)));
  const categories = buttons.map((el) => ({name: el.dataset.category || text(el),
                                           text: text(el), ...rect(el)}));
  const paramCandidates = [...document.querySelectorAll(
      '[data-param], label:has(> input), label:has(> select), label:has(> textarea)')].filter(visible);
  // A wrapping label and its own tagged control are one visual row. Keep
  // separately tagged controls (including extra controls inside a label).
  const paramSet = new Set(paramCandidates);
  const wrappingLabel = el => {
    const parent = el.closest('label');
    return parent && parent !== el && parent.control === el && paramSet.has(parent) ? parent : null;
  };
  const paramNodes = paramCandidates.filter(el => !wrappingLabel(el));
  const paramRect = el => {
    const r = rect(el), control = el.tagName === 'LABEL' && el.control;
    if (!control || !visible(control) || !el.contains(control)
        || (paramSet.has(control) && wrappingLabel(control) !== el)) return r;
    // Preserve overflow evidence even when the wrapping label, not its
    // associated control, is the only tagged/fallback parameter candidate.
    const c = rect(control), top = Math.min(r.top, c.top), left = Math.min(r.left, c.left),
          right = Math.max(r.right, c.right), bottom = Math.max(r.bottom, c.bottom);
    return {top, left, right, bottom, width: round(right - left), height: round(bottom - top)};
  };
  const params = paramNodes.slice(0, 40).map((el) => ({label: text(el).slice(0, 60), ...paramRect(el)}));
  const layoutNodes = [...document.querySelectorAll('main h1,main h2,main h3,[data-ui-design-region]')].filter(visible);
  // Only coordinates and stable identifiers; CSS class or label text alone
  // must not manufacture a different layout.
  const layout = [...layoutNodes.slice(0, 40), ...paramNodes.slice(0, 40)].map(el => {
    const r = paramSet.has(el) ? paramRect(el) : rect(el);
    return [el.id || el.getAttribute('data-ui-design-region') || el.parentElement?.id || el.tagName,
            r.top, r.left, r.width, r.height];
  });
  const chromeOf = (el, source) => el && visible(el) ? {...rect(el), source,
      font_family: getComputedStyle(el).fontFamily, font_size: getComputedStyle(el).fontSize} : null;
  // Shared providers declare their actual chrome independently of HTML tag.
  // A home-only site title or content navigation is not the common component.
  const pickChrome = selectors => {
    for (const selector of selectors) {
      const el = document.querySelector(selector);
      if (el) return chromeOf(el, selector);
    }
    return null;
  };
  const header = pickChrome(['[data-ui-chrome]', 'header, [role=banner]']);
  const dock = pickChrome(['[data-ui-door]', '[data-dock]', 'nav, footer']);
  const bodyStyle = getComputedStyle(document.body);
  const headings = [...document.querySelectorAll('h1, h2, h3')].filter(visible).map(text).slice(0, 12);
  const root = document.documentElement;
  return {
    viewport: {width: innerWidth, height: innerHeight},
    overflow_px: Math.max(0, root.scrollWidth - root.clientWidth),
    categories, categories_tagged: tagged, params, headings, params_total: paramNodes.length,
    geometry_total: layoutNodes.length + paramNodes.length,
    geometry_truncated: layoutNodes.length > 40 || paramNodes.length > 40,
    loading: /Loading\\.\\.\\./.test(document.body ? document.body.innerText : ''),
    chrome: {font_family: bodyStyle.fontFamily, font_size: bodyStyle.fontSize, header, dock},
    signature: JSON.stringify(layout.map(row => JSON.stringify(row)).sort().map(row => JSON.parse(row))),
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
        elif mine:
            if mine.get("source") and theirs.get("source") and mine["source"] != theirs["source"]:
                diffs.append(f"{part} source home={mine['source']!r} page={theirs['source']!r}")
            if abs(mine["height"] - theirs["height"]) > tolerance_px:
                diffs.append(f"{part} height home={mine['height']}px page={theirs['height']}px")
    return diffs


def _unique_plan(items):
    return (isinstance(items, (list, tuple)) and bool(items)
            and all(isinstance(x, str) and x.strip() for x in items)
            and len(set(items)) == len(items))


def _exact_views(plan, views):
    return _unique_plan(plan) and isinstance(views, dict) and set(views) == set(plan)


def _geometry_key(seen):
    """Validate and compare measured rows, not their JSON spelling or order."""
    if seen.get("geometry_truncated") is not False:
        return None
    try:
        rows = json.loads(seen["signature"])
        if (isinstance(rows, list) and bool(rows) and len(rows) == seen.get("geometry_total")
            and all(isinstance(row, list) and len(row) == 5 and isinstance(row[0], str)
                    and all(type(value) in (int, float) and math.isfinite(value)
                            for value in row[1:]) for row in rows)):
            return tuple(sorted(map(tuple, rows)))
    except (KeyError, TypeError, ValueError, OverflowError):
        pass
    return None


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
    category_views = record.get("category_views")
    modes = record.get("design_modes")
    expected_modes = record.get("expected_modes")
    ok("category_plan_complete", _exact_views(expected, category_views)
       and len(expected) == record.get("expected_category_count"),
       "all independently planned categories must have exactly one observation")
    ok("mode_plan_complete", _exact_views(expected_modes, modes),
       "all independently planned design modes must have exactly one observation")
    if not _exact_views(expected, category_views) or not _exact_views(expected_modes, modes):
        return checks
    missing = [name for name in expected
               if not any(name in c["name"] or name in c["text"] for c in categories)]
    ok("categories_present", not missing,
       "missing: " + ", ".join(missing) if missing else f"{len(categories)} category button(s)")
    count = record.get("expected_category_count")
    if count:
        ok("category_count", len(categories) == count,
           f"{len(categories)} discovered, expected exactly {count}"
           + ("" if record.get("categories_tagged") else " (untagged buttons: known fields only)"))
    heights = [c["height"] for c in categories]
    spread = round(max(heights) - min(heights), 2) if heights else 0.0
    ok("category_button_heights_uniform", spread <= height_tolerance_px,
       f"height spread {spread}px over {len(heights)} button(s)")

    for name, seen in category_views.items():
        ok(f"category_opens:{name}", seen["found"] and seen.get("selected") is True and not seen["loading"]
           and seen["overflow_px"] <= mobile_probe.OVERFLOW_TOLERANCE_PX,
           "not found" if not seen["found"] else
           "not selected" if seen.get("selected") is not True else
           "Loading... stuck" if seen["loading"] else f"overflow {seen['overflow_px']}px")
        ok(f"param_observation_complete:{name}", seen.get("params_total") == len(seen["params"]),
           f"{len(seen['params'])}/{seen.get('params_total', '?')} rows observed")
        gap = min_param_gap(seen["params"])
        if gap is not None:
            ok(f"param_rows_not_cramped:{name}", gap >= min_gap_px,
               f"min parameter gap {gap}px over {len(seen['params'])} row(s)")
        clipped = [p for p in seen["params"]
                   if p["left"] < -mobile_probe.OVERFLOW_TOLERANCE_PX
                   or p["right"] > record["viewport"]["width"] + mobile_probe.OVERFLOW_TOLERANCE_PX]
        if seen["params"]:
            ok(f"param_rows_in_viewport:{name}", not clipped,
               f"{len(clipped)} of {len(seen['params'])} row(s) clipped")

    signatures = []
    for label, seen in modes.items():
        ok(f"design_mode_switches:{label}", seen["found"] and seen.get("selected") is True
           and seen["overflow_px"] <= mobile_probe.OVERFLOW_TOLERANCE_PX,
           "not found" if not seen["found"] else "not selected" if seen.get("selected") is not True
           else f"overflow {seen['overflow_px']}px")
        if seen["found"]:
            key = _geometry_key(seen)
            if key is not None:
                signatures.append(key)
            ok(f"mode_geometry_complete:{label}", key is not None,
               "layout geometry must not be empty or truncated")
            ok(f"mode_controls_preserved:{label}", seen.get("controls_preserved") is True,
               "native control state retained (values are not exported)")
    if len(signatures) > 1:
        ok("design_modes_differ", len(set(signatures)) == len(signatures),
           f"{len(set(signatures))} distinct measured geometry signature(s) over {len(signatures)} mode(s)")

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


def _category_selection(page, label, timeout_ms):
    """Explicit selection evidence, not just the absence of a click exception."""
    tagged = page.locator("[data-category]:visible, [data-pick-category]:visible")
    candidates = tagged if tagged.count() else page.locator("button:visible")
    target = candidates.filter(has_text=label)
    if target.count() != 1:
        return False, False
    try:
        target.click(timeout=timeout_ms)
        return True, target.get_attribute("aria-pressed") == "true" or target.get_attribute("aria-selected") == "true"
    except Exception:
        return False, False


def _native_mode_selection(page, label, timeout_ms):
    for select in page.locator("select:visible").all():
        options = select.locator("option").filter(has_text=label)
        if options.count() == 1 and options.inner_text().strip() == label:
            try:
                select.select_option(label=label, timeout=timeout_ms)
                return True, select.locator("option:checked").inner_text().strip() == label
            except Exception:
                return False, False
    return None


def _mode_selection(page, label, timeout_ms):
    # The same explicit selected-state contract applies to a native selector
    # whether already visible or first revealed by the settings disclosure.
    selected = _native_mode_selection(page, label, timeout_ms)
    if selected is not None:
        return selected
    _click_text(page, "⚙", "button, summary, [role=button]", timeout_ms)
    selected = _native_mode_selection(page, label, timeout_ms)
    if selected is not None:
        return selected
    target = page.locator("button:visible, label:visible, [role=radio]:visible, [role=option]:visible, [role=menuitem]:visible").filter(has_text=label)
    if target.count() != 1:
        return False, False
    handle = None
    try:
        handle = target.element_handle(timeout=timeout_ms)
        if handle is None:
            return False, False
        target.click(timeout=timeout_ms)
        return True, any(handle.get_attribute(attr) == "true"
                         for attr in ("aria-pressed", "aria-checked", "aria-selected"))
    except Exception:
        return False, False
    finally:
        if handle is not None:
            handle.dispose()


def probe(target: str, *, home: str | None = None, categories=DEFAULT_CATEGORIES,
          modes=DEFAULT_MODES, expected_category_count: int = EXPECTED_CATEGORY_COUNT,
          profile: str = "mobile", browser_name: str = "webkit", theme: str = "light",
          timeout_ms: int = 30000, settle_ms: int = 500) -> dict:
    """Open the workshop, click each field and design mode, and judge the record."""
    if browser_name not in BROWSERS:
        raise ValueError(f"browser must be one of {BROWSERS}")
    if profile not in ("mobile", "desktop"):
        raise ValueError("profile must be 'mobile' or 'desktop'")
    if theme not in ("light", "dark"):
        raise ValueError("theme must be 'light' or 'dark'")
    if not _unique_plan(categories) or not _unique_plan(modes):
        raise ValueError("categories and modes must be nonempty, unique names")
    url = mobile_probe.page_url(target)                 # input errors before any browser launches
    home_url = mobile_probe.page_url(home) if home else None
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise ValueError("Playwright is not installed; probing needs it (judge does not)") from exc
    record = {"schema": SCHEMA, "url": url, "browser": browser_name, "profile": profile,
              "device": mobile_probe.DEVICE if profile == "mobile" else "1280x800",
              "emulation": profile == "mobile", "real_device": False, "theme": theme,
              "expected_categories": list(categories), "expected_modes": list(modes),
              "expected_category_count": expected_category_count}
    click_ms = min(timeout_ms, 5000)
    with sync_playwright() as pw:
        browser = getattr(pw, browser_name).launch()
        try:
            options = (mobile_probe.context_options(pw.devices, browser_name) if profile == "mobile"
                       else {"viewport": {"width": 1280, "height": 800}})
            context = browser.new_context(**options, color_scheme=theme)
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
                    found, selected = _category_selection(page, name, click_ms)
                    if found and settle_ms:
                        page.wait_for_timeout(settle_ms)
                    seen = page.evaluate(_OBSERVE, list(categories)) if found else None
                    record["category_views"][name] = {
                        "found": found, "selected": selected,
                        "loading": seen["loading"] if seen else False,
                        "overflow_px": seen["overflow_px"] if seen else 0,
                        "params": seen["params"] if seen else [],
                        "params_total": seen["params_total"] if seen else None,
                        "headings": seen["headings"] if seen else []}
                record["design_modes"] = {}
                # Compare layouts on a single independently selected field.
                base_found, base_selected = _category_selection(page, categories[0], click_ms)
                if not base_found or not base_selected:
                    raise ValueError("mode comparison field could not be selected")
                if settle_ms:
                    page.wait_for_timeout(settle_ms)
                record["mode_baseline"] = categories[0]
                scope = page.locator("main[data-ui-design-scope='simulation']")
                if not scope.count():
                    scope = page.locator("main:visible")
                # The mode selector/labels and category navigation intentionally
                # change presentation; the native calculation fields must not.
                snapshot = ui_contracts.capture_native_controls(
                    scope, exclude="[data-ui-design-local], #gear-menu, button[data-ui-design-words], "
                    "button[data-category], button[data-pick-category], button[data-pick-experiment]")
                try:
                    for label in modes:
                        found, selected = _mode_selection(page, label, click_ms)
                        if found and settle_ms:
                            page.wait_for_timeout(settle_ms)
                        seen = page.evaluate(_OBSERVE, list(categories)) if found else None
                        record["design_modes"][label] = {
                            "found": found, "selected": selected,
                            "overflow_px": seen["overflow_px"] if seen else 0,
                            "signature": seen["signature"] if seen else "",
                            "geometry_truncated": seen["geometry_truncated"] if seen else True,
                            "geometry_total": seen["geometry_total"] if seen else 0,
                            "controls_preserved": ui_contracts.compare_native_controls(snapshot)["ok"] if found else False}
                finally:
                    snapshot.dispose()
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
                        help="field name that must open (repeatable; default: seven published fields)")
    parser.add_argument("--mode", action="append", default=None,
                        help="design-mode label in the ⚙ menu (repeatable; default: A/B/C)")
    parser.add_argument("--expect-category-count", type=int, default=EXPECTED_CATEGORY_COUNT)
    parser.add_argument("--profile", choices=("mobile", "desktop"), default="mobile")
    parser.add_argument("--browser", choices=BROWSERS, default="webkit")
    parser.add_argument("--theme", choices=("light", "dark"), default="light")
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
                       profile=args.profile, browser_name=args.browser, theme=args.theme,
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
