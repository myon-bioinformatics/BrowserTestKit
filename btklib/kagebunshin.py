"""Judge several real-pointer hover targets at once, each on its own page.

A page has one mouse pointer, so one cursor cannot hover two controls together.
Each target therefore gets a fresh browser context. The pointer moves to the
target's integer centre, and the record keeps the hit, whether the target is
`:hover`, the CSS cursor keyword, and elements that became visible only after
that hover. Geometry stays an observation: a covered centre fails the hover
judgment, and a ratio is not computed here.

    python -m btklib.kagebunshin PAGE --target id:save --target css:#menu

PAGE is a file or an http(s) URL. `--target` repeats. `--workers` defaults to
the same bound as `browser_execution.workerBudget`: at most 4, and at most the
CPU count and one worker per 2 GiB. Records stay in target order.

Exit codes: 0 every target passed, 1 a target failed, 2 input or launch error.
"""
from __future__ import annotations

import argparse
import json
import multiprocessing
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "cursor-probe/1"
RUN_SCHEMA = "cursor-probe-run/1"
BROWSERS = ("chromium", "firefox", "webkit")
DEFAULT_VIEWPORT = {"width": 1280, "height": 800}

_HIT = """(el, [x, y]) => {
  const top = document.elementFromPoint(x, y);
  return {
    tag: top ? top.tagName.toLowerCase() : null,
    id: top && top.id ? top.id : null,
    self: !!top && (top === el || el.contains(top)),
    cursor: top ? getComputedStyle(top).cursor : null,
  };
}"""
_VISIBLE = """() => [...document.querySelectorAll('[id]')].filter(el => {
  const style = getComputedStyle(el);
  if (style.display === 'none' || style.visibility === 'hidden' || Number(style.opacity) === 0) return false;
  const box = el.getBoundingClientRect();
  return box.width > 0 && box.height > 0;
}).map(el => el.id)"""
_HOVERED = """el => el.matches(':hover') || !!el.querySelector(':hover')"""


class ProbeError(ValueError):
    """The command cannot start: bad input, or Playwright is missing."""


