# Element Annotation Overlay, Highlight CSS, and TAP Assertions

`btklib/element_overlay.py` (Python stdlib-only; Node calls it through `vendor/py_launch.cjs`) provides target coordinate calculation, annotation overlay rendering, DOM highlight CSS generation, and Poku-style zero-dependency TAP element assertions.

It absorbs key capabilities from:
- **SeleniumBase & Midscene**: DOM element highlight CSS rules (`build_highlight_css`) for pre-screenshot visual indication.
- **Callstack agent-device & Midscene**: Bounding box target annotations (`[1]`, `[2]`, label badges, `x, y, w, h`, role, selector) and SVG overlay generation (`render_svg_overlay`).
- **Poku & PuppetSharp**: Zero-dependency TAP assertion formatting (`assert_elements`) and element trace digests.

## Python Command-Line Usage

```sh
# Annotate element coordinates and badges into JSON
python -S -m btklib.element_overlay --file elements.json --viewport 1280x720

# Filter elements by search query and generate SVG overlay diagram
python -S -m btklib.element_overlay --file elements.json --find "submit" --format svg --out overlay.svg

# Run zero-dependency TAP element assertions
python -S -m btklib.element_overlay --file elements.json --assert-role button --assert-min-count 1 --format tap

# Generate CSS highlight rules for pre-screenshot DOM injection
python -S -m btklib.element_overlay --file elements.json --format css --color "#ff0055"
```

## Python One-Liners (`python -m` / `python -c`)

```sh
# One-liner module CLI after installation
python -m btklib.element_overlay --file elements.json --format tap

# Python one-liner code snippet
python -S -c "from btklib import element_overlay; print(element_overlay.build_highlight_css(['#submit-btn', '.btn-primary']))"
```

## From Node

There is one implementation, the Python file: Node runs it through the kit's launcher (the Node twin
`element_overlay.mjs` was removed so the marks and boxes are drawn in one place).

```sh
node vendor/py_launch.cjs --env-var BTK_PYTHON --site btklib/element_overlay.py --file elements.json --format svg --shape rect
```

## Flow sibling collision evidence

`overlay_collisions(groups, slack=1)` accepts groups of `[label, [x, y, width, height, fixed]]` in page pixels and returns `(findings, marks)`. It compares only siblings in each group; an intersection must exceed the tolerance on both axes. Repeated labels remain distinct by input position and the exact overlapping boxes are returned for annotation. Invalid geometry or tolerance is rejected rather than counted as a clean result. PSWB/Portfolio may supply their own DOM group extraction; the geometry and marks belong here. No browser or UI library is required for this calculation.

## Evidence Schema (`btk-element-overlay/1`)

The overlay accepts finite numeric coordinates, excluding booleans. Elements with
missing or invalid coordinates, non-positive dimensions, or overflowing bounds
are skipped; invalid viewport dimensions are ignored. An explicitly supplied
coordinate takes precedence over its alias even when invalid.

Coordinates and centers use binary64 operations:
`floor(value * 100 + 0.5) / 100`, with half ties toward positive infinity
(`0.125` → `0.13`, `-0.125` → `-0.12`). Values with magnitude at least `2**52`
are already integral and bypass scaling. This is a binary floating-point rule,
not exact decimal arithmetic.

Output data adheres to schema `btk-element-overlay/1`:

```json
{
  "schema": "btk-element-overlay/1",
  "count": 1,
  "viewport": { "width": 1280, "height": 720 },
  "items": [
    {
      "index": 1,
      "label": "1",
      "name": "Submit Form",
      "role": "button",
      "selector": "#submit-btn",
      "x": 100.0,
      "y": 200.0,
      "width": 120.0,
      "height": 40.0,
      "cx": 160.0,
      "cy": 220.0,
      "clipped": false
    }
  ]
}
```

### Numeric and output parity

- Geometry uses binary64 numbers. Booleans, strings, null, NaN and infinities
  are invalid coordinates. Width and height must be strictly positive before
  rounding; a tiny positive dimension can therefore be reported as zero.
- An invalid element is skipped without consuming an index. Invalid viewports
  become `null`. Viewport strings use ASCII digits in `WxH` form (case-insensitive
  `x`) with optional surrounding ASCII whitespace; viewport objects use positive finite dimensions without rounding.
