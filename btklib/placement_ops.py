"""Board/room placement observation contract (github.io #1174/#1175).

One trace records what a page observably did with discrete placement:
a board size, objects registered with a shape digest and a cell (or
``None`` while stowed off-board), select / place / swap / cancel via
mouse, touch, keyboard, hand or text, rejected out-of-bounds or
occupied attempts, undo/redo with the resulting cells, save/reload
snapshots, and optional turn passes with per-side clocks.

The checker verifies from the trace alone that placement never changes
a shape digest, two objects never share a cell, a rejected attempt
changes nothing and keeps the selection, cancel keeps the original
cell, swap exchanges cells exactly, undo/redo restore the observed
cells (not just a count), save/reload match the observed state, and a
turn never passes twice to the same side or while a selection is
pending. It does not judge game rules (legal moves, wins), rendering,
real devices or AR tracking; a passing synthetic trace is not
real-device evidence.
"""
from __future__ import annotations

from collections.abc import Mapping
from sys import float_info

VIA = frozenset({"mouse", "touch", "keyboard", "hand", "text"})
ACTIONS = frozenset({"select", "place", "swap", "cancel", "reject"})
KNOWN = frozenset({"viewport", "board", "object", "op", "undo", "redo",
                   "save", "reload", "turn", "error"})
DEFAULT_REQUIRE = ("board", "object", "select", "place", "swap",
                   "cancel", "reject", "save", "reload", "undo", "redo")


def _cell(value):
    """Return (x, y) for a 2-int cell, else None. Bools are not ints."""
    if (isinstance(value, (list, tuple)) and len(value) == 2
            and all(type(v) is int for v in value)):
        return (value[0], value[1])
    return None


def _cells_snapshot(value, shapes):
    """Normalise an {id: cell-or-None} mapping, or return None."""
    if not isinstance(value, Mapping) or set(value) != set(shapes):
        return None
    cells = {}
    for oid, raw in value.items():
        if raw is None:
            cells[oid] = None
        else:
            cell = _cell(raw)
            if cell is None:
                return None
            cells[oid] = cell
    return cells


