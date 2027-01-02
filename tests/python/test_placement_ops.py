import json
import pathlib
import tempfile
import unittest

from btklib import placement_ops, workspace_ops
from btklib.placement_ops import check_placement_ops


def ev(kind, **fields):
    return {"type": kind, **fields}


def op(oid, via, action, **fields):
    return ev("op", id=oid, via=via, action=action, **fields)


SHAPES = {"chair": "chair-v1", "table": "table-v1", "lamp": "lamp-v1"}


def clean_trace(width=390):
    # 8x8 board: reject keeps the selection, cancel keeps the cell,
    # swap exchanges exactly, undo/redo restore observed cells, and
    # save/reload reproduce the same placement and turn.
    return [
        ev("viewport", width=width),
        ev("board", cols=8, rows=8),
        ev("object", id="chair", shape="chair-v1", cell=[0, 0]),
        ev("object", id="table", shape="table-v1", cell=[1, 0]),
        ev("object", id="lamp", shape="lamp-v1", cell=None),  # stowed
        ev("turn", side="white", clock={"white": 600, "black": 600}),
        op("chair", "touch", "select", shape="chair-v1"),
        op("chair", "touch", "reject", cell=[8, 0]),      # out of bounds
        op("chair", "touch", "reject", cell=[1, 0]),      # occupied
        op("chair", "keyboard", "place", cell=[2, 0], shape="chair-v1"),
        op("table", "mouse", "select"),
        op("table", "mouse", "cancel"),
        op("chair", "hand", "select"),
        op("chair", "hand", "swap", other="table"),
        ev("undo", via="keyboard",
           cells={"chair": [2, 0], "table": [1, 0], "lamp": None}),
        ev("redo", via="text",
           cells={"chair": [1, 0], "table": [2, 0], "lamp": None}),
        ev("turn", side="black", clock={"white": 590, "black": 600}),
        ev("save", objects=dict(SHAPES), turn="black",
           cells={"chair": [1, 0], "table": [2, 0], "lamp": None}),
        ev("reload", objects=dict(SHAPES), turn="black",
           cells={"chair": [1, 0], "table": [2, 0], "lamp": None}),
    ]


def prefix():
    return clean_trace()[:5]


