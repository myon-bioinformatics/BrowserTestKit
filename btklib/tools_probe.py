"""Audit every /tools/ hash sub-page mechanically at mobile width (#442).

Issue #442 (linked to github.io #807/#809/#810) asks for automatic detection,
not eyeballs, across all 20 ``/tools/`` sub-pages: the view really updates
after a ``hashchange``, no broken visible ``<img>`` (``src=""`` / ``naturalWidth===0``),
no unrendered LaTeX or backticks left in visible text, no child container
scrolling sideways (``.ui-math-scroll`` and friends), no canvas clipped by
the viewport or covered by the footer (``#slide-studio``, ``#tetris-board``),
no doubled title in the same semantic region (``#tetris-board``, ``#etch-sketch``), no duplicated error
(``#model-studio``), and no top ticker / floating icon overlapping content --
all at a phone width around 390px.

Routes are discovered from the original document's declared view IDs, excluding
home (the live router may park inactive views), and the tour expects
``--expect-route-count`` of them (20 for /tools/); ``--route`` plans
them explicitly instead. Either way every planned route must produce exactly
one observation, so a missing sub-page fails rather than shrinking the tour.
One ``btk-tools-probe/1`` record; a page that fails to load is a failed
record, not a crash. Only probing needs Playwright; ``judge`` is pure and
stdlib-only, so CI tests the judging on fixtures and synthetic records
without depending on the deployed site. Emulation, not a real device.

    python -m btklib.tools_probe 'https://myon-bioinformatics.github.io/tools/' \\
        --json --out tools-mobile.json
    python -m btklib.tools_probe URL --route slide-studio --route tetris-board

Exit codes: 0 every check passed, 1 a check failed, 2 input error.
"""
from __future__ import annotations

import argparse, json, sys
from pathlib import Path

from btklib import mobile_probe

SCHEMA = "btk-tools-probe/1"
BROWSERS = mobile_probe.BROWSERS
EXPECTED_ROUTE_COUNT = 20       # /tools/ sub-pages (#442); --expect-route-count overrides
LISTED = 5                      # offenders named in a check detail