def check_placement_ops(events, *, require=DEFAULT_REQUIRE):
    """Return violations for one placement trace; missing evidence fails.

    ``require`` names evidence kinds that must appear (``select`` /
    ``place`` / ``swap`` / ``cancel`` / ``reject`` mean those op
    actions; add ``"turn"`` for board games with a turn pass); pass
    ``require=()`` to judge a nonempty partial trace. Unknown or
    malformed events are violations, never silently skipped. A
    malformed requirement declaration cannot silently disable
    required observations.
    """
    if isinstance(require, (str, bytes, bytearray, Mapping)):
        return ["require must be an iterable of evidence names"]
    try:
        require = tuple(require)
    except TypeError:
        return ["require must be an iterable of evidence names"]
    if any(not isinstance(name, str) or not name for name in require):
        return ["require must contain nonempty evidence names"]
    if isinstance(events, (str, bytes, dict)):
        return ["trace must be a sequence of events"]
    try:
        events = iter(events)
    except TypeError:
        return ["trace must be a sequence of events"]
    problems = []
    board = None         # (cols, rows)
    shapes = {}          # id -> registered shape digest
    cells = {}           # id -> (x, y) or None (stowed off-board)
    pending = None       # selected object id awaiting place/swap/cancel
    undo_stack = []      # cell snapshots before each place/swap
    redo_stack = []
    turn = None          # side to move, once a turn event appears
    clocks = {}          # side -> last observed remaining seconds
    seen = set()

    def inside(cell):
        return board is not None and 0 <= cell[0] < board[0] \
            and 0 <= cell[1] < board[1]

    def occupant(cell, exclude=None):
        for oid, held in cells.items():
            if held == cell and oid != exclude:
                return oid
        return None

    for i, ev in enumerate(events):
        kind = ev.get("type") if isinstance(ev, dict) else None
        if not isinstance(kind, str) or kind not in KNOWN:
            problems.append(f"event {i}: unknown type {kind!r}")
            continue
        if kind == "error":
            problems.append(f"event {i}: page error {ev.get('message')!r}")
        elif kind == "viewport":
            width = ev.get("width")
            if type(width) not in (int, float) or not 0 < width <= float_info.max:
                problems.append(
                    f"event {i}: viewport width must be finite and positive")
            seen.add("viewport")
        elif kind == "board":
            cols, rows = ev.get("cols"), ev.get("rows")
            if type(cols) is not int or type(rows) is not int \
                    or cols <= 0 or rows <= 0:
                problems.append(f"event {i}: board cols/rows must be positive ints")
            elif board is not None and board != (cols, rows):
                problems.append(f"event {i}: board size changed")
            else:
                board = (cols, rows)
                seen.add("board")
        elif kind == "object":
            oid, shape = ev.get("id"), ev.get("shape")
            raw = ev.get("cell")
            cell = None if raw is None else _cell(raw)
            if not isinstance(oid, str) or not oid \
                    or not isinstance(shape, str) or not shape:
                problems.append(f"event {i}: object needs id and shape digest")
            elif "cell" not in ev:
                problems.append(f"event {i}: object needs an explicit cell or null")
            elif raw is not None and cell is None:
                problems.append(f"event {i}: object cell must be [x, y] or null")
            elif oid in shapes:
                problems.append(f"event {i}: object {oid} registered twice")
            elif cell is not None and board is None:
                problems.append(f"event {i}: object placed before board size")
            elif cell is not None and not inside(cell):
                problems.append(f"event {i}: object {oid} starts out of bounds")
            elif cell is not None and occupant(cell) is not None:
                problems.append(f"event {i}: cell {cell} already occupied")
            else:
                shapes[oid] = shape
                cells[oid] = cell
                seen.add("object")
        elif kind == "op":
            oid, via, action = ev.get("id"), ev.get("via"), ev.get("action")
            if not isinstance(via, str) or via not in VIA:
                problems.append(f"event {i}: unknown via {via!r}")
            if not isinstance(action, str) or action not in ACTIONS:
                problems.append(f"event {i}: unknown action {action!r}")
                continue
            if not isinstance(oid, str) or oid not in shapes:
                problems.append(f"event {i}: op on unregistered object {oid!r}")
                continue
            if "shape" in ev and ev["shape"] != shapes[oid]:
                problems.append(f"event {i}: shape of {oid} changed by {action}")
            if action == "select":
                if pending is not None:
                    problems.append(
                        f"event {i}: select {oid} while {pending} is pending")
                else:
                    pending = oid
            elif pending != oid:
                problems.append(
                    f"event {i}: {action} on {oid} without its selection")
                continue
            elif action == "cancel":
                pending = None
            elif action == "reject":
                cell = _cell(ev.get("cell"))
                if cell is None:
                    problems.append(f"event {i}: reject needs the attempted cell")
                elif board is None:
                    problems.append(f"event {i}: reject before board size observed")
                    continue
                elif inside(cell) and occupant(cell, exclude=oid) is None:
                    problems.append(
                        f"event {i}: reject of legal cell {cell} for {oid}")
                # A justified rejection changes nothing; selection stays
                # so the user can retry another cell or cancel.
            elif action == "place":
                cell = _cell(ev.get("cell"))
                if cell is None:
                    problems.append(f"event {i}: place needs a [x, y] cell")
                    continue
                if not inside(cell):
                    problems.append(f"event {i}: place {oid} out of bounds {cell}")
                    continue
                holder = occupant(cell, exclude=oid)
                if holder is not None:
                    problems.append(
                        f"event {i}: place {oid} on cell held by {holder}")
                    continue
                undo_stack.append(dict(cells))
                redo_stack.clear()
                cells[oid] = cell
                pending = None
            elif action == "swap":
                other = ev.get("other")
                if not isinstance(other, str) or other not in shapes \
                        or other == oid:
                    problems.append(f"event {i}: swap needs another object")
                    continue
                if cells[oid] is None or cells[other] is None:
                    problems.append(f"event {i}: swap with an off-board object")
                    continue
                undo_stack.append(dict(cells))
                redo_stack.clear()
                cells[oid], cells[other] = cells[other], cells[oid]
                pending = None
            seen.add(action)
        elif kind in {"undo", "redo"}:
            if not isinstance(ev.get("via"), str) or ev["via"] not in VIA:
                problems.append(f"event {i}: unknown via {ev.get('via')!r}")
            if pending is not None:
                problems.append(f"event {i}: {kind} while {pending} is pending")
                continue
            stack = undo_stack if kind == "undo" else redo_stack
            if not stack:
                problems.append(f"event {i}: {kind} with empty history")
                continue
            # Objects registered after the snapshot keep their cell.
            expected = {oid: stack[-1].get(oid, cells[oid]) for oid in shapes}
            occupied = [cell for cell in expected.values() if cell is not None]
            if len(occupied) != len(set(occupied)):
                problems.append(f"event {i}: {kind} restores an occupied cell")
                continue
            observed = _cells_snapshot(ev.get("cells"), shapes)
            if observed != expected:
                problems.append(
                    f"event {i}: {kind} cells differ from the state it restores")
                continue
            stack.pop()
            (redo_stack if kind == "undo" else undo_stack).append(dict(cells))
            cells = dict(expected)
            seen.add(kind)
        elif kind in {"save", "reload"}:
            if pending is not None:
                problems.append(
                    f"event {i}: {kind} while {pending} is pending; "
                    "place or cancel first")
                continue
            if ev.get("objects") != shapes:
                problems.append(
                    f"event {i}: {kind} objects differ from registered shapes")
            if _cells_snapshot(ev.get("cells"), shapes) != cells:
                problems.append(
                    f"event {i}: {kind} cells differ from observed placement")
            if "turn" in ev and ev["turn"] != turn:
                problems.append(f"event {i}: {kind} turn differs from observed")
            seen.add(kind)
        elif kind == "turn":
            side = ev.get("side")
            if not isinstance(side, str) or not side:
                problems.append(f"event {i}: turn needs a side name")
                continue
            if pending is not None:
                problems.append(f"event {i}: turn pass while {pending} is pending")
                continue
            if side == turn:
                problems.append(f"event {i}: turn passed twice to {side}")
                continue
            clock = ev.get("clock")
            if clock is not None:
                if not isinstance(clock, Mapping) or any(
                        not isinstance(s, str) or type(v) not in (int, float)
                        or not 0 <= v <= float_info.max
                        for s, v in clock.items()):
                    problems.append(
                        f"event {i}: clock must map sides to finite seconds >= 0")
                    continue
                gained = [s for s, v in clock.items()
                          if s in clocks and v > clocks[s]]
                if gained:
                    problems.append(
                        f"event {i}: clock increased for {', '.join(gained)}")
                    continue
                clocks.update(clock)
            turn = side
            seen.add("turn")
    if pending is not None:
        problems.append(f"trace ends with {pending} still selected")
    if not seen and not problems:
        problems.append("empty trace")
    for name in require:
        if name not in seen:
            problems.append(f"missing required evidence: {name}")
    return problems


