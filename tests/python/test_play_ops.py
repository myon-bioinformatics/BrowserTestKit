"""Virtual boxing / cooking observation contract (github.io #1175)."""
import unittest

from btklib.play_ops import check_play_ops


def ev(kind, **fields):
    return {"type": kind, **fields}


def boxing_session(**over):
    base = dict(activity="boxing", safety_notice=True,
                reduced_motion=False, camera=False, microphone=False,
                min_impulse=1.0, cooldown_ms=300, max_impulse=10.0,
                max_swing_deg=45.0)
    return ev("session", **{**base, **over})


def hit(t, impulse, swing, score, counted=True, via="touch"):
    return ev("hit", t_ms=t, impulse=impulse, swing_deg=swing,
              score_delta=score, counted=counted, via=via)


def cooking_session(**over):
    base = dict(activity="cooking", safety_notice=True,
                reduced_motion=False, camera=False, microphone=False,
                min_impulse=0.0, cooldown_ms=0, max_impulse=0.0,
                max_swing_deg=0.0)
    return ev("session", **{**base, **over})


class BoxingTest(unittest.TestCase):
    def test_clean_boxing_trace_all_inputs(self):
        trace = [boxing_session(),
                 hit(0, 0.5, 2.0, 0, counted=False, via="mouse"),
                 hit(100, 2.0, 10.0, 5, via="touch"),
                 hit(200, 3.0, 12.0, 0, counted=False, via="hand"),
                 hit(500, 4.0, 20.0, 9, via="keyboard"),
                 hit(900, 8.0, 40.0, 15, via="text")]
        self.assertEqual(check_play_ops(trace, require=("session", "hit")),
                         [])

    def test_safety_notice_and_opt_in(self):
        trace = [boxing_session(safety_notice=False), hit(0, 2, 10, 5)]
        self.assertTrue(any("safety" in p for p in
                            check_play_ops(trace, require=())))
        trace = [boxing_session(camera=True), hit(0, 2, 10, 5)]
        self.assertTrue(any("opt-in" in p for p in
                            check_play_ops(trace, require=())))
        trace = [boxing_session(camera=True, explicit_opt_in=True),
                 hit(0, 2, 10, 5)]
        self.assertEqual(check_play_ops(trace, require=()), [])

    def test_weak_cooldown_and_caps(self):
        weak = [boxing_session(), hit(0, 0.5, 2, 1)]
        self.assertTrue(any("weak" in p for p in
                            check_play_ops(weak, require=())))
        fast = [boxing_session(), hit(0, 2, 10, 5), hit(100, 3, 12, 6)]
        self.assertTrue(any("cooldown" in p for p in
                            check_play_ops(fast, require=())))
        over = [boxing_session(), hit(0, 11, 50, 5)]
        problems = check_play_ops(over, require=())
        self.assertTrue(any("impulse exceeds" in p for p in problems))
        self.assertTrue(any("swing exceeds" in p for p in problems))
        scored = [boxing_session(), hit(0, 0.5, 2, 3, counted=False)]
        self.assertTrue(any("must not score" in p for p in
                            check_play_ops(scored, require=())))

    def test_counted_hits_need_observed_cooldown_timestamps(self):
        first, second = hit(0, 2, 10, 5), hit(300, 3, 12, 6)
        for missing in (0, 1):
            with self.subTest(missing=missing):
                hits = [dict(first), dict(second)]
                del hits[missing]["t_ms"]
                self.assertTrue(any("cooldown timestamp" in p for p in
                                    check_play_ops([boxing_session(), *hits], require=())))
                self.assertEqual(check_play_ops(
                    [boxing_session(cooldown_ms=0), *hits], require=()), [])
        self.assertEqual(check_play_ops(
            [boxing_session(), first, second], require=()), [])

    def test_monotonicity_checks_all_hits_at_equal_impulses(self):
        lower = [hit(0, 2, 10, 9), hit(300, 2, 20, 5)]
        for hits in (lower, list(reversed(lower))):
            # Preserve chronological timestamps while changing the input order.
            hits = [dict(h, t_ms=i * 300) for i, h in enumerate(hits)]
            with self.subTest(hits=hits):
                self.assertTrue(any("monotonic" in p for p in check_play_ops(
                    [boxing_session(), *hits, hit(600, 4, 25, 6)], require=())))
                self.assertEqual(check_play_ops(
                    [boxing_session(), *hits, hit(600, 4, 25, 9)], require=()), [])

    def test_huge_numeric_evidence_is_rejected_without_overflow(self):
        for value in (10**400, -10**400):
            for field in ("t_ms", "impulse", "swing_deg", "score_delta"):
                with self.subTest(value=value, field=field):
                    bad = dict(hit(0, 2, 10, 5), **{field: value})
                    self.assertTrue(check_play_ops([boxing_session(), bad], require=()))
            for field in ("min_impulse", "cooldown_ms", "max_impulse", "max_swing_deg"):
                with self.subTest(value=value, field=field):
                    self.assertTrue(check_play_ops(
                        [boxing_session(**{field: value})], require=()))

    def test_monotonic_and_reduced_motion_cap(self):
        trace = [boxing_session(), hit(0, 2, 20, 9), hit(500, 4, 10, 5)]
        self.assertTrue(any("monotonic" in p for p in
                            check_play_ops(trace, require=())))
        reduced = [boxing_session(reduced_motion=True,
                                  reduced_swing_cap_deg=10.0),
                   hit(0, 2, 20, 5)]
        self.assertTrue(any("swing exceeds" in p for p in
                            check_play_ops(reduced, require=())))
        missing_cap = [boxing_session(reduced_motion=True),
                       hit(0, 2, 5, 5)]
        self.assertTrue(any("reduced motion" in p for p in
                            check_play_ops(missing_cap, require=())))


