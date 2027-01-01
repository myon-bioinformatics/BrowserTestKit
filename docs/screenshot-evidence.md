# Screenshot evidence across repositories

<img src="https://myon-bioinformatics.github.io/BrowserTestKit/marks/camera-validation.png" alt="Camera Validation: a camera with a validation check" width="156" height="170">


This is the shared screenshot knowledge entry point for browser-test-kit consumers.
Keep portable procedures and validators here; keep routes, selectors, app bootstrap,
and framework scroll adapters in the owning application.

## Existing implementation and limits

📦 These validators are commands of the one stdlib file `btk.py` (until 2026-11 they were separate files:
`check_png.py`, `check_evidence.py`, `check_capture_evidence.py`, `write_capture_evidence.py`,
`probe_capture_rejections.py`). Arguments and exit codes are unchanged: a pinned consumer moving its pin replaces
`tools/check_capture_evidence.py ARGS` with `btk.py check-capture-evidence ARGS`, and so on.

- `btk.py check-png`: stdlib-only PNG signature, positive IHDR dimensions, chunk framing and CRCs,
  required IDAT and terminal IEND checks. This is a structural check, not a full image decoder or visual review.
- `btk.record_screenshot(engine, screenshot, root, run_id=..., head_sha=...)`:
  stdlib-only receipt for one existing PNG, preserving the established
  `browser-screenshot-evidence/1` format (engine, run identity, checkout SHA,
  safe relative screenshot path, byte count and SHA-256). No browser launch,
  file mutation or assertion of freshness. Playwright/Stagehand execution and
  application-specific readiness checks remain with the caller.
- `btk.py check-evidence`: requires exact project identities with at least one
  `stage: "complete"` receipt and validates every complete PNG record, including
  retries. Optional recorded dimensions must match the PNG.
- `tests/node/smoke.spec.ts`, `tests/python/test_smoke.py` and
  `.github/workflows/ci.yml`: working Node/Python reference lanes.
- [btk-event/1](evidence-events.md): optional event stream and evidence board.
  Its stage/status vocabulary is separate from the screenshot receipt's
  `stage: "complete"`; do not interchange those formats.

`btk.py check-capture-evidence` separately handles multi-image `captures[]`
receipts. It requires a complete named capture set per project, validates every
complete retry, checks checkout SHA, PNG byte counts/hashes and optional dimensions,
and can compare canonical timestamps and run identity. The single-image validator
keeps its existing contract. Neither validator proves the visible screen's meaning;
application assertions and visual review remain necessary.

## Capture, validate, publish

1. Define the required project × scenario identities before execution. Record
   intentional skips and known blockers; they do not count as verified coverage.
2. Build the intended entrypoint and route at an explicit checkout. Record repository,
   reviewed head SHA, tested checkout SHA, CI run ID/attempt, Playwright/runtime version,
   engine/version, device profile and viewport. PR merge SHA and PR head SHA may differ.
3. Open the correct route, complete app bootstrap, perform the scenario, and assert
   its terminal state using current locators. For canonical metadata, compare the
   producer JSON, embedded asset and displayed values; preserve unknown values rather
   than substituting the device clock or a second Git collector.
4. Bring the intended content into the viewport using an operation supported by the
   engine/profile and the application's actual scroll container. A locator existing
   or passing a visibility check alone does not establish that it appears in the PNG.
5. Capture named success screenshots explicitly after the assertions. Failure-only
   screenshot configuration does not produce success evidence. Disable animations
   where appropriate and wait for deterministic state rather than an arbitrary delay.
6. Write receipts only after the required assertions and capture checks succeed.
   Record the reached stage and original error separately on failure; do not mark a
   failure screenshot as a complete success receipt.
7. Validate project/scenario identity, each PNG and any consumer-specific receipt
   fields. Fail a required evidence lane when required success evidence is missing.
   Preserve the original test failure if validation or cleanup also fails.
8. Upload available PNGs, receipts, report, trace/logs and canonical source JSON even
   after failure, using `if: always()`. Check upload results and publish a run/artifact
   link plus retention in the job summary. An uploaded failure bundle proves
   preservation, not success.

Use the existing single-capture validator where its receipt fits:

```sh
python -S btk.py check-evidence test-results \
  --pattern '**/evidence.json' \
  --expect chromium,firefox,webkit,mobile-webkit
```

This is an example matrix. Use the consumer's measured projects and keep CI browser
installation, Playwright config and expected identities in parity.

