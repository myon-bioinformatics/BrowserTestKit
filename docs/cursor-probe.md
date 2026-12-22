# Parallel cursor judgments

`btk.py observe --step` and `btk.py act` already click, hover, and type one locator at a time. A hover judgment still needs a real mouse pointer: `:hover`, the cursor under that pointer, and content that appears only while the pointer stays there. One page has one pointer.

`python -m btklib.cursor_probe` runs those judgments together. Each `--target` opens its own browser context, moves that page's pointer to the integer centre, and records:

- whether the point hits the target or a descendant
- whether the target matches `:hover`
- the CSS cursor keyword
- element ids that became visible after the hover

A covered centre fails. The records stay in the order of `--target`. `--workers` is bounded the same way as `browser_execution.workerBudget` (default at most 4).

```sh
python -m btklib.cursor_probe tests/fixtures/cursor_probe.html \
  --target id:save --target id:name --target id:menu --workers 2
```

This does not put several pointers on one page, and it does not click. Click and fill stay on the existing CLI.
