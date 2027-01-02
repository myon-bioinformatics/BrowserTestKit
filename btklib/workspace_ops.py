"""3D-workshop direct-operation observation contract (#522).

One trace records what a page (PC or phone viewport) observably did:
objects registered with a shape digest, operations via hand / text /
voice / tap, stash and recall, save and reload, undo and redo, and
rotary-dial releases. The checker verifies the Phase 1 invariants
from the trace alone: the shape digest never changes under transform
operations, a stashed object survives save/reload and returns as the
same id via text or direct tap, and a dial digit commits only after
reaching the stopper. Capability flags and undo/redo counts are
observations, not proof of fallback operation or restored state. It does
not observe rendering, real devices, camera or voice; a passing
synthetic trace is not real-device evidence (Phase 2 stays explicit).
"""
from __future__ import annotations

from collections.abc import Mapping
from sys import float_info

VIA = frozenset({"hand", "text", "voice", "tap"})
ACTIONS = frozenset({"move", "rotate", "scale", "reset", "place",
                     "align", "stash", "recall"})
KNOWN = frozenset({"viewport", "capability", "object", "op", "save",
                   "reload", "undo", "redo", "dial", "error"})
DEFAULT_REQUIRE = ("viewport", "capability", "object", "stash", "recall",
                   "save", "reload", "undo", "redo", "dial")


def check_workspace_ops(events, *, require=DEFAULT_REQUIRE):
    """Return violations for one operation trace; missing evidence fails.

    ``require`` names evidence kinds that must appear (``stash`` /
    ``recall`` mean those op actions); pass ``require=()`` to judge a
    nonempty partial trace. Unknown or malformed events are violations,
    never silently skipped. A malformed requirement declaration cannot
    silently disable required observations.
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
    shapes = {}          # id -> registered shape digest
    stashed = set()
    seen = set()         # evidence kinds present
    history = 0          # undoable operations observed
    redoable = 0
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
                problems.append(f"event {i}: viewport width must be finite and positive")
            seen.add("viewport")
        elif kind == "capability":
            for name in ("webxr", "speech"):
                if not isinstance(ev.get(name), bool):
                    problems.append(f"event {i}: capability {name} must be bool")
            seen.add("capability")
        elif kind == "object":
            oid, shape = ev.get("id"), ev.get("shape")
            if not isinstance(oid, str) or not oid \
                    or not isinstance(shape, str) or not shape:
                problems.append(f"event {i}: object needs id and shape digest")
            elif oid in shapes and shapes[oid] != shape:
                problems.append(f"event {i}: shape of {oid} changed")
            else:
                shapes[oid] = shape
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
            if ev.get("shape") != shapes[oid]:
                problems.append(
                    f"event {i}: shape of {oid} changed by {action}")
            if action == "stash":
                if oid in stashed:
                    problems.append(f"event {i}: {oid} stashed twice")
                stashed.add(oid)
            elif action == "recall":
                if oid not in stashed:
                    problems.append(f"event {i}: recall of non-stashed {oid}")
                stashed.discard(oid)
            elif oid in stashed:
                problems.append(f"event {i}: {action} on stashed {oid}")
            seen.add(action)
            history += 1
            redoable = 0
        elif kind in {"save", "reload"}:
            objects = ev.get("objects")
            if not isinstance(objects, dict) or objects != shapes:
                problems.append(
                    f"event {i}: {kind} objects differ from registered shapes")
            saved_stash = ev.get("stashed")
            if (not isinstance(saved_stash, (list, tuple))
                    or any(not isinstance(oid, str) or not oid for oid in saved_stash)):
                problems.append(f"event {i}: {kind} needs a stash id sequence")
            elif len(set(saved_stash)) != len(saved_stash) or set(saved_stash) != stashed:
                problems.append(
                    f"event {i}: {kind} stash set differs from observed stash or contains duplicates")
            seen.add(kind)
        elif kind == "undo":
            if not isinstance(ev.get("via"), str) or ev["via"] not in VIA:
                problems.append(f"event {i}: unknown via {ev.get('via')!r}")
            if history <= 0:
                problems.append(f"event {i}: undo with empty history")
            else:
                history -= 1
                redoable += 1
            seen.add("undo")
        elif kind == "redo":
            if not isinstance(ev.get("via"), str) or ev["via"] not in VIA:
                problems.append(f"event {i}: unknown via {ev.get('via')!r}")
            if redoable <= 0:
                problems.append(f"event {i}: redo without a preceding undo")
            else:
                redoable -= 1
                history += 1
            seen.add("redo")
        elif kind == "dial":
            symbol = ev.get("symbol")
            if not isinstance(symbol, str) or len(symbol) != 1:
                problems.append(f"event {i}: dial symbol must be one character")
            if not isinstance(ev.get("at_stopper"), bool) \
                    or not isinstance(ev.get("committed"), bool):
                problems.append(f"event {i}: dial flags must be bool")
            elif ev["committed"] and not ev["at_stopper"]:
                problems.append(
                    f"event {i}: dial committed before the stopper")
            seen.add("dial")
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
        prog="btklib.workspace_ops",
        description="3D-workshop direct-operation observation contract.")
    sub = parser.add_subparsers(dest="command")
    check = sub.add_parser("check", help="validate a JSON event trace")
    check.add_argument("trace", help="JSON file: a list of events or {\"events\": [...]}")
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
        problems = check_workspace_ops(events, require=require)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        print(f"workspace_ops: {error}", file=sys.stderr)
        return 2
    for problem in problems:
        print(problem)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