_OBSERVE = """() => {
  const visible = (el) => el.checkVisibility({visibilityProperty: true})
    && el.getBoundingClientRect().width > 0 && el.getBoundingClientRect().height > 0;
  const round = (v) => Math.round(v * 100) / 100;
  const rect = (el) => { const r = el.getBoundingClientRect();
    return {top: round(r.top), left: round(r.left), right: round(r.right),
            bottom: round(r.bottom), width: round(r.width), height: round(r.height)}; };
  const text = (el) => (el.textContent || '').replace(/\\s+/g, ' ').trim();
  const label = (el) => el.id ? '#' + el.id
    : el.tagName.toLowerCase() + (el.className && typeof el.className === 'string'
        ? '.' + el.className.trim().split(/\\s+/).join('.') : '');
  const headingNodes = [...document.querySelectorAll('h1, h2')].filter(visible);
  const scopes = [...document.querySelectorAll('[data-ui-quiz], section[aria-labelledby], article')];
  const headings = headingNodes.map(text).filter(Boolean);
  const headingScopes = headingNodes.map(el => ({
    title: text(el), scope: scopes.indexOf(el.closest('[data-ui-quiz], section[aria-labelledby], article'))
  })).filter(row => row.title);
  const imageCandidates = [...document.querySelectorAll('img')].filter((el) => {
    // Same effective-source selection as platform_adapter.view_audit_checkpoint.
    const source = el.currentSrc || (el.getAttribute('src') || '').trim() ||
        (el.getAttribute('srcset') || '').trim();
    return !source || (el.complete && el.naturalWidth === 0);
  }).map((el) => ({src: (el.getAttribute('src') || '').slice(0, 120),
                   natural_width: el.naturalWidth, complete: el.complete,
                   visible: visible(el)}));
  const brokenImages = imageCandidates.filter(row => row.visible);
  const hiddenImageCandidates = imageCandidates.filter(row => !row.visible);
  // Visible prose only: code/pre legitimately show backticks and LaTeX source.
  const markupPattern = /\\\\\\(|\\\\\\[|\\$\\$|\\\\(?:frac|sqrt|sum|int|alpha|beta|theta|pi|infty|cdot|times|leq|geq|neq|approx)\\b|`/;
  const unrendered = [];
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const parent = node.parentElement;
    if (!parent || parent.closest('code, pre, kbd, samp, script, style, textarea')
        || !visible(parent)) continue;
    const value = node.textContent.replace(/\\s+/g, ' ').trim();
    if (value && markupPattern.test(value)) unrendered.push(value.slice(0, 120));
  }
  const scrollers = [...document.querySelectorAll('body *')]
    .filter((el) => el.scrollWidth > el.clientWidth + 1)
    .filter((el) => el.matches('.ui-math-scroll, [data-ui-math-scroll], [data-ui-scroll], [class*=scroll]')
      || ['auto', 'scroll'].includes(getComputedStyle(el).overflowX))
    .filter(visible)
    .map((el) => {
      const css = getComputedStyle(el), old = el.scrollLeft;
      const row = {selector: label(el), scroll_width: el.scrollWidth,
        client_width: el.clientWidth, client_height: el.clientHeight,
        scroll_height: el.scrollHeight, overflow_y: css.overflowY,
        overflow_x: css.overflowX, position: css.position, clip_path: css.clipPath,
        aria_label: el.getAttribute('aria-label'), role: el.getAttribute('role'),
        tab_index: el.tabIndex};
      const controlled = el.getAttribute('aria-controls');
      const target = controlled && document.getElementById(controlled);
      if (el.matches('.ui-math-scroll,[data-ui-math-scroll]') && el.querySelector('math'))
        row.contract = 'math';
      else if (el.hasAttribute('data-ui-scroll')) row.contract = 'table';
      else if (el.matches('.ui-scroll-top') && target && target.hasAttribute('data-ui-scroll'))
        row.contract = 'table-header';
      else if (el.matches('.ui-scroll-hint') && el.clientWidth <= 1 && el.clientHeight <= 1 &&
               css.position === 'absolute' && css.clipPath === 'inset(50%)')
        row.contract = 'clipped-hint';
      if (row.contract && row.contract !== 'clipped-hint') {
        try {
          // Match platform_adapter.horizontal_scroll_checkpoint: CSS smooth
          // scrolling must not make a synchronous geometry probe asynchronous.
          el.scrollTo({left: el.scrollWidth, behavior: 'instant'});
          const high = el.scrollLeft;
          el.scrollTo({left: -el.scrollWidth, behavior: 'instant'});
          row.scroll_range = Math.abs(high - el.scrollLeft);
        } finally {
          el.scrollTo({left: old, behavior: 'instant'});
          row.restored = el.scrollLeft === old;
        }
      }
      return row;
    });
  const footer = [...document.querySelectorAll('footer, [data-ui-door], [data-dock]')]
    .find(visible) || null;
  const footerRect = footer ? rect(footer) : null;
  const intersection = (a, b) => b
    ? Math.max(0, Math.min(a.right, b.right) - Math.max(a.left, b.left))
      * Math.max(0, Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top))
    : 0;
  const canvases = [...document.querySelectorAll('canvas')].filter(visible).map((el) => {
    const r = rect(el);
    const overlap = intersection(r, footerRect);
    const row = {selector: label(el), ...r, footer_overlap_px2: round(overlap)};
    if (overlap > 0) {
      // A viewport-fixed footer can cover a scrollable canvas at an arbitrary
      // scroll offset. Check whether normal scrolling actually clears it.
      const offsets = [];
      for (let parent = el.parentElement; parent; parent = parent.parentElement)
        offsets.push([parent, parent.scrollLeft, parent.scrollTop]);
      const x = window.scrollX, y = window.scrollY;
      try {
        el.scrollIntoView({block: 'center', inline: 'nearest', behavior: 'instant'});
        const a = rect(el), f = footer ? rect(footer) : null;
        const area = intersection(a, f);
        const hit = document.elementFromPoint((a.left+a.right)/2, (a.top+a.bottom)/2);
        row.after_scroll = {canvas: a, footer: f, footer_overlap_px2: round(area),
          center_hit: hit === el || el.contains(hit),
          within_viewport: a.top >= -1 && a.bottom <= innerHeight + 1};
      } finally {
        for (const [parent, left, top] of offsets)
          parent.scrollTo({left, top, behavior: 'instant'});
        window.scrollTo({left: x, top: y, behavior: 'instant'});
      }
    }
    return row;
  });
  const errorLike = /エラー|error|できません|未対応|unsupported|使えません/i;
  const errorNodes = [...document.querySelectorAll('[role=alert], [class*=error], [id*=error], p, li, div, span')]
    .filter((el) => visible(el) && el.children.length === 0 && errorLike.test(el.textContent || ''));
  const isErrorMessage = el => el.closest('[role=alert], .error, [aria-invalid=true]')
    || /^(?:エラー|error|unsupported|未対応)(?:[：:\\s]|$)/i.test(text(el));
  const errorTexts = errorNodes.filter(isErrorMessage).map(text).filter(Boolean);
  const errorLikeProse = errorNodes.filter(el => !isErrorMessage(el)).map(text).filter(Boolean);
  const overlays = [...document.querySelectorAll(
      '[data-ticker], [class*=ticker], [data-floating], [class*=floating], [class*=float-]')]
    .filter(visible);
  const victims = [...document.querySelectorAll('h1, h2, canvas, button, a[href], select, input')]
    .filter(visible);
  const overlayOverlaps = [];
  for (const overlay of overlays) {
    const a = rect(overlay);
    for (const victim of victims) {
      if (overlay.contains(victim) || victim.contains(overlay)) continue;
      const b = rect(victim);
      const area = Math.max(0, Math.min(a.right, b.right) - Math.max(a.left, b.left))
        * Math.max(0, Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top));
      if (area > 0) overlayOverlaps.push({overlay: label(overlay),
        target: label(victim) || text(victim).slice(0, 40), overlap_px2: round(area)});
    }
  }
  const root = document.documentElement;
  const bodyText = (document.body ? document.body.innerText : '').replace(/\\s+/g, ' ').trim();
  return {
    hash: location.hash.replace(/^#/, ''),
    active_views: [...document.querySelectorAll('[data-ui-view][id]')].filter(visible).map(el => el.id),
    title: document.title, headings, heading_scopes: headingScopes,
    viewport: {width: innerWidth, height: innerHeight},
    overflow_px: Math.max(0, root.scrollWidth - root.clientWidth),
    broken_images: brokenImages, hidden_image_candidates: hiddenImageCandidates,
    unrendered_markup: unrendered,
    child_scrollers: scrollers,
    canvases, footer: footerRect,
    error_texts: errorTexts, error_like_prose: errorLikeProse,
    overlay_overlaps: overlayOverlaps,
    signature: JSON.stringify([document.title, headings, bodyText.slice(0, 2000)]),
  };
}"""

