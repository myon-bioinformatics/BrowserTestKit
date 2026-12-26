"""Browser sweep for switchable CSS layout presets (pswb-layout-presets/1).

Transferred from PySaiyanWeBoo's ``tools/layout_presets.py`` so BrowserTestKit
owns Playwright viewport overflow/overlap verification while PySaiyanWeBoo keeps
CSS and radio-control generation (``layout_presets_css``, ``layout_switch_html``).

``sweep()`` (Playwright, imported lazily) opens a page at each width, clicks each
preset's radio like a person would, and checks the layout: no horizontal overflow,
and the listed items neither overlap nor leave the viewport. Several presets may
pass; all passing presets are recorded as candidates (``pswb-layout-candidates/1``).

    python -m btklib.layout_presets sweep viewer.html --presets layout-presets.json \\
        --widths 320 384 768 1280 --items ".ui-matrix-tiles li" --out candidates.json
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

__all__ = [
    "SCHEMA",
    "CANDIDATES",
    "MAX_PRESETS",
    "validate_presets",
    "sweep",
    "candidates",
    "main",
]

SCHEMA = "pswb-layout-presets/1"
CANDIDATES = "pswb-layout-candidates/1"
MAX_PRESETS = 12

_PRESET_ID = re.compile(r"[a-z][a-z0-9-]{0,31}")
_PRESET_VAR = re.compile(r"--ui-[a-z][a-z0-9-]{0,47}")
_PRESET_VALUE = re.compile(r"(?:0|\d{1,4}(?:\.\d{1,3})?(?:px|rem|em|%|vw|fr))")

_CHECK_JS = r"""items => {
  const failed = [], de = document.documentElement;
  if (de.scrollWidth > de.clientWidth + 0.5) failed.push('horizontal_overflow');
  const boxes = [...document.querySelectorAll(items)].filter(e => e.getClientRects().length)
    .map(e => e.getBoundingClientRect());
  if (boxes.length === 0) failed.push('no_items');
  boxes.forEach((r, i) => { if (r.left < -0.5 || r.right > innerWidth + 0.5) failed.push('outside:' + i); });
  for (let i = 0; i < boxes.length; i++) for (let j = i + 1; j < boxes.length; j++) {
    const a = boxes[i], b = boxes[j];
    if (Math.min(a.right, b.right) - Math.max(a.left, b.left) > 0.5 &&
        Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 0.5) failed.push('overlap:' + i + ':' + j);
  }
  return {failed: failed.slice(0, 20), items: boxes.length};
}"""


def validate_presets(spec: Any) -> dict[str, Any]:
    """Validate a ``pswb-layout-presets/1`` document before sweeping in a browser.

    🧬 PySaiyanWeBoo owns the schema (``validate_layout_presets``); this is its mirror, kept so that the sweep does not
    import the page builder. tests/python/test_layout_presets.py fails when the two give different verdicts.
    """
    if not isinstance(spec, dict) or spec.get("schema") != SCHEMA:
        raise ValueError(f"expected schema {SCHEMA}")
    presets = spec.get("presets")
    if not isinstance(presets, list) or not 1 <= len(presets) <= MAX_PRESETS:
        raise ValueError(f"presets must list 1..{MAX_PRESETS} entries")
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    names: set[str] | None = None
    for preset in presets:
        if not isinstance(preset, dict) or set(preset) - {"id", "label", "vars", "note"}:
            raise ValueError("a preset has id, label, vars and an optional note")
        pid, label, values = preset.get("id"), preset.get("label"), preset.get("vars")
        if not isinstance(pid, str) or not _PRESET_ID.fullmatch(pid) or pid in seen:
            raise ValueError(f"preset id must be a unique lowercase token: {pid!r}")
        if not isinstance(label, str) or not label.strip() or len(label) > 60:
            raise ValueError(f"preset {pid}: label must be 1..60 characters")
        if not isinstance(values, dict) or not values:
            raise ValueError(f"preset {pid}: vars must be a nonempty object")
        for name, value in values.items():
            if not _PRESET_VAR.fullmatch(name) or not isinstance(value, str) or not _PRESET_VALUE.fullmatch(value):
                raise ValueError(f"preset {pid}: {name}: {value!r} is not a --ui-* length")
        if names is not None and set(values) != names:
            raise ValueError(f"preset {pid}: every preset must set the same variables")
        names = set(values)
        note = preset.get("note", "")
        if not isinstance(note, str) or len(note) > 120:
            raise ValueError(f"preset {pid}: note must be at most 120 characters")
        seen.add(pid)
        out.append({"id": pid, "label": label, "vars": dict(values), "note": note})
    default = spec.get("default", out[0]["id"])
    if default not in seen:
        raise ValueError(f"default preset {default!r} is not listed")
    return {"default": default, "presets": out}


def sweep(url: str, spec: Any, widths: list[int], *, items: str, height: int = 800, browser: Any = None) -> dict[str, Any]:
    """Try every preset at every width with a real click; all passing presets are candidates."""
    data = validate_presets(spec)
    if not widths or any(type(w) is not int or not 240 <= w <= 3840 for w in widths):
        raise ValueError("widths must be integers from 240 to 3840")
    if not isinstance(items, str) or not items.strip():
        raise ValueError("items must be a CSS selector")
    from playwright.sync_api import sync_playwright

    rows: list[dict[str, Any]] = []
    with sync_playwright() as pw:
        engine = browser or pw.chromium.launch()
        try:
            for width in widths:
                page = engine.new_page(viewport={"width": width, "height": height})
                try:
                    page.goto(url)
                    for preset in data["presets"]:
                        page.locator(f'input[name="ui-layout"][value="{preset["id"]}"]').click()
                        page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
                        result = page.evaluate(_CHECK_JS, items)
                        rows.append({
                            "preset": preset["id"],
                            "width": width,
                            "ok": not result["failed"],
                            "failed": result["failed"],
                            "items": result["items"],
                        })
                finally:
                    page.close()
        finally:
            if browser is None:
                engine.close()
    return candidates(data, rows)


def candidates(data: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any]:
    """``pswb-layout-candidates/1``: per preset, the widths that passed and failed; per width, the passing presets."""
    presets = {p["id"]: {"passed": [], "failed": []} for p in data["presets"]}
    by_width: dict[str, list[str]] = {}
    for row in rows:
        presets[row["preset"]]["passed" if row["ok"] else "failed"].append(row["width"])
        by_width.setdefault(str(row["width"]), [])
        if row["ok"]:
            by_width[str(row["width"])].append(row["preset"])
    return {
        "schema": CANDIDATES,
        "default": data["default"],
        "presets": presets,
        "by_width": by_width,
        "every_width_has_a_candidate": all(by_width.values()),
        "observations": rows,
    }


def _load(path: str | Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sweep_parser = sub.add_parser("sweep")
    sweep_parser.add_argument("url", help="http(s) URL or a local HTML file")
    sweep_parser.add_argument("--presets", required=True)
    sweep_parser.add_argument("--widths", nargs="+", type=int, default=[320, 384, 768, 1280])
    sweep_parser.add_argument("--items", required=True, help="CSS selector of the boxes that must not overlap")
    sweep_parser.add_argument("--out")
    args = parser.parse_args(argv)
    try:
        url = args.url if re.match(r"https?://", args.url) else Path(args.url).resolve().as_uri()
        result = sweep(url, _load(args.presets), args.widths, items=args.items)
        text = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
        if args.out:
            Path(args.out).write_text(text, encoding="utf-8")
        for width, ids in result["by_width"].items():
            print(f"{width}px: {', '.join(ids) or 'no preset holds'}")
        return 0 if result["every_width_has_a_candidate"] else 1
    except (OSError, ValueError, UnicodeError) as exc:
        parser.exit(2, f"layout presets: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
