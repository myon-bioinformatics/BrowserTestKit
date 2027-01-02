# Route trail execution

`route_trail` keeps the dependency-free planner and adds optional Playwright execution.
It accepts legacy emoji → route JSON or Dart string maps, and a portable JSON catalog:

```json
{"schema":"route-trail/1","pages":[
  {"id":"home","emoji":"🏠","title":"Home","route":"/","ready":{"selector":"#page","text":"🏠 Home"}},
  {"id":"world","emoji":"🌍","title":"World","route":"/world","ready":{"selector":"#page","text":"🌍 World"}}
]}
```

Use emoji or `@id` in a trail; they can be mixed:

```sh
python -S -m btklib.route_trail '🏠 ↔ 🌍' --registry pages.json --base https://example.test --run --json
python -S -m btklib.route_trail '🏠 ↔ @world' --registry pages.json --base https://example.test --run --json
```

An emoji is matched as a complete registry identity, including ZWJ sequences,
skin tones, flags and keycaps. Only whitespace and variation selectors are
normalized; skin tones and ZWJ are retained. Emoji alone selects a registered
page, not an arbitrary emoji substring of a title. If an application consistently
puts its unique identity at a known title position, a consumer can read that
identity and pass it to `resolve`; display-language changes do not alter lookup.
Both leading (`🏠 Home`) and trailing (`Home 🏠`) conventions are supported
by passing the extracted identity. In Python use `title.split(maxsplit=1)[0]`
for a leading identity or `title.rsplit(maxsplit=1)[-1]` for a trailing one.
Flutter Navigation Basic uses the trailing convention. The shared browser
fixture tests both positions.
There is no automatic scan of all title/body emojis or fuzzy title matching.
Duplicate normalized identities are errors, and unknown emojis fail before any
navigation. Registration is required; aliases resolve to the canonical page.

`→` visits each listed page; `↔` expands to
outbound and return visits. IDs are stable ASCII names, independent of display
emoji/title. IDs, normalized emoji and routes must be unique. Variation selectors
are ignored only for emoji lookup; readiness text retains the original text.
Unknown fields are errors. `ready.selector` waits for a visible locator;
optional `ready.text` is literal, exact text with Playwright whitespace normalization.
Avoid non-unique readiness selectors. Title is metadata, not a document-title assertion.

## CLI and CI

Planning still works with `python -S`, without installed Playwright:

```sh
python -S -m btklib.route_trail '@home ↔ @world' --registry pages.json --base https://example.test --json
python -S -m btklib.route_trail '@home ↔ @world' --registry pages.json --base https://example.test --run --json
python -S -m btklib.route_trail '@home ↔ @world' --registry pages.json --base https://example.test --run --backend python-async --json
```

Execution starts **one worker, one browser and one Page for the entire trail**.
Python workers use the same interpreter with site packages enabled; install the
consumer's Playwright and browser binaries first. From Node, start the same CLI
through the vendored launcher: `node vendor/py_launch.cjs --env-var BTK_PYTHON --site
btklib/route_trail.py … --run --json` (the former `--backend node` and its `.mjs`
helper are gone; Python is the one runtime).

`--browser chromium|firefox|webkit`, `--timeout-ms` (per Playwright wait, default
10000 ms), `--run-timeout` (whole subprocess, default 120 seconds), `--path-routing`
and `--ready-selector` (visible default marker for pages without their own marker)
are available. Limits: 1000 steps, 2 MiB worker input, 120000 ms per wait,
3600 seconds whole run. Execution accepts absolute HTTP(S) and local file URLs;
credentials and executable URL schemes are rejected before navigation.
Callbacks should enforce their own deadlines; the CLI has an overall deadline.

Exit codes: 0 success, 1 execution/setup/protocol failure, 2 invalid input.
`--run --json` emits one `route-trail-run/1` receipt with `ok`, `total`,
`completed`, verified `steps`, and on failure `error` (index/route when available,
phase, message). Execution stops at the first failure. Only the completed prefix
is successful; a cleanup error does not replace the primary error.
Without `--json`, execution prints a compact PASS/FAIL line.

For evidence replay, `validate_receipt(plan, receipt)` checks the independently
resolved plan against the recorded prefix, including page IDs, ready markers,
exact observed URLs, step order and integer counts. It accepts structurally
consistent failure receipts without turning them into successes. The Python
subprocess bridge uses the same validator. No additional browser execution is
needed; a consumer may evaluate domain-specific propositions on the validated
evidence. This verifies consistency, not the authenticity of arbitrary JSON.


## Existing Page and resumable APIs

```python
from btklib.route_trail import load_registry, walk, walk_steps, awalk, awalk_steps
registry = load_registry(open("pages.json", encoding="utf-8").read())
result = walk(page, "@home ↔ @world", registry, base=base)
result = await awalk(page, "@home ↔ @world", registry, base=base)

async for step in awalk_steps(page, "@home ↔ @world", registry, base=base):
    await inspect_current_page(page, step)  # next navigation starts after this work
```

Python `walk_steps` is a sync generator; `awalk_steps` is an async generator.
`walk` / `awalk` collect a receipt. `TrailExecutionError.receipt` contains the
completed prefix and failing phase. The caller owns the Page/context/browser.
Hooks `navigate(page, step)`, `ready(page, step)`, `check(page, step)` run in that
order (step includes zero-based index). Explicit `False` fails a hook. Sync
execution rejects awaitables; async execution accepts sync or async hooks.