class PlacementOpsTest(unittest.TestCase):
    def test_clean_trace_phone_and_pc_widths(self):
        for width in (320, 390, 1280):
            with self.subTest(width=width):
                self.assertEqual(
                    check_placement_ops(clean_trace(width),
                                        require=(*placement_ops.DEFAULT_REQUIRE,
                                                 "turn")), [])

    def test_shape_change_and_duplicate_registration(self):
        trace = clean_trace()
        trace[9] = op("chair", "keyboard", "place", cell=[2, 0],
                      shape="chair-v2")
        self.assertTrue(any("shape" in p for p in check_placement_ops(trace)))
        trace = prefix() + [ev("object", id="chair", shape="chair-v1",
                               cell=[3, 3])]
        self.assertTrue(check_placement_ops(trace, require=()))

    def test_occupancy_bounds_and_board_rules(self):
        cases = [
            [ev("board", cols=0, rows=8)],
            [ev("object", id="a", shape="a", cell=[0, 0])],  # before board
            prefix() + [ev("object", id="x", shape="x", cell=[0, 0])],
            prefix() + [ev("object", id="x", shape="x", cell=[0, 8])],
            prefix() + [ev("board", cols=4, rows=4)],        # size changed
            prefix() + [op("chair", "mouse", "select"),
                        op("chair", "mouse", "place", cell=[1, 0])],
            prefix() + [op("chair", "mouse", "select"),
                        op("chair", "mouse", "place", cell=[-1, 0])],
            prefix() + [op("chair", "mouse", "select"),
                        op("chair", "mouse", "place", cell=[True, 0])],
        ]
        for trace in cases:
            with self.subTest(trace=trace[-1]):
                self.assertTrue(check_placement_ops(trace, require=()))

    def test_selection_discipline(self):
        cases = [
            prefix() + [op("chair", "mouse", "place", cell=[2, 0])],
            prefix() + [op("chair", "mouse", "select"),
                        op("table", "mouse", "select")],
            prefix() + [op("chair", "mouse", "select")],     # left pending
            prefix() + [op("chair", "mouse", "select"),
                        ev("save", objects=dict(SHAPES),
                           cells={"chair": [0, 0], "table": [1, 0],
                                  "lamp": None})],
            prefix() + [op("ghost", "mouse", "select")],
            prefix() + [op("chair", "voice", "select")],     # not a via here
        ]
        for trace in cases:
            with self.subTest(trace=trace[-1]):
                self.assertTrue(check_placement_ops(trace, require=()))

    def test_reject_must_be_justified_and_keeps_selection(self):
        trace = prefix() + [op("chair", "touch", "select"),
                            op("chair", "touch", "reject", cell=[2, 0])]
        self.assertTrue(any("legal" in p
                            for p in check_placement_ops(trace, require=())))
        # After a justified reject the same selection can still place.
        trace = prefix() + [op("chair", "touch", "select"),
                            op("chair", "touch", "reject", cell=[9, 9]),
                            op("chair", "touch", "place", cell=[2, 0])]
        self.assertEqual(check_placement_ops(trace, require=()), [])

    def test_reject_requires_previously_observed_board(self):
        stowed = ev("object", id="lamp", shape="lamp-v1", cell=None)
        board = ev("board", cols=8, rows=8)
        attempt = [
            op("lamp", "touch", "select"),
            op("lamp", "touch", "reject", cell=[8, 0]),
            op("lamp", "touch", "cancel"),
        ]
        # A later board observation cannot justify an earlier rejection.
        for suffix in ([], [board]):
            with self.subTest(suffix=suffix):
                problems = check_placement_ops(
                    [stowed, *attempt, *suffix], require=())
                self.assertTrue(any("reject before board size" in p
                                    for p in problems), problems)
        self.assertEqual(check_placement_ops(
            [stowed, board, *attempt], require=("reject",)), [])

    def test_swap_needs_two_placed_objects(self):
        for other in ("lamp", "chair", "ghost"):
            trace = prefix() + [op("chair", "hand", "select"),
                                op("chair", "hand", "swap", other=other)]
            with self.subTest(other=other):
                self.assertTrue(check_placement_ops(trace, require=()))

    def test_undo_redo_restore_observed_cells_not_counts(self):
        base = prefix() + [op("chair", "mouse", "select"),
                           op("chair", "mouse", "place", cell=[2, 0])]
        wrong = base + [ev("undo", via="keyboard",
                           cells={"chair": [3, 0], "table": [1, 0],
                                  "lamp": None})]
        self.assertTrue(check_placement_ops(wrong, require=()))
        self.assertTrue(check_placement_ops(
            prefix() + [ev("undo", via="keyboard", cells={})], require=()))
        # A fresh place after undo clears the redo future.
        trace = base + [
            ev("undo", via="keyboard",
               cells={"chair": [0, 0], "table": [1, 0], "lamp": None}),
            op("table", "mouse", "select"),
            op("table", "mouse", "place", cell=[3, 0]),
            ev("redo", via="keyboard",
               cells={"chair": [2, 0], "table": [1, 0], "lamp": None}),
        ]
        self.assertTrue(check_placement_ops(trace, require=()))

    def test_history_restore_cannot_collide_with_later_registration(self):
        base = prefix() + [op("chair", "mouse", "select"),
                           op("chair", "mouse", "place", cell=[2, 0])]
        undone = {"chair": [0, 0], "table": [1, 0], "lamp": None}
        redone = {"chair": [2, 0], "table": [1, 0], "lamp": None}
        for kind, before, target, occupied_cell in (
            ("undo", base, undone, [0, 0]),
            ("redo", base + [ev("undo", via="keyboard", cells=undone)],
             redone, [2, 0]),
        ):
            for cell in (occupied_cell, [3, 0], None):
                with self.subTest(kind=kind, cell=cell):
                    trace = before + [
                        ev("object", id="new", shape="new-v1", cell=cell),
                        ev(kind, via="keyboard", cells=dict(target, new=cell)),
                    ]
                    problems = check_placement_ops(trace, require=())
                    if cell == occupied_cell:
                        self.assertTrue(any("occupied cell" in p for p in problems),
                                        problems)
                    else:
                        self.assertEqual(problems, [])

    def test_missing_object_cell_is_not_explicit_stowage(self):
        trace = clean_trace()
        del trace[4]["cell"]
        self.assertTrue(any("explicit cell" in p
                            for p in check_placement_ops(trace)))
        self.assertEqual(check_placement_ops(clean_trace()), [])

    def test_save_reload_must_match_placement(self):
        for kind in ("save", "reload"):
            trace = prefix() + [ev(kind, objects=dict(SHAPES),
                                   cells={"chair": [0, 0], "table": [2, 0],
                                          "lamp": None})]
            with self.subTest(kind=kind):
                self.assertTrue(check_placement_ops(trace, require=()))

    def test_turn_alternates_and_clock_never_gains(self):
        cases = [
            prefix() + [ev("turn", side="white"), ev("turn", side="white")],
            prefix() + [op("chair", "mouse", "select"),
                        ev("turn", side="white")],
            prefix() + [ev("turn", side="white", clock={"white": 600}),
                        ev("turn", side="black", clock={"white": 601})],
            prefix() + [ev("turn", side="white", clock={"white": -1})],
        ]
        for trace in cases:
            with self.subTest(trace=trace[-1]):
                self.assertTrue(check_placement_ops(trace, require=()))
        # No clock at all is the explicit no-time-limit form.
        trace = prefix() + [ev("turn", side="white"), ev("turn", side="black")]
        self.assertEqual(check_placement_ops(trace, require=("turn",)), [])

    def test_malformed_trace_and_require_fail_closed(self):
        self.assertTrue(check_placement_ops([]))
        self.assertTrue(check_placement_ops("trace"))
        self.assertTrue(check_placement_ops([{"type": "teleport"}],
                                            require=()))
        self.assertTrue(check_placement_ops(clean_trace(), require="place"))
        self.assertTrue(check_placement_ops(clean_trace(), require=(1,)))
        missing = check_placement_ops(prefix())
        self.assertTrue(any("missing required evidence" in p for p in missing))

    def test_numeric_evidence_outside_finite_float_range_is_rejected(self):
        for value in (10**400, -10**400, float("inf"), -float("inf"),
                      float("nan"), True, -1):
            with self.subTest(value=value):
                self.assertTrue(check_placement_ops(
                    [ev("viewport", width=value)], require=("viewport",)))
                self.assertTrue(check_placement_ops(
                    [ev("turn", side="white", clock={"white": value})],
                    require=("turn",)))
        self.assertEqual(check_placement_ops(
            [ev("viewport", width=390.5),
             ev("turn", side="white", clock={"white": 0})],
            require=("viewport", "turn")), [])

    def test_operation_trace_cli_rejects_ambiguous_json(self):
        # Both receipt readers use Ironmate's pinned strict JSON parser.
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "trace.json"
            for module in (placement_ops, workspace_ops):
                for payload, expected in (
                    ('[{"type":"viewport","width":390}]', 0),
                    ('{"events":[{"type":"viewport","width":390}]}', 0),
                    ('{"events":[],"events":[{"type":"viewport","width":390}]}', 2),
                    ('[{"type":"viewport","width":0,"width":390}]', 2),
                    ('[{"type":"viewport","width":390,"unused":NaN}]', 2),
                    (r'[{"type":"viewport","width":390,"unused":"\ud800"}]', 2),
                    ('[{"type":"viewport","width":390,"unused":1e400}]', 2),
                    ('[{"type":"viewport","width":0}]', 1),
                ):
                    with self.subTest(module=module.__name__, payload=payload):
                        path.write_text(payload, encoding="utf-8")
                        self.assertEqual(module.main(
                            ["check", str(path), "--require", "viewport"]),
                            expected)

    def test_cli_check_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            good = pathlib.Path(tmp) / "good.json"
            good.write_text(json.dumps({"events": clean_trace()}),
                            encoding="utf-8")
            bad = pathlib.Path(tmp) / "bad.json"
            bad.write_text(json.dumps(clean_trace()[:5]), encoding="utf-8")
            self.assertEqual(placement_ops.main(["check", str(good)]), 0)
            self.assertEqual(placement_ops.main(["check", str(bad)]), 1)
            self.assertEqual(
                placement_ops.main(["check", str(pathlib.Path(tmp) / "no.json")]),
                2)
        self.assertEqual(placement_ops.main([]), 0)


if __name__ == "__main__":
    unittest.main()