For multi-capture receipts such as Flutter's Home/Build diagnostics format:

```sh
python -S btk.py check-capture-evidence test-results \
  --expect chromium,firefox,webkit,mobile-webkit \
  --captures home.png,build-diagnostics.png \
  --sha "$TESTED_SHA" --canonical build/metadata.json
```

Each receipt requires `project`, `sha`, and a nonempty `captures` list with
`file`, integer `bytes`, and lowercase `sha256` for each PNG. Files must stay
inside the receipt directory, including after symlink resolution. Optional capture
`width`/`height` must match. `--canonical` expects `head.sha`, `head.timestamp`
and `generated_at`; receipts must match them as `sha`, `committed_at` and
`generated_at`. Pass the actual producer JSON path; the path above is illustrative.
Receipt metadata equality does not establish equality with embedded/displayed values.

An explicit `stage` other than `complete` is ignored as incomplete. An absent stage
supports Flutter's legacy success-only receipt: the producer must write it only after
assertions and all captures succeed. Partial receipts from different retries cannot
combine into a successful scenario set. Extra projects/captures are permitted but
their complete receipts and images are also validated.

Use `--run-id "$GITHUB_RUN_ID" --run-attempt "$GITHUB_RUN_ATTEMPT"` when receipts
record these exact strings as `run_id` and `run_attempt`. Without both flags the tool
prints a note and cannot reject old evidence from the same SHA; clean the output
directory before the attempt. Exit codes are 0 for valid evidence, 1 for failed
validation, and 2 for invalid CLI arguments. Output is capped at 20 notes/errors each.

## Receipts, retries and screenshot meaning

| Concern | Rule |
| --- | --- |
| Project and scenario | Check each required identity, not only a total file count. |
| Multiple captures | Declare required scenario file names and validate every image with `btk.py check-capture-evidence`, or use separate single-image receipts. |
| Retry/run attempt | Keep attempt identity and output directories distinct. Extra retry artifacts must not cause a false count failure, and old runs must not satisfy current-run coverage. |
| Provenance | Record reviewed SHA and tested SHA explicitly; validate source-derived values against the build actually exercised. |
| Image integrity | Check file presence, PNG structure and positive dimensions. When a receipt records size/hash, recompute them from the saved bytes. |
| Semantic proof | Assert expected state and viewport intersection before success capture; inspect images when layout or canvas content matters. A hash alone cannot prove the intended screen is shown. |
| Different screenshots | Different hashes can help detect accidental duplicate captures but do not prove that the correct scenario was captured. |
| Pixel regression | Stabilize capture candidates before making pixel baselines blocking. |
| Mobile/WebKit | Record emulation explicitly. Playwright WebKit evidence is not physical iOS/Safari evidence. |
| Workflow green | A skipped/untriggered capture lane does not establish screenshot coverage. Verify the required evidence job and artifact on the relevant SHA. |

A focused screenshot lane can run automatically on relevant UI/metadata changes.
Keep its triggers explicit and its build/scenarios bounded. Full E2E may remain
manual; the job summary must say which lane ran and which coverage remains unmeasured.

## Where knowledge and binaries live

Commit procedures, incident records, schemas/fixtures and reusable validator code.
Store run-specific screenshots, traces and reports in CI artifacts with declared
retention. A deliberately selected visual baseline may be versioned separately;
do not turn every diagnostic run into repository binary history.

Link source runs and preserve compact textual facts in incident records. CI artifacts
expire, so an artifact URL alone is not durable knowledge.

## Adoption

1. Link this guide from a consumer's testing documentation.
2. Record its required scenarios, engine/profile matrix, entrypoint and receipt mapping.
3. Reuse kit validators with an explicit upstream commit and the consumer's provenance
   convention. Do not copy validators silently or assume the kit is imported everywhere.
4. Keep application interactions local until repeated measured evidence justifies a
   portable adapter. Share a small deterministic fixture and tests when extracting one.
5. Feed new failures back as incident records with source head/run and verification status.

| Consumer | Existing evidence pattern | Next use of this guide |
| --- | --- | --- |
| browser-test-kit | Node/Python matrix and single-capture validator | Shared reference and future portable fixtures. |
| flutter_navigation_basic | PR #128 focused Home/Build diagnostics lane, four projects, local multi-capture receipts | Keep Flutter scrolling/bootstrap local; resolve and measure the current incident before claiming portable interaction. |
| Ironmate | CLI captures of stub and consumer examples | Map named scenarios and metadata to receipts if adopting the stronger contract. |
| MAKIMONO | Stub/Pages and frontend evidence lanes | Apply the same success/failure/provenance rules to each actual capture lane. |

