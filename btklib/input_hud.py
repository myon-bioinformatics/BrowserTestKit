#!/usr/bin/env python3
"""Test-only Input & State HUD visualizer for BrowserTestKit.

Renders a high-precision, non-intrusive test HUD showing:
- Full keyboard key highlights (Tab, modifiers, shortcuts, arrows, F1-F12, Japanese IME keys)
- Mousepad position, drag vector, 3-button state, scroll wheel, cursor keyword, and touch gestures
- Test execution toast (e.g. ``✓ Ctrl+S 保存完了``), step progress, settle status, dialog state
- Scenario/environment badges (network online/offline/latency/http-error, viewport, color-scheme,
  reduced-motion, focus target, and hit-test status)

Stdlib-only; runs under ``python -S``::

    python -S -m btklib.input_hud --state state.json --format html --out hud.html
    python -S -m btklib.input_hud --state state.json --format svg --out hud.svg
    python -S -m btklib.input_hud --from-observe run.json --step-index 1 --format html --out hud.html

Exit codes: 0 OK; 2 usage or input/validation error.
"""
from __future__ import annotations

import argparse
import html
import json
import math
import re
import sys
from pathlib import Path
from typing import Any

SCHEMA = "btk-input-hud/1"

VALID_TOAST_STATUSES = ("ok", "fail", "warn", "pending")
VALID_NETWORK_MODES = ("unknown", "online", "offline", "latency", "http-error")
VALID_COLOR_SCHEMES = ("unknown", "light", "dark")
VALID_IME_MODES = ("unknown", "alnum", "hankaku", "zenkaku", "kana")
VALID_MOUSE_BUTTONS = ("left", "middle", "right")
VALID_HIT_STATUSES = ("hit", "occluded", "miss")

_KEY_ALIASES: dict[str, str] = {
    "control": "Ctrl",
    "ctrl": "Ctrl",
    "controlormeta": "Ctrl",
    "primary": "Ctrl",
    "shift": "Shift",
    "alt": "Alt",
    "option": "Alt",
    "meta": "Meta",
    "win": "Meta",
    "super": "Meta",
    "command": "Meta",
    "cmd": "Meta",
    "tab": "Tab",
    "enter": "Enter",
    "return": "Enter",
    "escape": "Esc",
    "esc": "Esc",
    " ": "Space",
    "space": "Space",
    "spacebar": "Space",
    "backspace": "BS",
    "bs": "BS",
    "delete": "Del",
    "del": "Del",
    "arrowup": "Up",
    "up": "Up",
    "arrowdown": "Down",
    "down": "Down",
    "arrowleft": "Left",
    "left": "Left",
    "arrowright": "Right",
    "right": "Right",
    "hankaku": "半角",
    "zenkaku": "半角",
    "hankakuzenkaku": "半角",
    "kanji": "半角",
    "eisu": "英数",
    "alphanumeric": "英数",
    "capslock": "英数",
    "nonconvert": "無変換",
    "muhenkan": "無変換",
    "convert": "変換",
    "henkan": "変換",
    "home": "Home",
    "end": "End",
    "pageup": "PgUp",
    "pagedown": "PgDn",
}

# Keyboard rows: (key_id, label, width_units)
KEYBOARD_ROWS: tuple[tuple[tuple[str, str, float], ...], ...] = (
    (
        ("Esc", "Esc", 1.0),
        ("F1", "F1", 1.0), ("F2", "F2", 1.0), ("F3", "F3", 1.0), ("F4", "F4", 1.0),
        ("F5", "F5", 1.0), ("F6", "F6", 1.0), ("F7", "F7", 1.0), ("F8", "F8", 1.0),
        ("F9", "F9", 1.0), ("F10", "F10", 1.0), ("F11", "F11", 1.0), ("F12", "F12", 1.0),
        ("Del", "Del", 1.2),
    ),
    (
        ("半角", "半角", 1.1),
        ("1", "1", 1.0), ("2", "2", 1.0), ("3", "3", 1.0), ("4", "4", 1.0), ("5", "5", 1.0),
        ("6", "6", 1.0), ("7", "7", 1.0), ("8", "8", 1.0), ("9", "9", 1.0), ("0", "0", 1.0),
        ("-", "-", 1.0), ("BS", "BS", 1.5),
    ),
    (
        ("Tab", "Tab", 1.4),
        ("Q", "Q", 1.0), ("W", "W", 1.0), ("E", "E", 1.0), ("R", "R", 1.0), ("T", "T", 1.0),
        ("Y", "Y", 1.0), ("U", "U", 1.0), ("I", "I", 1.0), ("O", "O", 1.0), ("P", "P", 1.0),
        ("Enter", "Enter", 1.8),
    ),
    (
        ("英数", "英数", 1.6),
        ("A", "A", 1.0), ("S", "S", 1.0), ("D", "D", 1.0), ("F", "F", 1.0), ("G", "G", 1.0),
        ("H", "H", 1.0), ("J", "J", 1.0), ("K", "K", 1.0), ("L", "L", 1.0),
        ("Home", "Home", 1.3), ("End", "End", 1.3),
    ),
    (
        ("Shift", "Shift", 1.9),
        ("Z", "Z", 1.0), ("X", "X", 1.0), ("C", "C", 1.0), ("V", "V", 1.0), ("B", "B", 1.0),
        ("N", "N", 1.0), ("M", "M", 1.0), (",", ",", 1.0), (".", ".", 1.0),
        ("Up", "↑", 1.0), ("PgUp", "PgU", 1.3),
    ),
    (
        ("Ctrl", "Ctrl", 1.4),
        ("Meta", "◆", 1.1),
        ("Alt", "Alt", 1.1),
        ("無変換", "無変換", 1.4),
        ("Space", "Space", 3.3),
        ("変換", "変換", 1.3),
        ("Left", "←", 1.0),
        ("Down", "↓", 1.0),
        ("Right", "→", 1.0),
        ("PgDn", "PgD", 1.0),
    ),
)