class CookingTest(unittest.TestCase):
    def clean(self):
        return [cooking_session(),
                ev("ingredient", id="egg", state="raw"),
                ev("cook", id="egg", action="grab", via="touch"),
                ev("cook", id="egg", action="toss_miss", state="raw"),
                ev("cook", id="egg", action="grab", via="keyboard"),
                ev("cook", id="egg", action="toss_in", state="raw"),
                ev("cook", id="egg", action="stir", state="heating",
                   in_pan=True, heat_on=True),
                ev("cook", id="egg", action="state", state="done",
                   in_pan=True, heat_on=True)]

    def test_clean_cooking_trace_miss_is_recoverable(self):
        self.assertEqual(
            check_play_ops(self.clean(), require=("session", "cook")), [])

    def test_state_machine_guards(self):
        skip = self.clean()
        skip[6] = ev("cook", id="egg", action="state", state="done",
                     in_pan=True, heat_on=True)
        self.assertTrue(any("skipped" in p for p in
                            check_play_ops(skip, require=())))
        cold = self.clean()
        cold[6] = ev("cook", id="egg", action="stir", state="heating",
                     in_pan=True, heat_on=False)
        self.assertTrue(any("heated pan" in p for p in
                            check_play_ops(cold, require=())))
        back = self.clean() + [ev("cook", id="egg", action="state",
                                  state="raw", in_pan=True, heat_on=True)]
        self.assertTrue(any("backwards" in p for p in
                            check_play_ops(back, require=())))

    def test_delete_and_unknown_ingredient(self):
        trace = self.clean() + [ev("cook", id="egg", action="delete")]
        self.assertTrue(any("never deleted" in p for p in
                            check_play_ops(trace, require=())))
        trace = [cooking_session(),
                 ev("cook", id="ghost", action="grab")]
        self.assertTrue(any("unknown ingredient" in p for p in
                            check_play_ops(trace, require=())))


class TraceShapeTest(unittest.TestCase):
    def test_empty_unknown_and_missing_evidence(self):
        self.assertTrue(check_play_ops([]))
        self.assertTrue(check_play_ops([ev("mystery")], require=()))
        self.assertTrue(any("missing" in p for p in
                            check_play_ops([boxing_session()])))
        self.assertTrue(any("before session" in p for p in
                            check_play_ops([hit(0, 2, 10, 5)],
                                           require=())))


    def test_malformed_event_names_report_violations(self):
        for bad in ([], {}):
            prefix = [cooking_session(), ev("ingredient", id="egg")]
            cases = [
                ([ev(bad)], "unknown type"),
                ([boxing_session(activity=bad)], "unknown activity"),
                ([boxing_session(), hit(0, 2, 10, 5, via=bad)], "hit via"),
            ]
            for field, message in (("action", "unknown cook action"),
                                   ("id", "unknown ingredient"),
                                   ("via", "cook via")):
                fields = dict(id="egg", action="grab", via="touch")
                fields[field] = bad
                cases.append((prefix + [ev("cook", **fields)], message))
            for trace, message in cases:
                with self.subTest(bad=bad, message=message):
                    self.assertTrue(any(message in p for p in
                                        check_play_ops(trace, require=())))

    def test_malformed_require_cannot_disable_evidence(self):
        trace = [boxing_session()]
        for require in ("", b"", bytearray(), {}, None, (["session"],), ("",)):
            with self.subTest(require=require):
                self.assertTrue(any("require must" in p for p in
                                    check_play_ops(trace, require=require)))
        for require in ((), [], ("session",), ["session"], iter(["session"])):
            with self.subTest(require=require):
                self.assertEqual(check_play_ops(trace, require=require), [])
        self.assertEqual(check_play_ops(trace, require=("hit",)),
                         ["missing required evidence: hit"])


if __name__ == "__main__":
    unittest.main()
