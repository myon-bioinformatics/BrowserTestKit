# Platform matrix application adapters

`platform_probe.py collect` still defaults to the local SRI fixture. Its OS × engine ×
profile × mode workflow remains 42 environments (including optional Chrome/Edge).
No published-site request is added to that fixture lane.

The application lane (`.github/workflows/platform-apps.yml`) is retired. It observed the
published Flutter app (nine pages from `adapters/flutter.json`) and was removed together with
that adapter set on 2026-11-18, after flutter_navigation_basic was archived at 09:46 JST.
No adapter ships in this repository now. The adapter format, `platform_probe.py collect
--adapter`, `app_comparison.py` and `app_digest.py` stay and work with any adapter file you
provide. The adapter set (`btk-platform-adapters/1`) keeps pages that differ only by URL in one
file: `shared` holds the fields every page has, and `adapters` maps each id to what differs.
`--adapter FILE#ID` measures one of them, `--adapter FILE` measures all, and a single-adapter
file (`btk-platform-adapter/1`) works too. The earlier Flutter lane and its case record stay
in git history and in `docs/antipatterns.md`.

This is deliberately a selected-control contract, not a guarantee for every screen,
all painted text, or every app feature. Flutter's invisible semantics labels do not
have the same glyph metrics as its canvas. Their `scrollWidth` is not treated as
painted-text clipping; screenshots support visual inspection. No production Dart
changes, forced application clicks, or synthetic application state updates are used.
Flutter's opt-in accessibility placeholder is activated once: a centre tap/click
for Android's full-screen placeholder, or a DOM click for the off-screen desktop
placeholder. Polling never repeatedly dispatches activation events.
Application actions use measured integer centres with mouse or touch input and must
satisfy the app-specific postcondition. Flutter bypasses the ordinary DOM
`elementFromPoint` check because its semantics forward input to the canvas; its
real-input postcondition still fails when an overlay blocks the action.

```sh
python -m btklib.platform_probe collect --browser chromium --profile desktop \
  --adapter path/to/adapters.json#counter --widths 320 384 \
  --out app-results --evidence-dir app-results/counter/screenshots
python -S -m btklib.platform_probe merge app-results --out app-matrix/dataset.json
uv run --group pages python -m btklib.platform_probe render app-matrix/dataset.json --out app-matrix/index.html
```

`--url https://.../#/route` overrides the adapter URL, for example for a locally
served pinned app build. Only HTTP(S) targets without embedded credentials are
accepted. Point adapters only at test actions that are appropriate to execute.
Use a distinct evidence directory per environment/adapter.

## Adapter contract

An adapter is trusted JSON with `schema: btk-platform-adapter/1`, a stable `id`, a
`url`, disjoint CSS `elements`, and a `click` object. Every layout element must be
unique, have a nonzero visible box, fit inside the viewport, and not intersect any
other listed element. Ordinary DOM controls must also be unclipped and unobscured.
Do not list a container together with its child (intentional nesting is not overlap).
The rules are property checks rather than cross-engine pixel equality.

A consumer that keeps its pages as a spec table (adapter id to `page`,
optional `fragment`, `elements` and `click`) builds the documents with
`btklib.adapter_spec.build_adapter` / `build_adapter_set` instead of writing
the schema fields itself; the selectors and postconditions stay app-owned,
and `load_adapters` still validates the result when it is read back. The
builder is standard-library only, so a consumer that prints adapters without
BrowserTestKit installed can vendor that one file unchanged.

`click.target` must be listed in `elements`. `click.observe`, `attribute`, `before`
and `after` describe an application-state transition. `attribute: textContent`
observes exact text; other values observe a DOM attribute. JSON `null` means an
absent attribute. Before and after must differ. Missing or ambiguous elements fail
closed. Optional `bindings` map alphanumeric names to `{selector, text}` and resolve
exact visible semantics text to `[data-btk-probe="name"]` markers; markers are
refreshed after layout changes. This supports Flutter controls without stable ids.
`flutter_semantics: true` waits for Flutter's accessibility tree before binding.
Optional `provenance: {path, field}` names a same-site JSON file and the key path of
the build identity in it; the Flutter adapters read
`assets/assets/diagnostics/build_metadata.json` → `repository.revision.sha`, the commit
the Pages deployment was built from. The record keeps it as
`target.provenance` (`url`, `status`, `value`, `error`) and the summary prints
`build=<sha>`. It is reported, never gating: a missing file or field gives
`value: null` with the reason. Only relative paths without `..` are accepted.

