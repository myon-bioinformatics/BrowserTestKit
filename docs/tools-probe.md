# Tools probe: all /tools/ sub-pages at mobile width (#442)

`btklib/tools_probe.py` audits every `/tools/` hash sub-page mechanically
instead of by eye (linked to github.io #807/#809/#810). It opens the page in
Playwright's iPhone 13 profile (390px, reusing `mobile_probe`'s context;
WebKit by default), tours each hash route, and judges one
`btk-tools-probe/1` record. Emulation, not a real device.

Routes are discovered from the loaded document's `data-ui-view` declarations
(excluding home, even when the router parks views outside the live DOM), not
its unrelated fragment links. They must number exactly
`--expect-route-count` (20, the current /tools/ sub-pages); `--route` plans them
explicitly instead. Every planned route must produce exactly one observation,
so a missing sub-page fails rather than shrinking the tour.

Per view, after the `hashchange` settles: the hash matches and the view
signature (title, headings, visible text) actually changed from the previous
view and the corresponding declared view is exclusively visible; no uncaught or duplicated page/console error; no horizontal overflow;
no broken visible `<img>` (`src=""` or `complete && naturalWidth === 0`); no
unrendered LaTeX (`\(`, `\[`, `$$`, `\frac`-style commands) or backticks in
visible prose (`code`/`pre` are exempt — they legitimately show source); no
undeclared or unreachable child container scrolling sideways (`.ui-math-scroll`, `[class*=scroll]`
with `scrollWidth > clientWidth`); declared math/table scroll regions are recorded
and only accepted when labelled, keyboard reachable, scrollable across their
full range, and restored. Noninteractive clipped accessibility hints are
recorded separately from unintended horizontal clipping; every visible canvas stays inside the
viewport horizontally and clear of the footer/dock after normal scrolling (initial
intersection remains recorded; clearance must have zero intersection, a
visible canvas, and a center hit, not just a changed scroll offset) (the `#slide-studio` /
`#tetris-board` 見切れ・被り detection); no doubled visible `h1`/`h2` title within the same semantic region
(`#tetris-board`, `#etch-sketch`); no duplicated visible error text
(`#model-studio`); and no ticker / floating element
(`[data-ticker]`, `[class*=ticker]`, `[data-floating]`, `[class*=floating]`)
overlapping a heading, canvas or control. Offenders are named in each check
detail, capped at five; the raw record retains all observations. Hidden image placeholders and explanatory error-like prose are reported separately, while visible broken images and actual error messages still fail. Repeated headings in distinct labelled regions or quizzes are not duplicate page titles.

## Live audit (#442)

```sh
python -m btklib.tools_probe 'https://myon-bioinformatics.github.io/tools/' \
  --json --out tools-mobile.json
python -m btklib.tools_probe 'https://myon-bioinformatics.github.io/tools/' \
  --route slide-studio --route tetris-board --route etch-sketch \
  --route model-studio --browser chromium --out tools-spot.json
```

The live-site runs are the caller's: CI here probes only the local fixture
(`fixtures/tools_probe.html`, three hash sub-pages, a fitting math container,
a loaded image, a canvas clear of the footer, a non-overlapping ticker, plus
a `?fault=broken` variant injecting a broken image, unrendered LaTeX, a
doubled title and a duplicated error) so the suite never depends on the
deployed site. Exit codes: 0 all checks pass, 1 a check failed, 2 input
error.