_DISCOVER = """html => {
  const doc = new DOMParser().parseFromString(html, 'text/html');
  return [...doc.querySelectorAll('[data-ui-view][id]')].map(el => el.id);
}"""
_VIEW_READY = """route => {
  const views = [...document.querySelectorAll('[data-ui-view][id]')].filter(el =>
    el.checkVisibility({visibilityProperty: true}) &&
    el.getBoundingClientRect().width > 0 && el.getBoundingClientRect().height > 0);
  return location.hash.slice(1) === route && views.length === 1 &&
    views[0].id === route && !views[0].querySelector(':scope>[data-ui-view-wait]');
}"""


def _duplicates(values):
    seen, dupes = set(), []
    for value in values:
        if value in seen and value not in dupes:
            dupes.append(value)
        seen.add(value)
    return dupes


def _intentional_scroll(row):
    """Only declared, focusable-by-contract and measured scrollers are allowed."""
    kind = row.get("contract")
    if kind == "clipped-hint":
        return (type(row.get("client_width")) is int and 0 <= row["client_width"] <= 1
                and type(row.get("client_height")) is int and 0 <= row["client_height"] <= 1
                and type(row.get("scroll_width")) is int
                and row["scroll_width"] > row["client_width"] + 1
                and row.get("position") == "absolute"
                and row.get("clip_path") == "inset(50%)"
                and row.get("overflow_x") == "hidden")
    return (kind in ("math", "table", "table-header")
            and row.get("overflow_x") in ("auto", "scroll")
            and type(row.get("client_width")) is int and row["client_width"] > 0
            and type(row.get("scroll_width")) is int and row["scroll_width"] > row["client_width"] + 1
            # Match platform_adapter.horizontal_scroll_checkpoint: a horizontal
            # waiver must not hide vertical clipping or missing observations.
            and row.get("overflow_y") in ("auto", "scroll", "hidden", "clip", "visible")
            and type(row.get("client_height")) is int and row["client_height"] > 0
            and type(row.get("scroll_height")) is int and row["scroll_height"] >= row["client_height"]
            and not (row["overflow_y"] in ("hidden", "clip")
                     and row["scroll_height"] > row["client_height"] + .5)
            and isinstance(row.get("aria_label"), str) and bool(row["aria_label"].strip())
            and row.get("role") in ("group", "region")
            and type(row.get("tab_index")) is int and row["tab_index"] >= 0
            and row.get("restored") is True
            and type(row.get("scroll_range")) in (int, float)
            and row["scroll_width"] - row["client_width"] - 1 <= row["scroll_range"]
            <= row["scroll_width"] - row["client_width"] + 1)


