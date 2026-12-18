#!/usr/bin/env python3
"""Reusable MIDI Fighter-style pad → keyboard / SFX assignment maps (stdlib only).

Builds dense pad grids for sizes 64 / 128 / 256 / 512 / 1024, stuffing each pad with:
- a unique keyboard chord (bank + modifiers + key) other workshops can reuse
- a procedural sound-effect recipe (Web Audio friendly; no binary assets)
- a workshop-oriented action label (edit / nav / diagnostic / music)

Stdlib-only; runs under ``python -S``::

    python -S -m btklib.midi_pad_map --size 64 --format json
    python -S -m btklib.midi_pad_map --size 256 --format summary
    python -S -m btklib.midi_pad_map --size 64 --boxes --cell 36 --gap 4

Exit codes: 0 OK; 2 usage or input error.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from typing import Any

SCHEMA = "btk-midi-pad-map/1"

# Square / near-square layouts that cover common MIDI Fighter densities and
# larger workshop banks (128–1024) without inventing a second mapping schema.
PAD_LAYOUTS: dict[int, tuple[int, int]] = {
    64: (8, 8),
    128: (8, 16),
    256: (16, 16),
    512: (16, 32),
    1024: (32, 32),
}

# MIDI Fighter 64 factory-ish note floor (C1 = 36); larger banks keep ascending notes.
MIDI_NOTE_BASE = 36

# Keys accepted by Playwright ``keyboard.press`` style chords (no bare Meta-only).
_BASE_KEYS: tuple[str, ...] = (
    *tuple("ABCDEFGHIJKLMNOPQRSTUVWXYZ"),
    *tuple("0123456789"),
    *(f"F{i}" for i in range(1, 13)),
    "Comma",
    "Period",
    "Slash",
    "Semicolon",
    "Quote",
    "BracketLeft",
    "BracketRight",
    "Backslash",
    "Minus",
    "Equal",
    "Backquote",
    "ArrowUp",
    "ArrowDown",
    "ArrowLeft",
    "ArrowRight",
    "Home",
    "End",
    "PageUp",
    "PageDown",
    "Insert",
    "Delete",
    "Space",
    "Tab",
)

# Eight modifier layers × base keys cover the first dense band; banks extend to 1024.
_MOD_LAYERS: tuple[str, ...] = (
    "",
    "Shift+",
    "Control+",
    "Alt+",
    "Control+Shift+",
    "Alt+Shift+",
    "Control+Alt+",
    "Control+Alt+Shift+",
)

# Workshop shortcuts other repos can bind; round-robin onto pads.
WORKSHOP_SHORTCUTS: tuple[dict[str, str], ...] = (
    {"id": "save", "label": "Save", "kind": "edit"},
    {"id": "save_as", "label": "Save As", "kind": "edit"},
    {"id": "undo", "label": "Undo", "kind": "edit"},
    {"id": "redo", "label": "Redo", "kind": "edit"},
    {"id": "cut", "label": "Cut", "kind": "edit"},
    {"id": "copy", "label": "Copy", "kind": "edit"},
    {"id": "paste", "label": "Paste", "kind": "edit"},
    {"id": "select_all", "label": "Select All", "kind": "edit"},
    {"id": "find", "label": "Find", "kind": "nav"},
    {"id": "find_next", "label": "Find Next", "kind": "nav"},
    {"id": "replace", "label": "Replace", "kind": "edit"},
    {"id": "goto_line", "label": "Go to Line", "kind": "nav"},
    {"id": "zoom_in", "label": "Zoom In", "kind": "view"},
    {"id": "zoom_out", "label": "Zoom Out", "kind": "view"},
    {"id": "zoom_reset", "label": "Zoom Reset", "kind": "view"},
    {"id": "toggle_sidebar", "label": "Toggle Sidebar", "kind": "view"},
    {"id": "command_palette", "label": "Command Palette", "kind": "nav"},
    {"id": "new_tab", "label": "New Tab", "kind": "nav"},
    {"id": "close_tab", "label": "Close Tab", "kind": "nav"},
    {"id": "next_tab", "label": "Next Tab", "kind": "nav"},
    {"id": "prev_tab", "label": "Previous Tab", "kind": "nav"},
    {"id": "focus_search", "label": "Focus Search", "kind": "nav"},
    {"id": "run_test", "label": "Run Test", "kind": "diagnostic"},
    {"id": "rerun_failed", "label": "Rerun Failed", "kind": "diagnostic"},
    {"id": "toggle_breakpoint", "label": "Toggle Breakpoint", "kind": "diagnostic"},
    {"id": "step_over", "label": "Step Over", "kind": "diagnostic"},
    {"id": "step_into", "label": "Step Into", "kind": "diagnostic"},
    {"id": "continue", "label": "Continue", "kind": "diagnostic"},
    {"id": "capture_evidence", "label": "Capture Evidence", "kind": "diagnostic"},
    {"id": "open_hud", "label": "Open Input HUD", "kind": "diagnostic"},
    {"id": "layout_pulse", "label": "Layout Pulse", "kind": "diagnostic"},
    {"id": "hit_probe", "label": "Hit Probe", "kind": "diagnostic"},
    {"id": "wave_compare", "label": "Wave Compare", "kind": "diagnostic"},
    {"id": "mute_all", "label": "Mute All", "kind": "music"},
    {"id": "solo_pad", "label": "Solo Pad", "kind": "music"},
    {"id": "tap_tempo", "label": "Tap Tempo", "kind": "music"},
    {"id": "metronome", "label": "Metronome", "kind": "music"},
    {"id": "quantize", "label": "Quantize", "kind": "music"},
    {"id": "record_arm", "label": "Record Arm", "kind": "music"},
    {"id": "play_stop", "label": "Play / Stop", "kind": "music"},
    {"id": "duplicate", "label": "Duplicate", "kind": "edit"},
    {"id": "rename", "label": "Rename", "kind": "edit"},
    {"id": "comment", "label": "Toggle Comment", "kind": "edit"},
    {"id": "format", "label": "Format Document", "kind": "edit"},
    {"id": "fold", "label": "Fold Region", "kind": "edit"},
    {"id": "unfold", "label": "Unfold Region", "kind": "edit"},
    {"id": "split_editor", "label": "Split Editor", "kind": "view"},
    {"id": "toggle_terminal", "label": "Toggle Terminal", "kind": "view"},
    {"id": "toggle_problems", "label": "Toggle Problems", "kind": "diagnostic"},
    {"id": "show_output", "label": "Show Output", "kind": "diagnostic"},
    {"id": "reload_window", "label": "Reload Window", "kind": "nav"},
    {"id": "quick_open", "label": "Quick Open", "kind": "nav"},
    {"id": "symbol_search", "label": "Symbol Search", "kind": "nav"},
    {"id": "peek_definition", "label": "Peek Definition", "kind": "nav"},
    {"id": "go_back", "label": "Go Back", "kind": "nav"},
    {"id": "go_forward", "label": "Go Forward", "kind": "nav"},
    {"id": "compare_wave", "label": "Compare Wave", "kind": "diagnostic"},
    {"id": "snapshot_pad", "label": "Snapshot Pad", "kind": "diagnostic"},
    {"id": "inventory", "label": "Element Inventory", "kind": "diagnostic"},
    {"id": "settle_wait", "label": "Settle Wait", "kind": "diagnostic"},
    {"id": "bank_up", "label": "Bank Up", "kind": "music"},
    {"id": "bank_down", "label": "Bank Down", "kind": "music"},
    {"id": "scene_launch", "label": "Scene Launch", "kind": "music"},
    {"id": "clip_launch", "label": "Clip Launch", "kind": "music"},
    {"id": "nudge_plus", "label": "Nudge +", "kind": "music"},
    {"id": "nudge_minus", "label": "Nudge −", "kind": "music"},
    {"id": "swing_up", "label": "Swing Up", "kind": "music"},
    {"id": "swing_down", "label": "Swing Down", "kind": "music"},
)

# Procedural SFX recipes (hz / wave / ms) — safe to synthesize in a browser fixture.
SFX_CATALOG: tuple[dict[str, Any], ...] = (
    {"id": "kick", "label": "Kick", "hz": 55.0, "wave": "sine", "ms": 140, "gain": 0.45},
    {"id": "snare", "label": "Snare", "hz": 180.0, "wave": "triangle", "ms": 110, "gain": 0.35},
    {"id": "hat_closed", "label": "Hat Closed", "hz": 8000.0, "wave": "square", "ms": 40, "gain": 0.12},
    {"id": "hat_open", "label": "Hat Open", "hz": 6500.0, "wave": "square", "ms": 180, "gain": 0.1},
    {"id": "clap", "label": "Clap", "hz": 900.0, "wave": "sawtooth", "ms": 90, "gain": 0.22},
    {"id": "rim", "label": "Rim", "hz": 1200.0, "wave": "triangle", "ms": 60, "gain": 0.2},
    {"id": "tom_low", "label": "Tom Low", "hz": 90.0, "wave": "sine", "ms": 200, "gain": 0.35},
    {"id": "tom_mid", "label": "Tom Mid", "hz": 140.0, "wave": "sine", "ms": 170, "gain": 0.32},
    {"id": "tom_high", "label": "Tom High", "hz": 220.0, "wave": "sine", "ms": 140, "gain": 0.28},
    {"id": "crash", "label": "Crash", "hz": 4200.0, "wave": "sawtooth", "ms": 420, "gain": 0.08},
    {"id": "ride", "label": "Ride", "hz": 3200.0, "wave": "triangle", "ms": 360, "gain": 0.1},
    {"id": "cowbell", "label": "Cowbell", "hz": 740.0, "wave": "square", "ms": 120, "gain": 0.18},
    {"id": "shaker", "label": "Shaker", "hz": 5000.0, "wave": "sawtooth", "ms": 70, "gain": 0.08},
    {"id": "click", "label": "Click", "hz": 2000.0, "wave": "square", "ms": 25, "gain": 0.15},
    {"id": "blip", "label": "Blip", "hz": 880.0, "wave": "sine", "ms": 50, "gain": 0.2},
    {"id": "chirp", "label": "Chirp", "hz": 1320.0, "wave": "triangle", "ms": 80, "gain": 0.18},
    {"id": "bass_c", "label": "Bass C", "hz": 65.41, "wave": "sine", "ms": 220, "gain": 0.4},
    {"id": "bass_g", "label": "Bass G", "hz": 98.0, "wave": "sine", "ms": 220, "gain": 0.38},
    {"id": "lead_e", "label": "Lead E", "hz": 329.63, "wave": "sawtooth", "ms": 160, "gain": 0.16},
    {"id": "lead_b", "label": "Lead B", "hz": 493.88, "wave": "sawtooth", "ms": 160, "gain": 0.14},
    {"id": "pad_a", "label": "Pad A", "hz": 220.0, "wave": "triangle", "ms": 500, "gain": 0.12},
    {"id": "pad_e", "label": "Pad E", "hz": 329.63, "wave": "triangle", "ms": 500, "gain": 0.11},
    {"id": "riser", "label": "Riser", "hz": 110.0, "wave": "sawtooth", "ms": 600, "gain": 0.1},
    {"id": "sweep", "label": "Sweep", "hz": 440.0, "wave": "sine", "ms": 450, "gain": 0.12},
    {"id": "glitch", "label": "Glitch", "hz": 1600.0, "wave": "square", "ms": 45, "gain": 0.14},
    {"id": "noise_burst", "label": "Noise Burst", "hz": 2400.0, "wave": "sawtooth", "ms": 55, "gain": 0.1},
    {"id": "vinyl", "label": "Vinyl Crack", "hz": 3600.0, "wave": "triangle", "ms": 35, "gain": 0.07},
    {"id": "laser", "label": "Laser", "hz": 1800.0, "wave": "sawtooth", "ms": 100, "gain": 0.12},
    {"id": "coin", "label": "Coin", "hz": 988.0, "wave": "square", "ms": 90, "gain": 0.15},
    {"id": "ui_ok", "label": "UI OK", "hz": 660.0, "wave": "sine", "ms": 70, "gain": 0.18},
    {"id": "ui_warn", "label": "UI Warn", "hz": 330.0, "wave": "triangle", "ms": 120, "gain": 0.2},
    {"id": "ui_err", "label": "UI Error", "hz": 165.0, "wave": "square", "ms": 160, "gain": 0.16},
    {"id": "tom_floor", "label": "Floor Tom", "hz": 70.0, "wave": "sine", "ms": 240, "gain": 0.36},
    {"id": "perc_wood", "label": "Woodblock", "hz": 980.0, "wave": "triangle", "ms": 55, "gain": 0.2},
    {"id": "perc_tabla", "label": "Tabla", "hz": 210.0, "wave": "sine", "ms": 130, "gain": 0.28},
    {"id": "fx_whoosh", "label": "Whoosh", "hz": 280.0, "wave": "sawtooth", "ms": 380, "gain": 0.09},
    {"id": "fx_impact", "label": "Impact", "hz": 48.0, "wave": "sine", "ms": 300, "gain": 0.42},
    {"id": "fx_sparkle", "label": "Sparkle", "hz": 2400.0, "wave": "triangle", "ms": 220, "gain": 0.08},
    {"id": "chord_cmaj", "label": "C Major", "hz": 261.63, "wave": "triangle", "ms": 320, "gain": 0.14},
    {"id": "chord_gmaj", "label": "G Major", "hz": 392.0, "wave": "triangle", "ms": 320, "gain": 0.13},
    {"id": "chord_amin", "label": "A Minor", "hz": 220.0, "wave": "triangle", "ms": 320, "gain": 0.13},
    {"id": "arp_up", "label": "Arp Up", "hz": 523.25, "wave": "square", "ms": 90, "gain": 0.11},
    {"id": "arp_down", "label": "Arp Down", "hz": 392.0, "wave": "square", "ms": 90, "gain": 0.11},
    {"id": "sub_drop", "label": "Sub Drop", "hz": 36.71, "wave": "sine", "ms": 500, "gain": 0.5},
    {"id": "tick", "label": "Tick", "hz": 1400.0, "wave": "square", "ms": 18, "gain": 0.12},
    {"id": "tock", "label": "Tock", "hz": 900.0, "wave": "square", "ms": 22, "gain": 0.12},
    {"id": "notify", "label": "Notify", "hz": 740.0, "wave": "sine", "ms": 110, "gain": 0.17},
    {"id": "confirm", "label": "Confirm", "hz": 520.0, "wave": "triangle", "ms": 140, "gain": 0.16},
)


def supported_sizes() -> tuple[int, ...]:
    return tuple(sorted(PAD_LAYOUTS))


def layout_for(size: int) -> tuple[int, int]:
    if size not in PAD_LAYOUTS:
        raise ValueError(f"size must be one of {supported_sizes()}, got {size!r}")
    return PAD_LAYOUTS[size]


def _chord_for_index(index: int) -> dict[str, Any]:
    """Unique chord for any pad index in 0..1023 using banks × modifier layers × keys."""
    if type(index) is not int or index < 0:
        raise ValueError("index must be a nonnegative integer")
    per_bank = len(_MOD_LAYERS) * len(_BASE_KEYS)
    bank = index // per_bank
    rem = index % per_bank
    layer = rem // len(_BASE_KEYS)
    key = _BASE_KEYS[rem % len(_BASE_KEYS)]
    prefix = _MOD_LAYERS[layer]
    chord = f"{prefix}{key}" if bank == 0 else f"Bank{bank}+{prefix}{key}"
    return {
        "bank": bank,
        "layer": layer,
        "key": key,
        "chord": chord,
        "playwright": chord.replace("Control+", "ControlOrMeta+") if prefix.startswith("Control") else chord,
    }


def _sfx_for_index(index: int) -> dict[str, Any]:
    base = dict(SFX_CATALOG[index % len(SFX_CATALOG)])
    # Slight pitch/duration drift so every pad keeps a distinct recipe even when
    # the catalog wraps — workshops can still group by ``id``.
    wrap = index // len(SFX_CATALOG)
    base["hz"] = round(float(base["hz"]) * (1.0 + 0.015 * wrap), 4)
    base["ms"] = int(base["ms"]) + (wrap % 5) * 8
    base["instance"] = index
    return base


def _action_for_index(index: int) -> dict[str, str]:
    item = WORKSHOP_SHORTCUTS[index % len(WORKSHOP_SHORTCUTS)]
    return {"id": item["id"], "label": item["label"], "kind": item["kind"]}


def build_pad(index: int, *, rows: int, cols: int) -> dict[str, Any]:
    if type(index) is not int or not 0 <= index < rows * cols:
        raise ValueError(f"index must be in 0..{rows * cols - 1}")
    row, col = divmod(index, cols)
    # MIDI notes wrap each 128-wide MIDI range while keeping a stable offset.
    midi_note = MIDI_NOTE_BASE + (index % 88)
    midi_channel = 1 + (index // 88) % 16
    shortcut = _chord_for_index(index)
    sfx = _sfx_for_index(index)
    action = _action_for_index(index)
    return {
        "index": index,
        "row": row,
        "col": col,
        "midi_note": midi_note,
        "midi_channel": midi_channel,
        "shortcut": shortcut,
        "sfx": sfx,
        "action": action,
        "tags": sorted({action["kind"], "pad", sfx["id"].split("_")[0]}),
    }


def build_pad_map(size: int) -> dict[str, Any]:
    rows, cols = layout_for(size)
    pads = [build_pad(i, rows=rows, cols=cols) for i in range(size)]
    chords = [p["shortcut"]["chord"] for p in pads]
    if len(set(chords)) != len(chords):
        raise RuntimeError("internal error: duplicate shortcut chords")
    return {
        "schema": SCHEMA,
        "size": size,
        "rows": rows,
        "cols": cols,
        "midi_note_base": MIDI_NOTE_BASE,
        "shortcut_catalog_size": len(WORKSHOP_SHORTCUTS),
        "sfx_catalog_size": len(SFX_CATALOG),
        "pads": pads,
    }


def pad_boxes(
    size: int,
    *,
    origin: tuple[float, float] = (16.0, 16.0),
    cell: float = 36.0,
    gap: float = 4.0,
) -> list[dict[str, float]]:
    """Axis-aligned boxes for proximity / layout wave tests (no browser required)."""
    rows, cols = layout_for(size)
    if not math.isfinite(cell) or cell <= 0:
        raise ValueError("cell must be a finite positive number")
    if not math.isfinite(gap) or gap < 0:
        raise ValueError("gap must be a finite nonnegative number")
    ox, oy = origin
    if not (math.isfinite(ox) and math.isfinite(oy)):
        raise ValueError("origin must be finite")
    boxes: list[dict[str, float]] = []
    for r in range(rows):
        for c in range(cols):
            boxes.append(
                {
                    "x": ox + c * (cell + gap),
                    "y": oy + r * (cell + gap),
                    "width": cell,
                    "height": cell,
                }
            )
    return boxes


def map_summary(pad_map: dict[str, Any]) -> dict[str, Any]:
    pads = pad_map["pads"]
    kinds: dict[str, int] = {}
    for pad in pads:
        kind = pad["action"]["kind"]
        kinds[kind] = kinds.get(kind, 0) + 1
    return {
        "schema": pad_map["schema"],
        "size": pad_map["size"],
        "rows": pad_map["rows"],
        "cols": pad_map["cols"],
        "unique_chords": len({p["shortcut"]["chord"] for p in pads}),
        "unique_sfx_ids": len({p["sfx"]["id"] for p in pads}),
        "action_kinds": dict(sorted(kinds.items())),
        "midi_note_range": [min(p["midi_note"] for p in pads), max(p["midi_note"] for p in pads)],
        "banks": sorted({p["shortcut"]["bank"] for p in pads}),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--size",
        type=int,
        default=64,
        choices=sorted(PAD_LAYOUTS),
        help="pad count (default: 64)",
    )
    parser.add_argument(
        "--format",
        choices=("json", "summary"),
        default="json",
        help="full pad map JSON or compact summary",
    )
    parser.add_argument(
        "--boxes",
        action="store_true",
        help="emit pad bounding boxes instead of the assignment map",
    )
    parser.add_argument("--cell", type=float, default=36.0, help="box cell size when --boxes")
    parser.add_argument("--gap", type=float, default=4.0, help="box gap when --boxes")
    parser.add_argument("--out", type=str, default="", help="optional output path (stdout when omitted)")
    args = parser.parse_args(argv)
    try:
        if args.boxes:
            payload: Any = {
                "schema": SCHEMA,
                "size": args.size,
                "cell": args.cell,
                "gap": args.gap,
                "boxes": pad_boxes(args.size, cell=args.cell, gap=args.gap),
            }
        else:
            pad_map = build_pad_map(args.size)
            payload = map_summary(pad_map) if args.format == "summary" else pad_map
        text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.out:
        try:
            with open(args.out, "w", encoding="utf-8") as handle:
                handle.write(text)
        except OSError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
