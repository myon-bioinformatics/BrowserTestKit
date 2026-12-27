# Mobile probe: memory APIs absent (iOS Safari profile)

`btklib/mobile_probe.py` opens pages in Playwright's iPhone 13 profile
(WebKit by default) after an init script shadows `navigator.deviceMemory` and
`performance.memory` with `undefined` — the iOS Safari shape, reproduced in
every engine before any page script runs. Emulation, not a real device:
Playwright WebKit is not Mobile Safari.

Each target gets one `btk-mobile-probe/1` record. It passes when the memory
APIs really read as absent, the viewport is phone-width, there is no uncaught
page error, no horizontal overflow, at least one visible enabled control
remains (the fallback route is not a dead end), every visible dropdown
(`<select>`) sits inside the viewport, and every `--expect` wording is
visible. Visible error-like text is recorded (capped) for wording review;
console errors are recorded but do not fail the record — an uncaught error is
the stuck signal. A target that fails to load is a failed record, not an
aborted tour.

## /ask fallback check (#443)

```sh
python -m btklib.mobile_probe https://myon-bioinformatics.github.io/ \
  --expect キーワード検索 --json --out ask-mobile.json
```

Use the `--expect` wording of the current fallback guidance; when the wording
changes, the probe fails until the expectation is updated with it, which is
the point.

## Workshop tour (#443)

```sh
python -m btklib.mobile_probe \
  'https://myon-bioinformatics.github.io/tools/#pdf-studio' \
  'https://myon-bioinformatics.github.io/tools/#simulation' \
  --select-top-tolerance 8 --out workshops-mobile.json
```

The tour records each page's first visible dropdown position and reports the
spread of tops/lefts across pages; `--select-top-tolerance PX` turns that
spread into a gate (dropdown placement drift). For a named shared dropdown,
`--select-anchor '[data-door-select]'` requires exactly one visible match
on every target and compares its viewport top/left; the original first-select
positions remain recorded separately. A select initially beyond the horizontal
viewport is only reachable when normal scrolling brings it fully into view,
its center hit is the select, and the original scroll offsets restore. Per
page, overflow, clipped
dropdowns, disabled/usable control counts and page errors are in the record,
so a 見切れ or 操作不能 page is named rather than averaged away.

The live-site runs are the caller's: CI here probes only the local fixture
(`fixtures/mobile_probe.html`, an /ask-shaped guarded fallback plus a
dropdown) so the suite never depends on the deployed site. Exit codes: 0 all
pass, 1 a target or the gated spread failed, 2 input error.
