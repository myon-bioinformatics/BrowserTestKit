import unittest

from btklib.workspace_ops import check_workspace_ops


def ev(kind, **fields):
    return {"type": kind, **fields}


def op(oid, via, action, shape="cube-v1"):
    return ev("op", id=oid, via=via, action=action, shape=shape)


def clean_trace(width=390):
    return [
        ev("viewport", width=width),
        ev("capability", webxr=False, speech=False),  # 非対応でも完結
        ev("object", id="cube", shape="cube-v1"),
        op("cube", "hand", "move"),
        op("cube", "hand", "rotate"),
        op("cube", "text", "place"),
        op("cube", "hand", "stash"),
        ev("save", objects={"cube": "cube-v1"}, stashed=["cube"]),
        ev("reload", objects={"cube": "cube-v1"}, stashed=["cube"]),
        op("cube", "tap", "recall"),  # 直接タップで同一物体
        ev("undo", via="text"),
        ev("redo", via="hand"),
        ev("dial", symbol="3", at_stopper=False, committed=False),
        ev("dial", symbol="3", at_stopper=True, committed=True),
    ]


class WorkspaceOpsTest(unittest.TestCase):
    def test_clean_trace_phone_and_pc_widths(self):
        for width in (390, 1280):
            with self.subTest(width=width):
                self.assertEqual(check_workspace_ops(clean_trace(width)), [])

    def test_shape_change_is_a_violation(self):
        trace = clean_trace()
        trace[3] = op("cube", "hand", "move", shape="cube-v2")
        self.assertTrue(any("shape" in p for p in check_workspace_ops(trace)))

    def test_recall_without_stash_and_op_on_stashed(self):
        trace = [ev("viewport", width=390),
                 ev("object", id="cube", shape="cube-v1"),
                 op("cube", "text", "recall")]
        self.assertTrue(check_workspace_ops(trace, require=()))
        trace = [ev("viewport", width=390),
                 ev("object", id="cube", shape="cube-v1"),
                 op("cube", "hand", "stash"), op("cube", "hand", "move")]
        self.assertTrue(check_workspace_ops(trace, require=()))

    def test_save_reload_must_match_shapes_and_stash(self):
        trace = clean_trace()
        trace[8] = ev("reload", objects={"cube": "cube-v1"}, stashed=[])
        self.assertTrue(check_workspace_ops(trace))
        trace = clean_trace()
        trace[7] = ev("save", objects={}, stashed=["cube"])
        self.assertTrue(check_workspace_ops(trace))

    def test_dial_commits_only_at_stopper(self):
        trace = clean_trace()
        trace[-1] = ev("dial", symbol="3", at_stopper=False, committed=True)
        self.assertTrue(any("stopper" in p for p in check_workspace_ops(trace)))

    def test_undo_redo_share_one_history(self):
        base = [ev("viewport", width=1280),
                ev("object", id="cube", shape="cube-v1")]
        self.assertTrue(check_workspace_ops(
            [*base, ev("undo", via="hand")], require=()))
        self.assertTrue(check_workspace_ops(
            [*base, op("cube", "hand", "move"), ev("redo", via="text")],
            require=()))
        # 手操作→文字undo→手redo は同一履歴として通る
        self.assertEqual(check_workspace_ops(
            [*base, op("cube", "hand", "move"), ev("undo", via="text"),
             ev("redo", via="hand")], require=()), [])

    def test_missing_evidence_and_malformed_events(self):
        self.assertTrue(check_workspace_ops([]))
        self.assertTrue(check_workspace_ops(clean_trace()[:3]))
        for bad in (None, {}, ev("mystery"), ev("error", message="boom"),
                    ev("viewport", width=0), ev("object", id="x"),
                    op("ghost", "hand", "move"), op("cube", "telepathy", "move")):
            with self.subTest(bad=bad):
                trace = [ev("object", id="cube", shape="cube-v1"), bad]
                self.assertTrue(check_workspace_ops(trace, require=()))


    def test_invalid_field_mutations_return_violations(self):
        for index, field in ((3, "via"), (3, "action"), (3, "id"),
                             (10, "via"), (11, "via")):
            for value in ([], {}, None, True, 42):
                with self.subTest(index=index, field=field, value=value):
                    trace = clean_trace()
                    trace[index][field] = value
                    self.assertTrue(check_workspace_ops(trace))
        for width in (float("nan"), float("inf"), -float("inf"), 10**400,
                      0, -1, True, [], {}, "390"):
            with self.subTest(width=width):
                self.assertTrue(check_workspace_ops(clean_trace(width)))
        for index in (7, 8):
            for value in (None, True, 42, "cube", {"cube": True},
                          [[]], [{}], ["cube", "cube"]):
                with self.subTest(index=index, value=value):
                    trace = clean_trace()
                    trace[index]["stashed"] = value
                    self.assertTrue(check_workspace_ops(trace))
            trace = clean_trace()
            del trace[index]["stashed"]
            self.assertTrue(check_workspace_ops(trace))

    def test_required_observations_and_nonempty_partial_trace(self):
        for kind in ("capability", "undo", "redo"):
            with self.subTest(kind=kind):
                trace = [event for event in clean_trace() if event["type"] != kind]
                self.assertIn(f"missing required evidence: {kind}", check_workspace_ops(trace))
        for trace in ([], (), {}, "", None, 42):
            with self.subTest(trace=trace):
                self.assertTrue(check_workspace_ops(trace, require=()))
        self.assertEqual(check_workspace_ops(iter(clean_trace())), [])
        self.assertEqual(check_workspace_ops([ev("viewport", width=390.5)], require=()), [])
        # Explicit empty stash is valid; missing stash is not an observation.
        trace = [ev("object", id="cube", shape="cube-v1"),
                 ev("save", objects={"cube": "cube-v1"}, stashed=[])]
        self.assertEqual(check_workspace_ops(trace, require=()), [])
        del trace[-1]["stashed"]
        self.assertTrue(check_workspace_ops(trace, require=()))

    def test_requirement_declaration_mutations(self):
        partial = [ev("viewport", width=390)]
        for require in ("", b"", bytearray(), {}, {"viewport": False},
                        None, 42, [[]], [{}], [True], [""]):
            with self.subTest(require=require):
                problems = check_workspace_ops(partial, require=require)
                self.assertTrue(problems)
                self.assertTrue(problems[0].startswith("require must"), problems)
        for require in ((), [], ("viewport",), ["viewport"], {"viewport"},
                        iter(["viewport"])):
            with self.subTest(require=require):
                self.assertEqual(check_workspace_ops(partial, require=require), [])
        self.assertEqual(check_workspace_ops(partial, require=("dial",)),
                         ["missing required evidence: dial"])


if __name__ == "__main__":
    unittest.main()
