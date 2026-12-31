"""Synthetic MediaStream lifecycle observation for AR common-input tests (#519).

BrowserTestKit owns the generic observation contract only: a synthetic
``getUserMedia`` whose tracks are countable, and a pure checker over the
recorded event log.  Provider behaviour (what a workshop does with the
stream) stays with the provider; real-device camera behaviour is never
claimed from these synthetic events.

Contract checked by :func:`check_media_lifecycle`:

- no track goes live before an explicit ``start``;
- after any terminal signal (``stop`` / ``pagehide`` / ``hidden`` /
  ``route-leave`` / ``revoke``) every live track ends;
- a permission that resolves late, after a terminal signal, must end its
  tracks immediately (``late-resolve`` followed by ``track-ended``);
- no ``network`` / ``record`` / ``save`` / ``visible-video`` event may
  appear (raw video is neither shown, recorded, saved, nor sent).
"""
from __future__ import annotations

TERMINAL = frozenset({"stop", "pagehide", "hidden", "route-leave", "revoke"})
FORBIDDEN = frozenset({"network", "record", "save", "visible-video"})
KNOWN = TERMINAL | FORBIDDEN | {"start", "track-live", "track-ended",
                               "denied", "late-resolve"}


def check_media_lifecycle(events):
    """Return a list of violation strings; empty means the contract held.

    ``events`` is an iterable of mappings with ``type`` and, for track
    events, ``track`` (an identifier).  Unknown event types are violations
    so a provider cannot silently widen the vocabulary.
    """
    problems, live, started, terminated = [], set(), False, False
    for i, ev in enumerate(events):
        kind = ev.get("type") if isinstance(ev, dict) else None
        if kind not in KNOWN:
            problems.append(f"event {i}: unknown type {kind!r}")
            continue
        if kind in FORBIDDEN:
            problems.append(f"event {i}: forbidden {kind}")
        elif kind == "start":
            started, terminated = True, False
        elif kind == "track-live":
            if not started:
                problems.append(f"event {i}: track live before explicit start")
            if terminated:
                problems.append(f"event {i}: track live after terminal signal")
            live.add(ev.get("track"))
        elif kind == "track-ended":
            live.discard(ev.get("track"))
        elif kind == "late-resolve":
            if not terminated:
                problems.append(f"event {i}: late-resolve without terminal signal")
        elif kind in TERMINAL:
            terminated = True
            # Tracks still live at the end of the log are reported below;
            # ending them after the signal is the expected shape.
        elif kind == "denied":
            if live:
                problems.append(f"event {i}: denied while tracks live")
    if live:
        problems.append(f"tracks never ended: {sorted(map(str, live))}")
    return problems


def synthetic_media_script():
    """JS installing a countable synthetic getUserMedia (no real camera).

    Tracks come from ``canvas.captureStream()``; every lifecycle step is
    appended to ``window.__btkMediaEvents`` for :func:`check_media_lifecycle`.
    ``window.__btkMediaDeny`` / ``__btkMediaDelayMs`` let a test drive the
    denial and late-resolve paths.  Nothing is displayed, recorded, saved,
    or sent over the network.
    """
    return """
(() => {
  const events = window.__btkMediaEvents = [];
  let seq = 0;
  const log = (type, track) => events.push(track ? {type, track} : {type});
  const canvas = document.createElement('canvas');
  canvas.width = 2; canvas.height = 2;
  navigator.mediaDevices.getUserMedia = async (constraints) => {
    log('start');
    const delay = window.__btkMediaDelayMs || 0;
    if (delay) await new Promise(r => setTimeout(r, delay));
    if (window.__btkMediaDeny) { log('denied'); throw new DOMException('denied', 'NotAllowedError'); }
    const stream = canvas.captureStream();
    for (const track of stream.getTracks()) {
      const id = 'track-' + (++seq);
      track.__btkId = id;
      const stop = track.stop.bind(track);
      track.stop = () => { log('track-ended', id); stop(); };
      log('track-live', id);
    }
    return stream;
  };
  for (const name of ['pagehide']) addEventListener(name, () => log(name));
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
