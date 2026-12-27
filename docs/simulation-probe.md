# Simulation probe: workshop fields, design modes, mobile width (#432)

`btklib/simulation_probe.py` audits the simulation workshop
(`/tools/#simulation`) mechanically instead of by eye. It opens the page in
Playwright's iPhone 13 profile by default (reusing `mobile_probe`'s context;
`--profile desktop` for a 1280px window), clicks through the field
categories and the three design modes inside `⚙`, and judges one
`btk-simulation-probe/1` record. Emulation, not a real device.

Checks: all seven independently planned published fields (物理・工学 / 化学 / 生命・医療 /
地球・環境 / 情報・流れ / 確率・統計 / 資格・学習) each select and open with no stuck `Loading...`,
no uncaught page error and no horizontal overflow; at least 7 category
buttons are discovered (`[data-category]` when present, otherwise buttons
naming a known field — the record says which); wrapped category buttons keep
one height (spread ≤ 2px); parameter rows keep a minimum gap (≥ 4px, the
余白詰まり detection) and stay inside the viewport; every planned category/mode has exactly one observation, no truncated parameter or geometry rows are accepted; each design mode
(`A · 標準アイコン・条件先` / `B · テキスト・観測先` /
`C · 操作卓（数値・並列表示）`) is found in the `⚙` menu, switches without
overflow, and has confirmed selection, keeps native controls, and produces a distinct measured geometry signature (not a class-name or text signature); and, with `--home`, the
workshop's body font, header height and dock height match the home page's
(drift ≤ 2px), so `/` vs `/tools/#simulation` chrome differences are named
rather than eyeballed.

## Live audit (#432)

```sh
python -m btklib.simulation_probe \
  'https://myon-bioinformatics.github.io/tools/#simulation' \
  --home https://myon-bioinformatics.github.io/ \
  --json --out simulation-mobile.json
python -m btklib.simulation_probe \
  'https://myon-bioinformatics.github.io/tools/#simulation' \
  --home https://myon-bioinformatics.github.io/ --profile desktop --theme dark \
  --out simulation-desktop.json
```

Field and mode wording are expectations (`--category`, `--mode`): when the
site renames them, the probe fails until the expectation is updated with it,
which is the point. The live-site runs are the caller's: CI here probes only
the local fixture (`fixtures/simulation_probe.html`, seven categories, a `⚙`
menu with three rearranging modes, spaced parameter rows, matching
header/dock) so the suite never depends on the deployed site. Exit codes: 0
all checks pass, 1 a check failed, 2 input error.
