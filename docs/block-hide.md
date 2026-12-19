# Temporary HTML block hide

`btklib/block_hide.py` hides one HTML block at a time on a live page, then restores it. Use that to see which block causes an overlap, which text is duplicated, and which control is covered.

Hiding is observational. An overlap or a blocked hit point is recorded with the viewport and the failing point. A ratio or a hide/show delta does not prove clickability.

## Blocks

Discovery prefers semantic blocks: `header`, `nav`, `main`, `footer`, `aside`, `section`, `article`, `form`, `[data-block]`, `[data-btk-block]`, and landmark roles. If fewer than two of those exist, the direct children of `body` are used. Overlay hosts are excluded. Nested parent/child boxes are recorded as containment, not as sibling overlap.

Two hide modes:

| Mode | Effect |
| --- | --- |
| `layout` (default) | `display: none` — the block leaves layout, so remaining boxes can reflow |
| `paint` | `visibility: hidden` — the box stays, so what sat underneath can be inspected without reflow |

Restore puts back the previous inline `display` / `visibility` values.

## Commands

```sh
python -m btklib.block_hide open fixtures/block_hide.html --headed --hold
python -m btklib.block_hide scan fixtures/block_hide.html --size 800x600
python -m btklib.block_hide scan fixtures/block_hide.html --hide cover --mode layout
```

`open` injects a checklist overlay. Uncheck a block to hide it. `scan` hides each block in turn, records overlaps, duplicate text, and covered controls, then restores everything.

Schema: `btk-block-hide/1`.
