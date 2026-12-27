# Temporary HTML block hide

`btklib/block_hide.py` hides one HTML block at a time on a live page, then restores it. Use that to see which block causes an overlap, which text is duplicated, and which control is covered. `check` also hides or adds a tag, then passes or fails the display against predicted or expected coordinates.

Hiding is observational. An overlap or a blocked hit point is recorded with the viewport and the failing point. A ratio or a hide/show delta does not prove clickability. `check` separates the measured boxes from the declared case: watched selectors, coordinate source, tolerance, overlap slack, and allowed pairs.

## Blocks

Discovery prefers semantic blocks: `header`, `nav`, `main`, `footer`, `aside`, `section`, `article`, `form`, `[data-block]`, `[data-btk-block]`, and landmark roles. If fewer than two of those exist, the direct children of `body` are used. Overlay hosts are excluded. Nested parent/child boxes are recorded as containment, not as sibling overlap.

Two hide modes:

| Mode | Effect |
| --- | --- |
| `layout` (default) | `display: none` — the block leaves layout, so remaining boxes can reflow |
| `paint` | `visibility: hidden` — the box stays, so what sat underneath can be inspected without reflow |

Restore puts back the previous inline `display` / `visibility` values. A temporary add is removed on the same restore.

## Tag hide and add

`check` hides the first match of `--hide`, every match of `--hide-all`, or every element of `--hide-tag`. `--add` inserts a temporary tag under `--add-parent` (default `body`). `--add-box` places that tag in viewport CSS pixels with `position: fixed`. The assigned selector is `#btk-added-1`, then `#btk-added-2`.

## Display check

Boxes are viewport CSS pixels from the live page. Predicted coordinates are the boxes measured before the temporary change. Expected coordinates come from `--expect SELECTOR=x,y,width,height`, or from `--add-box` for the tag just added. A watched box passes when every edge stays within `--tolerance` (default 0.5 px). Missing or zero-area targets fail and leave IoU unset.

Watched pairs fail when the intersection exceeds `--slack` (default 0.5 px) on both axes, unless `--allow-overlap` names that pair. Edge contact has zero area. Layout hide requires the hidden target to lose its box. Paint hide requires the box to stay and the target to be invisible.

The overlay draws a dashed mark on each reference box and a solid mark on each measured box. The page is restored before the command exits. Exit 0 means the case passed. Exit 1 means a coordinate, visibility, overlap, or restore check failed.

## Commands

```sh
python -m btklib.block_hide open fixtures/block_hide.html --headed --hold
python -m btklib.block_hide scan fixtures/block_hide.html --size 800x600
python -m btklib.block_hide scan fixtures/block_hide.html --hide cover --mode layout
python -m btklib.block_hide check fixtures/block_hide.html --hide '#cover' --watch '#save'
python -m btklib.block_hide check fixtures/block_hide.html --add div --add-box 40,48,96,32 --watch '#save'
```

`open` injects a checklist overlay. Uncheck a block to hide it. `scan` hides each block in turn, records overlaps, duplicate text, and covered controls, then restores everything. `check` applies the declared hide or add, judges the watched display, draws the overlay marks, and restores the page.

Schema: `btk-block-hide/1`.