def judge(record: dict) -> list[dict]:
    """One observed tour record -> checks. Pure: the page is not needed."""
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
    width = record["viewport"]["width"]
    ok("mobile_viewport", 0 < width <= mobile_probe.MAX_MOBILE_WIDTH, f"innerWidth={width}")
    ok("no_page_errors", not record["page_errors"],
       "; ".join(record["page_errors"][:LISTED]) if record["page_errors"] else "")
    dup_errors = _duplicates(record["page_errors"]) + _duplicates(record.get("console_errors", []))
    ok("no_duplicate_page_errors", not dup_errors, "; ".join(dup_errors[:LISTED]))

    planned = record.get("expected_routes", [])
    views = record.get("views", {})
    plan_ok = (isinstance(planned, list) and bool(planned)
               and all(isinstance(r, str) and r for r in planned)
               and len(set(planned)) == len(planned)
               and isinstance(views, dict) and set(views) == set(planned)
               and all(isinstance(views[r], dict) for r in planned)
               and type(record.get("expected_route_count")) is int
               and len(planned) == record["expected_route_count"])
    ok("route_plan_complete", plan_ok,
       f"{len(views) if isinstance(views, dict) else 0} view(s) for "
       f"{len(planned) if isinstance(planned, list) else 0} planned route(s), "
       f"expected exactly {record.get('expected_route_count')}")
    if not plan_ok:
        return checks

    previous = record.get("initial_signature")
    if not ok("initial_view_observed", isinstance(previous, str) and bool(previous.strip()),
              "initial signature missing or invalid"):
        return checks
    for route in planned:
        seen = views[route]
        signature = seen.get("signature")
        updated = (isinstance(previous, str) and bool(previous.strip())
                   and isinstance(signature, str) and bool(signature.strip())
                   and signature != previous)
        ok(f"view_updates:{route}", seen.get("hash") == route and updated,
           f"hash={seen.get('hash')!r}" if seen.get("hash") != route
           else "" if updated else "view signature missing, invalid or unchanged after hashchange")
        previous = signature
        if record.get("declared_views"):
            ok(f"active_view:{route}", seen.get("active_views") == [route],
               f"active views={seen.get('active_views')!r}")
        ok(f"no_horizontal_overflow:{route}",
           seen["overflow_px"] <= mobile_probe.OVERFLOW_TOLERANCE_PX,
           f"overflow {seen['overflow_px']}px")
        ok(f"no_broken_images:{route}", not seen["broken_images"],
           "; ".join(f"src={img['src']!r} naturalWidth={img['natural_width']}"
                     for img in seen["broken_images"][:LISTED]))
        ok(f"no_unrendered_markup:{route}", not seen["unrendered_markup"],
           "; ".join(seen["unrendered_markup"][:LISTED]))
        unintended = [row for row in seen["child_scrollers"] if not _intentional_scroll(row)]
        ok(f"no_unintended_child_h_scroll:{route}", not unintended,
           "; ".join(f"{s.get('selector', '?')} {s.get('scroll_width', '?')}px in {s.get('client_width', '?')}px"
                     for s in unintended[:LISTED]))
        clipped = [c for c in seen["canvases"]
                   if c["left"] < -mobile_probe.OVERFLOW_TOLERANCE_PX
                   or c["right"] > width + mobile_probe.OVERFLOW_TOLERANCE_PX]
        ok(f"canvas_in_viewport:{route}", not clipped,
           "; ".join(f"{c['selector']} left={c['left']} right={c['right']} viewport={width}"
                     for c in clipped[:LISTED]))
        covered = [c for c in seen["canvases"] if c["footer_overlap_px2"] > 0
                   and not (c.get("after_scroll", {}).get("footer_overlap_px2") == 0
                            and c["after_scroll"].get("center_hit") is True
                            and c["after_scroll"].get("within_viewport") is True)]
        ok(f"canvas_not_under_footer:{route}", not covered,
           "; ".join(f"{c['selector']} initial overlap {c['footer_overlap_px2']}px2; after scroll {c.get('after_scroll', {})}"
                     for c in covered[:LISTED]))
        dup_titles = [title for _, title in _duplicates(
            (row["scope"], row["title"]) for row in seen["heading_scopes"])]
        ok(f"no_duplicate_titles:{route}", not dup_titles, "; ".join(dup_titles[:LISTED]))
        dup_texts = _duplicates(seen["error_texts"])
        ok(f"no_duplicate_errors:{route}", not dup_texts, "; ".join(dup_texts[:LISTED]))
        ok(f"no_overlay_overlap:{route}", not seen["overlay_overlaps"],
           "; ".join(f"{o['overlay']} over {o['target']} ({o['overlap_px2']}px2)"
                     for o in seen["overlay_overlaps"][:LISTED]))
    return checks