- Clipping compares the original, unrounded bounds with the viewport. Touching
  its edge is allowed; any negative origin or right/bottom bound beyond the
  edge is clipped. No viewport means `clipped: false`.
- JSON parity means equal records parsed as binary64, including every numeric value;
  whitespace and representations such as `1` versus `1.0` may differ.
- SVG parity means identical strings. Integral values use exact decimal text;
  fractional values use 17 significant digits, half-away-from-zero formatting,
  and normalized exponents. This preserves binary64 precision instead of
  truncating geometry to six significant digits. Negative zero renders as `0`.
- Text metadata (`name`, `label`, `text`, `innerText`, `role`, `selector`, `id`)
  is expected to contain strings. Empty names/selectors fall back to the next
  name field or element ID.
- `--format svg --shape rect|ellipse|triangle|arrow` (with `--label-field`, `--spotlight`) draws the 🔲 marks
  `btklib/evidence_gif.py` puts on screenshots instead of boxes and dots: both go through `mark_svg()`.
- A callout (pill, cushion, outline) keeps `EDGE_MARGIN` (12 px) from every viewport edge. It takes the first place
  beside the mark (right, below, above, left) that has that much room and covers no other mark or label. It also
  tries positions clamped to the margin if the preferred positions are blocked. Labels use the available width
  and wrap at character boundaries, keeping combining marks and common emoji sequences together. Each line is
  rendered at 16 px where space permits. The complete label block is used for placement, including all of its
  wrapped lines. evidence_gif's 🎬 capture overlay keeps the same margin and avoids the marks and wrapped labels.
- `--label-style` (or `label_style` on a mark) chooses the callout look. The default is `pill` (the current opaque
  rounded box). `band` is a strip above the viewport, 32 px high for a single row of one-line labels.
  `cushion` is a semi-transparent black seat (`fill-opacity` 0.7) with
  white letters. `outline` is white letters with a dark edge (`stroke`, `paint-order="stroke fill"`) and no seat.
  For `cushion`, contrast is measured on the colour after source-over compositing onto the page. For `outline`, it is
  white against the dark edge. `cushion` and `outline` stay at least 4.5:1 on white, black, mid grey, and saturated
  backgrounds. The default `pill` colour (`#e53935` with white letters) is left as it is.
  The GIF `frame` step does not take `label_style` (it is not in `MARK_KEYS`). A band SVG is taller than the
  viewport, and `draw_frame` pins the overlay at `top:0`, which would shift the marks down and paint the strip over
  the page. `band`, `cushion`, and `outline` remain available on `mark_svg()` and the CLI.
  Band labels are ordered by mark x and packed within 12 px side margins. A long label wraps inside its own
  block. When the next block cannot fit beside the others, it starts a new row. The strip grows above the
  viewport to keep all label text and the marks visible.


## Compare final HTML previews (one Chromium launch)

Preview complete generated documents unchanged. The batch API
`btk.chrome_preview_batch` takes local files or URLs; use `site_root` for one
publication tree or `site_roots` to preserve separate build roots. Each input
has a fresh Chromium browser context, even when both share the same origin.
For loopback-served files, the receipt identifies the source path and SHA-256.

For semantic regions, JSON maps a name to its selector in each document,
e.g. `{"display":["#old-preview","#new-preview"]}`.

```sh
python -S -m btklib.platform_adapter --preview before/index.html after/index.html \
  --site-roots before after --selectors regions.json --width 320 --height 800 \
  --output-dir evidence
```

Use `--pixels` only when needed: it captures both PNGs, runs the existing
image-diff backend and writes the 50%-opacity pixel overlay. Without it, the
optional evidence directory contains only the viewport-aligned rectangle
overlay (blue reference, red candidate). Same-sized rectangles can still
contain different text or pixels, and IoU alone cannot prove clickability.
The caller declares any required IoU/edge/coverage thresholds and retains
interaction, clipping and transient-frame contracts. Missing, ambiguous,
invisible and zero-area regions are not a successful match. The normal
layout observation preserves its own overlap/visibility findings.
This is a point observation after navigation and font readiness, not
a guarantee that all asynchronous app work or animation has completed.
The source must be trusted HTML; this is not a hardened isolation sandbox.

Do not add a browser build dependency to a repository solely to satisfy a
fleet count. Build or render with its existing provider, compare the final
output under the same viewport/theme/state, and retain static/terminal
checks where they are the correct boundary.