The generator snapshots the plan before the first action and validates the full plan first. Pausing between yields retains the
same Page and browser state **within that running process**. Separate CLI calls
start fresh browser contexts; this is not a persistent browser service.

Default navigation is `goto`, waits for DOMContentLoaded, rejects HTTP errors,
waits for the marker/hooks, then verifies the exact URL. Without a marker the
receipt says `verification: "url"`: it does not claim application rendering was
verified. Hash transitions keep the document; path navigation may reload it.
Framework semantics, Home confirmation dialogs and clicking UI controls remain
consumer hooks: supply `navigate` to implement them, then `ready`/`check` for
framework-specific readiness. Direct `goto` does not test clicks/history-back.

## Reuse and validation

This extends the existing `route_trail` planner introduced from
Flutter Navigation Basic's JSON/emoji identity workflow. No Flutter or Dart
runtime is needed; application identities/readiness live in the consumer catalog.
Existing Dart map parsing remains a source-text compatibility adapter.

`fixtures/route_trail.toon` is the shared native TOON portable catalog. Its delayed
hash router proves marker waits, forward/return visits and retained document
state. Python tests cover sync/async on desktop Chromium/Firefox/WebKit and
mobile emulation using Playwright's Pixel 7 (Chromium) and iPhone 13 (WebKit)
device descriptors, matching the Node project profiles. Each profile checks
navigation, delayed rendering, return visits, retained document state and
failure receipts containing only the completed prefix. These are emulation
checks, not physical-device tests. Unit tests
cover strict catalogs, whole-plan validation, hooks, prefix errors, bounded
subprocesses and receipt validation. These execute in existing CI jobs.

## Per-page screenshots without another execution layer

Use the existing `check` hook to capture after navigation, readiness and URL
verification, before the next transition. Repeated visits get distinct numeric
filenames (emoji/route text does not become a file path). Create a fresh output
directory in the consumer or use pytest `tmp_path` / Playwright `testInfo.outputPath`.
Playwright may overwrite a screenshot path: directory selection and retention
are caller-owned. An exception while capturing fails the current step; the
completed prefix remains available in `TrailExecutionError.receipt`.

One-liners on an existing Page (with `shots` a `pathlib.Path` directory):

```python
result = walk(page, '🏠 ↔ 🌍', registry, base=base, check=lambda p, s: p.screenshot(path=str(shots / f"{s['index']:03}.png"), full_page=True))
result = await awalk(page, '🏠 ↔ 🌍', registry, base=base, check=lambda p, s: p.screenshot(path=str(shots / f"{s['index']:03}.png"), full_page=True))
```

```js
const result = await walk(page, steps, {check: (p, s) => p.screenshot({path: `${shots}/${s.index}.png`, fullPage: true})});
```

A shell command using the Python API (install Playwright/browser binaries first):

```sh
PYTHONPATH=. python - pages.json https://example.test '🏠 ↔ 🌍' screenshots <<'PY'
import json, sys
from pathlib import Path
from playwright.sync_api import sync_playwright
from btklib.route_trail import load_registry, walk
catalog, base, trail, output = sys.argv[1:]
registry = load_registry(Path(catalog).read_text(encoding='utf-8'), name=catalog)
shots = Path(output)
shots.mkdir(parents=True, exist_ok=False)  # Choose a fresh directory for each run.
with sync_playwright() as pw:
    browser = pw.chromium.launch()
    try:
        result = walk(browser.new_page(), trail, registry, base=base,
                      check=lambda p, s: p.screenshot(path=str(shots / f"{s['index']:03}.png"), full_page=True))
        print(json.dumps(result, ensure_ascii=False))
    finally:
        browser.close()
PY
```

The built-in `--run` currently emits receipts; screenshot capture uses these
API hooks, not a new CLI screenshot flag. For an installed kit, omit
`PYTHONPATH=.`. Existing sync/async Python browser matrix tests
capture each step and check that actual PNG files were produced.
This validates capture, not visual-baseline comparison.


### Execution URL contract

The full plan is checked before navigation or a runtime subprocess starts. It
accepts HTTP(S) with ASCII DNS labels (including localhost and a trailing
dot), canonical four-octet decimal IPv4, or bracketed IPv6 without a zone ID.
An explicit destination port must be **1..65535**: 65535 is accepted; 0, 65536,
and 99999 are rejected. Port 0 is reserved and is not a supported destination.
Legacy shortened, octal, and hexadecimal IPv4 spellings are rejected.

Host labels must be 1..63 characters, cannot start/end with a hyphen, and the
host without its optional trailing dot is at most 253 characters. Unicode
hosts and `xn--` IDN labels are deliberately unsupported until a shared IDNA
implementation exists; Python's IDNA2003 and WHATWG do not share a contract.
This tightens the Unicode-host acceptance once proposed in the (since removed)
`twin_parity.py` design; the contract is now checked by
`tests/python/test_route_trail.py`.
Unicode remains supported in paths, queries and fragments. URL length is at
most 4096 Unicode code points.

Credentials, empty/malformed authorities, controls, Unicode whitespace, and
backslashes are rejected. Local absolute `file:///path` and
`file://localhost/path` URLs are also accepted. A passing preflight establishes
syntax and supported address forms; DNS resolution, file existence, service
availability and browser-specific blocked ports remain runtime concerns.
The existing exact observed-URL verification still applies after navigation.