def _is_finite_number(value: Any) -> bool:
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False  # JSON integers can exceed the finite float range.


def normalize_key(key: str) -> str:
    """Normalize a Playwright/DOM/BTK key name to a canonical HUD key ID."""
    if not isinstance(key, str) or not key:
        raise ValueError(f"key must be a non-empty string: {key!r}")
    stripped = key.strip()
    if not stripped and key != " ":
        raise ValueError(f"key must not be whitespace-only: {key!r}")
    if key == " ":
        return "Space"
    low = stripped.lower()
    if low in _KEY_ALIASES:
        return _KEY_ALIASES[low]
    if re.fullmatch(r"f([1-9]|1[0-2])", low):
        return low.upper()
    if re.fullmatch(r"key([a-z])", low):
        return low[3].upper()
    if re.fullmatch(r"digit([0-9])", low):
        return low[5]
    if len(stripped) == 1:
        if stripped.isalpha():
            return stripped.upper()
        return stripped
    return stripped


def parse_shortcut(shortcut: str) -> list[str]:
    """Parse a shortcut expression like 'Ctrl+S' or 'ControlOrMeta+Shift+Z'."""
    if not isinstance(shortcut, str) or not shortcut.strip():
        raise ValueError(f"shortcut must be a non-empty string: {shortcut!r}")
    parts = [part for part in shortcut.split("+") if part != ""]
    if not parts:
        raise ValueError(f"invalid shortcut: {shortcut!r}")
    seen: list[str] = []
    for part in parts:
        norm = normalize_key(part)
        if norm not in seen:
            seen.append(norm)
    return seen


def default_state() -> dict[str, Any]:
    """Return a clean baseline btk-input-hud/1 state dictionary."""
    return {
        "schema": SCHEMA,
        "test_only": True,
        "keys": [],
        "shortcut": None,
        "ime": {"mode": "unknown", "composing": False, "text": ""},
        "mouse": {
            "x": 0.0,
            "y": 0.0,
            "norm_x": 0.5,
            "norm_y": 0.5,
            "buttons": [],
            "wheel_dx": 0.0,
            "wheel_dy": 0.0,
            "dragging": False,
            "drag_from": None,
            "move_from": None,
            "cursor": "unknown",
        },
        "touch": {"active": False, "gesture": None, "points": []},
        "focus": {"selector": None, "role": None, "tag": None, "name": None, "frame": None},
        "nav": {"url": None, "can_back": False, "can_forward": False, "viewport": "unknown"},
        "toast": {"status": "pending", "label": "待機中", "detail": ""},
        "scenario": {
            "network": "unknown",
            "latency_ms": 0,
            "http_status": None,
            "color_scheme": "unknown",
            "reduced_motion": None,
            "locale": None,
        },
        "hit_test": {"status": None, "target": None, "actual": None},
        "step": {"index": 0, "total": 0, "action": None, "settle_quiet": None, "dialog": None},
    }


