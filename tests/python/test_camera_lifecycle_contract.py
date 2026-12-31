"""Synthetic camera/tracking lifecycle contract (#519): trace judging only.

No browser, camera or model runs here; synthetic traces stand in for the
consumer's MediaStream/tracking observations, and real-device behaviour
stays unverified by design.
"""
import importlib.util
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "camera_lifecycle_contract", ROOT / "btklib" / "camera_lifecycle_contract.py")
contract = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(contract)
validate = contract.validate_trace

START = [
    {"kind": "explicit_start"},
    {"kind": "permission_granted"},
    {"kind": "track_started", "track": "v1", "media": "video"},
]
SAMPLE = {"kind": "tracking_sample", "confidence": 0.9, "age_ms": 40, "x": 0.5, "y": 0.25}


def test_explicit_start_sample_stop_passes():
    trace = START + [SAMPLE, {"kind": "operation_committed"},
                     {"kind": "explicit_stop"},
                     {"kind": "track_stopped", "track": "v1"}]
    assert validate(trace) == ()


def test_camera_off_alternative_needs_no_track():
    assert validate([{"kind": "alternative_operation"}]) == ()


def test_track_without_explicit_start_is_rejected():
    trace = [{"kind": "permission_granted"},
             {"kind": "track_started", "track": "v1"},
             {"kind": "track_stopped", "track": "v1"}]
    assert any("without explicit start" in v for v in validate(trace))


def test_audio_display_recording_and_external_request_are_rejected():
    trace = START + [
        {"kind": "track_started", "track": "a1", "media": "audio"},
        {"kind": "video_displayed"},
        {"kind": "recording_started"},
        {"kind": "external_request"},
        {"kind": "explicit_stop"},
        {"kind": "track_stopped", "track": "v1"},
        {"kind": "track_stopped", "track": "a1"},
    ]
    violations = validate(trace)
    assert sum("must not be displayed" in v for v in violations) == 3
    assert any("only video tracks" in v for v in violations)


def test_lifecycle_triggers_require_all_tracks_stopped():
    for trigger in ("hidden", "pagehide", "route_leave", "permission_revoked"):
        assert validate(START + [{"kind": trigger},
                                 {"kind": "track_stopped", "track": "v1"}]) == ()
        assert any("live tracks" in v
                   for v in validate(START + [{"kind": trigger}]))


def test_late_permission_grant_must_stop_without_sampling():
    stopped = [{"kind": "explicit_start"}, {"kind": "explicit_stop"},
               {"kind": "permission_granted"},
               {"kind": "track_started", "track": "v1"},
               {"kind": "track_stopped", "track": "v1"}]
    assert validate(stopped) == ()
    sampled = stopped[:-1] + [SAMPLE, {"kind": "track_stopped", "track": "v1"}]
    assert any("after stop" in v for v in validate(sampled))


def test_permission_denied_and_bad_samples_are_rejected():
    assert validate([{"kind": "explicit_start"},
                     {"kind": "permission_denied"}]) == ()
    for bad in ({"confidence": 0.1}, {"age_ms": 10_000}, {"x": float("nan")}):
        sample = {**SAMPLE, **bad}
        trace = START + [sample, {"kind": "explicit_stop"},
                         {"kind": "track_stopped", "track": "v1"}]
        assert validate(trace), bad


def test_tracking_loss_requires_cancel_before_commit():
    lost = START + [{"kind": "tracking_lost"}, {"kind": "operation_committed"},
                    {"kind": "explicit_stop"},
                    {"kind": "track_stopped", "track": "v1"}]
    assert any("without cancel" in v for v in validate(lost))
    cancelled = START + [{"kind": "tracking_lost"},
                         {"kind": "operation_cancelled"},
                         {"kind": "explicit_stop"},
                         {"kind": "track_stopped", "track": "v1"}]
    assert validate(cancelled) == ()


def test_unknown_events_and_bad_thresholds_are_rejected():
    assert validate([{"kind": "surprise"}])
    for kwargs in ({"min_confidence": 2}, {"max_age_ms": -1}):
        try:
            validate([], **kwargs)
        except ValueError:
            pass
        else:
            raise AssertionError(kwargs)


def test_cli_check_exit_codes(tmp_path):
    import json
    good = tmp_path / "good.json"
    good.write_text(json.dumps(START + [{"kind": "explicit_stop"},
                                        {"kind": "track_stopped", "track": "v1"}]))
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps([{"kind": "video_displayed"}]))
    assert contract.main(["check", str(good)]) == 0
    assert contract.main(["check", str(bad)]) == 1
    assert contract.main(["check", str(tmp_path / "missing.json")]) == 2
