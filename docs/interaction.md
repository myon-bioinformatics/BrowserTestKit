# Measured input and side-effect records

`btklib/browser_execution.mjs` (Node) and `btklib/interaction.py` (Python sync/async)
are small helpers for an existing Playwright Page. They have no dependency of
their own; the caller owns Playwright, the Page and the Locator. Both produce the
same JSON records, so results can be collected first and checked at the end.

## press: real input where the DOM node is not the hit target

Flutter Web paints controls on a canvas; the semantics DOM node can be covered by
another node, so `locator.click()` fails as "intercepts pointer events" while
`el.click()` reaches the node through a path no user can take
(`SYNTHETIC_DOM_CLICK`). `press` instead:

1. scrolls the target into view and waits for it to be visible;
2. requires `ratio` (default 0.9) of its box to be inside the viewport;
3. clicks or taps at the **integer** centre (`FRACTIONAL_HIT_COORDINATES`), and refuses
   when a lowered `ratio` leaves that centre outside the viewport;
4. returns a `pointer-press/1` record, including which element was on top at the point.

```js
import {press} from './btklib/browser_execution.mjs';
const record = await press(page, page.getByText('Photo Studio', {exact: true}).first(),
  {touch: testInfo.project.use.hasTouch});
```

```python
from btklib.interaction import press, apress
record = press(page, page.get_by_text("Photo Studio", exact=True).first, touch=False)
```

`touch` omitted means `navigator.maxTouchPoints > 0` decides (`input_source` says
which); this detection is asserted only in Chromium profiles, so pass `touch`
explicitly in WebKit/Firefox projects. `hit.self: false` is expected under a
canvas UI: it is an observation, not a failure. As a `route_trail` hook,
`navigate: (page, step) => press(page, page.getByText(step.title), {touch})`
tests the click path that direct `goto` does not.

## inventory: what the page exposes, before choosing what to press

`inventory(page)` lists each matching element's role, `aria-label`, text
(trimmed), identifier (`flt-semantics-identifier`, `id` or `data-testid`), box and
whether it is in the viewport, as one `element-inventory/1` record (`total`,
`truncated`). The default selector covers Flutter semantics nodes, `[role]` and
native controls; pass `selector` / `limit` to narrow it.

`aria_label` is the raw attribute, **not** the computed accessible name. A
`<button>Submit</button>`, `aria-labelledby`, a native `<label>` or an image `alt`
give a name to Playwright's `getByRole(role, {name})` while `aria_label` stays
`null`. `aria-labelledby` takes precedence over `aria-label`, so even a
non-null raw label may differ from the accessible name. `text` is only the
element's own text content: a labelled input can have empty `text` while its
accessible name comes from an external label. Let Playwright's role/name locator
do the actual matching. This record is for comparing boxes, not for re-implementing
accessible-name computation.

```js
import {inventory, press} from './btklib/browser_execution.mjs';
const listed = await inventory(page, {selector: 'flt-semantics'});
```

```python
listed = inventory(page, selector="flt-semantics")
```

Measured on flutter_navigation_basic PR #182 (Door-to-Door journey): Flutter merged
the dropdown into its card as one button-role node about 122–130px tall, so a press
at that node's centre landed on the card, not the 40px field, and the menu never
opened. Changing the locator's role did not help; giving the dropdown its own
`Semantics` boundary and identifier, and pressing that, did (390px and 1280px).
`fixtures/interaction.html` reproduces it with `#door-card` around `#door-field`
(`MERGED_SEMANTICS_HIT_AREA`). Listing boxes first shows the mismatch before any
coordinate is chosen.

## watch: what a page did while input was handled

For tools that accept untrusted input (pasted HTML, files), record requests,
dialogs (dismissed), uncaught errors, popups and Web Storage changes:

```js
import {watch} from './btklib/browser_execution.mjs';
const w = await watch(page);
await page.locator('#paste-load').click();
const report = await w.stop();   // side-effects/1, report.quiet === true when nothing happened
```

```python
w = watch(page); page.locator("#paste-load").click(); report = w.stop()
w = await awatch(page); ...; report = await w.stop()
```

