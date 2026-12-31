"""Synthetic MediaStream lifecycle observation for AR common-input tests (#519).

One trace covers one explicit start and one permission request. The caller
records the actual start/stop interactions independently of getUserMedia;
this fixture records request, resolution and track state. It does not observe
real camera behaviour, network, recording, saving or video visibility.
"""
from __future__ import annotations

TERMINAL = frozenset({"stop", "pagehide", "hidden", "route-leave", "revoke"})
FORBIDDEN = frozenset({"network", "record", "save", "visible-video"})
KNOWN = TERMINAL | FORBIDDEN | {"start", "request", "resolved", "track-live",
                               "track-ended", "denied", "late-resolve"}


def check_media_lifecycle(events):
    """Return violations for one complete request trace, not a privacy verdict.

    A successful resolution declares nonempty, unique track IDs; all must be
    observed live and ended. A late resolution must follow a terminal signal.
    A denied request needs no tracks. Missing evidence is a violation.
    """
    problems, expected, seen, live = [], set(), set(), set()
    started = requested = settled = terminated = late = False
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
    if not (started and requested and settled):
        problems.append("incomplete start/request/resolution evidence")
    if seen != expected:
        problems.append("resolved tracks missing live observations")
    if expected and not terminated:
        problems.append("missing terminal signal")
    if live:
        problems.append(f"tracks never ended: {sorted(live)}")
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
    """Print the lifecycle contract vocabulary (module entry point)."""
    import argparse

    argparse.ArgumentParser(
        prog="btklib.media_lifecycle",
        description="Synthetic MediaStream lifecycle observation contract.",
    ).parse_args(argv)
    print("terminal:", " ".join(sorted(TERMINAL)))
    print("forbidden:", " ".join(sorted(FORBIDDEN)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