def probe(target: str, *, routes=(), expected_route_count: int = EXPECTED_ROUTE_COUNT,
          browser_name: str = "webkit", timeout_ms: int = 30000,
          settle_ms: int = 500) -> dict:
    """Tour every planned (or discovered) hash route at mobile width; one judged record."""
    if browser_name not in BROWSERS:
        raise ValueError(f"browser must be one of {BROWSERS}")
    planned = [route.lstrip("#") for route in routes]
    if planned and (len(set(planned)) != len(planned) or not all(planned)):
        raise ValueError("routes must be nonempty and unique")
    if expected_route_count < 1:
        raise ValueError("expected_route_count must be positive")
    url = mobile_probe.page_url(target)                 # input errors before any browser launches
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise ValueError("Playwright is not installed; probing needs it (judge does not)") from exc
    record = {"schema": SCHEMA, "url": url, "browser": browser_name,
              "device": mobile_probe.DEVICE, "emulation": True, "real_device": False,
              "expected_route_count": len(planned) if planned else expected_route_count}
    with sync_playwright() as pw:
        browser = getattr(pw, browser_name).launch()
        try:
            context = browser.new_context(**mobile_probe.context_options(pw.devices, browser_name))
            page = context.new_page()
            page_errors, console_errors = [], []
            page.on("pageerror", lambda exc: page_errors.append(str(exc)[:300]))
            page.on("console", lambda msg: console_errors.append(msg.text[:300]) if msg.type == "error" else None)
            try:
                response = page.goto(url, wait_until="load", timeout=timeout_ms)
                record["http_status"] = response.status if response else None
                if settle_ms:
                    page.wait_for_timeout(settle_ms)
                initial = page.evaluate(_OBSERVE)
                record["viewport"] = initial["viewport"]
                # The router can park inactive views outside the live DOM.
                # Read the same browser response, not unrelated nested anchors.
                declared = page.evaluate(_DISCOVER, response.text()) if response else []
                record["declared_views"] = declared
                if not planned:
                    planned = [route for route in declared if route != "home"]
                # Start the tour at a distinct, observed view when the input
                # already opens the first planned route.
                if planned and initial.get("active_views") == [planned[0]] and "home" in declared:
                    page.evaluate("() => { location.hash = 'home'; }")
                    page.wait_for_function(_VIEW_READY, arg="home", timeout=timeout_ms)
                    initial = page.evaluate(_OBSERVE)
                record["initial_signature"] = initial["signature"]
                record["expected_routes"] = list(planned)
                record["views"] = {}
                for route in planned:
                    page.evaluate("(route) => { location.hash = route; }", route)
                    if declared:
                        page.wait_for_function(_VIEW_READY, arg=route, timeout=timeout_ms)
                    if settle_ms:
                        page.wait_for_timeout(settle_ms)
                    record["views"][route] = page.evaluate(_OBSERVE)
            except Exception as exc:                    # a stuck page is a failed record, not a crash
                record.setdefault("load_error", f"{type(exc).__name__}: {str(exc).splitlines()[0][:300]}")
            record["page_errors"] = page_errors
            record["console_errors"] = console_errors
        finally:
            browser.close()
    record["checks"] = judge(record)
    record["status"] = "pass" if all(c["ok"] for c in record["checks"]) else "fail"
    return record


