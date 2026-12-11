# Optional browser DOM capture

This example belongs to the browser-testing lane. It uses the repository's existing
`browser` dependency group (Playwright) and Chromium installation, rather
than adding a browser dependency to the stdlib scripts.

```sh
python examples/capture_browser_dom.py https://chatgpt.com/ --selector h1 --output chatgpt-dom.json
python examples/capture_browser_dom.py http://127.0.0.1:7860 --selector '#dom-lab-body' --output local-dom.json
```

The sample opens a fresh isolated context, navigates once, requires a unique
selector, and stores HTML, textContent, innerText, source URL/time and hash. It
does not log in, submit, accept consent or retry. Normal page subresources run.
Output is historical evidence, not content validation: `content_verified` is false.
Timeouts apply per operation; `--max-bytes` bounds the complete UTF-8 JSON receipt
(including metadata and framing), not all network traffic/memory. The default
2,000,000-byte limit matches the existing offline replay reader; an explicitly
larger capture may exceed that reader's limit. Oversized receipts are rejected
before creating the output file. Existing evidence files are not overwritten. Exit 0 means
captured, 1 ambiguous selection, 2 error. `--headed` shows the temporary browser.

`--aria-snapshot` also stores the selected element's Playwright aria snapshot (roles
and the browser's accessible names, including CSS generated content such as
`::before`), so static readers can be compared with the browser. BlueProbe's
`names.compare_aria_snapshot()` uses it on its `tests/cases/pages/` corpus.
`--same-origin-only` aborts requests to other origins (badges, analytics, fonts) and
lists them in `blocked_requests`; the captured page then depends only on the served
commit. `browser_version` is always recorded.

```sh
python examples/capture_browser_dom.py http://127.0.0.1:8000/index.html --aria-snapshot --same-origin-only --output page.json
```

Use existing `btklib/page_text.py` for static extraction without a browser.
`python -m btklib.page_text <URL> --compare-rendered page.json` compares that static
text with this capture's `visible` (`innerText`); capture the same element
(`--selector main` when the page has a `<main>`) so the scopes match.
GHI's selected-body HTML reader remains a separate downstream consumer. No GHI
import or vendor update is required here. Local fixture coverage runs in the
existing Python Playwright CI lane; external sites are not core test fixtures.
CLI preflight passed locally; real Chromium execution awaits that CI lane because
the authoring environment has no installed Playwright/browser binaries.

## Shared documentation evidence, separate extraction contracts

`fixtures/page_text/python-method.html` is a small live DOM fragment from Python's
HTMLParser.feed documentation, captured 2026-10-09 at
https://docs.python.org/3/library/html.parser.html . Python documentation is under
PSF License Version 2 (https://docs.python.org/3/license.html). The capture has a
terminal newline added for storage. It covers definition lists, highlighted
signature spans, nested inline code and relative documentation links.

The recorded browser innerText did not show the `¶` permalink. Static page_text
and GHI selected-body extraction both retain it because CSS hides it in the live
page. Their token sequences matched in an optional local cross-check against GHI
#24; this is not an assertion of browser-visible equivalence. No parser was copied
between repositories. `test_page_text.py` uses existing page_text and
find_elements, and verifies link resolution. Consumers may adopt this fixture at
an explicit revision for their own contract, without adopting a second parser.

The first real-browser CI exposed an omitted charset in the local test fixture:
UTF-8 bytes were displayed as mojibake. The fixture now declares UTF-8 explicitly;
it does not force the browser's encoding or hide the problem in comparison logic.

## Static extraction regressions from saved DOM

`tests/python/test_page_text.py` reuses saved Alpine and Deno
DOM fragments. Explicit `hidden` and inline `display:none` subtrees are excluded
without text deduplication; `aria-hidden` alone is not visual hiding. Hidden void
and nested elements must neither leak text nor swallow following siblings.
Stylesheet rules, CSS escapes/comments/variables and the full cascade are outside
the stdlib reader's visibility model. `hidden=until-found` is not discarded.

Preformatted spaces, tabs and literal linefeeds now survive normalization,
including terminal and repeated linefeeds. Tests compare Python strings, not
`print()` output, so a CLI output separator cannot conceal a content difference.
This is separate from the Markdown converter's round-trip extra-LF issue.

web-ui PR #43 adds an optional real Gradio/Chromium host regression which imports
this parser at an exact commit; acquisition and extraction remain owned here.

Known-unusable output paths are rejected before Playwright import or browser
launch: existing files/directories, dangling symlinks, and missing/non-directory
parents. The final write still uses exclusive creation to reject a path created
by another process during capture. Preflight does not certify later write access
or prevent races; it avoids network work for a destination already known invalid.
A local HTTP counter and import sentinel verify zero requests/browser imports
and unchanged evidence for these rejected cases.

## Offline handoff to BlueProbe

BrowserTestKit owns acquisition, interaction and actual browser observations. Use the
existing capture's `html_sha256` (UTF-8 bytes), `source_kind`, URL and optional ARIA
snapshot to hand evidence to BlueProbe; do not introduce another capture format.
For example, from a trusted BlueProbe checkout (see [its responsibility boundaries](https://github.com/myon-bioinformatics/BlueProbe/blob/main/docs/boundaries.md)):

```sh
python /path/to/BlueProbe/blueprobe.py names page.json --format json
python /path/to/BlueProbe/blueprobe.py headings page.json --format json
python /path/to/BlueProbe/blueprobe.py references page.json --format json
```

For both accessibility reports in one parse, use
`blueprobe.observe_accessibility(capture)` through the existing
`examples/replay_dom_with_blueprobe.py` without `--find`. Add
`--include-resources` to reuse the receipt for the combined ID-reference and asset
URL observer as well; without an inventory the asset declarations remain
unverified. The explicit `--find` mode remains a separate text-search operation.
BlueProbe owns these
offline observations. Use its findings to choose targeted browser checks, and
reuse browser receipts for static regression cases. A matching
HTML hash is byte consistency only; the separate ARIA snapshot and rendered text
are not proven simultaneous or authenticated by that hash. A static result does
not prove clickability, computed style or runtime success.

For live locale checks, observe the document language and visible DOM items once
with `btklib.lang_leak.observe_locale_items(page, target_lang="en")`, then pass
that list to `blueprobe.locale.filter_items(items)` from a trusted, pinned
BlueProbe checkout (integration baseline `155fcb135aadb796c547c3c0b8eb00768fa186f5`).
The document language record is present even for a textless document; missing
or malformed observations are not clean results. Reuse the same list for
different allow patterns. BTK does not duplicate the classifier or require a
BlueProbe runtime import. This classifier detects Japanese/CJK/fullwidth residue,
not arbitrary non-English prose; the observation is limited to the collected
document DOM text and attributes, not all frames, shadow trees or visual content.
