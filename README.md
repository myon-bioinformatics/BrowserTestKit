# BrowserTestKit

**Canonical layout:** `btk.py` at the repository root is the copyable standard-library tool. Specialized modules and browser assets live in `btklib/`, invoked as `python -m btklib.<module>`. There are no former `tools/` entrypoint shims.

🌐 [GitHub Pages](https://myon-bioinformatics.github.io/BrowserTestKit/) · 🏠 [Portfolio](https://myon-bioinformatics.github.io/)

<img src="https://myon-bioinformatics.github.io/BrowserTestKit/icon.png" alt="Validation Buddy: browser, desktop, and mobile inputs leading to screenshot validation" width="191" height="212">

Cross-browser testing reference kit for Playwright Node/Python, screenshots, mobile web, and GitHub Actions. Stagehand and Replay lanes are planned but not yet implemented.

[Artwork and icon usage](#artwork-and-icon-usage) describes the supplied visual marks and their separate roles.

🧰 How to run the scripts, and checks that really run them: the [GitHub Pages guide](https://myon-bioinformatics.github.io/BrowserTestKit/) (🧩 機能一覧 / 🔬 検証ガイド / 🎞 GIF デモ), so this README does not list them.

## Name origin

The name says what it is: a kit of tools for testing and observing with a browser. `btk` is the short name of the CLI and environment variables; the Python distribution is `browsertestkit`.

## Scope

The kit's center is browser testing: Playwright lanes, evidence acquisition and validation, execution strategy, and reproducible diagnostics. It also hosts stdlib-only engineering utilities that the same agents and CI jobs use around that work, such as repository orientation, GitHub/CI operations, log digests, Python-version matrices, HTML fixture building, and explicit-file commits. Stdlib utilities must run under `python -S`, stay bounded in their output, and have unit tests. A utility that grows its own dependencies or domain belongs in its own repository.

## Workflow concept

<a href="docs/assets/repository-concept.png"><img src="docs/assets/repository-concept.png" alt="Browser Test Kit concept: local fixtures and a platform matrix feed Node/Python Playwright checks, evidence events, and CI/debugging lanes." width="498"></a>

This supplied panel is an orientation aid, not a complete execution diagram.
[`evidence_board.py`](btklib/evidence_board.py) summarizes event logs rather than validating screenshot
pixels. Screenshot validation is a separate check, and Stagehand/Replay remain
optional lanes. [Crop provenance](docs/assets/repository-concept.toon).

### Challenges, roles, and outcomes

<a href="docs/assets/repository-concept-v2.png"><img src="docs/assets/repository-concept-v2.png" alt="Browser Test Kit challenges, roles, and outcomes: compare repeated browser checks, divide test execution, parity checking, and evidence collection, and reuse CI templates and test examples." width="507"></a>

This additional supplied panel complements the workflow view above; it does not
replace it. The outcomes describe the kit's intended uses, not a guarantee
that every browser or environment has been tested.
[Additional panel provenance](docs/assets/repository-concept-v2.toon).

## 🎞️ Browser evidence

![BrowserTestKit fixtures, interaction and platform matrix in Chromium](docs/evidence/browser.gif)

🗓️ 2026-11-07 · 🧭 Chromium 153 (Playwright 1.64 test harness) · 🐧 Linux · receipt [`docs/evidence/browser.json`](docs/evidence/browser.json) (sha256, per-shot status, page errors)

| 🧪 Suite | ✅ | ⏭️ | 🚫 Not run here |
| --- | ---: | ---: | --- |
| `pytest -m browser` (Python) | 72 | 1 | 37 Firefox/WebKit cases (engines not installed) |
| Playwright Test `chromium` + `mobile-chromium` | 36 | 2 | `firefox` / `webkit` / `mobile-webkit` projects |
| 🎞️ `btklib/evidence_gif.py` shots | 9 | 0 | — |

🔁 Re-record (the receipt is also the plan):

```sh
python -m btklib.platform_probe collect --browser chromium --profile desktop --out /tmp/rec
python -m btklib.platform_probe collect --browser chromium --profile pixel --out /tmp/rec
uv run --group pages python -m btklib.platform_probe render /tmp/rec --out test-results/evidence/platform-matrix.html
uv run --group pages --group browser python -m btklib.evidence_gif docs/evidence/browser.gif --serve . --plan docs/evidence/browser.json --force
```

Playwright-free mechanical shots (Chromium CLI `--screenshot` / `--print-to-pdf`, then
PySaiyanWeBoo `gif.js` under Node 26+) live in `btklib/mechanical_evidence.py`: URL/ID
plans, paged HTML blocks (`<!-- btk:page -->`), and emoji trails via `btklib.route_trail`.
Interactive click/fill/layout GIFs stay on `evidence_gif` below.

```bash
python -m btklib.mechanical_evidence docs/evidence/mechanical.gif --serve . \
  --shot '🏠 fixture|/fixtures/index.html|800x600' --force
```

Both the standalone `btk.py chrome shot/pdf` commands and mechanical GIF
recording use the same Chromium capture implementation, a fresh temporary
profile, structural artifact validation and actual PNG dimensions. The JSON
capture receipt includes the file path, SHA-256 and executable identity.
Sandbox disabling is explicit through `--no-sandbox` or
`BTK_CHROMIUM_NO_SANDBOX=1`.

For CDP observations of the same page, reuse a fresh Chromium session and one
navigation via the standalone CLI. The JSON contains the selected observation
records; console, network and security use the events captured before the other
queries. Optional JavaScript evaluation runs last, so its side effects cannot
change the earlier records. Security evidence identifies page-level state or the main document response;
TLS metadata comes from that document response. Storage reports the final
document URL and redacted cookies and storage keys.
Use separate invocations for different viewports,
URLs or settling budgets. Timing and heap counters may differ from isolated
runs because enabled CDP domains have overhead. A new-document load is matched
to the navigation's frame and loader IDs (not a preceding blank page or iframe).
A failed navigation, download or missing load event fails the observation
instead of returning an apparently successful inspection of the wrong document.

```bash
python btk.py chrome inspect fixtures/index.html --width 390 --height 844 \
  --checks console net layout a11y frames eval --expression 'document.title'
```

The opt-in `frames` check uses the same bounded `frame_rows` projection
as `btk observe`: actual document URL, child frame count, ordered frame
addresses, names, evidence URLs (credentials, query and fragment omitted),
origins, and truncation status. It omits transient
Chromium IDs and does not enter child documents or enumerate out-of-process
frames that are not visible to the attached page target. This is a browser
observation, not static iframe parsing or a cross-origin interaction API.
The default six passive checks are unchanged.

For multiple already-rendered HTML files at one viewport and settling budget,
use the existing preview command once (also works through OLNM's
`chromepreview` after updating its BTK pin):

```bash
python btk.py chrome preview fixtures/index.html fixtures/interaction.html --site-root fixtures --json
```

Batch preview preserves input order and allocates one fresh browser context per
document within a single Chromium process; it does not share cookies, local
storage, or page events. The optional `--site-root` serves complete, unmodified
build outputs with their relative/root-relative assets; the optional
`--output-dir` writes numbered PNGs. Single-target preview without these
flags keeps its existing output, including stdin HTML and `--out`.
A batch failure fails the command and releases Chromium; process-level
resources remain shared, so independent browsers remain required for
process isolation and cross-engine comparisons.


`btklib/evidence_gif.py` is the shared recorder the other repositories use for their README GIFs: page × viewport × steps (⏺ `record` bursts, 🔍 `zoom` from one capture, 🔲 `frame` marks in a colour and shape, with callouts, numbers and a spotlight; 🎬 `overlay` shows PySaiyanWeBoo's capture overlay — ● LIVE, step n/m, elapsed time, detection, 🎲 seed and 2x2 views the kit shoots — hidden for every still; 📸 `--stills` PNGs for slides), captioned in Meiryo, in Chromium, Firefox or WebKit. Only screenshots cross the socket (identical ones skipped, ⏺ `clip` sends just the element); PySaiyanWeBoo's `gif.js` does palette, delta frames and LZW in the browser — no Pillow — under `--colors` / `--max-bytes` / `--max-frames`. Network refused and listed (`external`), pinned CDN assets answered locally with `--map PREFIX=DIR`. See [docs/screenshot-evidence.md](docs/screenshot-evidence.md#readme-gif-evidence-toolsevidence_gifpy).

A recording plan can include a layout checkpoint such as `{"layout":["#save","#cancel"]}`. Choose controls expected to be visible and separate in the viewport. Each checkpoint checks six hit points per control on every animation frame for 250 ms, retaining transient occlusions, disappearance, overlaps and movements. Its caption and the shot's JSON `layout_checks` record the outcome, first/last failure frames and measured geometry. The GIF and optional layout PNGs mark the recorded failure positions on the final checkpoint screenshot, even after recovery. A failed check fails the shot and recording continues. See [continuous layout checkpoints](docs/screenshot-evidence.md#continuous-layout-checkpoints) for configurable plans, Python calls and observation limits. Generated guide tours check the footer selector and HTML size together on desktop and mobile. The Chromium CI artifact `python-browser-evidence` contains `layout-demo/pulse/` with the GIF, JSON receipt, HTML fixture and 📜 TOON replay plan (`--plan` reads TOON, and JSON such as a receipt). Run `evidence-gif replay.gif --serve layout-demo/pulse --plan layout-demo/pulse/layout-pulse-plan.toon` to reproduce the intentional failure and the passing checkpoint that follows.

📘 In a repository whose Pages workflow builds a guide, one line records it — the guide built as CI builds it (PySaiyanWeBoo's `guide_inputs` + `guide_site`: page, assets, ♻️ brand icons, features, folder), served from a temporary folder; 🧾 the plan in the last receipt (`browser.json`), else 🧭 every tab at 1280×800 px and the first at 392×848 px; ⬇️ Playwright, PySaiyanWeBoo and Chromium fetched by evidence-gif itself when missing:

```bash
uvx --from git+https://github.com/myon-bioinformatics/BrowserTestKit evidence-gif docs/evidence/browser.gif --guide --force
```

## Compare browser behavior across two builds

Call `browser_parity.compare_pages()` to exercise two served pages in Chromium. Keep the scenario and expected results in the repository that owns the UI.

```python
from btklib.browser_parity import compare_pages

def exercise(page, url):
    page.goto(url)
    page.get_by_role("button", name="Continue").click()
    return page.get_by_role("status").inner_text()

reference, candidate = compare_pages(reference_url, candidate_url, exercise)
assert reference.page_errors == candidate.page_errors == ()
```

Each run gets a fresh context. The callback receives the page before navigation, so it can install initialization scripts or routes. Sync Playwright and its Chromium are required at execution time. The comparison raises with a readable diff when the callback results differ. Each observation also includes request URLs and page errors for assertions about each build.

## Python support

[Formal evidence checks](docs/formal-verification.md) pair Lean proofs of one
test execution's phase reduction and status counting with the actual evidence
board. They do not certify browser rendering or screenshot pixels.

- Stdlib-only modules and the base package: **Python 3.12+**, with no runtime dependencies.
- Versions: ✅ 3.12 confirmed by SHA comparison / 🧪 built and tested on the newest 3.x / ⭐ recommended: the newest 3.x.
  Run a source script with `python -S btk.py check-png --help`, or install the
  base package with `uv venv && uv pip install .` (an active virtual environment is required) and use `python -m btk --help`. Every tool lives
  in `btklib/`; only the standalone `btk.py` lives at the root. Import specialists through `btklib.*`.
- Image diff (`btklib/image_diff.py` / `python -m btklib.image_diff`): **Python 3.12+**, using the vendored stdlib-only `png.py` backend. Compare two images, or `--compose` a labeled left-right still (default 前 / 後). See [image comparison](docs/image-diff.md).
- Development, tests, browser integrations, and this repository's **uv project
  environment/lockfile: Python 3.12+**. Use
  `uv run --locked --python 3.12 pytest tests/python -q -m "not browser"`. Add `--group browser` for browser
  integration dependencies; `--group pages` (included in `dev`) adds [PySaiyanWeBoo](https://github.com/myon-bioinformatics/PySaiyanWeBoo)'s
  `pysaiyanweboo`, pinned to a commit, which builds the platform-matrix and app-digest pages (`render` / `app_digest.py`;
  `collect` / `merge` / `summary` stay stdlib-only).

The Python support CI checks actual 3.12 stdlib execution and base wheel
installation without test dependencies, and the complete browserless test suite at the 3.12 floor. Existing browser CI
continues on its configured newer Python version.

## Find JavaScript files and loading references

Run `python -S -m btklib.js_search PATH [QUERY] [--limit 100]` on a checkout or a built site.
From Python, call `btklib.js_search.js_search(path, "mermaid")`. The JSON lists JS/MJS/CJS filenames and byte sizes,
matching source lines, and references from HTML and JavaScript. Each reference includes its source path,
line, raw target and kind: `script-src`, `modulepreload`, `static-import` (including re-exports), `dynamic-import`, or `require`. The optional case-insensitive literal query matches filenames, reference targets and JS source lines.
Counts cover all matches; the limit applies separately to each output list. The search reads local files only.

Compare two or more checkouts or built sites for shared external browser scripts:
```sh
python -S -m btklib.js_search project-a --shared-with project-b --shared-with project-c
```
The Python API is `btklib.js_search.shared_js([project_a, project_b, project_c])`. It groups identical HTTP(S)
or protocol-relative URL literals, preserving versions and query strings. Results include the count
and source locations per project. Repeated references within one project alone do not qualify.
The limit caps reported URLs and locations per project after counting. Check whether a match
comes from a vendored copy, fixture or generated file before changing its owner.

For a diagram that opens on demand, call `await import("./mermaid.mjs")` inside the open/render handler.
A dynamic import at module top level can still start during page load. Check the browser's network requests
before and after opening the diagram to measure timing. This inventory uses common literal import syntax;
computed URLs, template expressions, regular-expression literals, bundler mappings and runtime-inserted scripts
need separate inspection. Scan generated HTML to include modules emitted by Python builders.

## Fast Init

Implementation is staged by evidence layer. Deterministic Node/Python Playwright lanes are already implemented; optional agent/exploratory lanes remain separate and must not be described as proven until their own contracts are measured.

Initial implementation target (implemented status is listed under Sequence status below):
- Playwright Node/TypeScript and Playwright Python API/CLI as equal reference lanes.
- Chromium, Firefox, and WebKit, with explicit desktop/mobile profiles.
- Screenshot evidence validated by command result, file existence/size, PNG signature, and human-inspectable CI artifacts.
- Stagehand v4 Python as an optional agent-oriented lane, not a replacement for deterministic Playwright.
- terminal-browser as an optional real-Chromium CLI/TUI exploratory lane for fast local/agent feedback before the deterministic matrix.
- Replay as an optional recorded-execution/debug lane.
- Core CI uses a local deterministic fixture; external network failures remain a separate failure layer.

### Anti-patterns to preserve

The implementation must guard against lessons already observed in sibling repositories:

- **EXIT_ZERO_ONLY / NONEMPTY_IMAGE_ONLY:** exit 0 or `test -s` alone does not prove a valid screenshot; validate PNG magic bytes and useful metadata.
- **BROWSER_MATRIX_DRIFT:** keep configured Chromium/Firefox/WebKit projects in parity with CI/Docker browser installation.
- **ONE_ENGINE_ASSUMPTION:** Chromium green is not cross-browser green.
- **SAFARI_EQUALS_WEBKIT:** call Playwright's engine WebKit, not Safari.
- **MOBILE_VIEWPORT_ONLY:** distinguish a narrow viewport from a named device profile.
- **STALE_ELEMENT_HANDLE_WAIT:** re-query locators when frameworks replace nodes.
- **SILENT_CLEANUP_EXCEPTION:** do not discard the diagnostics needed to understand the original failure.
- **CLI_ARG_GREEDINESS:** unit-test exact wrapper argv, especially Playwright `--project=...` handling.
- **BROWSER_BINARY_MISMATCH:** keep package and installed browser revisions aligned.
- **EXTERNAL_SITE_AS_CORE_FIXTURE:** deterministic core tests must not depend on third-party availability/403/429 behavior.
- **FAILURE_LAYER_FLATTENING:** report whether failure occurred at install, launch, navigate, interact, assert, screenshot, artifact, or cleanup.
- **VISUAL_DIFF_TOO_EARLY:** validate deterministic screenshot candidates before making pixel baselines blocking.
- **NODE_OR_PYTHON_MONOCULTURE:** show equivalent Node and Python patterns rather than selecting one as canonical for every repository.
- **AGENT_REPLACES_DETERMINISTIC_TEST:** Stagehand remains an additional lane.
- **TERMINAL_BROWSER_AS_MATRIX:** terminal-browser is a fast Chromium exploratory lane, not evidence of Firefox/WebKit parity.
- **MISSING_FAILURE_ARTIFACTS:** retain screenshot/trace/video/logs on failure where useful.

### Screenshot knowledge across repositories

See [docs/screenshot-evidence.md](docs/screenshot-evidence.md) for the shared
capture/validation/publishing procedure, existing validator limits and consumer
adoption map. Application-specific incidents retain source head/run and measured
repair status; the first record covers flutter_navigation_basic PR #128 (merged).

### Provenance

The initial rules were distilled from working patterns and incidents in `MAKIMONO`, `flutter_navigation_basic`, `PySaiyanWeBoo`, `markdown`, and `Ironmate`.

Notable portable lessons include WebKit producing a PNG before a non-zero shutdown, browser-config/install parity tests, exact Playwright CLI argv regression tests, staged visual-regression rollout, `python -m playwright screenshot` for simple Python CLI capture, and keeping Stagehand separate from deterministic Playwright.

### Incident record format

When a new repository teaches a reusable lesson, record: repository/PR, runtime (Node/Python/Stagehand/Replay), browser, device/profile, failure stage, observed symptom, root cause, fix, regression guard, and portable lesson.

### Page text without a browser (`btklib/page_text.py`)

Stdlib-only static extraction (runs under `python -S`) in the shape of a browser `get_page_text`: `Title:`, `URL:` (after redirects), `Source element:`, then the text.

```bash
python -m btklib.page_text https://example.com/ --max-chars 20000
python -m btklib.page_text fixtures/index.html --json
curl -sL https://example.com/ | python -m btklib.page_text - --url https://example.com/
python -m btklib.page_text <URL> --find "status page"
python -m btklib.page_text <URL> --compare-rendered rendered.txt
python -m btklib.page_text <URL> --compare-rendered page.json   # capture_browser_dom.py output
```

- The text comes from the first `<main>`, else the first `<article>`, else `<body>`; `script`, `style`, `noscript`, `template`, `svg`, and `textarea` are dropped with their contents, as is the never-rendered fallback content of `iframe`, `noembed`, and `noframes`.
- Line breaks follow `innerText` for each element's default display: a blank line around `<p>`, a new line for other block elements and `<br>`, and a tab between table cells. `<pre>` keeps its indentation, whitespace runs collapse to one space, and blank-line runs collapse to one.
- `--find` lists links, buttons, headings, and `[role=link|button]` elements whose text, `aria-label`, or `title` contains the query (case-insensitive), with hrefs resolved to absolute URLs. No match exits 1.
- `--json` adds `truncated`, `total_chars`, `bytes`, `byte_limit_hit`, `status`, `content_type`, and `fetched_at`. `--find ""` lists every candidate. `--max-chars`, `--max-bytes`, and `--timeout` bound the work.
- Exit codes: 0 OK (or EQUAL comparison); 1 no `--find` match, non-EQUAL comparison, or an HTTP error status (the page is still printed; a 404 adds a `LOGIN_WALL_AS_404` hint); 2 usage, input, or network error.
- JavaScript is not run and CSS is not evaluated, so an empty result on a single-page app is `PAGE_TEXT_AS_RENDERED_TEXT`, not an empty page. Core tests use only local fixtures and a local HTTP server.
- `--compare-rendered FILE` compares static extracted text against Playwright's `inner_text()` (or terminal-browser's rendered text) from a file or stdin, classifying differences into `EQUAL`, `JS_RENDERED_ADDED`, `CSS_HIDDEN_REMOVED`, or `MUTATED_TEXT`. A `capture_browser_dom.py` JSON file contributes its `visible` (`innerText`); `textContent` and `html` are never used as rendered text. A truncated static text (`--max-chars`) is refused with exit 2.

### Hit maps with few probes (`btklib/hit_probe.py`, `littlebit-approx`)

Stdlib-only (`python -S`) search for where a target really receives clicks, Minesweeper-style: probe a coarse lattice, infer blocks whose corners agree, and split and probe again only where they disagree or score near the threshold. Scores are 0..1 (in the browser test, the fraction of a cell's 2x2 sub-points that `elementFromPoint` lands on the target), so a near-threshold cell is treated like a low-confidence Jev decision. The map is then described LittleBit-style as a few binary row-mask x column-mask rectangles with a scale (mean probed score); a plain box is rank 1 with no residual, while rounded corners, rotation, or an overlay leave a residual or need more rank.

```bash
python -S -m btklib.hit_probe factorize test-results/hit-probe/map.json --rank 3
```

- Python is the one implementation. From Node, call it through the vendored launcher: `node vendor/py_launch.cjs --env-var BTK_PYTHON btklib/hit_probe.py factorize map.json --rank 3` (the Node twin `hit_probe.mjs` is gone).
- Scale accumulation follows Python's compensated `sum` (3.12+; the reference CI uses Python 3.15), then Python's six-decimal rounding. A regression covers the summation boundary and importing from stdin/eval without running the CLI.
- `tests/python/test_platform.py` maps four targets in `fixtures/hit_probe.html` (plain, rounded, covered by a blocker plus a `pointer-events:none` ghost, rotated) on Chromium, Firefox, and WebKit. It asserts that the map equals an exhaustive probe, uses under half the probes, and that real clicks on cells either side of the boundary match the map. Evidence goes to `test-results/hit-probe/<browser>.json`.
- Assumption: no feature thinner than the starting stride; the exhaustive comparison is what guards it. Only the computation is borrowed; there is no model or special runtime.
- Lessons from the first CI runs (PR #57), kept as regression tests:
  - `CORNER_POKES_BETWEEN_CORNERS`: a corner of a rotated target can poke into a block between its four agreeing corners (Firefox showed `exact=False`). Blocks of 4+ cells next to a differently labelled probe are therefore split, like opening the cells next to a Minesweeper number. On 300 random rotated boxes this went from 62 misses to none, at about 21% of cells probed; `test_random_rotated_boxes_match_exhaustive` keeps 60 of them.
  - `FRACTIONAL_HIT_COORDINATES`: engines round fractional coordinates differently, both in `elementFromPoint` and in `mouse.click` (WebKit clicked where the prediction said miss). Sub-points and the grid origin are integer pixels.
  - Each run prints one `::notice` per browser (probes, exact match, clicks, factors, residual), so the numbers are readable from the check annotations without downloading artifacts.
- Exit codes: 0 OK; 2 input error.

### Emoji page trails to URLs (`btklib/route_trail.py`)

Stdlib-only (`python -S`). Pages are named by their emoji identity, and a trail is walked in order: `A → B` goes to B, `A ↔ B` goes to B and back (ASCII `->` / `<->` also work). The registry is a JSON object or any source file with `'/route': '🏠'` pairs, such as flutter_navigation_basic's generated `page_identities.g.dart` (`--map pageEmojis`; values that are routes, i.e. alias maps, are skipped).

The `page_identities.g.dart` example needs a flutter_navigation_basic checkout; `fixtures/route_trail.toon` works without one.

```bash
python -S -m btklib.route_trail '🏠 → 🗺 → 🌍 ↔ 🕶' --registry lib/shared/navigation/page_identities.g.dart \
  --map pageEmojis --base https://myon-bioinformatics.github.io/flutter_navigation_basic/
python -S -m btklib.route_trail '🏠 ↔ 🗺' --registry fixtures/route_trail.toon --json   # identity, route, URL, and readiness metadata
```

- Emoji are compared without variation selectors (`EMOJI_VARIATION_SELECTOR`); an emoji naming two routes after that is a registry error.
- Hash routing (`BASE#/route`, as Flutter web) by default; `--path-routing` for `BASE/route`.
- `tests/python/test_route_trail.py` walks a trail on Chromium, Firefox, and WebKit against a hash-router fixture and checks each step shows its page.
- 🩺 `--run --viewport 390x844 --page-checks` (`run_plan(..., viewport=, page_checks=True)`): each page, once ready, fails its step on an uncaught page error or on content wider than the window. The parent's audit site walks its pages this way.
- Exit codes: 0 OK; 1 a step failed; 2 unknown emoji, malformed trail, or bad registry.

Execution APIs and CLI (`--run`) are documented in [route trail execution](docs/route-trail-execution.md).

Measured mouse/touch `press` for canvas-painted UIs (Flutter Web) and a `watch` that records requests, dialogs, errors and storage while untrusted input is handled: [interaction](docs/interaction.md) (`btklib/browser_execution.mjs` / `btklib/interaction.py`).

Browserless mirror tests — several independent implementations (markdown-it / marked, ExcelJS / SheetJS / a stdlib OOXML reader, your own code) must agree on one artifact: [mirror tests](docs/mirror-tests.md) (`btklib/mirror_facts.mjs` / `btklib/mirror_check.py`).

Run these existing comparisons without downloading browsers: `npm ci --ignore-scripts && npm run test:browserless`. Python rules use `uv run --locked pytest -m "not browser"` (3.12+ uv environment; see **Python support** above); real browser tests use `uv run --locked --group browser pytest -m browser`. See [separate execution](docs/mirror-tests.md#separate-browserless-execution).
The same JSON catalog supports stable `@id` names and readiness markers; Python
sync/async execution reuse one Page for the whole trail.

### OS × browser × device comparison (`btklib/platform_probe.py`, `platform-matrix`)

Opens `fixtures/platform_probe.html` in one environment and records `btk-platform-facts/1`: screen and available area, window outer/inner size (the difference is the window frame, real only with `--headed`), scrollbar width (page and an always-scrolling probe, so overlay scrollbars show as 0 px), `devicePixelRatio`, `visualViewport`, safe-area insets, pointer/hover/touch, measured font widths, platform and browser version. An environment **passes** when the layout holds (no horizontal overflow, no overlap, nothing clipped) and a real click — a tap on touch profiles — at the integer centre of the button registers. `min_ok_width` is the narrowest viewport width where the layout still holds, found by binary search (≤ 13 probes).

```bash
python -m btklib.platform_probe collect --browser webkit --profile iphone --out platform-results
xvfb-run -a python -m btklib.platform_probe collect --browser chromium --headed --out platform-results
python -S -m btklib.platform_probe summary platform-results            # one line each; exit 1 if any fail
uv run --group pages python -m btklib.platform_probe render platform-results --out matrix.html  # the page comes from PySaiyanWeBoo's pysaiyanweboo
```

- `matrix.html` is self-contained: tab rows for OS, browser (engine or channel), device and mode. Switching a tab highlights every value that changed from the previous selection; `*` marks values that differ anywhere in the dataset; a scaled diagram shows screen, available area, window, viewport and scrollbar.
- `.github/workflows/platform-matrix.yml` runs every engine × profile × mode on `ubuntu-26.04`, `windows-latest` and `macos-latest` (plus branded `chrome`/`msedge` where installed), prints one `::notice` per environment, and uploads the merged `platform-matrix` artifact (`dataset.json`, `index.html`).
- Profiles are emulations (`MOBILE_VIEWPORT_ONLY`), and Playwright WebKit is not Safari (`SAFARI_EQUALS_WEBKIT`). Engines are compared by pass/fail and properties, not equal numbers (`CROSS_ENGINE_PIXEL_EQUALITY`).
- Adopted third-party JS (`js-adopt`, see the parent's `js_adopt.py`) is checked here too: the fixture loads every file in `js.lock.json` with its SRI, and an environment passes only if DOMPurify sanitizes, seedrandom returns the same first value as every other engine, and a tag with a deliberately wrong `integrity` is refused. `collect` serves the fixture over a local HTTP server because SRI with `crossorigin` does not apply to `file://` pages.
- Only `collect` needs Playwright. Exit codes: 0 OK; 1 an environment failed; 2 input error.

### Live SVG text readability (`btklib/svg_text.py`)

`observe_svg_text(locator, background_selector=".ui-card", minimum_css_px=12,
minimum_contrast=4.5)` observes selected SVG `text` / `tspan` nodes through a
synchronous Playwright locator. The caller supplies the opaque solid background
ancestor and acceptance thresholds. Results preserve exact text, browser boxes,
computed paint, transform, per-line evidence, and `pass` / `fail` / `unsupported`
status. Empty selections fail. Pure `tspan` groups report the smallest line font
and contrast; a hidden, tiny, or faint line fails the group.

The font measurement is a conservative transformed em size, including rotation,
nonuniform scaling, and shear. Solid sRGB paint uses the existing
`element_overlay.source_over` and `contrast_ratio`; unsupported backgrounds,
gradients, strokes, clipping paths, masks, filters, and `textLength` compression
never pass. This observes computed paint, not screenshot pixels or glyph quality.
Keep overlap, viewport clipping, and occlusion in `platform_adapter.layout_checkpoint`,
and expected content, identifiers, and semantic relationships in the consumer.
For consumers that intentionally permit overlapping labels,
`platform_adapter.evaluate_layout_checkpoint(receipt, allow_overlap=True)`
evaluates the existing receipt without another browser call. The strict default
rejects overlap; permitting overlap accepts only witnessed pairwise overlaps.
For mixed layouts, pass `allow_overlap=[("#white", "#black")]` to accept only
that unordered pair of declared selectors; other overlapping pairs still fail.
This evaluates the same receipt, not the page again. The original geometry and
failure evidence stay intact, and clipping, missing elements, incomplete
sampling and requested occlusion checks still fail. This is a geometry policy,
not proof of operability: retain required hit tests and real input postconditions.

For SVG renderers with an explicit paper/plot rectangle, specify
`background_kind="svg_rect"` and a selector identifying one direct rect child
of the nearest SVG. The rect must precede the text, have opaque solid fill,
have no rounded corners or visible stroke, and its axis-aligned screen box
must contain the text. Ambiguous or unsupported surfaces do not pass. The
computed fill of the declared rectangle (not the HTML background color) is
used. This does not infer the topmost paint layer or certify clipping,
occlusion, or raster glyph quality. The caller still owns surface selection.
A recorded observation can be re-evaluated with `evaluate_svg_text` without
another browser call. Missing or invalid visibility, background-kind, unsupported
paint or line evidence cannot pass re-evaluation. The observed `line_count` must
match the retained `lines` list, so deleting a line from a detached receipt cannot
silently pass; this is a consistency check, not cryptographic authentication.
Older receipts without the count remain unverified. An unpainted background
remains unsupported even if its computed color is available.

No DOM mutation, rendering engine, or additional runtime dependency is involved.

### Element annotation overlay, DOM highlight CSS, and TAP assertions (`btklib/element_overlay.py`)

Target coordinate calculation, SVG annotation overlays, DOM element highlight CSS, and Poku-style TAP element assertions: [element overlay](docs/element-overlay.md) (`btklib/element_overlay.py`). Absorbs patterns from SeleniumBase, Callstack agent-device, Midscene, Poku, and PuppetSharp.

```bash
python -S -m btklib.element_overlay --file elements.json --viewport 1280x720
python -S -m btklib.element_overlay --file elements.json --format svg --out overlay.svg
python -S -m btklib.element_overlay --file elements.json --format svg --shape rect --label-field name --label-style cushion --out overlay.svg
python -S -m btklib.element_overlay --file elements.json --assert-role button --format tap
python -m btklib.element_overlay --file elements.json --format css
```

### Page observe, locate, and act (`btk.py`)

Separate commands for a loopback page: passive observe, offline locate, and one declared action. The design follows REA's browser observation notes (morluto/rea, MIT), not that project's server. See [REA observation](docs/rea-observation.md). Later phases stay on [issue 117](https://github.com/myon-bioinformatics/BrowserTestKit/issues/117).

```bash
python btk.py observe http://127.0.0.1:8765/page --json --out observe.json
python -S btk.py locate observe.json --query "Save draft" --unique --json
python btk.py act http://127.0.0.1:8765/page --action click --locator id:save-draft --json
node vendor/py_launch.cjs --env-var BTK_PYTHON --site btk.py locate observe.json --query "Save draft" --unique --json
python -S btk.py compare before.json after.json --json
python -S btk.py reduce obs.json --json
python btk.py replay obs.json --json
python btk.py observe http://127.0.0.1:8765/page --viewport 390x844 \
  --step focus:id:search --step type:id:search=env:SEARCH --step press:Enter \
  --step wait:id:results --step click:id:result-1 --out obs.json
python btk.py observe http://127.0.0.1:8765/page --out before.json --after-action click:id:next --after-out after.json
```

- A completed click, tap, check, submit, or key press also records `press`: the event name, locator, button or key, and the integer centre of the locator box when that box was available. The text log prints that point. `python -S btk.py reduce RUN.json` turns a `btk-page-observe-run/1` file back into the `--step` tokens and that log. `python btk.py replay RUN.json` re-runs those tokens. A literal or file value stays redacted, so reduce refuses it instead of guessing. An `env:NAME` value is replayed from the environment. Reduce/replay refuse empty or failed runs, missing observations/comparisons and unperformed or misordered steps. A pointer's `locator_box_center` is an estimate, not an observed native input coordinate. Replay's `ok` reports step execution, not state equivalence; check `final_relation` separately.
- `observe --step` records a `btk-page-observe/1` snapshot before the steps and after each step, then compares each pair with the existing `compare` function. The file schema is `btk-page-observe-run/1`. `--out-dir DIR` also writes each of those observation objects as `00-initial.json` and `NN-action.json` in an existing directory. Those files are slices of the run, not a second schema. `--after-action` (`click:`, `hover:`, `scroll:DX,DY`, `scroll-into:`) is one step from that same performer, written to two snapshot files.
- Steps cover keyboard (`type`, `fill`, `clear`, `press`, `shortcut`, `focus`, `blur`), mouse (`click`, `dblclick`, `rightclick`, `hover`, `drag`, `scroll`, `scroll-into-view`), form (`check`, `uncheck`, `select`, `set-files`, `submit`), page (`goto`, `back`, `forward`, `reload`, `wait`, `resize`, `settle`), and touch (`tap` on every engine when `hasTouch` is set; `long-press`, `swipe`, and `touch-scroll` on Chromium via CDP Input, and `unsupported` on Firefox and WebKit because those protocols only have a point tap). `settle` is Chromium-only: readyState past loading and no DOM mutation for 400 ms, from CDP lifecycle and DOM events, with `quiet: false` on timeout. Firefox and WebKit report `settle` unsupported because they have no CDP DOM mutation stream. `Primary` is Playwright `ControlOrMeta`. Values from `env:NAME` and `file:PATH` are redacted in full. Exception text and JSON output also apply Stagehand's key redaction (query keys, `sk-` keys, Browserbase keys, `AIza` keys, and bearer tokens).
- `compare` reads two observe files offline. Each section is `same`, `different`, or `unknown` (a missing or truncated section is never `same`), with open, closed, and total shadow-root counts and their deltas. It reports when the browser, profile, touch, emulation, or viewport differ.
- Targets are `http://127.0.0.1:PORT/...` or `http://[::1]:PORT/...` only. Hostnames, file URLs, and missing ports are rejected.
- `observe` on Chromium reads CDP and does not call the page. It counts author open and closed shadow roots in a pierced DOM (`shadow_roots` section) and enters the open ones: `elements` is the number of elements inside them and `controls` lists the controls there with their addresses. Closed roots are counted only; Chromium user-agent shadow roots are reported separately as `user_agent`. Child frames are listed by name, URL, and origin in document order (`frames.items`); each frame whose document is in the same process is entered (`elements`, `controls`), and a control inside one is addressed as `frame:N>ADDRESS`, which `act` and `--step` accept. Firefox and WebKit report CDP unavailable instead of inventing a DOM. Storage is keys and SHA-256 fingerprints, never values. A missing section is not a claim that two captures match. `python -S -m btklib.archive_fetch --lock parts.lock.json --part node --dest DIR` checks one archive's integrity and extracts the named member. Playwright there is `>=1.64.1`, a lower bound with no upper bound. The Node package `@playwright/test` uses the same lower bound.
- iPhone and Pixel profiles are Playwright device emulation (`real_device: false`). `--viewport` is only a size. `--touch` sets `hasTouch` without naming a phone.
- `act` runs one action from the same vocabulary. It re-queries the locator and rejects `h:N`. Dialogs are recorded and dismissed unless `--dialog-policy accept`.
- From Node, run `btk.py` through the vendored `vendor/py_launch.cjs` CLI (Node 26 or later, no upper bound): `node vendor/py_launch.cjs --env-var BTK_PYTHON --site btk.py ...`. `--site` keeps site-packages so Playwright is importable. `BTK_PYTHON` picks the interpreter; when it is set there is no fallback, and an interpreter that cannot run fails the launch with exit 2. Without it the launcher tries `PYTHON`, `python3`, then `python`. There is no per-tool `.cjs` wrapper: the former `tools/page_inspect.cjs` compatibility entry is gone (it ran exactly this command), as is the earlier `require()` API (`module.exports`, including JS helpers such as `similarity`). The former `tools/btk.cjs` and the `twin_parity.py` helper-parity design were removed; Python is the single implementation of score, loopback, fingerprint, and evidence comparison.
- Ordered emoji routes are planned with `route_trail.py --registry ROUTES --path-routing --base URL --json`. Use the first planned URL as the `observe` target and each remaining URL as a repeated `--step goto:URL`. All runs use `btk-page-observe-run/1`; `act --action goto --routes --text` still supports a single emoji target.
- Exit codes: `0` success; `1` no match or a shared top score; `2` usage, a bad snapshot, or launch/navigate/inspect/cleanup failure. Headless is the default.

### Platform and fault scenarios (PR #123)

The **active** `scenario` subcommand verifies OS-dependent shortcuts, display settings,
browser-context offline/HTTP errors/latency, permissions and bounded file interactions.
It uses the same `btk-page-observe/1` envelope and Node `vendor/py_launch.cjs --env-var BTK_PYTHON --site`
launch without replacing `observe --step`, `act`, or `compare`.

```bash
python -m btklib.page_inspect_scenarios http://127.0.0.1:8765/scenarios --case display --viewport 390x844 --color-scheme dark --reduced-motion reduce --locale ja-JP --timezone Asia/Tokyo --json
python -m btklib.page_inspect_scenarios http://127.0.0.1:8765/scenarios --case offline --json
python -m btklib.page_inspect_scenarios http://127.0.0.1:8765/scenarios --case permission --permission geolocation --permission-state grant --json
node vendor/py_launch.cjs --env-var BTK_PYTHON --site btk.py scenario http://127.0.0.1:8765/scenarios --case shortcut --json
```

The local test fixture is `fixtures/page_inspect_scenarios.html`, served with the
`/api/probe` and `/scenario.txt` fixture routes. `scenario` can also test
`http-error`, `latency`, `upload`, and `download`; see
[platform scenario contract](docs/page-inspect-platform-scenarios.md).
`.nvmrc` selects **Node 26**. Emulated phone profiles are not real devices.
Only a complete section with an eligible digest can compare as `same`.

### Sequence status

Implemented:

1. Documentation and evidence contract (`docs/`, `docs/evidence-events.md`).
2. Shared local deterministic fixtures and artifact validators (`fixtures/`, `btklib/evidence_board.py`).
3. Playwright Node matrix (`.github/workflows/ci.yml`, `platform-matrix.yml`).
4. Playwright Python API and CLI matrix (`btklib/platform_probe.py`).
5. Browser parity guards (Node `tests/node-unit/btk_playwright.test.mjs` runs observe, act, and scenario through `vendor/py_launch.cjs` in Chromium).
7. terminal-browser quick CLI/TUI lane (`btklib/terminal_browser.py`).
10. Passive page observe, locate, and a fixed act vocabulary (`btk.py`). Stagehand is still a separate, unimplemented lane.

Not yet implemented in this repository:

6. Stagehand v4 Python optional lane.
8. Replay optional lane.
9. Reusable workflow and template examples.

### terminal-browser quick lane

See [`docs/terminal-browser.md`](docs/terminal-browser.md). The stdlib-only wrapper uses the shared `btklib/btk_events.py` module, keeps missing-tool failures explicit and passes upstream CLI arguments through unchanged:

```sh
python -m btklib.terminal_browser --check        # verified: discovery + JSONL events
python -m btklib.terminal_browser -- <args...>   # passes args through unchanged
```

Upstream [zenbu-labs/terminal-browser](https://github.com/zenbu-labs/terminal-browser) documents `open <url>`, `action`, `ls`, and `upgrade`, installed via its own install script or Homebrew -- not the npm `terminal-browser@1.0.2` package, which is an unrelated same-name project. This repo's CI does not exercise the real upstream tool, so the wrappers here remain unverified against it. Arguments are forwarded as-is; see "Non-interactive subcommand wrappers" in docs/terminal-browser.md.

### Evidence events (btk-event/1)

See [`docs/evidence-events.md`](docs/evidence-events.md) for the shared JSONL
event contract (schema `btk-event/1`) that `btklib/terminal_browser.py`
emits, that the opt-in `btklib/pytest_btk_events.py` pytest plugin writes
per test, and that `btklib/evidence_board.py` aggregates into a Markdown
table, `--json`, or a GitHub Step Summary. Nothing here loads implicitly:
there is no `conftest.py`, and the plugin only runs when a project opts in
with `pytest -p btklib.pytest_btk_events --btk-events PATH`.

### Shared bounded browser exploration

`btklib/browser_execution.mjs` owns resource-aware `workerBudget`, stateless
seeded `choice`, and bounded `explore` on an existing Playwright-compatible Page.
Applications supply readiness, allowed button names and input values; the helper
returns `browser-exploration/1` receipts and preserves partial receipts on errors.
See [browser execution](docs/browser-execution.md). Generic checks run once in
this repository's browserless Node lane; consumers keep their application
contracts and immutable source/hash checks, rather than copying the test suite.
Emoji identities and ordered page movement continue to use `route_trail.py`.

Application adapters for the platform matrix (no adapter ships now; the published Flutter lane was retired):
[configuration, scope and tooling](docs/platform-adapters.md).


## Discover production entry points

[Discovery usage and optional source inspection](docs/convention-discovery.md).

Comparison and digest selection now accept `--page`, `--env`, and a read-only
`--list` plan. See [selected comparison plans](docs/platform-adapters.md#select-a-comparison-or-digest-plan).


Page-inspect network boundary (issue 116): `observe` and `act` accept only
`http://127.0.0.1:PORT/...` or `http://[::1]:PORT/...` (HTTPS the same way).
The port must be written in the URL. Hostnames (including `localhost`),
credentials, file URLs, and other addresses are rejected before browser launch.
The same request guard applies to page resources; HTTP redirects are refused
without following them. Service workers are blocked. This is a browser request
boundary, not an OS-level sandbox. Storage records key names and SHA-256
fingerprints only. See [REA observation](docs/rea-observation.md).

## 🎭 Another repository's Playwright Test

`python -m btklib.pw_test` runs a repository's own Playwright Test (Node) and prints a short JSON receipt (`btk-pw-test/1`:
exit code, the browser used, the result lines). When Playwright's own Chromium is not installed it uses one already on
disk (another revision, then an installed Chrome / Chromium / Edge), so no `playwright install` is needed. The
repository's config is loaded through a bridge file written for the run. Chromium receives the fallback executable;
Firefox and WebKit retain their own settings and still need their browsers installed. Project test, output and snapshot
paths remain relative to the original configuration directory.

```sh
python -m btklib.pw_test --root ../myon-bioinformatics.github.io tests/project-catalog.spec.js
python -m btklib.pw_test --root ../some-repo --dry-run          # the command and the browser, nothing run
```

## Optional nano environment

[Opt-in Markdown/HTML nano environment](docs/nano-environment.md): both parsers and the existing browserless runner, with isolated outputs and no browser download; full XLSX/browser lanes stay unchanged.

## Focused test discovery

See [standard-library discovery commands](docs/unittest-discovery.md) for
validated `python -S -m unittest discover` recipes, filename/name filtering,
and the boundary with the full pytest suite.

## Artwork and icon usage

Artwork provenance: [docs/assets/brand/manifest.toon](docs/assets/brand/manifest.toon).

These assets are cropped from the project owner's supplied concept sheet. The
artwork, colors, rounded tiles, and opaque backgrounds are preserved. The three
large marks serve different roles rather than competing for one display slot:

- **Validation Buddy (A):** the main repository README illustration. Its simplified
  face-only mark is used for the existing fixture's 16, 32, and 64 px browser-tab
  icons, where a clear silhouette is more useful than a detailed diagram.
- **Camera Validation (B):** the screenshot-evidence documentation mark. A square,
  padded 180 px derivative is linked as the existing fixture's Apple touch icon.
  This is icon metadata only, not a PWA, an installability claim, or an Apple-device
  validation result.
- **Pipeline Hub (C):** the Fast Init execution-lanes illustration. It is a pipeline
  symbol, not the complete technical architecture or proof of supported lanes.
  The documentation and tested matrix remain the source of truth.

No GitHub account avatar or repository settings are changed. The supplied sheet's
"Repository Icon" caption describes an artwork use case, not an account action.

### Files and provenance

`source-sheet.png` is the original 1080 × 720 RGB PNG, retained without byte changes.
`manifest.toon` records its SHA-256, the lossless crop rectangles, resulting sizes,
and hashes for every output. Crop coordinates use Pillow's `(left, top, right,
bottom)` convention, with right/bottom exclusive. Crops are saved as RGB PNGs;
no background removal, redrawing, or generated details are applied.

The three `*-favicon-source.png` files preserve the sheet's largest simplified
favicon designs at their actual sheet-pixel dimensions. The size captions in the
sheet are intended use sizes, not exact pixel measurements of those drawings.
Camera and pipeline favicon alternatives are retained for future use; the existing
fixture currently uses Validation Buddy consistently across all tab sizes.

To reproduce the crops, open `source-sheet.png` with Pillow and call `crop()` with
each recorded rectangle, then save as PNG. To reproduce derived icons:

1. Resize `validation-buddy-favicon-source.png` to 16 × 16, 32 × 32, and 64 × 64
   using `Image.Resampling.LANCZOS`.
2. Paste the unscaled 195 × 212 camera crop at `(8, 0)` on a white RGB 212 × 212
   canvas, then resize that canvas to 180 × 180 with the same filter.

Only these derivative files were resampled when the artwork was prepared. The
Pillow instructions above document that authoring procedure, not a runtime or
development dependency. Do not regenerate the reviewed PNGs during tests.

`tests/python/test_brand_assets.py` uses the stdlib-only `png` decoder pinned
in `vendor.lock.json`. It checks every lossless crop against the original pixels,
and checks all four resized derivatives against frozen decoded RGB SHA-256
baselines from the reviewed artwork. It also checks encoded file hashes,
dimensions, source relationships, documentation references, and fixture links.
The pinned decoder has no resize/LANCZOS API, so these tests verify derivative
identity rather than re-executing the resampling algorithm. No asset is skipped
when Pillow is absent. A regression test runs the asset checks under `python -S`
and checks that Pillow was not imported.

PNG encoding may vary across authoring-tool versions. Compare decoded pixels and
review the artwork before intentionally updating hashes or pixel baselines.

All fixture icon paths are relative to `fixtures/index.html`, so they work for the
existing local-file example as well as a locally served repository. No network
request to an external asset host is introduced, and the fixture's visible body,
styles, controls, and script are unchanged.

♻️ The sheet and every crop now live in [CaChereCyCle](https://github.com/myon-bioinformatics/CaChereCyCle) (`BrowserTestKit.source-sheet`, `BrowserTestKit.<mark>.icon` / `.favicon`, the same bytes: `manifest.toon` names each one under `store` with its SHA-256). Pages publishes Validation Buddy as `icon.png` / `favicon.png` and the other two marks under `marks/`. The fixture's 16/32/64 px and 180 px derivatives stay in `fixtures/icons/` as test inputs.