Measured in CI (PR #61): Firefox records an `http://` beacon twice, once more as
`https://` (HTTPS-first upgrade), so assert membership (`toContain` / `in`), not an
exact request list. Chromium/WebKit/mobile profiles recorded one request, one
dialog, one page error and a new `localStorage` key on `file://`.

Storage is compared before/after the watch, not cleared. Each area records
`{keys, fingerprint}`: the key count and an FNV-1a hash of the sorted key/value
pairs, so overwriting an existing key with a same-length value is a change
(`#overwrite` in the fixture). Raw values are never put in the record. The hash
detects change; it is not a security or integrity proof. `null` means the area
could not be read (for example blocked storage). With
`dismissDialogs: false` / `dismiss_dialogs=False` the caller must handle dialogs.

## Assert late

```sh
python -S -m btklib.interaction check records.json         # a record, a list, or JSON lines
python -S -m btklib.interaction check records.json --json
```

Exit 0 when every side-effects record is quiet, 1 otherwise, 2 for invalid input.
Press records are summarized (input, point, visible ratio, top element).

## One-liners that need no helper

```js
// Download → parsed JSON (no file on disk)
const [d] = await Promise.all([page.waitForEvent('download'), page.locator('#download').click()]);
const json = JSON.parse(Buffer.concat(await (await d.createReadStream()).toArray()).toString('utf8'));
// No horizontal page scroll at the current viewport
expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
```

```sh
# Registered tests per project without launching browsers (HANDROLLED_SPEC_CENSUS)
npx playwright test --list --reporter=json > tests.json
```

## ui_contracts: what a screen pattern must do, not how it moves

`btklib/ui_contracts.py` (stdlib only; the caller owns the Page, as here) checks
the function of common screen patterns and writes one `ui-contract/1` record per
plan entry. Motion is out of scope: every verdict is read from the state right
after an action (no waits, no sampling of a transition), and "shown" ignores
opacity and transforms, so a fade or a slide neither passes nor fails anything.
A control that appears only on hover fails.

| contract | plan entry | passes when |
| --- | --- | --- |
| `dialog` | `{"contract": "dialog", "opener": "css:#open"}` | opening gives `role=dialog`/`alertdialog` or `<dialog open>` with focus inside; the opener (or `background`) can be neither hit nor focused; Escape and a visible close button (named close/閉じる/×, or `close`) each close it and return focus to the opener |
| `drawer` | `{"contract": "drawer", "opener": "css:#menu"}` | the dialog checks, and the opener's `aria-expanded` follows the real state. A `<details>` opened by its `<summary>` uses its `open` attribute instead, and its `<summary>` is the close control (no separate button needed). Its opener is inside the panel, so `focus_moves_inside` and the background are listed under `not_checked` with a reason (`background` checks the page behind) |
| `disclosure` | `{"contract": "disclosure", "opener": "css:#summary", "panel": "css:#content"}` | a native first `<summary>` toggles its `<details>` content open/closed using pointer, Enter and Space; the declared content belongs to that details. Starts closed. No modal/focus-trap/Escape requirement, no simulated application state. |
| `tabs` | `{"contract": "tabs", "tablist": "css:#tabs"}` | ARIA tabs: `tablist`/`tab`/`tabpanel`, exactly one `aria-selected`, every `aria-controls` names an element. Radio tabs (radios sharing a name, each labelled; the container's other children, or `panels`, are the panels in order; no script needed) are accepted too. Arrow keys (Up/Down when `aria-orientation="vertical"`) move the selection, wrapping, and the shown panel follows |
| `gesture` | `{"gesture": "swipe:css:.row", "alternative": "click:role:button[name=削除]", "state": "css:#list"}` | the alternative is there and usable without hover, changes `state`, and (from a fresh page each) gives the same `state` text as the gesture |
| `contrast` | `{"contract": "contrast", "scope": "css:#sample"}` | every visible text element reaches WCAG contrast 4.5:1 (`normal`), or 3:1 (`large`) for large text: 24px, or 14pt (18.67px) and bold. See below |
| `tap_target` | `{"contract": "tap_target", "scope": "css:#sample", "min": 44}` | every interactive element is at least `min` CSS px (default 40) wide and tall, is perceivable and does not cross the right edge of the viewport. See below |

Locators are btk's (`id:`, `testid:`, `css:` (first match), `role:ROLE/NAME#N`)
plus `role:ROLE[name=NAME]`. Gestures and alternatives are btk steps run by
`btk.perform_action`. Where btk cannot send a gesture (Firefox and WebKit, or a
context without `hasTouch`) the record is `"status": "unsupported"` with btk's
reason; the alternative is still checked, so a missing one fails everywhere.

```python
from btklib.ui_contracts import VIEWPORTS, context_options, run
for size in VIEWPORTS:                       # 390x844 (is_mobile, has_touch) and 1440x900
    context = browser.new_context(**context_options(size, browser_name))   # Firefox: no is_mobile
    page = context.new_page(); page.goto(url)
    records += run(page, plan, touch="has_touch" in VIEWPORTS[size])     # page.reload() before each entry
```

```bash
python -S -m btklib.ui_contracts check records.json               # 0 pass/unsupported, 1 a failure, 2 bad input
python -S -m btklib.ui_contracts check --viewports records.json   # also 1 when a contract lacks 390x844 or 1440x900 (contrast and tap_target: or 320x568)
```

`check` also refuses (exit 2) a record whose `status` does not follow from its
`checks`, or whose `not_checked` is not `{part: non-empty reason}`. Each result line
ends with the failed checks, the unsupported reason and `not checked: …`, so a part
that was not checked never reads as checked. Steppers, an expanding search and split views will follow as further
contracts in `CONTRACTS`.

### Post-render quality: `contrast` and `tap_target`

These two need no opener or gesture. They read any rendered page, or any fragment of one,
as it stands: `scope` is a btk locator (default `css:body`, first match), so a page of state
samples (empty, error, long title, narrow width) is checked by giving each sample's container.
They run at `NARROW_VIEWPORTS` too, `320x568` (is_mobile, has_touch; WCAG 1.4.10 reflow), and
`check --viewports` asks for it for these two contracts only (`required_viewports(contract)`).
The pages need `<meta name="viewport" content="width=device-width, initial-scale=1">` for 320 to mean 320 CSS px.

| check | passes when |
| --- | --- |
| `scope_present` | the scope matches an element |
| `contrast_normal`, `contrast_large` | no judged text is below `normal` (4.5) / `large` (3) |
| `contrast_observed` | at least one text element was judged across either size class. The detail also counts the inactive text that was exempt |
| `tap_target_observed` | at least one non-skipped target was judged; inline size-exempt targets still count for visibility and reachability |
| `tap_target_size` | no judged target is smaller than `min` in width or height, in the element or in a label that activates it. 0x0 fails. 0.5px of layout rounding is allowed. Inline links inside running text are exempt (WCAG 2.5.8) and counted |
| `tap_target_visible` | no target is focusable but not perceivable: opacity 0, `pointer-events: none`, `aria-hidden`, clipped (`clip`, `clip-path: inset(50%)`, an `overflow: hidden` ancestor that excludes it), or left of / above / right of the page. A hidden input (a custom checkbox or radio: `opacity: 0`, `clip`, off-page, `pointer-events: none`) passes when a visible label with a box (wrapping it, or `for=`) is the target, and that label's own reach is the one checked; `aria-hidden` on a focusable input still fails |
| `tap_target_reachable` | no target crosses the right edge of the layout viewport (the 320px overflow) |

Plan keys: `scope`; `exclude` (a CSS selector left out, for example a skip link that is meant to be hidden until focused);
contrast: `normal`, `large` (1 to 21); tap_target: `min` (1 to 200 CSS px), `selector` (replaces `TAP_SELECTOR`: links, buttons,
form controls, `summary`, and the usual interactive roles). A bad value is a failed `error` check.

Contrast is computed from computed styles: each ancestor's background and opacity form a group, the root group lands on a
white canvas, and the text colour (alpha included) is painted on the result, so nested opacity is exact. The luminance maths is
`element_overlay.contrast_ratio`, shared with `svg_text` (which keeps judging SVG text). Text that is not painted (display:none,
visibility:hidden, opacity 0, 1px or off-page "screen reader only" text) is not judged. Large text is 18pt (24px) or 14pt (14 * 96 / 72 px) and bold; a computed font-size is read as the engine prints it (18.6667px or 18.666666px), with 0.001px of rounding allowed. Firefox rounds a computed font-size to 4 decimals, so an authored `18.66px` is computed as `18.6667px` there and as `18.66px` in Chromium and WebKit: bold 18.66px text is large in Firefox and normal in the other two.

**Inactive controls are exempt** (WCAG 1.4.3) and counted, not listed: text of a `:disabled` control, of anything inside `aria-disabled="true"`, of a disabled `<fieldset>`'s descendants (except those in its first `<legend>`, which HTML does not disable), and of a `<label>` whose control is inactive. `tap_target` skips the same controls (reason `disabled`), so the two contracts agree; `inert` is skipped only by `tap_target` (inert text is still visible, so it is still judged). Text that is hidden by `hidden`, `display:none`, a closed `<details>` or `content-visibility` is in neither contract.

**Text that is painted but not in the text nodes** is listed under `not_checked` and never passed, by what it is: `placeholder` (a shown `::placeholder`), `generated_content` (`::before` / `::after` with a string, `attr()` or counter; an empty `""` decoration and an `url()` image are not text), `marker` (a `::marker` whose colour differs from its item's, or any marker of an item that has no visible text of its own, since then nothing else of the item is judged; the marker's text is its `content` when that is given, even if `list-style-type` is `none`, otherwise the `list-style-type`; `content: none`, an empty or blank string, and image markers (`content: url()`, `list-style-image`) paint no text and are not listed; `display: list-item` on an element other than `li` counts too, as far as the engine supports it), `first_letter` / `first_line` (the pseudo-element's `color`, or `-webkit-text-fill-color`, differs from its element's; Chromium does not report a pseudo-element's `-webkit-text-fill-color`, so a change of that one alone is seen in Firefox and WebKit only), **Known limit:** a `::marker` is compared by its `color` only. In WebKit a marker with `color: #000` and `-webkit-text-fill-color: #eee` paints light grey, but it is not listed (Chromium and Firefox paint it by `color`); `svg_text` (painted with `fill`, not `color`: `svg_text` judges it), `file_input` (the browser's own button and file name). They are not evaluated because the colour and the background of a pseudo-element can differ from the host's in ways computed styles of the host do not show, and each engine paints a placeholder with its own default opacity. **`text-shadow` and `-webkit-text-stroke` are ignored**: the text is judged by its colour alone, so a shadow or an outline never makes text pass, which is the conservative reading (a shadow that is itself dark enough to help is not credited). What styles cannot decide is **not
checked, never passed**: the record's `not_checked` says how many text elements and gives an example under one of
`background_image` (gradients and images, unless a later opaque layer covers them), `compositing` (filter, backdrop-filter,
mix-blend-mode), `backdrop_media` / `backdrop_painted` (positioned text over an `<img>`/`<video>`/`<canvas>`/`<svg>` or over another
element's background, found by hit-testing the middle of the text), `backdrop_unknown` (nothing could be hit there),
`canvas_color_scheme` (a dark canvas under `color-scheme: dark`), `color_format` (not sRGB: lab, oklch, display-p3), the text kinds above, and, for
both contracts, `shadow_dom` (open shadow roots are not entered) and `iframe`. A record can therefore be `pass` with parts
listed under `not_checked`; the CLI prints them. A quality record with zero judged elements fails its observation check even when the scope exists. An empty or entirely excluded scope is not evidence of quality; an all-unchecked or all-skipped scope also fails. Saved passing quality records must contain all required checks without duplicate names, the page identity, and the effective `plan` including numeric defaults. `counts` contains nonnegative integers `total`, `observed`, `skipped`, and `unchecked` for the collected items; the last three must sum to `total`, and the observation check must agree with `observed > 0`. Frames and shadow roots outside the collection remain separately reported in `not_checked`. `check --viewports` groups quality records by page URL, contract, name, browser and effective plan; it rejects duplicate quality viewports and cannot complete a matrix by mixing different pages or thresholds. URLs still omit query and fragment; use distinct declared names for distinct states or content at the same URL. An unsupported quality record is not a successful observation.

```python
from btklib.ui_contracts import ALL_VIEWPORTS, context_options, run
plan = [{"contract": "contrast", "scope": "css:#sample"}, {"contract": "tap_target", "scope": "css:#sample"}]
for size in ALL_VIEWPORTS:                   # 320x568, 390x844, 1440x900
    context = browser.new_context(**context_options(size, browser_name))
    page = context.new_page(); page.goto(url)
    records += run(page, plan, touch="has_touch" in ALL_VIEWPORTS[size])
```

```bash
# a page, a file or a fragment's container, in a browser the command starts (Playwright is imported only here)
python -m btklib.ui_contracts run page.html                                  # both contracts, three sizes, Chromium
python -m btklib.ui_contracts run https://example.org/ --scope css:#sample --min 44 --exclude .skip-link \
    --size 320x568 --browser webkit --contract tap_target --out records.json
python -m btklib.ui_contracts check --viewports records.json                 # the saved records, later
```

`run` exits 0 when every record passed, 1 when one failed, 2 when the page could not be opened or Playwright is missing.

### Opt-in input readiness

Use `python -m btklib.ui_contracts run page.html --contract input_readiness` to check the
rendered form fields in a scope. A placeholder does not count as a label, and a
prefilled value does not count as a hint for a cleared text field. The label
check looks for explicit naming evidence, including text in a resolved
`aria-labelledby` reference; it is not a full accessible-name or contrast audit.

### Signs: from a control's face and accessible name back to its meaning

`read_signs(items, table, area=None)` and `judge_signs(items, table, area=None)` use TaxOntOy's
pinned vocabulary (`btklib/emoji_signs.py` and `btklib/emoji-signs.toon`). The face and name are
independent evidence: words (including single words such as 実行 and Run), emoji, both, or a
registered icon must agree with the accessible name. Use the table's aliases and optional
area, not a second dictionary.

```python
from btklib import emoji_signs
from btklib.json_structure import parse_toon
from btklib.ui_contracts import judge_signs, read_signs

table = emoji_signs.table(parse_toon)
read_signs([{"path": "button", "text": "実行", "name": "実行"}], table)[0]["sign"]  # action.run
read_signs([{"path": "button", "text": "Run", "name": "Close"}], table)[0]["verdict"]  # other
```

On a live page the same judgement is the `signs` contract. It collects rendered controls
(`SIGN_SELECTOR`; `selector`, `exclude`, `scope`, `area` are options), visible text and
actual SVG shape/colour evidence; the accessible name comes from Playwright's ARIA
snapshot of the control or the field its label operates, not the raw aria-label/title.
A label and its associated field are one observation. Chromium's native summary name
uses the browser's AX tree when the Playwright snapshot omits the disclosure triangle;
on other engines an omitted native summary role is counted as unchecked, not as agreement or contradiction.
A scope with only unchecked signs fails sign_observed.

```python
check(page, {"contract": "signs"})
check(page, {"contract": "signs", "area": "header", "scope": "css:header"})
```

```sh
python -m btklib.ui_contracts run page.html --contract signs
```

The canonical grid or outline comes from `emoji_signs.icon`. DRAW's registered SVG form
(one rect per nontransparent cell or one filled path) is checked against its actual
view box, cell positions, sizes, computed fill and opacity, not a self-declared sign ID.
The check is structural and does not claim equivalence of arbitrary SVG paths, images,
canvas artwork, CSS overlays or pixel-level appearance. Unregistered artwork without
any known sign evidence is outside the contract; a known name with no visible face
or a known face with no matching name is a failure.

`same` means exactly one matching sign; `kin` retains TaxOntOy's broader emoji relation
(e.g. 📋 for a list title), `other` means a contradiction or missing name, and `none`
means no applicable sign evidence. `sign_agrees` diagnoses every observed `other`;
`sign_observed` fails when no sign was observed. The table and icon data are TaxOntOy's,
rendering is DRAW/PSWB's, and the observation and verdict are BTK's.

## Source and adoption

Extracted from intermediate work that did not reach a shared place:

| Source | Pattern | Here |
| --- | --- | --- |
| flutter_navigation_basic `e2e/tests/shared_header.spec.ts` (two copies) and PR #182 `home_discovery_journeys.spec.ts` | measured `press`, fractional centre | `press` (integer centre, viewport ratio, hit record) |
| flutter_navigation_basic `e2e/utils/helpers.ts` `tapSemantics` | `element.evaluate(n => n.click())` | `SYNTHETIC_DOM_CLICK` |
| flutter_navigation_basic PR #182 `route-audit.json` | hand-written receipt after the full journey | existing `btk.py write-capture-evidence` / `btk.py check-capture-evidence` |
| myon-bioinformatics.github.io `tests/html-import.spec.js` | request/dialog/storage inertness, download → JSON, no horizontal scroll | `watch`, one-liners above |
| PR #182 verification script | TypeScript transpile + vm stub to count tests; `replace` with `$` | `HANDROLLED_SPEC_CENSUS`, `REPLACEMENT_STRING_SPECIALS` |

Dart/Flutter widget tests stay with Flutter; this kit covers the browser side.
Tests: `tests/python/test_platform.py` (Chromium/Firefox/WebKit, sync and async)
and `tests/node/interaction.spec.ts` (all Node projects including mobile).

The shared `fixtures/inventory-names.json` cases compare Node, Python sync and
Python async results against Playwright role/name matching: button text,
`aria-labelledby` overriding a raw label, a native external label, and a
Flutter-shaped merged semantics node. This fixture models the DOM shape, not
the full Flutter runtime. The existing interaction fixture continues to verify
real mouse/touch input at the card centre and the smaller field.
