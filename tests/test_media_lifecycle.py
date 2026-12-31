import unittest

from btklib.media_lifecycle import check_media_lifecycle, synthetic_media_script


def ev(*items):
    return [{"type": t, **({"track": tr} if tr else {})} for t, tr in items]


class MediaLifecycleTest(unittest.TestCase):
    def test_clean_start_stop(self):
        self.assertEqual(check_media_lifecycle(ev(
            ("start", None), ("track-live", "a"), ("stop", None),
            ("track-ended", "a"))), [])

    def test_pagehide_ends_all(self):
        self.assertEqual(check_media_lifecycle(ev(
            ("start", None), ("track-live", "a"), ("track-live", "b"),
            ("pagehide", None), ("track-ended", "a"), ("track-ended", "b"))), [])

    def test_live_before_start_and_never_ended(self):
        problems = check_media_lifecycle(ev(("track-live", "a")))
        self.assertTrue(any("before explicit start" in p for p in problems))
        self.assertTrue(any("never ended" in p for p in problems))

    def test_forbidden_and_unknown(self):
        problems = check_media_lifecycle(ev(
            ("start", None), ("visible-video", None), ("network", None),
            ("mystery", None)))
        self.assertEqual(len(problems), 3)

    def test_late_resolve_must_end_tracks(self):
        self.assertEqual(check_media_lifecycle(ev(
            ("start", None), ("stop", None), ("late-resolve", None),
            ("track-ended", "a"))), [])
        problems = check_media_lifecycle(ev(
            ("start", None), ("stop", None), ("track-live", "a")))
        self.assertTrue(any("after terminal" in p for p in problems))

    def test_denied_without_tracks(self):
        self.assertEqual(check_media_lifecycle(ev(
            ("start", None), ("denied", None))), [])

    def test_script_is_synthetic_and_quiet(self):
        script = synthetic_media_script()
        self.assertIn("captureStream", script)
        for banned in ("fetch(", "XMLHttpRequest", "MediaRecorder",
                       "srcObject", "localStorage"):
            self.assertNotIn(banned, script)


if __name__ == "__main__":
    unittest.main()