def main(argv=None):
    """No args: print the contract vocabulary.

    ``check TRACE.json``: judge a saved trace (list, or {"events": [...]});
    exit 0 = pass, 1 = violations, 2 = bad input.
    """
    import argparse
    import pathlib
    import sys

    from btklib.json_structure import parse_json

    parser = argparse.ArgumentParser(
        prog="btklib.placement_ops",
        description="Board/room placement observation contract.")
    sub = parser.add_subparsers(dest="command")
    check = sub.add_parser("check", help="validate a JSON event trace")
    check.add_argument(
        "trace", help="JSON file: a list of events or {\"events\": [...]}")
    check.add_argument("--require", default=",".join(DEFAULT_REQUIRE),
                       help="comma-separated evidence kinds (empty = partial)")
    args = parser.parse_args(argv)
    if args.command != "check":
        print("via:", " ".join(sorted(VIA)))
        print("actions:", " ".join(sorted(ACTIONS)))
        print("events:", " ".join(sorted(KNOWN)))
        return 0
    try:
        payload = parse_json(pathlib.Path(args.trace).read_bytes())
        events = payload["events"] if isinstance(payload, dict) else payload
        require = tuple(s for s in args.require.split(",") if s)
        problems = check_placement_ops(events, require=require)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        print(f"placement_ops: {error}", file=sys.stderr)
        return 2
    for problem in problems:
        print(problem)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