def worker_budget(override: int | None = None) -> int:
    """Same bound as btklib/browser_execution.mjs workerBudget."""
    if override is not None:
        if type(override) is not int or isinstance(override, bool) or not 1 <= override <= 32:
            raise ProbeError("workers must be an integer from 1 to 32")
        return override
    cpus = os.cpu_count() or 1
    memory = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") if hasattr(os, "sysconf") else 2 * 1024 ** 3
    return max(1, min(4, cpus, memory // (2 * 1024 ** 3) or 1))


def page_url(page: str) -> str:
    if "://" in page:
        parsed = urlparse(page)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ProbeError("page must be a file, or an http or https URL")
        return page
    path = Path(page)
    if not path.is_file():
        raise ProbeError(f"{page}: no such file")
    return path.resolve().as_uri()


def _keyword(cursor) -> str:
    from btklib.input_hud import cursor_keyword
    return cursor_keyword(cursor)


def _fail(target: str, reason: str, **extra) -> dict:
    record = {"schema": SCHEMA, "target": target, "status": "fail", "reason": reason,
              "hovered": False, "hit": None, "cursor": None, "point": None, "revealed": []}
    record.update(extra)
    return record


def judge(page, target: str, *, timeout_ms: int = 5000) -> dict:
    """Hover one target on an existing page and return one cursor-probe/1 record."""
    import btk
    from btklib.interaction import press_point

    try:
        locator, _unique = btk._action_locator(page, target)
        if target.startswith("css:"):
            locator = locator.first
        locator.scroll_into_view_if_needed(timeout=timeout_ms)
        locator.wait_for(state="visible", timeout=timeout_ms)
    except Exception as exc:
        return _fail(target, "missing", detail=str(exc).splitlines()[0][:160])
    viewport = page.viewport_size or page.evaluate("() => ({width: innerWidth, height: innerHeight})")
    box = locator.bounding_box()
    try:
        point = press_point(box, viewport)
    except ValueError as exc:
        return _fail(target, "offscreen", detail=str(exc)[:160])
    page.mouse.move(0, 0)
    before = set(page.evaluate(_VISIBLE))
    page.mouse.move(point["x"], point["y"])
    hit = locator.evaluate(_HIT, [point["x"], point["y"]])
    hovered = bool(locator.evaluate(_HOVERED))
    revealed = [name for name in page.evaluate(_VISIBLE) if name not in before]
    cursor = _keyword(hit.get("cursor"))
    reason = "hovered" if hit.get("self") and hovered else "covered" if not hit.get("self") else "not-hovered"
    return {
        "schema": SCHEMA,
        "target": target,
        "status": "pass" if reason == "hovered" else "fail",
        "reason": reason,
        "hovered": hovered,
        "hit": {"tag": hit.get("tag"), "id": hit.get("id"), "self": bool(hit.get("self"))},
        "cursor": cursor,
        "point": {"x": point["x"], "y": point["y"]},
        "revealed": revealed,
    }


def _judge_batch(job: dict) -> list[tuple[int, dict]]:
    """One worker process: its own browser, one fresh context per target."""
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from playwright.sync_api import sync_playwright

    records = []
    with sync_playwright() as playwright:
        browser = getattr(playwright, job["browser"]).launch()
        try:
            for index, target in job["targets"]:
                context = browser.new_context(viewport=job["viewport"])
                try:
                    page = context.new_page()
                    page.goto(job["url"], wait_until="load", timeout=job["timeout_ms"])
                    record = judge(page, target, timeout_ms=job["timeout_ms"])
                except Exception as exc:
                    record = _fail(target, "error", detail=str(exc).splitlines()[0][:160])
                finally:
                    context.close()
                record["browser"] = job["browser"]
                record["viewport"] = dict(job["viewport"])
                records.append((index, record))
        finally:
            browser.close()
    return records


def probe(page: str, targets: list[str], *, browser: str = "chromium", workers: int | None = None,
          viewport: dict | None = None, timeout_ms: int = 5000) -> dict:
    """Run one real-pointer hover judgment per target, in parallel, and keep input order."""
    if browser not in BROWSERS:
        raise ProbeError("browser must be chromium, firefox, or webkit")
    if not targets or any(not isinstance(target, str) or not target.strip() for target in targets):
        raise ProbeError("pass at least one --target")
    if type(timeout_ms) is not int or isinstance(timeout_ms, bool) or not 1 <= timeout_ms <= 120000:
        raise ProbeError("timeout-ms must be an integer from 1 to 120000")
    url = page_url(page)
    size = dict(viewport or DEFAULT_VIEWPORT)
    if set(size) != {"width", "height"} or any(type(size[key]) is not int or size[key] < 1 for key in size):
        raise ProbeError("viewport must be positive integer width and height")
    try:
        import playwright.sync_api  # noqa: F401
    except ImportError as exc:
        raise ProbeError("cursor probe needs Playwright") from exc
    count = min(worker_budget(workers), len(targets))
    batches = [[] for _ in range(count)]
    for index, target in enumerate(targets):
        batches[index % count].append((index, target.strip()))
    jobs = [{"browser": browser, "url": url, "viewport": size, "timeout_ms": timeout_ms, "targets": batch}
            for batch in batches if batch]
    ordered: list[dict | None] = [None] * len(targets)
    context = multiprocessing.get_context("spawn")
    with ProcessPoolExecutor(max_workers=count, mp_context=context) as pool:
        for batch in pool.map(_judge_batch, jobs):
            for index, record in batch:
                ordered[index] = record
    records = [record for record in ordered if record is not None]
    if len(records) != len(targets):
        raise ProbeError("a worker returned no record")
    return {"schema": RUN_SCHEMA, "url": url, "browser": browser, "workers": count,
            "viewport": size, "records": records}


def _line(record: dict) -> str:
    cursor = record.get("cursor") or "-"
    return f"{record['status']} {record['target']} {record['reason']} cursor={cursor}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="btklib.kagebunshin", description=__doc__.split("\n\n")[0])
    parser.add_argument("page", help="file path or http(s) URL")
    parser.add_argument("--target", action="append", required=True, help="btk locator; repeat for each hover judgment")
    parser.add_argument("--browser", choices=BROWSERS, default="chromium")
    parser.add_argument("--workers", type=int, default=None, help="parallel pages, 1..32; default is the worker budget")
    parser.add_argument("--viewport", default="1280x800", help="WIDTHxHEIGHT in CSS px")
    parser.add_argument("--timeout-ms", type=int, default=5000)
    parser.add_argument("--json", action="store_true", help="write the cursor-probe-run/1 document")
    parser.add_argument("--out", help="write the JSON document to this path")
    args = parser.parse_args(argv)
    try:
        width, height = args.viewport.lower().split("x", 1)
        document = probe(args.page, args.target, browser=args.browser, workers=args.workers,
                         viewport={"width": int(width), "height": int(height)}, timeout_ms=args.timeout_ms)
    except (ProbeError, ValueError) as exc:
        print(f"kagebunshin: {exc}", file=sys.stderr)
        return 2
    if args.json or args.out:
        text = json.dumps(document, ensure_ascii=False, indent=1) + "\n"
        if args.out:
            Path(args.out).write_text(text, encoding="utf-8")
        if args.json:
            sys.stdout.write(text)
    else:
        for record in document["records"]:
            print(_line(record))
    return 1 if any(record["status"] != "pass" for record in document["records"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