def summary_line(record: dict) -> str:
    if record.get("load_error"):
        return f"fail {record['url']} load_error={record['load_error']}"
    failed = ",".join(c["name"] for c in record["checks"] if not c["ok"]) or "-"
    return (f"{record['status']:4} {record['url']} {record['browser']}/{record['device']} "
            f"viewport={record['viewport']['width']}x{record['viewport']['height']} "
            f"routes={len(record.get('views', {}))}/{record.get('expected_route_count')} "
            f"page_errors={len(record['page_errors'])} failed={failed}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("target", help="/tools/ URL or local HTML file")
    parser.add_argument("--route", action="append", default=[],
                        help="hash route to tour, without '#' (repeatable; default: discover declared view IDs)")
    parser.add_argument("--expect-route-count", type=int, default=EXPECTED_ROUTE_COUNT,
                        help="discovered routes must number exactly this (default 20, the /tools/ sub-pages)")
    parser.add_argument("--browser", choices=BROWSERS, default="webkit",
                        help="engine for the iPhone profile (default webkit, closest to Mobile Safari)")
    parser.add_argument("--timeout-ms", type=int, default=30000)
    parser.add_argument("--settle-ms", type=int, default=500, help="wait after load/hashchange for rendering")
    parser.add_argument("--json", action="store_true", help="print the record as JSON")
    parser.add_argument("--out", help="also write the record as JSON here")
    args = parser.parse_args(argv)
    try:
        record = probe(args.target, routes=tuple(args.route),
                       expected_route_count=args.expect_route_count,
                       browser_name=args.browser, timeout_ms=args.timeout_ms,
                       settle_ms=args.settle_ms)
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