def validate_state(raw: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalize a btk-input-hud/1 state payload."""
    if not isinstance(raw, dict):
        raise ValueError("HUD state must be a JSON object")
    schema = raw.get("schema", SCHEMA)
    if schema != SCHEMA:
        raise ValueError(f"unsupported HUD schema: {schema!r}")

    state = default_state()
    if "test_only" in raw:
        if not isinstance(raw["test_only"], bool):
            raise ValueError("test_only must be a boolean")
        state["test_only"] = raw["test_only"]

    if "shortcut" in raw and raw["shortcut"] is not None:
        if not isinstance(raw["shortcut"], str) or not raw["shortcut"].strip():
            raise ValueError("shortcut must be a non-empty string or null")
        state["shortcut"] = raw["shortcut"].strip()

    keys_in = raw.get("keys", [])
    if not isinstance(keys_in, list):
        raise ValueError("keys must be a list of key names")
    norm_keys: list[str] = []
    for k in keys_in:
        nk = normalize_key(k)
        if nk not in norm_keys:
            norm_keys.append(nk)
    if state["shortcut"]:
        for sk in parse_shortcut(state["shortcut"]):
            if sk not in norm_keys:
                norm_keys.append(sk)
    state["keys"] = norm_keys

    if "ime" in raw and raw["ime"] is not None:
        ime = raw["ime"]
        if not isinstance(ime, dict):
            raise ValueError("ime must be an object")
        mode = ime.get("mode", "unknown")
        if mode not in VALID_IME_MODES:
            raise ValueError(f"ime.mode must be one of {VALID_IME_MODES}: {mode!r}")
        composing = ime.get("composing", False)
        if not isinstance(composing, bool):
            raise ValueError("ime.composing must be a boolean")
        text = ime.get("text", "")
        if not isinstance(text, str):
            raise ValueError("ime.text must be a string")
        state["ime"] = {"mode": mode, "composing": composing, "text": text}

    if "mouse" in raw and raw["mouse"] is not None:
        m = raw["mouse"]
        if not isinstance(m, dict):
            raise ValueError("mouse must be an object")
        try:
            x = float(m.get("x", 0.0))
            y = float(m.get("y", 0.0))
            norm_x = float(m.get("norm_x", 0.5))
            norm_y = float(m.get("norm_y", 0.5))
            wheel_dx = float(m.get("wheel_dx", 0.0))
            wheel_dy = float(m.get("wheel_dy", 0.0))
        except (TypeError, OverflowError) as exc:
            raise ValueError("mouse coordinates and wheel offsets must be finite numbers") from exc
        for fname, val in (("x", x), ("y", y), ("norm_x", norm_x), ("norm_y", norm_y),
                           ("wheel_dx", wheel_dx), ("wheel_dy", wheel_dy)):
            if not _is_finite_number(val):
                raise ValueError(f"mouse.{fname} must be finite")
        if not (0.0 <= norm_x <= 1.0 and 0.0 <= norm_y <= 1.0):
            raise ValueError("mouse.norm_x and mouse.norm_y must be in [0, 1]")
        buttons = m.get("buttons", [])
        if not isinstance(buttons, list) or any(b not in VALID_MOUSE_BUTTONS for b in buttons):
            raise ValueError(f"mouse.buttons must contain only {VALID_MOUSE_BUTTONS}")
        dragging = m.get("dragging", False)
        if not isinstance(dragging, bool):
            raise ValueError("mouse.dragging must be a boolean")
        def origin(key):
            point = m.get(key)
            if point is None:
                return None
            if (not isinstance(point, (list, tuple)) or len(point) != 2
                    or not all(_is_finite_number(v) and 0 <= v <= 1 for v in point)):
                raise ValueError(f"mouse.{key} must be [norm_x, norm_y] in [0, 1] or null")
            return list(map(float, point))

        cursor = m.get("cursor", "unknown")
        if not isinstance(cursor, str) or not re.fullmatch(r"[a-z][a-z-]{0,24}", cursor):
            raise ValueError(f"mouse.cursor must be a CSS cursor keyword: {cursor!r}")
        state["mouse"] = {
            "x": x,
            "y": y,
            "norm_x": norm_x,
            "norm_y": norm_y,
            "buttons": list(dict.fromkeys(buttons)),
            "wheel_dx": wheel_dx,
            "wheel_dy": wheel_dy,
            "dragging": dragging,
            "drag_from": origin("drag_from"),
            "move_from": origin("move_from"),
            "cursor": cursor,
        }

    if "touch" in raw and raw["touch"] is not None:
        t = raw["touch"]
        if not isinstance(t, dict):
            raise ValueError("touch must be an object")
        active = t.get("active", False)
        if not isinstance(active, bool):
            raise ValueError("touch.active must be a boolean")
        gesture = t.get("gesture")
        if gesture is not None and not isinstance(gesture, str):
            raise ValueError("touch.gesture must be a string or null")
        pts = t.get("points", [])
        if not isinstance(pts, list):
            raise ValueError("touch.points must be a list")
        clean_pts = []
        for idx, pt in enumerate(pts):
            if not isinstance(pt, dict):
                raise ValueError("each touch point must be an object")
            try:
                px = float(pt.get("norm_x", 0.5))
                py = float(pt.get("norm_y", 0.5))
                point_id = int(pt.get("id", idx))
            except (TypeError, OverflowError) as exc:
                raise ValueError("touch point coordinates and id must be numeric") from exc
            if not (_is_finite_number(px) and _is_finite_number(py) and 0.0 <= px <= 1.0 and 0.0 <= py <= 1.0):
                raise ValueError("touch point norm_x/norm_y must be in [0, 1]")
            clean_pts.append({"id": point_id, "norm_x": px, "norm_y": py})
        state["touch"] = {"active": active, "gesture": gesture, "points": clean_pts}

    if "focus" in raw and raw["focus"] is not None:
        f = raw["focus"]
        if not isinstance(f, dict):
            raise ValueError("focus must be an object")
        state["focus"] = {
            "selector": f.get("selector"),
            "role": f.get("role"),
            "tag": f.get("tag"),
            "name": f.get("name"),
            "frame": f.get("frame"),
        }

    if "nav" in raw and raw["nav"] is not None:
        n = raw["nav"]
        if not isinstance(n, dict):
            raise ValueError("nav must be an object")
        can_back = n.get("can_back", False)
        can_forward = n.get("can_forward", False)
        if not isinstance(can_back, bool) or not isinstance(can_forward, bool):
            raise ValueError("nav.can_back and nav.can_forward must be booleans")
        state["nav"] = {
            "url": n.get("url"),
            "can_back": can_back,
            "can_forward": can_forward,
            "viewport": n.get("viewport", "unknown"),
        }

    if "toast" in raw and raw["toast"] is not None:
        toast = raw["toast"]
        if not isinstance(toast, dict):
            raise ValueError("toast must be an object")
        status = toast.get("status", "pending")
        if status not in VALID_TOAST_STATUSES:
            raise ValueError(f"toast.status must be one of {VALID_TOAST_STATUSES}: {status!r}")
        label = toast.get("label", "")
        detail = toast.get("detail", "")
        if not isinstance(label, str) or not isinstance(detail, str):
            raise ValueError("toast.label and toast.detail must be strings")
        state["toast"] = {"status": status, "label": label, "detail": detail}

    if "scenario" in raw and raw["scenario"] is not None:
        sc = raw["scenario"]
        if not isinstance(sc, dict):
            raise ValueError("scenario must be an object")
        network = sc.get("network", "unknown")
        if network not in VALID_NETWORK_MODES:
            raise ValueError(f"scenario.network must be one of {VALID_NETWORK_MODES}: {network!r}")
        latency_ms = sc.get("latency_ms", 0)
        if type(latency_ms) is not int or latency_ms < 0:
            raise ValueError("scenario.latency_ms must be a non-negative integer")
        http_status = sc.get("http_status")
        if http_status is not None and (type(http_status) is not int or http_status < 100 or http_status > 599):
            raise ValueError("scenario.http_status must be an HTTP status code or null")
        color_scheme = sc.get("color_scheme", "unknown")
        if color_scheme not in VALID_COLOR_SCHEMES:
            raise ValueError(f"scenario.color_scheme must be one of {VALID_COLOR_SCHEMES}")
        reduced_motion = sc.get("reduced_motion")
        if reduced_motion is not None and not isinstance(reduced_motion, bool):
            raise ValueError("scenario.reduced_motion must be a boolean or null")
        locale = sc.get("locale")
        if locale is not None and not isinstance(locale, str):
            raise ValueError("scenario.locale must be a string or null")
        state["scenario"] = {
            "network": network,
            "latency_ms": latency_ms,
            "http_status": http_status,
            "color_scheme": color_scheme,
            "reduced_motion": reduced_motion,
            "locale": locale,
        }

    if "hit_test" in raw and raw["hit_test"] is not None:
        ht = raw["hit_test"]
        if not isinstance(ht, dict):
            raise ValueError("hit_test must be an object")
        ht_status = ht.get("status")
        if ht_status is not None and ht_status not in VALID_HIT_STATUSES:
            raise ValueError(f"hit_test.status must be one of {VALID_HIT_STATUSES} or null")
        state["hit_test"] = {
            "status": ht_status,
            "target": ht.get("target"),
            "actual": ht.get("actual"),
        }

    if "step" in raw and raw["step"] is not None:
        st = raw["step"]
        if not isinstance(st, dict):
            raise ValueError("step must be an object")
        index = st.get("index", 0)
        total = st.get("total", 0)
        if type(index) is not int or index < 0 or type(total) is not int or total < 0:
            raise ValueError("step.index and step.total must be non-negative integers")
        settle_quiet = st.get("settle_quiet")
        if settle_quiet is not None and not isinstance(settle_quiet, bool):
            raise ValueError("step.settle_quiet must be a boolean or null")
        state["step"] = {
            "index": index,
            "total": total,
            "action": st.get("action"),
            "settle_quiet": settle_quiet,
            "dialog": st.get("dialog"),
        }

    return state


def state_from_observe_step(step_entry: dict[str, Any], *, index: int = 1, total: int = 1,
                            after: dict[str, Any] | None = None) -> dict[str, Any]:
    """Project a native publish_step record, not an action plan or inferred UI state."""
    if not isinstance(step_entry, dict):
        raise ValueError("observe step entry must be a dict")
    action = step_entry.get("action")
    if not isinstance(action, str) or not action:
        raise ValueError("observe step action must be a non-empty string")
    state = default_state()
    state["step"].update(index=index, total=total, action=action)
    url = step_entry.get("url_after")
    if isinstance(url, str):
        state["nav"]["url"] = url
    if isinstance(after, dict) and after.get("schema") == "btk-page-observe/1":
        environment = after.get("environment") or {}
        vp = environment.get("viewport")
        if isinstance(vp, dict) and vp.get("width") and vp.get("height"):
            state["nav"]["viewport"] = f"{vp['width']}x{vp['height']}"
        dialogs = (after.get("sections") or {}).get("dialogs", {})
        items = dialogs.get("items") if isinstance(dialogs, dict) else None
        if isinstance(items, list) and items and isinstance(items[-1], dict):
            state["step"]["dialog"] = items[-1].get("type")
    status = step_entry.get("status")
    quiet = step_entry.get("quiet")
    if isinstance(quiet, bool):
        state["step"]["settle_quiet"] = quiet
    if status == "done":
        # These are executed key actions, not measured held-key state.
        key = step_entry.get("key")
        if action in ("press", "shortcut") and isinstance(key, str) and key:
            if action == "shortcut" or "+" in key:
                state["shortcut"] = key
                state["keys"] = parse_shortcut(key)
            else:
                state["keys"] = [normalize_key(key)]
        toast_status = "warn" if quiet is False else "ok"
        label = f"{action} (settle timeout)" if quiet is False else action
    elif status == "unsupported":
        toast_status, label = "warn", f"{action} (unsupported)"
    elif status == "error":
        toast_status, label = "fail", action
    else:
        toast_status, label = "pending", f"{action} (unobserved)"
    reason = step_entry.get("reason") or step_entry.get("unsupported_reason")
    state["toast"] = {"status": toast_status, "label": label,
                      "detail": reason if isinstance(reason, str) else ""}
    return validate_state(state)


def states_from_observe_run(run_doc: dict[str, Any]) -> list[dict[str, Any]]:
    """Convert native step records and their already-captured snapshots, in order."""
    if (not isinstance(run_doc, dict) or run_doc.get("schema") != "btk-page-observe-run/1"
            or not isinstance(run_doc.get("steps"), list)):
        raise ValueError("expected a btk-page-observe-run/1 document with steps")
    steps = run_doc["steps"]
    observations = run_doc.get("observations", [])
    if not isinstance(observations, list):
        raise ValueError("observe run observations must be a list")
    return [state_from_observe_step(step, index=i, total=len(steps),
                                    after=observations[i] if i < len(observations) else None)
            for i, step in enumerate(steps, 1)]


def cursor_keyword(cursor: Any) -> str:
    """Retain only the CSS fallback keyword, never a cursor image URL."""
    keyword = cursor.rsplit(",", 1)[-1].strip() if isinstance(cursor, str) else ""
    return keyword if re.fullmatch(r"[a-z][a-z-]{0,19}", keyword) else "unknown"


def pointer_event(action: str, events: list[dict]) -> dict | None:
    """Match a move, mouse click or touch release to the observed input in order."""
    if (action not in ("hover", "click", "tap") or not isinstance(events, list)
            or not all(isinstance(event, dict) for event in events)):
        return None
    expected = {"hover": "pointermove", "click": "click", "tap": "pointerup"}[action]
    i = next((i for i in reversed(range(len(events))) if events[i].get("event") == expected), None)
    if i is None:
        return None
    event = events[i]
    source = event if action == "hover" else next(
        (e for e in reversed(events[:i]) if e.get("event") == "pointerdown"), {})
    # Passive hover and completed click/tap require no pressed buttons.
    # A pointermove during a drag is not evidence of a passive hover.
    if type(event.get("buttons")) is not int or event["buttons"] != 0:
        return None
    if action != "hover" and (type(source.get("buttons")) is not int or source["buttons"] != 1):
        return None
    # WebKit emits a separate compatibility mouse click after a real touch.
    # Use the matched touch release, never that click, for the tap marker.
    if action == "tap":
        if (source.get("input") != "touch" or event.get("input") != "touch"
                or type(source.get("pointer_id")) is not int or type(event.get("pointer_id")) is not int
                or source["pointer_id"] != event["pointer_id"] or event.get("same_target") is not True
                or source.get("target") != event.get("target")):
            return None
    # Older engines may expose a click as MouseEvent without pointerType.
    elif source.get("input") != "mouse" or event.get("input") not in (None, "mouse"):
        return None
    position = event.get("position")
    client = event.get("client")
    if (all(isinstance(e.get("target"), str) and e["target"].strip() for e in (source, event))
            and isinstance(client, dict) and all(_is_finite_number(client.get(k)) for k in ("x", "y"))
            and isinstance(position, dict)
            and all(_is_finite_number(position.get(k)) and 0 <= position[k] < 1 for k in ("x", "y"))):
        # Bind both coordinate representations to the browser's measured viewport.
        viewport = event.get("viewport")
        if (not isinstance(viewport, dict)
                or not all(_is_finite_number(viewport.get(k)) for k in ("x", "y", "width", "height"))
                or viewport["width"] <= 0 or viewport["height"] <= 0):
            return None
        for axis, size in (("x", "width"), ("y", "height")):
            actual = (float(client[axis]) - float(viewport[axis])) / float(viewport[size])
            if not (0 <= actual < 1 and math.isclose(actual, position[axis], rel_tol=0, abs_tol=1e-12)):
                return None
        return event
    return None


def state_from_gif_step(
    step: dict[str, Any],
    *,
    index: int = 1,
    total: int = 1,
    note: str = "",
    ok: bool | None = None,
    pointer_record: dict[str, Any] | None = None,
    previous_pointer: dict[str, Any] | None = None,
    layout_check: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Project completed actions and their browser receipts. A plan alone is pending."""
    if not isinstance(step, dict):
        raise ValueError("gif step must be a dict")
    state = default_state()
    action = next(iter(step), "wait")
    state["step"].update(index=max(0, int(index)), total=max(0, int(total)), action=action)

    # Key highlights describe a completed press. fill, select and window.scrollTo
    # provide no evidence of an IME, pressed mouse button or wheel event.
    if action == "press" and ok is True:
        key = step["press"]
        if "+" in key and key != "+":
            state["shortcut"] = key
        else:
            state["keys"] = [normalize_key(key)]
    elif action == "pointer":
        pointer = step["pointer"]
        gesture = pointer.get("action") if isinstance(pointer, dict) else None
        selector = pointer.get("selector") if isinstance(pointer, dict) else None
        record = pointer_record if isinstance(pointer_record, dict) else {}
        if ok is True:
            event = None
            if (record.get("status") == "observed" and record.get("action") == gesture
                    and isinstance(selector, str) and selector.strip()
                    and record.get("selector") == selector):
                event = pointer_event(gesture, record.get("events", []))
            if event is None:
                ok = None
            else:
                x, y = event["position"]["x"], event["position"]["y"]
                if gesture == "tap":
                    state["touch"].update(active=True, gesture=gesture,
                                          points=[{"id": event["pointer_id"], "norm_x": x, "norm_y": y}])
                else:
                    previous = previous_pointer if isinstance(previous_pointer, dict) else {}
                    if (previous.get("status") == "observed" and previous.get("action") in ("hover", "click")
                            and isinstance(previous.get("selector"), str) and previous["selector"].strip()):
                        prior = pointer_event(previous["action"], previous.get("events", []))
                        if (prior and event.get("viewport") and prior.get("viewport") == event["viewport"]
                                and prior["position"] != event["position"]):
                            state["mouse"]["move_from"] = [prior["position"][k] for k in ("x", "y")]
                    client = event["client"]
                    state["mouse"].update(x=client["x"], y=client["y"], norm_x=x, norm_y=y,
                                          cursor=cursor_keyword(event.get("cursor")),
                                          buttons=[name for bit, name in ((1, "left"), (2, "right"), (4, "middle"))
                                                   if event["buttons"] & bit])
                state["hit_test"].update(status="hit", target=record["selector"], actual=event.get("target"))
    elif action == "layout" and isinstance(layout_check, dict):
        # A timeout, overlap or failed annotation is not evidence of occlusion.
        layout = step["layout"]
        if not (isinstance(layout, dict) and layout.get("flutter_semantics")):
            if layout_check.get("occlusions"):
                state["hit_test"]["status"] = "occluded"
            elif (layout_check.get("ok") is True and layout_check.get("complete") is True
                  and layout_check.get("targets") and layout_check.get("frames")):
                state["hit_test"]["status"] = "hit"

    status = "ok" if ok is True else "fail" if ok is False else "pending"
    state["toast"] = {"status": status, "label": (note or action)[:60], "detail": ""}
    return validate_state(state)


def _toast_badge(toast: dict[str, Any]) -> tuple[str, str, str]:
    icons = {"ok": "✓", "fail": "✗", "warn": "⚠", "pending": "⏳"}
    colors = {"ok": "#1e7e34", "fail": "#c62828", "warn": "#b26a00", "pending": "#455a64"}
    st = toast["status"]
    return icons[st], colors[st], toast["label"]


def render_hud_svg(state: dict[str, Any], *, width: int = 780, height: int = 270) -> str:
    """Render a self-contained SVG visualization of the validated HUD state."""
    state = validate_state(state)
    esc = html.escape
    pressed = set(state["keys"])
    mouse = state["mouse"]
    touch = state["touch"]
    sc = state["scenario"]
    ht = state["hit_test"]
    st = state["step"]
    ime = state["ime"]
    toast_icon, toast_color, toast_label = _toast_badge(state["toast"])

    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'width="{width}" height="{height}" data-btk-hud="1" '
        f'style="max-width:100%;height:auto;font-family: ui-sans-serif, system-ui, -apple-system, sans-serif;">',
        f'<rect x="1" y="1" width="{width - 2}" height="{height - 2}" rx="12" '
        f'fill="#1c1f24" stroke="#3a404a" stroke-width="2"/>',
    ]

    # Top status bar
    parts.append('<rect x="10" y="8" width="760" height="32" rx="6" fill="#262b33"/>')
    step_txt = f"Step {st['index']}/{st['total']}" if st["total"] else "HUD"
    parts.append(
        f'<text x="20" y="29" fill="#d0d7de" font-size="12" font-weight="700">{esc(step_txt)}</text>'
    )

    # Environment pills
    net_color = {"online": "#1e7e34", "unknown": "#455a64"}.get(sc["network"], "#c62828")
    net_label = sc["network"].upper()
    if sc["network"] == "latency" and sc["latency_ms"]:
        net_label = f"LATENCY {sc['latency_ms']}ms"
    elif sc["network"] == "http-error" and sc["http_status"]:
        net_label = f"HTTP {sc['http_status']}"
    parts.append(f'<rect x="100" y="13" width="110" height="22" rx="4" fill="{net_color}"/>')
    parts.append(
        f'<text x="155" y="28" text-anchor="middle" fill="#ffffff" font-size="11" font-weight="700">'
        f'{esc(net_label)}</text>'
    )

    vp_txt = state["nav"]["viewport"] or "unknown"
    theme_txt = f"{vp_txt} · {sc['color_scheme']}"
    if sc["reduced_motion"]:
        theme_txt += " · reduced"
    parts.append(
        f'<text x="224" y="28" fill="#9da7b3" font-size="11">{esc(theme_txt)}</text>'
    )

    if ht["status"]:
        ht_colors = {"hit": "#1e7e34", "occluded": "#c62828", "miss": "#b26a00"}
        parts.append(f'<rect x="440" y="13" width="90" height="22" rx="4" fill="{ht_colors[ht["status"]]}"/>')
        parts.append(
            f'<text x="485" y="28" text-anchor="middle" fill="#ffffff" font-size="11" font-weight="700">'
            f'HIT: {esc(ht["status"].upper())}</text>'
        )

    # Toast badge on top-right
    parts.append(f'<rect x="542" y="12" width="220" height="24" rx="5" fill="{toast_color}"/>')
    parts.append(
        f'<text x="652" y="28" text-anchor="middle" fill="#ffffff" font-size="11" font-weight="700">'
        f'{esc(toast_icon + " " + (toast_label or "Ready"))}</text>'
    )

    # Keyboard panel (left)
    kb_x, kb_y = 14, 48
    parts.append(f'<rect x="{kb_x}" y="{kb_y}" width="510" height="184" rx="8" fill="#d9d4c7" stroke="#8b8577"/>')
    row_h = 26
    unit_w = 32.0
    gap = 3.0
    for r_idx, row in enumerate(KEYBOARD_ROWS):
        cur_x = kb_x + 8.0
        cur_y = kb_y + 8.0 + r_idx * (row_h + gap)
        for key_id, label, units in row:
            kw = units * unit_w
            is_active = key_id in pressed
            fill = "#f7c948" if is_active else "#f8f7f3"
            stroke = "#b27600" if is_active else "#a7a093"
            txt_fill = "#1f1a0a" if is_active else "#2b2b2b"
            parts.append(
                f'<rect x="{cur_x:.1f}" y="{cur_y:.1f}" width="{kw:.1f}" height="{row_h}" rx="4" '
                f'fill="{fill}" stroke="{stroke}" stroke-width="1.2" '
                f'data-key="{esc(key_id)}" data-pressed="{"true" if is_active else "false"}"/>'
            )
            parts.append(
                f'<text x="{cur_x + kw / 2:.1f}" y="{cur_y + 17:.1f}" text-anchor="middle" '
                f'fill="{txt_fill}" font-size="10.5" font-weight="{"700" if is_active else "500"}">'
                f'{esc(label)}</text>'
            )
            cur_x += kw + gap

    # Mousepad & Mouse panel (right)
    pad_x, pad_y, pad_w, pad_h = 538, 48, 228, 184
    parts.append(f'<rect x="{pad_x}" y="{pad_y}" width="{pad_w}" height="{pad_h}" rx="8" fill="#1e537d" stroke="#133a59"/>')

    # Cursor point & drag trail on pad
    cx = pad_x + 14 + mouse["norm_x"] * (pad_w - 28)
    cy = pad_y + 14 + mouse["norm_y"] * (pad_h - 28)
    # Mouse body centered around (pad_x + 114, pad_y + 92) or at cursor dot
    mx, my = pad_x + pad_w / 2, pad_y + pad_h / 2
    left_fill = "#f7c948" if "left" in mouse["buttons"] else "#eceae2"
    mid_fill = "#f7c948" if "middle" in mouse["buttons"] else "#c4c0b6"
    right_fill = "#f7c948" if "right" in mouse["buttons"] else "#eceae2"
    parts.append(f'<rect x="{mx - 26:.1f}" y="{my - 42:.1f}" width="52" height="84" rx="24" fill="#e2dfd5" stroke="#6d695f" stroke-width="1.5"/>')
    parts.append(f'<path d="M{mx - 24:.1f} {my - 10:.1f} L{mx - 24:.1f} {my - 22:.1f} Q{mx - 24:.1f} {my - 40:.1f} {mx - 4:.1f} {my - 40:.1f} L{mx - 4:.1f} {my - 10:.1f} Z" fill="{left_fill}" stroke="#6d695f"/>')
    parts.append(f'<path d="M{mx + 4:.1f} {my - 10:.1f} L{mx + 4:.1f} {my - 40:.1f} Q{mx + 24:.1f} {my - 40:.1f} {mx + 24:.1f} {my - 22:.1f} L{mx + 24:.1f} {my - 10:.1f} Z" fill="{right_fill}" stroke="#6d695f"/>')
    parts.append(f'<rect x="{mx - 4:.1f}" y="{my - 36:.1f}" width="8" height="22" rx="3" fill="{mid_fill}" stroke="#6d695f"/>')

    if mouse["wheel_dy"] != 0:
        w_arrow = "↓" if mouse["wheel_dy"] > 0 else "↑"
        parts.append(f'<text x="{mx:.1f}" y="{my + 16:.1f}" text-anchor="middle" fill="#1c1f24" font-size="14" font-weight="700">{w_arrow}</text>')

    start = mouse["drag_from"] if mouse["dragging"] else mouse["move_from"]
    if start and (mouse["dragging"] or mouse["cursor"] != "unknown"):
        color = "#ffd54f" if mouse["dragging"] else "#80deea"
        fx = pad_x + 14 + start[0] * (pad_w - 28)
        fy = pad_y + 14 + start[1] * (pad_h - 28)
        parts.append(
            f'<line x1="{fx:.1f}" y1="{fy:.1f}" x2="{cx:.1f}" y2="{cy:.1f}" '
            f'stroke="{color}" stroke-width="2.5" stroke-dasharray="4 3"/>'
        )
        parts.append(f'<circle cx="{fx:.1f}" cy="{fy:.1f}" r="4" fill="{color}" opacity="0.7"/>')

    # Cursor coordinate dot
    if mouse["cursor"] != "unknown":
        parts.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="5" fill="#ff5252" stroke="#ffffff" stroke-width="1.5"/>')

    # Touch points if active
    if touch["active"]:
        for pt in touch["points"]:
            tx = pad_x + 14 + pt["norm_x"] * (pad_w - 28)
            ty = pad_y + 14 + pt["norm_y"] * (pad_h - 28)
            parts.append(f'<circle cx="{tx:.1f}" cy="{ty:.1f}" r="9" fill="none" stroke="#80deea" stroke-width="2"/>')
        if touch["gesture"]:
            parts.append(
                f'<text x="{pad_x + 10}" y="{pad_y + pad_h - 10}" fill="#80deea" font-size="11" font-weight="700">'
                f'TOUCH: {esc(touch["gesture"])}</text>'
            )

    parts.append(
        f'<text x="{pad_x + pad_w - 10}" y="{pad_y + pad_h - 10}" text-anchor="end" fill="#cfe8ff" font-size="10.5">'
        f'cursor: {esc(mouse["cursor"])}</text>'
    )

    # Bottom info strip (Focus, IME, Dialog, Settle)
    focus_str = state["focus"]["selector"] or state["focus"]["role"] or "none"
    ime_str = f"IME:{ime['mode']}" + (f" [{ime['text']}]" if ime["composing"] else "")
    extra_bits = [f"Focus: {focus_str}", ime_str]
    if st["dialog"]:
        extra_bits.append(f"Dialog: {st['dialog']}")
    if st["settle_quiet"] is not None:
        extra_bits.append("Settle: quiet" if st["settle_quiet"] else "Settle: timeout")
    parts.append(
        f'<text x="16" y="{height - 14}" fill="#9da7b3" font-size="11">{esc("  |  ".join(extra_bits))}</text>'
    )
    parts.append("</svg>")
    return "\n".join(parts)