This table identifies integration points; it does not claim those repositories already
consume this guide or the same receipt schema.

## Incident index

- [Flutter diagnostics #128: scroll and failure preservation](incidents/flutter-diagnostics-128.md)
- [Stable anti-pattern catalogue](antipatterns.md)
- [Reference lane contract](fast-init.md)

## Sealing existing CLI capture lanes

`btk.py write-capture-evidence` adapts existing PNG capture jobs to multi-image receipts.
Pass an explicit project/bundle identity, required filenames, tested SHA, run ID,
attempt and `--stage complete|failed|skipped`. Clear success images/receipts before
capture and call the writer after application assertions/capture outcome is known.
Only complete bundles pass `btk.py check-capture-evidence`; failed/skipped receipts are
preserved but never cover required success. The writer checks all required inputs,
records byte/hash/dimensions, and saves a failed receipt on invalid/missing input.
It cannot prove fresh capture or visible semantics merely by hashing a PNG.

`btk.py probe-capture-rejections` first validates an actual CI bundle, then mutates
isolated temporary copies (missing image, wrong hash, stale run ID, failed receipt)
and requires each to fail the same validator. It never modifies the actual evidence.
Use the same expect/captures/SHA/run/attempt and receipt pattern as the real lane.
A mixed-engine bundle must be named honestly; it is not an individual engine project.

## Mechanical Chromium CLI evidence (`btklib/mechanical_evidence.py`)

Playwright-free path for static shots: Chromium/Chrome CLI (`--screenshot` /
`--print-to-pdf`) → PNG frames → PySaiyanWeBoo `gif.js` Encoder under Node →
`btk-mechanical-evidence/1` receipt. Interactive steps stay on
`btklib/evidence_gif.py`. Capture stops the writer only after a complete PNG
(`btk.png_dimensions`) or PDF (`%PDF` + terminal `%%EOF`); magic alone is not
enough. `--no-sandbox` is opt-in for containers that need it.

| Mode | Flag | Role |
| --- | --- | --- |
| A URLs / IDs | `--shot` / `--plan` | label\|url\|viewport stills |
| B blocks / pages | `--paged-html` (+ optional `--pdf`) | split on `<!-- btk:page -->` / `<hr data-btk-page>`; PDF is Chromium print |
| C emoji trail | `--trail` + `--registry` | `btklib.route_trail` stops, then CLI shots |

```bash
python -m btklib.mechanical_evidence out/demo.gif --serve fixtures \
  --shot '🏠|/index.html|800x600' --force
python -m btklib.mechanical_evidence out/pages.gif --paged-html pages.html --pdf out/pages.pdf --force
python -m btklib.mechanical_evidence out/trail.gif --serve fixtures \
  --trail '🏠 → 🗺' --registry fixtures/route_trail_registry.json --force
```

Judgment: GIF header + receipt digests; with `--stills` and `--sha`, stills also
seal via `btk.py write-capture-evidence` for `check-capture-evidence`.

## README GIF evidence (`btklib/evidence_gif.py`)

A README wants one picture a reviewer can watch, not a bundle to download. `btklib/evidence_gif.py`
records a plan of shots (page × viewport × steps: `click`, `fill`, `select`, `press`, `scroll`, `wait`,
`eval`, `layout`, ⏺ `record`, 🔍 `zoom`, 🔲 `frame`, 🎬 `overlay`, 👆 `pointer`) in Chromium, Firefox or WebKit (`--browser`) and writes
`docs/evidence/browser.gif` plus `docs/evidence/browser.json`.

```
uv run --project ../BrowserTestKit --group pages --group browser \
  python ../BrowserTestKit/btklib/evidence_gif.py docs/evidence/browser.gif --serve _site --plan docs/evidence/browser.json --force
```

🔌 Where the bytes go — Python drives, the browser does the pixel work, nothing is shipped twice:

```
page ──📸 PNG──▶ Python ──(identical? ♻️ skip)──▶ encoder page ──🎞️ GIF──▶ Python
                 sha256          one call per shot (≤ 4 MiB base64)    once, at the end
```

- 📸 Playwright's screenshot is the only image that crosses the socket, once. A byte-identical screenshot
  (a step that changed nothing) is not sent again; ⏺ `record` with `clip` sends only the element's box and the
  encoder lays it on the last full screenshot.
- 🧱 The encoder page is PySaiyanWeBoo's `pswlib.gif.gif_recorder_document()`, built from Python. The browser decodes,
  fits, zooms and captions on a canvas (Meiryo, Japanese fallbacks; no font file), and `gif.js` adds only what no
  browser offers: a 6-bit bucket histogram while frames arrive, changed rectangles only, one global palette
  (exact when it fits, else median cut + refinement), tight delta frames (transparent where unchanged when that
  is smaller), 12-bit LZW → GIF89a. No Pillow, no image library, in any engine.
- 🔲 `frame` marks an element for one frame with a coloured shape — `rect`, `ellipse`, `triangle` around it or an
  `arrow` pointing at it (Ironmate's shape names), `color` `#rgb`/`#rrggbb`, `width`, `pad` — so the viewer sees
  where the next step lands. The mark is an overlay that takes no clicks and is removed before the next step acts;
  `"keep": true` leaves it until the next 🔲 or the end of the shot.
  For slides and walkthroughs a mark also takes a callout `label` (Meiryo, placed where it covers no other mark), a
  `number` badge and `"spotlight": true` (everything else dimmed); a list of up to 8 marks draws them together,
  numbered ① ② … . The drawing is `element_overlay.mark_svg()` — the same marks `element_overlay.py --format svg
  --shape` writes from a DOM capture.
- 🔲 A `click` / `fill` / `select` frame marks its own target with the 🔲 default (a red `rect`, where the element is after
  the step), so every plan shows where each step landed without a `frame` step. A target that is gone or hidden after the
  step is not marked. The mark goes when the next step starts; `--no-mark-actions` records without it.
- 👆 `{"pointer": "#save"}` adds an arrow for one GIF frame. For a finger use
  `{"pointer": {"selector": "#save", "preset": "finger"}}`. For a speech bubble use
  `{"pointer": {"selector": "#save", "preset": "callout", "label": "保存する"}}` with 1–40 characters on one line.
  The kit scrolls the element into view and points at the centre of its visible part. PySaiyanWeBoo's GIF
  encoder draws the pointer at composition time, so source screenshots and PNG stills keep their original pixels.
  The graphic can extend into the padded area around the image and is clipped at the canvas edges.
  To tie the graphic to real input, opt into `action` on a pointer step:
  ```json
  {"pointer": {"selector": "#save", "action": "hover"}}
  {"pointer": {"selector": "#save", "action": "click"}}
  {"pointer": {"selector": "#save", "action": "tap", "preset": "callout", "label": "タップ"}}
  ```
  These invoke Playwright's native locator actions (tap requires a touch-enabled context). They do
  not alter the application's DOM/CSS, inject synthetic events, bypass actionability checks,
  or replace the coordinate-input `interaction.press` API. An annotation-only step shows an arrow;
  a real hover defaults to `preset: "auto"`, a PSWB callout such as `hover: help`, `hover: pointer`
  or `hover: text`, derived from the CSS cursor observed at the trusted event. Click/tap default to
  a finger; `preset: "auto"` can label those actions as well. Explicit arrow/finger/callout overrides
  still work. `auto` requires an action and does not reproduce OS cursor artwork or custom cursor
  URLs. This makes contact visibly distinct without changing product styles or adding GIF frames.
  The receipt's `pointer_actions` contains the resolved `marker`, the trusted event type,
  pointer source, CSS client coordinates, normalized screenshot position, viewport and computed
  cursor at the event. A mouse click can lack a pointer type, so its input source comes
  from pointerdown. A tap uses the touch pointerup paired with pointerdown on the same
  DOM node and pointer ID. A subsequent compatibility click is recorded separately and
  may report a mouse on WebKit. The marker denotes the historical input point, not a successful
  postcondition. Assert the application's actual state separately. No event, document navigation
  (including same-document navigation reported by Playwright) or a changed viewport is explicitly
  incomplete, fails the shot and adds no misleading pointer to the later image. A planned action
  interrupted or skipped by another failure is recorded as `not_completed`; the page-error
  `allow` list cannot waive missing pointer evidence.
  A plan that intentionally navigates can instead use the ordinary click step; it has no observed
  pointer marker. Product styles remain intact; any hover/pressed/disabled variants introduced
  specifically for a regression belong to local test fixtures.
- ⌨️ `--input-hud` displays the recorded input for each step. The cursor, click and tap
  indicators use the same trusted event as the GIF marker. A preset alone is only a graphic.
  The cyan dotted segment on the HUD pad links distinct positions from consecutive observed
  mouse hovers or clicks in one document and viewport. It shows displacement only. Intermediate
  positions are unknown. A tap, failed action or intervening step breaks the segment.
  The yellow drag vector remains separate.
  A completed keyboard press highlights the executed keys. Fill values stay out of the HUD.
  The live page supplies focus type, viewport and media preferences. Unobserved metadata
  stays unknown. Layout failures show occlusion only when the checkpoint saw a blocked target.
  Assert button reactions separately from input delivery.
- 📸 `--stills DIR` also writes the page as loaded and every 🔲 frame as a PNG (no caption, for a deck or a doc), named
  `<--stills-prefix>01-top-1280x800-02-save<--stills-suffix>.png`: shot number and label, viewport, the still's number
  in the shot and what is marked. The receipt lists each file with its sha256.
- 🏷️ Names follow `btklib.gif_recorder.gif_targets`:
  `--timestamp` / `--git-commit` add when the run started (UTC) and the current directory's commit to the GIF's and
  every still's name, in the order given, so repeated runs by people or agents keep their own files; without them an
  existing GIF or still is refused unless `--force` (refreshing a committed `docs/evidence/browser.gif` needs it).
  Every name is decided before the browser starts, with no dependency on PySaiyanWeBoo.
  🧾 The stills are also sealed as a capture bundle, `evidence-<engine>.json` next to them, in the format
  `btk.py check-capture-evidence` reads (`project` = the engine; `complete` only when every shot passed and `--sha` is a
  full commit, and only after that validator accepted it):
  `python -S btk.py check-capture-evidence DIR --pattern 'evidence-*.json' --expect chromium --captures A.png,B.png --sha SHA`.
- 🪶 Nano environments: without PySaiyanWeBoo's `pysaiyanweboo` installed, `--stills` still records (stills and receipt, no
  GIF), so a Playwright-only environment needs no git dependency. 🧭 `--executable auto` (default) launches
  Playwright's own build, or — when that revision is not installed — the newest build of the same browser already on
  disk (`PLAYWRIGHT_BROWSERS_PATH`, the per-OS caches), or an installed Chrome / Chromium / Edge for chromium; the
  receipt's `executable` says which. `bundled` forbids the fallback; a path forces one browser. The finder is
  `btk.find_browser()`, which `btk observe` / `act` use too.
- 🎬 `overlay` shows PySaiyanWeBoo's capture overlay (`capture_overlay_document`, the same component its own browser tests
  check at 390x844 and 1440x900) over the page and feeds it what the runner knows: ● LIVE, step n/m (the shot's steps other
  than 🎬), the time since the page loaded, the detection result (a `click` / `fill` / `select` / 🔲 / 🔍 / clipped ⏺ step that
  finds its element: found; one that fails: missing, on the ⛔ frame) and the plan's `seed` on its 🎲 dial. `grid` takes 1-4
  views (`caption`, `viewport`, and `url`, `eval` for a theme or a state, `color_scheme` light / dark) that the kit shoots in
  their own contexts and passes in as JPEG data URLs, laid out 2x2 (phone vs PC, one theme vs another). It updates after every
  step; `{"overlay": "hide"}` hides it, and every 📸 still is taken with it hidden right before (the stills are byte for byte
  the ones of a run without it). The overlay is its own document in a sandboxed iframe (`allow-scripts` only: it cannot read or
  store anything of the page), clicks go through it, nothing moves, and the kit talks to it only through PySaiyanWeBoo's
  `ui-capture` event (`bindCapture`) — the dependency is one way, this kit on PySaiyanWeBoo. `detection`, `live` and `label`
  override what the runner shows. A page whose Content-Security-Policy forbids inline scripts or styles cannot show it (the
  iframe inherits the policy): that step fails with a message saying so.
  - A step that takes the page to another document (a link, a form, a reload) takes the iframe with the old one. The kit then
    mounts the overlay again on the new page with the state it had — the values, the seed, shown or hidden — before it sends
    anything; the receipt's `overlay.remounts` counts how often. The new page needs inline scripts too (see the CSP above).
  - 🧭 After every step the overlay keeps clear of the 🔲 marks. Every shape a frame step draws is an exclusion zone,
    plus a gap of `EDGE_MARGIN` px: the mark around the element (rect, ellipse, triangle, an arrow's shaft and head), its
    label's pill or cushion, and its number badge. A bare `{"frame": sel}` with no label is a zone too, so the marked
    element is never under the overlay. Only the spotlight's dimming is not a zone. A zone is cut to the viewport, so a
    mark that runs off the screen counts only for the part on it. On a PC the box tries top right, top left, bottom right, then bottom left.
    On a phone the sheet tries the bottom, then the top. The overlay takes the first place that covers no zone. Every
    place keeps 12 px from the viewport's edges: on a phone the sheet stands 12 px in from both sides. When no place is
    clear, it takes the one that covers the fewest zones (marks or labels), and the receipt counts it in `overlay.clashes`. The receipt's
    `overlay.place` says where the overlay was last. The kit moves it with an attribute on the overlay's own root, read
    only by the kit's own style. Nothing animates.
  - On a phone (390x844, `is_mobile`) a page without `<meta name="viewport">` is laid out 980px wide and zoomed out to fit.
    The iframe is then sized to the screen (`innerWidth × visualViewport.scale`) and scaled back up, so the overlay keeps its
    phone layout (the bottom sheet) at its normal size instead of the PC box shrunk to 40%. A page the user has zoomed in
    (`scale > 1`) keeps the plain 100% iframe.

  ```json
  {"label": "📱 Top", "url": "/index.html", "viewport": "390x844", "steps": [
    {"overlay": {"seed": 7, "grid": [{"caption": "📱", "viewport": "390x844"}, {"caption": "🖥️", "viewport": "1440x900"},
                                     {"caption": "🌙", "viewport": "390x844", "color_scheme": "dark"}]}},
    {"click": "#save"}, {"frame": "#done"}, {"overlay": "hide"}]}
  ```
- 🔍 `zoom` eases onto an element (outlined) in `steps` frames over `ms` and holds — all drawn from one capture.
- ⏺ `record` captures every `every` ms for `for` ms (delays are the measured ones), for animations and transitions.
- 🎚️ Limits: `--colors` (≤ 255), `--max-bytes 800K` (fewer colours, then fewer ⏺ frames, until it fits; over
  budget is reported, not fatal), `--max-frames` (⏺ frames are cut first), `--hold`, `--last-hold`,
  `--width/--height` (multiples of 8 px). Delays are centiseconds ≥ 2 (browsers stretch 0–1 cs to 10 cs), rounded on
  the real timeline so the total stays true; the GIF loops forever.
- 🌐 For served (`/…`) shots every request leaving 127.0.0.1 is refused and listed under `external`; it
  does not fail the shot, so the evidence never depends on the network. `--map PREFIX=DIR` answers a pinned
  CDN prefix (jsDelivr web-ui CSS, cdn.plot.ly) from a local checkout so the page is recorded styled.
- ⛔ A page error, console error (with its URL) or HTTP ≥ 400 fails the shot; `"allow": ["text"]` keeps
  errors a fixture raises on purpose (a deliberately wrong SRI hash) under `allowed` instead. Exit 1 still
  writes the GIF so the failure can be seen.
- 🏷️ Each shot records the page's `<meta name="generator">` as `generator` (PySaiyanWeBoo writes
  `web_ui <commit>`), so the receipt says which generator drew what the GIF shows.
