"""Synthetic MediaStream lifecycle observation for AR common-input tests (#519).

The single canonical checker for this contract. One trace covers one
explicit start and one permission request, plus the tracking-operation
events observed during it; a trace of only ``alternative-operation``
events is a valid camera-off completion and needs no track. The caller
records the actual start/stop interactions independently of getUserMedia;
this fixture records request, resolution and track state. It does not
observe real camera behaviour, network, recording, saving or video
visibility, and a passing synthetic trace is not real-device evidence.

Tracking events (``type`` field, same trace):
``tracking-sample`` (``confidence`` in [0, 1], ``age_ms`` freshness,
finite ``x``/``y``; only while a track is live, never after a terminal
signal or a late resolution), ``tracking-lost`` then
``operation-cancelled`` before any ``operation-committed``, and
``alternative-operation`` (keyboard / two-tap / touch, camera off).
"""
from __future__ import annotations

import math

TERMINAL = frozenset({"stop", "pagehide", "hidden", "route-leave", "revoke"})
FORBIDDEN = frozenset({"network", "record", "save", "visible-video"})
TRACKING = frozenset({"tracking-sample", "tracking-lost",
                      "operation-cancelled", "operation-committed",
                      "alternative-operation"})
KNOWN = TERMINAL | FORBIDDEN | TRACKING | {
    "start", "request", "resolved", "track-live",
    "track-ended", "denied", "late-resolve"}


def _finite_number(value):
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(float(value)))


def check_media_lifecycle(events, *, min_confidence=0.5, max_age_ms=250.0):
    """Return violations for one complete request trace, not a privacy verdict.

    A successful resolution declares nonempty, unique track IDs; all must be
    observed live and ended. A late resolution must follow a terminal signal.
    A denied request needs no tracks. Missing evidence is a violation.
    Tracking samples must be confident, fresh and finite, and only while a
    track is live; a commit after tracking loss needs a cancel first.
    """
    if not _finite_number(min_confidence) or not 0.0 <= float(min_confidence) <= 1.0:
        raise ValueError("min_confidence must be in [0, 1]")
    if not _finite_number(max_age_ms) or float(max_age_ms) < 0:
        raise ValueError("max_age_ms must be a non-negative number")
    problems, expected, seen, live = [], set(), set(), set()
    started = requested = settled = terminated = late = False
    lost_uncancelled = False
    alternatives = 0
    for i, ev in enumerate(events):
        kind = ev.get("type") if isinstance(ev, dict) else None
        if not isinstance(kind, str) or kind not in KNOWN:
            problems.append(f"event {i}: unknown type {kind!r}")
            continue
        if kind in FORBIDDEN:
            problems.append(f"event {i}: forbidden {kind}")
        elif kind == "start":
            if started or requested or terminated:
                problems.append(f"event {i}: repeated or misplaced start")
            started = True
        elif kind == "request":
            if not started or requested or terminated:
                problems.append(f"event {i}: request without a fresh explicit start")
            requested = True
        elif kind in {"resolved", "late-resolve", "denied"}:
            if not requested or settled:
                problems.append(f"event {i}: resolution without pending request")
                continue
            settled = True
            if kind == "denied":
                continue
            late = kind == "late-resolve"
            if late != terminated:
                problems.append(f"event {i}: resolution does not match terminal state")
            tracks = ev.get("tracks")
            if (not isinstance(tracks, list) or not tracks or
                    not all(isinstance(t, str) and t for t in tracks) or
                    len(set(tracks)) != len(tracks)):
                problems.append(f"event {i}: invalid resolution track IDs")
                continue
            expected = set(tracks)
        elif kind == "track-live":
            track = ev.get("track")
            if not started:
                problems.append(f"event {i}: track live before explicit start")
            if terminated and not late:
                problems.append(f"event {i}: track live after terminal signal")
            if not isinstance(track, str) or track not in expected or track in seen:
                problems.append(f"event {i}: unexpected or repeated live track")
                continue
            seen.add(track)
            live.add(track)
        elif kind == "track-ended":
            track = ev.get("track")
            if not isinstance(track, str) or track not in live:
                problems.append(f"event {i}: end without observed live track")
                continue
            live.remove(track)
        elif kind in TERMINAL:
            terminated = True
        elif kind == "tracking-sample":
            if terminated or late:
                problems.append(f"event {i}: sample after terminal/late resolution")
            if not live:
                problems.append(f"event {i}: sample without a live track")
            confidence, age = ev.get("confidence"), ev.get("age_ms")
            if not _finite_number(confidence) or not 0.0 <= float(confidence) <= 1.0:
                problems.append(f"event {i}: confidence must be in [0, 1]")
            elif float(confidence) < float(min_confidence):
                problems.append(f"event {i}: confidence below threshold")
            if not _finite_number(age) or float(age) < 0:
                problems.append(f"event {i}: age_ms must be non-negative")
            elif float(age) > float(max_age_ms):
                problems.append(f"event {i}: stale sample")
            if not (_finite_number(ev.get("x")) and _finite_number(ev.get("y"))):
                problems.append(f"event {i}: coordinates must be finite numbers")
        elif kind == "tracking-lost":
            lost_uncancelled = True
        elif kind == "operation-cancelled":
            lost_uncancelled = False
        elif kind == "operation-committed":
            if lost_uncancelled:
                problems.append(f"event {i}: commit after tracking loss without cancel")
            if terminated:
                problems.append(f"event {i}: commit after a terminal signal")
        elif kind == "alternative-operation":
            alternatives += 1  # camera-off completion; never needs a track
    camera_off_only = alternatives and not (started or requested or expected)
    if not (started and requested and settled) and not camera_off_only:
        problems.append("incomplete start/request/resolution evidence")
    if seen != expected:
        problems.append("resolved tracks missing live observations")
    if expected and not terminated:
        problems.append("missing terminal signal")
    if live:
        problems.append(f"tracks never ended: {sorted(live)}")
    if lost_uncancelled:
        problems.append("trace ends after tracking loss without cancel")
    return problems


