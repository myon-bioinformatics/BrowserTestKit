import unittest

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
