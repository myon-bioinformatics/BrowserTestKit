"""Virtual boxing / cooking observation contract (github.io #1175).

One trace records what a page observably did in the two play
applications that reuse the common object operations: a session
declaration (activity, safety notice, reduced-motion and camera /
microphone opt-in, impulse thresholds), boxing hits against an
inanimate target, and cooking operations on registered ingredients.

The checker verifies from the trace alone that the safety notice
precedes play, camera and microphone stay off without explicit
opt-in, weak contacts and hits inside the cooldown never score,
counted hits respect the impulse and swing caps (the reduced cap
under reduced motion), swing and score grow monotonically with
impulse, ingredient state only advances raw -> heating -> done
while in the pan with the heat on, and a missed toss never deletes
an ingredient. It does not judge rendering, real hands, real
cameras or real-device comfort; a passing synthetic trace is not
real-device evidence. Threshold values are declared by the session
event because they are provisional until real-device tuning.
"""
from __future__ import annotations

from collections.abc import Mapping
from itertools import groupby
from sys import float_info

VIA = frozenset({"mouse", "touch", "keyboard", "hand", "text"})
ACTIVITIES = frozenset({"boxing", "cooking"})
KNOWN = frozenset({"session", "hit", "ingredient", "cook", "error"})
COOK_ACTIONS = frozenset(
    {"grab", "toss_in", "toss_miss", "stir", "heat", "state"})
STATES = ("raw", "heating", "done")
DEFAULT_REQUIRE = ("session", "hit", "cook")


def _number(value):
    """Return a finite float for an int/float (not bool), else None."""
    if type(value) not in (int, float) or not -float_info.max <= value <= float_info.max:
        return None
    return float(value)