def render_hud_html(state: dict[str, Any], *, standalone: bool = True) -> str:
    """Render a standalone HTML document (or fragment) containing the test HUD."""
    validated = validate_state(state)
    svg = render_hud_svg(validated)
    if not standalone:
        return f'<div class="btk-input-hud" data-btk-hud-root="1">{svg}</div>'
    # A script data block is still parsed as HTML; keep JSON text inert.
    payload = json.dumps(validated, ensure_ascii=False).replace("<", "\\u003c")
    return (
        "<!DOCTYPE html>\n"
        '<html lang="ja">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        "<title>BrowserTestKit Input HUD (Test Only)</title>\n"
        "<style>"
        "body{margin:0;padding:16px;background:#111317;color:#e6edf3;font-family:system-ui,sans-serif;display:flex;flex-direction:column;align-items:center;gap:12px}"
        ".btk-input-hud{max-width:100%;overflow-x:auto}"
        "</style>\n</head>\n<body>\n"
        f'<div class="btk-input-hud" data-btk-hud-root="1">{svg}</div>\n'
        f'<script type="application/json" id="btk-hud-state">{payload}</script>\n'
        "</body>\n</html>\n"
    )


def mount_observed_hud(page, state: dict[str, Any]) -> None:
    """Show the active element after input without collecting field values or labels."""
    facts = page.evaluate("""() => {
        let el = document.activeElement;
        while (el?.shadowRoot?.activeElement) el = el.shadowRoot.activeElement;
        return {
            focus: !el || el === document.body || el === document.documentElement ? null : el.localName,
            viewport: innerWidth + "x" + innerHeight,
            scenario: {
                color_scheme: matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light",
                reduced_motion: matchMedia("(prefers-reduced-motion: reduce)").matches,
                locale: navigator.language
            }
        };
    }""")
    page.evaluate(hud_mount_js({**state, "focus": {"selector": facts["focus"]},
                                "nav": {**state["nav"], "viewport": facts["viewport"]},
                                "scenario": {**state["scenario"], **facts["scenario"]}}))