Browser/OS facts live in `btklib/platform_facts.js` and are used by both lanes:
screen, window, viewport, DPR, safe areas, input/media preferences, platform and font
widths. Two font facts answer "does this page really show Meiryo here": `fonts.body_family` is the
stack the page declares (the body's computed `font-family`), and `fonts.meiryo` is whether the OS has
Meiryo (`"Meiryo", monospace` and `"Meiryo", serif` measure the same only when Meiryo itself draws the text;
`null` when the two generic fallbacks cannot be told apart). The summary prints `meiryo=yes|no|unknown`.
It is reported, never gating: most Linux and macOS machines lack Meiryo, and no font file can be bundled.
What the generated files ask for is checked offline, by exit code:
`python -S -m btklib.check_font_family out/` fails on a `font-family`, `font:` shorthand or Plotly `family`
that does not start with Meiryo (or `inherit`, `var(...)`, a monospace stack) and on a Plotly figure with no family. A shadow-isolated measuring probe avoids application CSS contaminating the
classic scrollbar measurement. Fixture-only library/SRI checks stay in the fixture.

## Width search, evidence and failures

The fixture retains its original monotonic binary search. Application layouts can
have passing islands around responsive breakpoints, so adapters scan widths in 8 px
steps from 256px to the initial viewport width, stopping at the first layout pass.
### Pixel values: an 8 px default, not a rule

Widths this kit picks on its own default to multiples of 8: the search grid
(`--width-step 8` from 256px, the first grid width above Windows WebKit's 250px floor)
and the click widths 320/384 px. That keeps runs, Ironmate tiles (160x320, 8px gap) and
the web-ui viewer on one grid, halves stay integral, and it matches Material's 8 dp
grid (its 4 dp half-step and the Material 3 window classes at 600/840 dp are on it too).

It is a convenience, so every value can be switched when the question needs it:

| Question | Use |
| --- | --- |
| Compare runs, tools and environments side by side | defaults: `--width-step 8`, `--widths 320 384` |
| Does a real device width work? | device widths, e.g. `--widths 390 412` (any width from 250 px) |
| Where exactly does a breakpoint flip? | `--width-step 1` (search from 250 px) and widths either side, e.g. `--widths 419 420` |

flutter_navigation_basic itself branches at 420, 560, 620, 720, 760, 900, 1000 and
1180 px; half of those (420, 620, 900, 1180) are not multiples of 8, so the 8 px grid
reports only the first passing sample and can miss a passing interval between grid
points. Use step 1 when an integer-pixel edge matters. Device
profiles always keep their real viewports (iPhone 390 px, Pixel 412 px). `collect` takes `--width-step` and `--widths`. Records keep the grid used in `width_search.step` and `low`. The screenshot comparison
and digest use the last requested click width (384px by default), so custom device
widths do not leave the report searching for an uncaptured 384px image.

`min_ok_width` is the **first sampled passing width**, not an exact minimum for an
8px search. It is **layout-only**, scoped to those bounds, the search grid and the current
viewport height, with the tested failures retained in `width_search.observations`. A
result at the search floor (256px, or 250px with step 1) is lower-bound-censored: it says
nothing about narrower widths (Windows WebKit refuses viewports below 250 px). The first passing width and explicit
`--widths` also receive independent real clicks; a click failure
makes the record fail, without relabelling the layout threshold as a click threshold.
The real click uses the shared `interaction.press_point` geometry: at least 90% of the box and its integer centre must be inside the viewport. An unreachable target returns a failed click receipt without dispatching input or scrolling to change the observed placement.
Each click sample uses a **fresh browser context**, isolating cookies and persistent
browser storage. Records contain per-width boxes, failure reasons and click before/
after values. Screenshots capture initial and tested widths.

The facts schema remains `btk-platform-facts/1` with additive target/sample fields;
old fixture records are still readable. Environment ids remain unchanged. File and
merge keys additionally include the adapter config hash and URL, so multiple pages
on one environment cannot overwrite each other. The viewer has a Target axis and
shows per-width results. The config snapshot and observation time accompany live
observations. A public deployment can change between runs: it is not a pinned app
artifact. Network failures or missing app controls are errors, never a passing
measurement. The application workflow's failing collect job remains failed even
when the report job can render other completed observations.

Offline regressions exercise a different DOM without fixture hooks, nonmonotonic
width rules, touch and mouse postconditions, persistent-storage isolation, overlap,
occlusion and missing elements. They use a loopback server and no public network.

## Screenshot comparison artifact

A report step can call `btklib/app_comparison.py` from a pinned BrowserTestKit
checkout; a separate Ironmate checkout is not needed. `platform-app-matrix/screenshots/` contains `sheet.png`,
a labeled `index.html`, `tiles/` and `report.json`. Open `screenshots/index.html` for
the grid and independent capture evidence, or the parent `index.html` for all
platform facts and per-width layout/click details. Capture job failures remain failures.

```sh
python -S -m btklib.app_comparison app-results \
  --adapters path/to/adapter-directory \
  --runners-json '["ubuntu-26.04","macos-latest","windows-latest"]' \
  --out app-matrix/screenshots
```

The bundled browser matrix decodes PNGs, normalizes tiles for DPR, and reports
MAE/RMSE using the canonical BrowserTestKit implementation. The OS plan and the adapter files define expected
coverage, so even a completely absent page or environment appears as missing. No
PNG at all is an error. Output must be new/empty and must not be a symlink; a report
rerun uses a fresh output directory. Parent directories are trusted.

The JSON retains original screenshot hashes/sizes, tile crop/pad rows, independent
observation verdicts, per-shot layout/click evidence, DPR, browser version, capture
time and deployment provenance. Captured and missing screenshot rows carry the
same canonical observation and build comparison fields; the HTML evidence table
also includes missing rows. The comparison and digest share one environment key
and ambiguity check. A missing observation or unknown/different build is explicit. A pixel score never changes an observation verdict. Missing PNGs are
coverage gaps, not measured UI failures; a passing observation does not certify the
whole UI. OS fonts, engine rendering, DPR, different viewport heights, animation and
capture timing can all cause differences. Width fitting crops/pads content, and
cropped content is outside the metric. Inspect the original PNG and relevant
layout/click failure before attributing a difference to an application defect.

## Select a comparison or digest plan

```sh
python -S -m btklib.app_comparison app-results --adapters path/to/adapter-directory --runners-json '["ubuntu-26.04"]' --page 'portal-*' --env '*-chromium-*' --list
uv run --group pages python -m btklib.app_digest app-results --adapters path/to/adapter-directory --runners-json '["ubuntu-26.04"]' --page 'flutter-home' --env 'Linux-*' --out digest
```

Both commands accept repeatable case-sensitive `--page` adapter filename-stem
and `--env` planned-environment globs. Rules are ORed within each group; groups
intersect. The required `--adapters` directory contains the actual capture plan.
By default all supplied adapters are selected; use `--page 'flutter-*'` for a
Flutter-only plan. Repeated matches do not duplicate targets, while duplicate
selected adapter ids are errors. Missing planned cells remain missing, and the
coverage denominator is the selected plan. Empty selections are input errors.

`--list` lists the selected pages/environments without importing the browser matrix module,
loading result JSON or decoding PNGs. It needs a results directory, adapters and
runner plan, but no `--out`; an output argument with `--list` is rejected. Generation keeps the existing strict JSON result loader,
selects observation records before joining them, and filters screenshots before
duplicate detection or decoding. Unrelated malformed JSON still causes the
existing input error; page filtering is not permission to hide invalid receipts.

Generation uses BrowserTestKit's bundled page/environment-aware screenshot
selection by default. The digest still uses the PySaiyanWeBoo renderer from the
`pages` dependency group. Both reports retain platform verdicts and provenance.

### Intentional local horizontal scrolling

For a caller-selected real locator, `platform_adapter.horizontal_scroll_checkpoint(locator, require_scroll=True)` measures the document and the local horizontal bounds, verifies `auto`/`scroll`, exercises both scroll directions and restores the prior offset. Use it for long figures, code and formula blocks that may extend vertically across the viewport. The returned `ok` and `failed` distinguish intentional local scroll from document overflow, hidden clipping, or an unreachable scroll extent. At wide viewports omit `require_scroll` when fitting without a scrollbar is valid. This is a separate geometry contract from `layout_checkpoint` (which continues to reject clipped ordinary elements). The caller supplies the selector, theme, content expectations and viewport; BTK does not select PSWB palettes or interpret emoji routes differently.

For individual labels or controls, pass `selectors=["#first", "#middle", "#last"]` (distinct CSS selectors scoped to the local element). The same checkpoint observes each target's count, visibility, local client bounds, viewport bounds and scroll offset, and returns target-specific failure reasons. It scrolls only the local element, restores the original offset and requires every declared target; missing or ambiguous matches cannot pass. A wide viewport uses the existing position when all content fits. This is programmatic geometric reachability, not evidence of keyboard/touch input, arbitrary nested clipping or pixel-level paint. Content identity and expected selectors remain caller-owned.


### Reuse layout evidence with local-scroll and containment policy

Use `evaluate_layout_checkpoint(layout, within={"canvas": canvas_box}, local_scroll=scroll_receipt, allow_overlap=[("#a", "#b")])` to combine a stable layout checkpoint with a successful local-scroll checkpoint of exactly the same selectors. The raw receipt remains unchanged. Only witnessed horizontal viewport displacement with matched original and endpoint geometry and reachable targets can be accepted. Vertical escape, occlusion, missing selectors, incomplete sampling and clipping still fail. Named stationary container boxes are checked against both endpoints and recorded failure witnesses using the canonical rectangle predicate. For moving regions, capture a new observation rather than reuse stale bounds. Expected overlap pairs are a caller policy, not a blanket waiver; the geometry and evidence are BTK's responsibility. A scroll receipt or container box alone is not proof of paint or arbitrary nested clip paths.

When reusing a receipt, pass `expected_layout=plan` (the independent original `layout_options` declaration) to bind its selector order, target membership, requested duration, hit regions, reference boxes and Flutter mode. A valid-looking substitute, geometry-only target set or Flutter semantics observation cannot satisfy a plan requesting painted DOM hit testing. Intentional target or reference order changes are equivalent. This checks declared fields, not provenance or actual input. Receipts produced without the explicit reference and Flutter mode fields cannot be bound to an independent plan; obtain a new observation for that use.

RFP migration candidates: PSWB native grid/formula and code scrollers, ascii_artist axis and grid capture, DRAgoWing heatmap layout policies, Portfolio long MathML and keyboard geometry. Adopt only after the integrated provider CI succeeds; retain renderer-specific semantics, expected label/cell IDs, allowed overlap pairs, and negative mutations at the caller. Replace duplicated geometry/scroll measurement and policy wrappers rather than adding compatibility shims.

For a tall figure in a normal vertically scrolling document, opt in to `horizontal_scroll_checkpoint(scroller, selectors=targets, page_vertical=True)`. The same target observation checks the local client box and viewport after local horizontal and, if necessary, document vertical movement. It records per-target document offsets and both original/restored document offsets, rejects document horizontal movement, and restores the local and page positions. This is not a general nested vertical-scroller or actual keyboard/touch input contract. A page-moving receipt cannot be used as the stationary `local_scroll` waiver in `evaluate_layout_checkpoint`. Keep such policies and real interaction checks separate.