def synthetic_media_script():
    """Install a synthetic camera fixture. Use a fresh trace per request.

    Tests append independently observed start/terminal interactions to
    ``window.__btkMediaEvents``. Calling getUserMedia only records a request.
    ``window.__btkMediaDeny`` and ``__btkMediaDelayMs`` drive permission paths.
    """
    return """
(() => {
  const events = window.__btkMediaEvents = [];
  const terminal = new Set(['stop', 'pagehide', 'hidden', 'route-leave', 'revoke']);
  let seq = 0;
  const log = (type, fields = {}) => events.push({type, ...fields});
  const canvas = document.createElement('canvas');
  canvas.width = 2; canvas.height = 2;
  navigator.mediaDevices.getUserMedia = async (constraints) => {
    log('request');
    const requestIndex = events.length;
    const delay = window.__btkMediaDelayMs || 0;
    if (delay) await new Promise(r => setTimeout(r, delay));
    if (window.__btkMediaDeny) { log('denied'); throw new DOMException('denied', 'NotAllowedError'); }
    const stream = canvas.captureStream();
    const tracks = stream.getTracks().map(track => ({track, id: 'track-' + (++seq)}));
    const late = events.slice(requestIndex).some(event => terminal.has(event.type));
    log(late ? 'late-resolve' : 'resolved', {tracks: tracks.map(entry => entry.id)});
    for (const {track, id} of tracks) {
      let reported = false;
      const ended = () => {
        if (!reported && track.readyState === 'ended') {
          reported = true;
          log('track-ended', {track: id});
        }
      };
      const stop = track.stop.bind(track);
      track.stop = () => { stop(); ended(); };
      track.addEventListener('ended', ended);
      if (track.readyState === 'live') log('track-live', {track: id});
    }
    return stream;
  };
  addEventListener('pagehide', () => log('pagehide'));
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'hidden') log('hidden');
  });
})();
""".strip()


def main(argv=None):
    """No args: print the contract vocabulary.

    ``check TRACE.json``: judge a saved trace (list, or {"events": [...]});
    exit 0 = pass, 1 = violations, 2 = bad input.
    """
    import argparse
    import json
    import pathlib
    import sys

    parser = argparse.ArgumentParser(
        prog="btklib.media_lifecycle",
        description="Synthetic MediaStream lifecycle observation contract.")
    sub = parser.add_subparsers(dest="command")
    check = sub.add_parser("check", help="validate a JSON event trace")
    check.add_argument("trace", help="JSON file: a list of events or {\"events\": [...]}")
    check.add_argument("--min-confidence", type=float, default=0.5)
    check.add_argument("--max-age-ms", type=float, default=250.0)
    args = parser.parse_args(argv)
    if args.command != "check":
        print("terminal:", " ".join(sorted(TERMINAL)))
        print("forbidden:", " ".join(sorted(FORBIDDEN)))
        print("tracking:", " ".join(sorted(TRACKING)))
        return 0
    try:
        payload = json.loads(pathlib.Path(args.trace).read_text(encoding="utf-8"))
        events = payload["events"] if isinstance(payload, dict) else payload
        problems = check_media_lifecycle(
            events, min_confidence=args.min_confidence, max_age_ms=args.max_age_ms)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        print(f"media_lifecycle: {error}", file=sys.stderr)
        return 2
    for problem in problems:
        print(problem)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