def hud_mount_js(state: dict[str, Any] | None = None) -> str:
    """Return a Playwright-safe JS snippet that mounts a pointer-events:none test HUD."""
    validated = validate_state(state or default_state())
    svg_json = json.dumps(render_hud_svg(validated), ensure_ascii=False)
    return (
        "(() => {"
        "  let host = document.querySelector('[data-btk-hud-host]');"
        "  if (!host) {"
        "    host = document.createElement('div');"
        "    host.setAttribute('data-btk-hud-host', '1');"
        "    Object.assign(host.style, {"
        "      position: 'fixed', right: '12px', bottom: '12px', zIndex: '2147483645',"
        "      pointerEvents: 'none', maxWidth: 'min(780px, 95vw)', opacity: '0.95'"
        "    });"
        "    (document.body || document.documentElement).appendChild(host);"
        "  }"
        f"  host.innerHTML = {svg_json};"
        "  return true;"
        "})()"
    )


def hud_unmount_js() -> str:
    """Return a JS snippet that cleanly removes the test HUD from the page."""
    return "(() => { const h = document.querySelector('[data-btk-hud-host]'); if (h) h.remove(); return Boolean(h); })()"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="BrowserTestKit test-only Input & State HUD")
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--state", type=Path, help="Path to a btk-input-hud/1 JSON file")
    src.add_argument("--from-observe", type=Path, help="Path to a btk-page-observe-run/1 JSON file")
    parser.add_argument("--step-index", type=int, default=1, help="1-based step index for --from-observe")
    parser.add_argument("--format", choices=("html", "svg", "json"), default="html")
    parser.add_argument("--out", type=Path, help="Write output to this file instead of stdout")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        if args.state is not None:
            raw = json.loads(args.state.read_text(encoding="utf-8"))
            state = validate_state(raw)
        else:
            run_doc = json.loads(args.from_observe.read_text(encoding="utf-8"))
            states = states_from_observe_run(run_doc)
            if not states:
                raise ValueError("observe run has no steps")
            idx = args.step_index - 1
            if idx < 0 or idx >= len(states):
                raise ValueError(f"--step-index must be between 1 and {len(states)}")
            state = states[idx]

        if args.format == "json":
            output = json.dumps(state, indent=2, ensure_ascii=False) + "\n"
        elif args.format == "svg":
            output = render_hud_svg(state) + "\n"
        else:
            output = render_hud_html(state, standalone=True)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"input_hud: {exc}", file=sys.stderr)
        return 2

    if args.out is not None:
        args.out.write_text(output, encoding="utf-8")
    else:
        sys.stdout.write(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
