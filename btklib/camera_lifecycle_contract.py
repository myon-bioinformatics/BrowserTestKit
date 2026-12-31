"""Synthetic camera/tracking lifecycle observation contract (stdlib only).

BrowserTestKit owns the generic observation; consumers (PSWB hand input,
Portfolio workshops) own acquisition, tracking and workshop state.  A
consumer records an ordered event trace from a synthetic MediaStream /
synthetic tracking source and this module judges the trace.  No camera,
microphone, model or network is touched here, and a passing synthetic
trace is not real-device evidence.

Event shape: mappings with a ``kind`` string.  Recognised kinds:

- ``explicit_start`` / ``explicit_stop``: user-operated camera switch.
- ``permission_granted`` / ``permission_denied`` / ``permission_revoked``.
- ``track_started`` / ``track_stopped``: ``track`` id, ``media`` kind
  (``video`` expected; ``audio`` is a violation for this contract).
- ``hidden`` / ``pagehide`` / ``route_leave``: lifecycle stop triggers.
- ``video_displayed`` / ``recording_started`` / ``frame_saved`` /
  ``external_request``: always violations (raw video stays invisible,
  unrecorded, unsaved and unsent).
- ``tracking_sample``: ``confidence`` in [0, 1], ``age_ms`` freshness,
  finite ``x``/``y`` coordinates.  Only accepted while a video track is
  live after an explicit start.
- ``tracking_lost`` then ``operation_cancelled``: an unconfirmed
  operation must be cancelled before any later ``operation_committed``.
- ``alternative_operation``: keyboard / two-tap / touch completion with
  the camera off; always allowed and never needs a track.
"""
from __future__ import annotations

import math
from collections.abc import Iterable, Mapping

STOP_TRIGGERS = frozenset(
    {"explicit_stop", "hidden", "pagehide", "route_leave", "permission_revoked"}
)
FORBIDDEN = frozenset(
    {"video_displayed", "recording_started", "frame_saved", "external_request"}
)
KNOWN = STOP_TRIGGERS | FORBIDDEN | frozenset({
    "explicit_start", "permission_granted", "permission_denied",
    "track_started", "track_stopped", "tracking_sample", "tracking_lost",
    "operation_cancelled", "operation_committed", "alternative_operation",
})


def _finite_number(value: object) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def validate_trace(
    events: Iterable[Mapping[str, object]],
    *,
    min_confidence: float = 0.5,
    max_age_ms: float = 250.0,
) -> tuple[str, ...]:
    """Return violation messages; an empty tuple means the trace passes."""
    if not _finite_number(min_confidence) or not 0.0 <= float(min_confidence) <= 1.0:
        raise ValueError("min_confidence must be in [0, 1]")
    if not _finite_number(max_age_ms) or float(max_age_ms) < 0:
        raise ValueError("max_age_ms must be a non-negative number")

    violations: list[str] = []
    armed = False            # explicit_start seen, not yet stopped/denied
    granted = False
    live: dict[object, object] = {}   # track id -> media kind
    stop_pending = False     # a stop trigger fired; no new samples/commits
    late_grant = False       # permission resolved after a stop trigger
    lost_uncancelled = False

    for index, event in enumerate(events):
        kind = event.get("kind")
        where = f"event {index} ({kind!r})"
        if kind not in KNOWN:
            violations.append(f"{where}: unknown event kind")
            continue
        if kind in FORBIDDEN:
            violations.append(f"{where}: raw video must not be displayed, "
                              "recorded, saved or sent")
        elif kind == "explicit_start":
            armed, granted, stop_pending, late_grant = True, False, False, False
        elif kind == "permission_granted":
            if not armed:
                violations.append(f"{where}: permission granted without explicit start")
            granted = True
            if stop_pending:
                late_grant = True
        elif kind == "permission_denied":
            armed, granted = False, False
            if live:
                violations.append(f"{where}: tracks live after permission denied")
        elif kind in STOP_TRIGGERS:
            stop_pending = True
            if kind == "permission_revoked":
                granted = False
        elif kind == "track_started":
            track, media = event.get("track"), event.get("media", "video")
            if media != "video":
                violations.append(f"{where}: only video tracks are allowed, got {media!r}")
            if not armed or not granted:
                violations.append(f"{where}: track started without explicit start + grant")
            if stop_pending and not late_grant:
                violations.append(f"{where}: track started after a stop trigger")
            if track in live:
                violations.append(f"{where}: duplicate live track {track!r}")
            live[track] = media
        elif kind == "track_stopped":
            track = event.get("track")
            if track not in live:
                violations.append(f"{where}: stop for non-live track {track!r}")
            live.pop(track, None)
        elif kind == "tracking_sample":
            if stop_pending or late_grant:
                violations.append(f"{where}: sample accepted after stop / late grant")
            if not live:
                violations.append(f"{where}: sample without a live track")
            confidence, age = event.get("confidence"), event.get("age_ms")
            if not _finite_number(confidence) or not 0.0 <= float(confidence) <= 1.0:
                violations.append(f"{where}: confidence must be in [0, 1]")
            elif float(confidence) < float(min_confidence):
                violations.append(f"{where}: confidence below threshold")
            if not _finite_number(age) or float(age) < 0:
                violations.append(f"{where}: age_ms must be non-negative")
            elif float(age) > float(max_age_ms):
                violations.append(f"{where}: stale sample")
            if not (_finite_number(event.get("x")) and _finite_number(event.get("y"))):
                violations.append(f"{where}: coordinates must be finite numbers")
        elif kind == "tracking_lost":
            lost_uncancelled = True
        elif kind == "operation_cancelled":
            lost_uncancelled = False
        elif kind == "operation_committed":
            if lost_uncancelled:
                violations.append(f"{where}: commit after tracking loss without cancel")
            if stop_pending:
                violations.append(f"{where}: commit after a stop trigger")
        # alternative_operation: camera-off completion, always allowed.

    if live:
        violations.append(f"trace ends with live tracks: {sorted(map(repr, live))}")
    if lost_uncancelled:
        violations.append("trace ends after tracking loss without cancel")
    return tuple(violations)


def main(argv: list[str] | None = None) -> int:
    """``check TRACE.json``: judge a saved trace (list, or {"events": [...]}).

    Exit 0 = pass, 1 = violations, 2 = bad input.
    """
    import argparse
    import json
    import pathlib
    import sys

    parser = argparse.ArgumentParser(
        prog="camera_lifecycle_contract",
        description="Judge a synthetic camera/tracking lifecycle trace.")
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("check", help="validate a JSON event trace")
    check.add_argument("trace", help="JSON file: a list of events or {\"events\": [...]}")
    check.add_argument("--min-confidence", type=float, default=0.5)
    check.add_argument("--max-age-ms", type=float, default=250.0)
    args = parser.parse_args(argv)
    try:
        payload = json.loads(pathlib.Path(args.trace).read_text(encoding="utf-8"))
        events = payload["events"] if isinstance(payload, dict) else payload
        violations = validate_trace(
            events, min_confidence=args.min_confidence, max_age_ms=args.max_age_ms)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        print(f"camera_lifecycle_contract: {error}", file=sys.stderr)
        return 2
    for violation in violations:
        print(violation)
    return 1 if violations else 0


if __name__ == "__main__":
    raise SystemExit(main())