def check_play_ops(events, *, require=DEFAULT_REQUIRE):
    """Return violations for one play trace; missing evidence fails.

    ``require`` names evidence kinds that must appear (``hit`` for
    boxing, ``cook`` for cooking); pass ``require=()`` to judge a
    nonempty partial trace. Unknown or malformed events are
    violations, never silently skipped.
    """
    if isinstance(require, (str, bytes, bytearray, Mapping)):
        return ["require must be an iterable of evidence names"]
    try:
        require = tuple(require)
    except TypeError:
        return ["require must be an iterable of evidence names"]
    if any(not isinstance(name, str) or not name for name in require):
        return ["require must contain nonempty evidence names"]
    problems = []
    if not isinstance(events, (list, tuple)) or not events:
        return ["trace must be a nonempty list of events"]

    session = None
    seen = set()
    last_t = None
    counted = []          # (impulse, swing, score_delta) of counted hits
    last_counted_t = None
    ingredients = {}      # id -> current state
    in_pan = {}           # id -> bool, from the latest cook event

    for i, ev in enumerate(events):
        if not isinstance(ev, Mapping):
            problems.append(f"event {i}: not a mapping")
            continue
        kind = ev.get("type")
        if not isinstance(kind, str) or kind not in KNOWN:
            problems.append(f"event {i}: unknown type {kind!r}")
            continue
        if kind == "error":
            problems.append(f"event {i}: page error {ev.get('message')!r}")
            continue
        seen.add(kind)

        t = _number(ev.get("t_ms")) if "t_ms" in ev else None
        if "t_ms" in ev:
            if t is None or t < 0:
                problems.append(f"event {i}: t_ms must be finite and >= 0")
            elif last_t is not None and t < last_t:
                problems.append(f"event {i}: t_ms went backwards")
            else:
                last_t = t

        if kind == "session":
            if session is not None:
                problems.append(f"event {i}: duplicate session")
                continue
            session = ev
            activity = ev.get("activity")
            if not isinstance(activity, str) or activity not in ACTIVITIES:
                problems.append(f"event {i}: unknown activity")
            if ev.get("safety_notice") is not True:
                problems.append(
                    f"event {i}: safety notice must precede play")
            for device in ("camera", "microphone"):
                if (ev.get(device) is True
                        and ev.get("explicit_opt_in") is not True):
                    problems.append(
                        f"event {i}: {device} on without explicit opt-in")
            for field in ("min_impulse", "cooldown_ms", "max_impulse",
                          "max_swing_deg"):
                value = _number(ev.get(field))
                if value is None or value < 0:
                    problems.append(
                        f"event {i}: session {field} must be finite and >= 0")
            if ev.get("reduced_motion") is True:
                cap = _number(ev.get("reduced_swing_cap_deg"))
                full = _number(ev.get("max_swing_deg"))
                if cap is None or cap < 0:
                    problems.append(
                        f"event {i}: reduced motion needs a swing cap")
                elif full is not None and cap > full:
                    problems.append(
                        f"event {i}: reduced swing cap exceeds full cap")
            continue

        if session is None:
            problems.append(f"event {i}: {kind} before session")
            continue

        if kind == "hit":
            if session.get("activity") != "boxing":
                problems.append(f"event {i}: hit outside a boxing session")
            via = ev.get("via")
            if not isinstance(via, str) or via not in VIA:
                problems.append(f"event {i}: hit via must be a known input")
            impulse = _number(ev.get("impulse"))
            swing = _number(ev.get("swing_deg"))
            score = _number(ev.get("score_delta"))
            if impulse is None or impulse < 0:
                problems.append(f"event {i}: impulse must be finite and >= 0")
                continue
            if swing is None or swing < 0 or score is None or score < 0:
                problems.append(
                    f"event {i}: swing_deg and score_delta must be >= 0")
                continue
            cap = _number(session.get("max_swing_deg"))
            if session.get("reduced_motion") is True:
                cap = _number(session.get("reduced_swing_cap_deg"))
            if cap is not None and swing > cap:
                problems.append(f"event {i}: swing exceeds the cap")
            if ev.get("counted") is not True:
                if score != 0:
                    problems.append(
                        f"event {i}: uncounted hit must not score")
                continue
            min_impulse = _number(session.get("min_impulse"))
            if min_impulse is not None and impulse < min_impulse:
                problems.append(f"event {i}: weak contact counted")
            max_impulse = _number(session.get("max_impulse"))
            if max_impulse is not None and impulse > max_impulse:
                problems.append(f"event {i}: impulse exceeds the cap")
            cooldown = _number(session.get("cooldown_ms"))
            if cooldown is not None and cooldown > 0 and t is None:
                problems.append(f"event {i}: counted hit needs a cooldown timestamp")
            elif (cooldown is not None and t is not None
                    and last_counted_t is not None
                    and t - last_counted_t < cooldown):
                problems.append(f"event {i}: counted hit inside cooldown")
            if t is not None:
                last_counted_t = t
            counted.append((impulse, swing, score))
            continue

        if kind == "ingredient":
            oid = ev.get("id")
            if not isinstance(oid, str) or not oid:
                problems.append(f"event {i}: ingredient needs an id")
            elif oid in ingredients:
                problems.append(f"event {i}: duplicate ingredient {oid}")
            elif ev.get("state", "raw") != "raw":
                problems.append(
                    f"event {i}: ingredient must start raw")
            else:
                ingredients[oid] = "raw"
                in_pan[oid] = False
            continue

        # kind == "cook"
        if session.get("activity") != "cooking":
            problems.append(f"event {i}: cook outside a cooking session")
        oid = ev.get("id")
        action = ev.get("action")
        if action in ("delete", "remove"):
            problems.append(f"event {i}: ingredients are never deleted")
            continue
        if not isinstance(action, str) or action not in COOK_ACTIONS:
            problems.append(f"event {i}: unknown cook action {action!r}")
            continue
        if not isinstance(oid, str) or oid not in ingredients:
            problems.append(f"event {i}: cook for unknown ingredient {oid!r}")
            continue
        via = ev.get("via", "touch")
        if not isinstance(via, str) or via not in VIA:
            problems.append(f"event {i}: cook via must be a known input")
        if action == "toss_in":
            in_pan[oid] = True
        elif action == "toss_miss":
            in_pan[oid] = False
        elif "in_pan" in ev:
            in_pan[oid] = ev.get("in_pan") is True
        state = ev.get("state", ingredients[oid])
        if state not in STATES:
            problems.append(f"event {i}: unknown ingredient state")
            continue
        before = STATES.index(ingredients[oid])
        after = STATES.index(state)
        if after < before:
            problems.append(f"event {i}: ingredient state went backwards")
        elif after > before + 1:
            problems.append(f"event {i}: ingredient state skipped a stage")
        elif after > before and not (in_pan[oid]
                                     and ev.get("heat_on") is True):
            problems.append(
                f"event {i}: state advanced outside the heated pan")
        if action == "toss_miss" and state != ingredients[oid]:
            problems.append(f"event {i}: missed toss changed the state")
        ingredients[oid] = state

    # Compare every hit against both maxima of the previous impulse group.
    # Equal impulses are not ordered; sorting by swing can hide a score drop.
    previous = None
    for _, hits in groupby(sorted(counted), key=lambda hit: hit[0]):
        group = list(hits)
        if previous is not None and any(
                swing < previous[0] or score < previous[1]
                for _, swing, score in group):
            problems.append(
                "counted hits are not monotonic in impulse")
            break
        previous = (max(hit[1] for hit in group), max(hit[2] for hit in group))

    for kind in require:
        if kind not in seen:
            problems.append(f"missing required evidence: {kind}")
    return problems


def main(argv=None):
    """No args: print the contract vocabulary.

    ``check TRACE.json``: judge a saved trace (list, or {"events": [...]});
    exit 0 = pass, 1 = violations, 2 = bad input.
    """
    import argparse
    import pathlib
    import sys

    parser = argparse.ArgumentParser(
        prog="btklib.play_ops",
        description="Virtual boxing/cooking observation contract.")
    sub = parser.add_subparsers(dest="command")
    check = sub.add_parser("check", help="validate a JSON event trace")
    check.add_argument(
        "trace", help="JSON file: a list of events or {\"events\": [...]}")
    check.add_argument("--require", default=",".join(DEFAULT_REQUIRE),
                       help="comma-separated evidence kinds (empty = partial)")
    args = parser.parse_args(argv)
    if args.command != "check":
        print("via:", " ".join(sorted(VIA)))
        print("activities:", " ".join(sorted(ACTIVITIES)))
        print("events:", " ".join(sorted(KNOWN)))
        return 0
    from btklib.json_structure import parse_json

    try:
        payload = parse_json(pathlib.Path(args.trace).read_bytes())
        events = payload["events"] if isinstance(payload, dict) else payload
        require = tuple(s for s in args.require.split(",") if s)
        problems = check_play_ops(events, require=require)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        print(f"play_ops: {error}", file=sys.stderr)
        return 2
    for problem in problems:
        print(problem)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