- 🧾 The receipt (`btk-evidence-gif/2`) holds the GIF's sha256, frames, browser, tested commit, per-shot results,
  the encoder's report (colours, buckets, merged / synthesised frames, budget steps), `transfer` (screenshots,
  PNG KiB, identical skipped, patches, KiB sent, calls, GIF KiB) and the plan itself, so `--plan
  docs/evidence/browser.json` re-records the same GIF.

📊 Re-recording every repository's existing plan with this encoder (same frames): 2635 → 2134 KiB (−19 %), each
GIF encoded in 0.1–0.3 s inside the browser. `tests/python/test_evidence.py` records in each engine and reads
the GIF back with a stdlib block parser, the engine itself and Pillow where installed; PySaiyanWeBoo checks
`gif.js` against an independently written decoder (`tests/gif.node.js`) and in every engine (`GifBrowserTests`).
It is review evidence, not a pixel baseline: GIF bytes depend on the browser build and fonts.

### Continuous layout checkpoints

The existing `layout` step uses `platform_adapter.layout_checkpoint()` to inspect
each animation frame. Its six hit-test points are the Cartesian product of
horizontal fractions `0.15, 0.5, 0.85` and vertical fractions `0.25, 0.75` within
each target's box. A hit on the target or a descendant passes. This extends the
[original layout checkpoint](https://github.com/myon-bioinformatics/BrowserTestKit/pull/237)
with the continuous inspection used in
[Portfolio #321](https://github.com/myon-bioinformatics/myon-bioinformatics.github.io/pull/321).

Existing plans keep their list form: all selectors receive geometry and hit
checks for 250 ms. The six sample coordinates are floored to integer CSS pixels
before hit-testing, following `FRACTIONAL_HIT_COORDINATES` in the antipattern
catalogue; JSON records these actual probed coordinates.

```json
{"layout": ["#menu", "#door"]}
```

Use the object form to choose the observation window and hit-test targets:

```json
{"layout": {
  "selectors": ["#menu", "#door"],
  "targets": ["#menu"],
  "duration_ms": 350
}}
```

`selectors` must be distinct, nonempty CSS selectors; each must match exactly one
element. `targets` defaults to all selectors and must be a distinct subset; `[]`
requests geometry checks only. `duration_ms` is an integer from 1 to 60000.
Optional `reference` is a list of boxes with `selector`, `x`, `y`, `width`, and
`height`, from a previous checkpoint at the same viewport. It must contain valid,
unique boxes for every selected element; an empty or incomplete reference is an
input error. Valid extra boxes allow a larger checkpoint to be reused for a subset.
Without `reference`, the first
sample supplies the reference for movement within this window. Optional boolean
`flutter_semantics` skips painted hit checks for Flutter accessibility geometry.

For intentionally layered controls (such as a piano key), declare the required
painted hit rectangle as `"hit_regions": {"#white": [0, 0.6, 1, 0.4]}`
inside the layout object. Each rectangle uses normalized `[x, y, width, height]`
inside a declared hit target. The same six-point grid is sampled there, and
the full element box still participates in geometry, clipping and overlap checks.
The receipt retains the region declaration; a grid point outside it after
integer conversion is a failure (`outside_region`). Unspecified targets retain
the full-box grid. This is sampled evidence, not an exhaustive hit map or a
real-click postcondition. Use the separate overlap policy and actual input
assertions for a layered control; a region cannot be specified for a
geometry-only or Flutter-semantics target.

Geometry checks cover overflow, visibility, clipping, viewport bounds, overlapping
boxes, missing or ambiguous selectors, and movement relative to the reference.
Ordinary DOM visibility includes fully transparent controls and ancestors through
the browser's `checkVisibility()` API. Flutter's intentionally unpainted semantics
remain exempt from that painted-visibility check.
The JSON receipt's `shots[].layout_checks[]` preserves each distinct failure even
if the page recovers. Each event retains its first geometry, `frame`, `elapsed_ms`,
`last_frame`, `last_elapsed_ms`, and `affected_frames`; occlusions identify blocked
points, blockers and their `blocker_box` rectangles (`null` when no element was hit).
Checkpoint `complete`, `sampled_ms`, `elapsed_ms`, and
`max_frame_gap_ms` describe observation coverage. A one-second watchdog bounds
startup; the observation watchdog starts at the first sampled frame and allows
the requested duration plus one second. Stalled frame collection still ends
with an incomplete failure instead of reporting a pass. A failed
checkpoint fails the shot and command; later recovery does not erase it.
If drawing the annotation fails after measurement, the measured events remain
in JSON alongside `annotation_error`; a checkpoint never reached is `not_run`.

The GIF shows the screenshot taken **after** the observation window, with explicitly
labeled historical markers for the recorded failure geometry. It is a diagnostic
image, not video of the failing frame. The full reasons and timing remain in JSON
even when a GIF caption is shortened. Composition continues through PSWB's
`gif_recorder_document()` → `UiGif.Recorder.add()` → `encodeBase64()`; diagnostic
checkpoint frames use `group: 0` so burst thinning cannot discard them.
With `--stills`, each layout checkpoint also has a planned PNG path and a saved
image, alongside the initial page and explicit `frame` steps. This preserves
diagnostic pixels in the stills-only mode when PSWB is unavailable. Direct
`layout_evidence()` calls clear earlier one-shot marks before measuring the next
checkpoint; cleanup or drawing failures retain the measurement and an annotation error.

Output canvas width and content height must be positive multiples of 8 px; width
and total height, including the 32 px caption, must not exceed 65535 px. For example,
`--width 720 --height 480` produces 720×512 px, and `--width 392 --height 848` produces
392×880 px. The tested viewport is unchanged: a 390×844 px viewport remains valid and
source screenshots retain those dimensions. rAF sample counts and encoded GIF
frame counts are separate because the encoder can merge identical images.

The regression fixture covers a 100 ms partial occlusion that leaves the target
centre clickable, then recovers before the checkpoint screenshot. Detection
depends on a sampled frame overlapping the fault: there is no guarantee outside
the observation window or across frame gaps of 100 ms or more. Six points sample
the control; an obstruction between them can remain undetected. Use the recorded
timing and coverage fields when interpreting a passing checkpoint.

Replay that fixture from a checkout (exit code 1 is expected for the injected fault):

```bash
uv run --locked --no-dev --group browser-test --group pages python -m btklib.evidence_gif \
  test-results/layout-pulse.gif --serve fixtures --plan fixtures/layout-pulse-plan.toon \
  --width 392 --height 848
```

### Portable execution from a consumer checkout

Keep the recorder in BrowserTestKit and the encoder in PySaiyanWeBoo. Consumers
keep their own plan, build/start commands, served directory and pinned CDN maps.
The parent can coordinate these commands using its existing repository inventory;
a second copy of the recorder or encoder is unnecessary. The recorder is also
included by the existing `tools/` module packaging (`python -m btklib.evidence_gif` after
installation). Pin the kit checkout and use its committed lock, including both
`pages` and `browser` groups; install the matching Playwright engine once in that
environment. This branch's recorder must reach the chosen upstream ref before
consumers can adopt it from that ref.

Run from the consumer root after building the served site from the intended
checkout. Resolve the kit path before changing directories. For Bash on a host
with GNU `timeout`, this preserves recording/timeout failures even when trimming
console output:

```bash
set -euo pipefail
# KIT is an absolute path to the explicitly pinned BrowserTestKit checkout.
: "${KIT:?Set KIT to the pinned BrowserTestKit checkout}"
tested_sha=$(git rev-parse HEAD)
mkdir -p artifacts/evidence
timeout 600 uv run --locked --project "$KIT" --group pages --group browser \
  python "$KIT/btklib/evidence_gif.py" artifacts/evidence/browser.gif \
  --plan docs/evidence/browser.json --serve _site --sha "$tested_sha" \
  2>&1 | tee artifacts/evidence/record.log | tail -2
```

Replace `_site` with the consumer's actual build directory and append its `--map`
arguments. Keep generated run output separate from the committed input receipt
until it has been reviewed. `--sha` records the consumer checkout, not the kit's
SHA; it does not verify that a pre-existing build came from that checkout. Record
the kit SHA and build command in the run log too. Do not reuse a successful old
GIF/receipt after a failed new attempt; use a clean per-attempt output directory.

For a consumer with a live backend, start it before recording, require a successful
HTTP readiness check with a bounded deadline, and arrange cleanup with an `EXIT`
trap. Stop and wait for only the PID started by that invocation; avoid a global
`pkill -f` that could stop another consumer's server. A readiness timeout must fail
the attempt rather than proceed with a stale or missing backend. Keep these
application-specific startup commands in the owning repository.

A parent batch should preserve each consumer's exit code, continue collecting the
remaining results if desired, and exit nonzero if any required consumer failed.
Retain the full log and any GIF/JSON produced on failure. CI reruns and polling
are operational follow-up, not part of the recording plan; a successful rerun
must still be checked against the current PR head.


### Shared failure reports with Err-o-RoadRunner

[Err-o-RoadRunner #64](https://github.com/myon-bioinformatics/Err-o-RoadRunner/pull/64)
adds `btk-evidence-gif/2` outcome aggregation to its existing `digest` command.
Once that change is adopted at an explicit commit, run from the consumer outputs:

```bash
python -S "$ROADRUNNER/triage.py" digest artifacts/*/browser.json
```

It reports failed shots across receipts alongside JUnit failures (exit 1), and
rejects malformed/inconsistent receipts (exit 2). It does not prove freshness,
complete consumer coverage or GIF contents. Wrap each recorder with the existing
RoadRunner `sentinel --exit-mode child` when command-level diagnostics are wanted;
preserve the original command's failure even when no receipt was written. Keep
aggregation in RoadRunner and app preparation/plans in the consumer. Reduced,
redacted failure fixtures belong upstream in RoadRunner's regression tests.
