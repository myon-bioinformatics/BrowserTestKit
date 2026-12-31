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


if __name__ == "__main__":
    unittest.main()
