import unittest

from btklib import media_lifecycle
from btklib.media_lifecycle import check_media_lifecycle, synthetic_media_script


def ev(kind, **fields):
    return {"type": kind, **fields}


class MediaLifecycleTest(unittest.TestCase):
    def setUp(self):
        self.request = [ev("start"), ev("request")]
        self.resolved = ev("resolved", tracks=["a", "b"])
        self.live = [ev("track-live", track=t) for t in ("a", "b")]
        self.ended = [ev("track-ended", track=t) for t in ("a", "b")]

    def test_clean_start_stop(self):
        for terminal in ("stop", "pagehide", "hidden", "route-leave", "revoke"):
            with self.subTest(terminal=terminal):
                self.assertEqual(check_media_lifecycle([
                    *self.request, self.resolved, *self.live, ev(terminal), *self.ended]), [])

    def test_late_resolve(self):
        prefix = [*self.request, ev("stop"), ev("late-resolve", tracks=["a", "b"])]
        self.assertEqual(check_media_lifecycle([*prefix, *self.live, *self.ended]), [])
        for suffix in ([], self.ended, self.live, [*self.live, self.ended[0]]):
            with self.subTest(suffix=suffix):
                self.assertTrue(check_media_lifecycle([*prefix, *suffix]))

    def test_denied_without_tracks(self):
        self.assertEqual(check_media_lifecycle([*self.request, ev("denied")]), [])

    def test_missing_or_corrupt_evidence(self):
        valid = [*self.request, self.resolved, *self.live, ev("stop"), *self.ended]
        cases = [[], valid[1:], valid[:1], valid[:2], valid[:3],
                 [*valid[:5], *self.ended], [*valid, ev("start")],
                 [*valid, ev("request")], [*valid, ev("track-ended", track="a")],
                 [*valid, ev("track-live", track="a")],
                 [*valid, ev("track-ended", track=[])],
                 [*valid, ev("track-ended")], [*valid, ev([])],
                 [*valid, ev({})], [*valid, None],
                 [*self.request, ev("denied"), ev("track-ended", track="a")],
                 [*self.request, ev("late-resolve", tracks=["a"]), *self.live, *self.ended],
                 [*self.request, ev("stop"), self.resolved, *self.live, *self.ended]]
        for tracks in ([], ["a", "a"], [None], [[]], "a"):
            cases.append([*self.request, ev("resolved", tracks=tracks), ev("stop")])
        for forbidden in ("network", "record", "save", "visible-video", "mystery"):
            cases.append([*valid, ev(forbidden)])
        for case in cases:
            with self.subTest(case=case):
                self.assertTrue(check_media_lifecycle(case))
        # Every single event removal from a valid trace loses required evidence.
        for i in range(len(valid)):
            with self.subTest(removed=i):
                self.assertTrue(check_media_lifecycle(valid[:i] + valid[i+1:]))

    # Tracking/alternative judgment absorbed from the former
    # camera_lifecycle_contract module (#523/#524 duplication, #519).
    def test_tracking_sample_and_commit_pass(self):
        sample = ev("tracking-sample", confidence=0.9, age_ms=40, x=0.5, y=0.25)
        trace = [*self.request, self.resolved, *self.live, sample,
                 ev("operation-committed"), ev("stop"), *self.ended]
        self.assertEqual(check_media_lifecycle(trace), [])
        for bad in ({"confidence": 0.1}, {"age_ms": 10_000}, {"x": float("nan")}):
            with self.subTest(bad=bad):
                trace = [*self.request, self.resolved, *self.live,
                         {**sample, **bad}, ev("stop"), *self.ended]
                self.assertTrue(check_media_lifecycle(trace))

    def test_camera_off_alternative_needs_no_track(self):
        self.assertEqual(check_media_lifecycle([ev("alternative-operation")]), [])
        # An alternative event does not excuse an incomplete camera trace.
        self.assertTrue(check_media_lifecycle(
            [ev("alternative-operation"), ev("start")]))

    def test_sample_after_terminal_or_late_and_loss_without_cancel(self):
        sample = ev("tracking-sample", confidence=0.9, age_ms=40, x=0.5, y=0.25)
        after_stop = [*self.request, self.resolved, *self.live,
                      ev("stop"), sample, *self.ended]
        self.assertTrue(any("after terminal" in p
                            for p in check_media_lifecycle(after_stop)))
        late = [*self.request, ev("stop"), ev("late-resolve", tracks=["a", "b"]),
                *self.live, sample, *self.ended]
        self.assertTrue(check_media_lifecycle(late))
        lost = [*self.request, self.resolved, *self.live, ev("tracking-lost"),
                ev("operation-committed"), ev("stop"), *self.ended]
        self.assertTrue(any("without cancel" in p
                            for p in check_media_lifecycle(lost)))
        cancelled = [*self.request, self.resolved, *self.live,
                     ev("tracking-lost"), ev("operation-cancelled"),
                     ev("stop"), *self.ended]
        self.assertEqual(check_media_lifecycle(cancelled), [])
        for kwargs in ({"min_confidence": 2}, {"max_age_ms": -1}):
            with self.assertRaises(ValueError):
                check_media_lifecycle([], **kwargs)

    def test_cli_check_exit_codes(self):
        import json
        import pathlib
        import tempfile
        good_trace = [*self.request, self.resolved, *self.live,
                      ev("stop"), *self.ended]
        with tempfile.TemporaryDirectory() as tmp:
            good = pathlib.Path(tmp) / "good.json"
            good.write_text(json.dumps(good_trace))
            bad = pathlib.Path(tmp) / "bad.json"
            bad.write_text(json.dumps([ev("visible-video")]))
            self.assertEqual(media_lifecycle.main(["check", str(good)]), 0)
            self.assertEqual(media_lifecycle.main(["check", str(bad)]), 1)
            self.assertEqual(
                media_lifecycle.main(["check", str(pathlib.Path(tmp) / "missing.json")]), 2)
            self.assertEqual(media_lifecycle.main([]), 0)

    def test_script_is_synthetic_and_quiet(self):
        script = synthetic_media_script()
        self.assertIn("captureStream", script)
        self.assertIn("log('request')", script)
        self.assertNotIn("log('start')", script)
        for banned in ("fetch(", "XMLHttpRequest", "MediaRecorder",
                       "srcObject", "localStorage"):
            self.assertNotIn(banned, script)


if __name__ == "__main__":
    unittest.main()
