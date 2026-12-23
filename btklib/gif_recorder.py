"""Browser GIF recording, screenshot zoom, output-file naming, and Chromium launching.

Canonical owner transferred from ``PySaiyanWeBoo/pysaiyanweboo.py`` under RFP.
Zero dependency on ``pysaiyanweboo``; Pillow is imported lazily only when zooming
or encoding GIFs.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import io
import math
from pathlib import Path
import os
import re
import shlex
import subprocess
import time

__all__ = [
    "NAME_PART",
    "RUN_DETAILS",
    "ZOOM_ANCHORS",
    "GifCamera",
    "add_gif_arguments",
    "checkout_commit",
    "encode_gif",
    "gif_targets",
    "gif_targets_from",
    "launch_chromium",
    "name_part",
    "run_timestamp",
    "zoom_shots",
]

# --- Output names for recordings (GIFs, stills) that people and agents rerun: <prefix><name><suffix>[-<run detail>...].<ext>.

NAME_PART = re.compile(r"[\w.-]{0,64}")


def name_part(value):
    """argparse type for ``--prefix`` / ``--suffix``: letters, digits, ``_``, ``.`` and ``-`` only (up to 64), so the name stays one file name."""
    if not NAME_PART.fullmatch(value):
        raise argparse.ArgumentTypeError(f"{value!r}: letters, digits, _ . - only, up to 64 characters")
    return value


RUN_DETAILS = ("timestamp", "git-commit")


class _AddRunDetail(argparse.Action):
    """``--timestamp`` / ``--git-commit``: append that detail to ``run_details`` in the order the options are given (a repeat adds nothing)."""

    def __init__(self, option_strings, dest, detail, **kwargs):
        super().__init__(option_strings, dest, nargs=0, default=[], **kwargs)
        self.detail = detail

    def __call__(self, parser, namespace, values, option_string=None):
        details = list(getattr(namespace, self.dest) or [])
        if self.detail not in details:
            details.append(self.detail)
        setattr(namespace, self.dest, details)


def add_gif_arguments(parser):
    """The output arguments shared by the CLI and ``PSWB_GIFS``: ``out``, ``--prefix``, ``--suffix``, ``--timestamp``, ``--git-commit``, ``--force``."""
    parser.add_argument("out", type=Path, help="directory for <prefix><name><suffix>[-<run detail>...].gif")
    parser.add_argument("--prefix", type=name_part, default="", metavar="TEXT", help="put TEXT before every file name")
    parser.add_argument("--suffix", type=name_part, default="", metavar="TEXT",
                        help="put TEXT right after the name, before the run details (write --suffix=-x when TEXT starts with -)")
    parser.add_argument("--timestamp", action=_AddRunDetail, detail="timestamp", dest="run_details",
                        help="add when this run started, in UTC as ISO 8601 basic format (-20261108T113412Z), so every run keeps its own file;"
                             " run details follow the order their options are given")
    parser.add_argument("--git-commit", action=_AddRunDetail, detail="git-commit", dest="run_details",
                        help="add the git commit the pages were built from (-288cbed, or -288cbed-dirty with uncommitted changes); records nothing in git")
    parser.add_argument("--force", action="store_true", help="replace existing GIFs")
    return parser


def run_timestamp(now=None):
    """``now`` (default: the current time) in UTC as ISO 8601 basic format, ``20261108T113412Z``: sorts in recording order, reads the same in any time zone."""
    now = datetime.now(timezone.utc) if now is None else now
    if now.tzinfo is None:
        raise ValueError("now needs a time zone")
    return now.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def checkout_commit(root=None):
    """``root``'s (default: the current directory's) short commit (``git rev-parse --short=7 HEAD``) plus ``-dirty`` when tracked files differ (``git describe --dirty``'s word)."""
    root = Path.cwd() if root is None else root
    try:
        head = subprocess.run(["git", "-C", str(root), "rev-parse", "--short=7", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
        dirty = subprocess.run(["git", "-C", str(root), "status", "--porcelain", "--untracked-files=no"], capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError) as exc:
        raise ValueError(f"--git-commit needs a git checkout at {root}") from exc
    return head + ("-dirty" if dirty else "")


def gif_targets(directory, stems, *, prefix="", suffix="", run_details=(), force=False, now=None, revision=None, ext=".gif", root=None):
    """``{stem: directory/<prefix><stem><suffix>[-<run detail>...]<ext>}`` (``ext`` .gif by default, .png for stills), one timestamp and
    commit for the whole batch; creates the directory. ``root`` is the checkout ``"git-commit"`` describes (default: the current directory).

    ``run_details`` lists ``RUN_DETAILS`` names in the order they are added, left to right: ``"timestamp"`` is ``run_timestamp(now)``,
    ``"git-commit"`` is ``revision`` (default ``checkout_commit(root)``), so repeated runs get files that say when and from which code they were
    recorded. Without ``force`` an existing target raises FileExistsError before anything is written.
    """
    directory = Path(directory)
    stems, run_details = list(stems), list(run_details)
    if len(set(stems)) != len(stems) or not all(NAME_PART.fullmatch(s) and s for s in stems):
        raise ValueError("stems are distinct file-name parts (letters, digits, _ . -)")
    if len(set(run_details)) != len(run_details) or set(run_details) - set(RUN_DETAILS):
        raise ValueError("run_details are distinct names from " + ", ".join(RUN_DETAILS))
    name_part(prefix), name_part(suffix)
    value = {"timestamp": lambda: run_timestamp(now), "git-commit": lambda: revision or checkout_commit(root)}
    details = "".join(f"-{value[d]()}" for d in run_details)
    if not re.fullmatch(r"\.[a-z0-9]{1,8}", ext):
        raise ValueError("ext is a file extension such as .gif or .png")
    targets = {stem: directory / f"{prefix}{stem}{suffix}{details}{ext}" for stem in stems}
    if not force and any(p.exists() for p in targets.values()):
        raise FileExistsError("refusing to overwrite " + ", ".join(str(p) for p in targets.values() if p.exists())
                              + " (add --force to replace it, or --timestamp to keep each run)")
    directory.mkdir(parents=True, exist_ok=True)
    return targets


def gif_targets_from(spec, stems, *, now=None, revision=None, ext=".gif", root=None):
    """``gif_targets`` from one setting string, ``"DIR [--prefix P] [--suffix S] [--timestamp] [--git-commit] [--force]"`` (``PSWB_GIFS`` in the
    browser tests). The words are split like a shell command line and parsed by the same argparse definitions as the CLI (the run details
    keep their order), so a bad option raises argparse.ArgumentError here instead of exiting.
    """
    parser = add_gif_arguments(argparse.ArgumentParser(prog="PSWB_GIFS", add_help=False, allow_abbrev=False, exit_on_error=False))
    args = parser.parse_args(shlex.split(spec))
    return gif_targets(args.out, stems, prefix=args.prefix, suffix=args.suffix, run_details=args.run_details,
                       force=args.force, now=now, revision=revision, ext=ext, root=root)


# --- Frame order helper (independent of pysaiyanweboo) ---

_GIF_ORDERS = ("forward", "reverse", "pingpong")


def _frame_order(n: int, order: str = "forward") -> list[int]:
    if type(n) is not int or n < 0:
        raise ValueError("a frame count is a non-negative integer")
    if order not in _GIF_ORDERS:
        raise ValueError(f"a GIF order is one of {', '.join(_GIF_ORDERS)}")
    forward = list(range(n))
    return forward[::-1] if order == "reverse" else forward + forward[-2:0:-1] if order == "pingpong" else forward


# --- Recording a page as a GIF: GifCamera keeps screenshots with their real times, encode_gif writes them (Pillow), launch_chromium opens one ---

ZOOM_ANCHORS = {"center": (.5, .5), "left": (0, .5), "right": (1, .5), "top": (.5, 0), "bottom": (.5, 1),
                "top-left": (0, 0), "top-right": (1, 0), "bottom-left": (0, 1), "bottom-right": (1, 1),
                "←": "left", "⬅": "left", "→": "right", "➡": "right", "↑": "top", "⬆": "top", "↓": "bottom", "⬇": "bottom",
                "↖": "top-left", "↗": "top-right", "↙": "bottom-left", "↘": "bottom-right", "🎯": "center", "📍": "center"}


class GifCamera:
    """Screenshots of a Playwright ``page`` with their real times; a scene calls ``hold``/``until`` where the GIF should show time passing.
    ``crop`` (a selector) keeps only that element's box; at most one screenshot per ``frame_ms`` while a scene waits."""

    def __init__(self, page, crop=None, frame_ms=80):
        self.page, self.crop, self.frame_ms, self.shots = page, crop, frame_ms, []

    def png(self):
        """One screenshot; with ``crop`` only that element's box, so the GIF is the part and not the empty page around it."""
        if not self.crop:
            return self.page.screenshot(type="png")
        box = self.page.eval_on_selector(self.crop, "e => { const r = e.getBoundingClientRect(); return {x: r.x, y: r.y, width: r.width, height: r.height} }")
        return self.page.screenshot(type="png", clip={k: round(v) for k, v in box.items()})

    def snap(self):
        self.shots.append((time.monotonic(), self.png()))

    def hold(self, ms):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            began = time.monotonic()
            self.snap()
            self.page.wait_for_timeout(max(0, self.frame_ms - (time.monotonic() - began) * 1000))

    def zoom(self, anchor=(0.5, 0.5), factor=2.5, steps=6, hold_ms=1500):
        """Zoom into what is on screen toward ``anchor`` and stay there. ``anchor`` is (x, y) from 0 to 1, a name (``"bottom-right"``) or an arrow
        emoji (``↘️``, ``⬅``, ``🎯`` for the centre; ``ZOOM_ANCHORS``). Every pixel changes in a zoom, so it costs a few frames; it does not zoom back."""
        from PIL import Image
        forward = _zoom_frames(Image.open(io.BytesIO(self.png())).convert("RGB"), _zoom_anchor(anchor), factor, steps)
        path = [(f, 60) for f in forward[:-1]] + [(forward[-1], hold_ms)]
        t = time.monotonic()
        for frame, ms in path:
            png = io.BytesIO()
            frame.save(png, format="PNG")
            self.shots.append((t, png.getvalue()))
            t += ms / 1000
        time.sleep(max(0, t - time.monotonic()))                  # the clock catches up with the frames just added

    def until(self, script, ms=20000):
        end = time.monotonic() + ms / 1000
        while not self.page.evaluate(script):
            if time.monotonic() > end:
                raise TimeoutError(script)
            self.hold(self.frame_ms)
        self.snap()


def _zoom_anchor(anchor):
    """(x, y) from 0 to 1 for an anchor: a pair, a name or an arrow emoji of ``ZOOM_ANCHORS`` (a presentation selector does not matter)."""
    if isinstance(anchor, str):
        name = anchor.replace("\ufe0e", "").replace("\ufe0f", "")
        anchor = ZOOM_ANCHORS.get(name)
        anchor = ZOOM_ANCHORS.get(anchor, anchor)
        if not isinstance(anchor, tuple):
            raise ValueError(f"not an anchor: {name!r}")
    elif (not isinstance(anchor, (tuple, list)) or len(anchor) != 2
          or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not 0 <= v <= 1 for v in anchor)):
        raise ValueError("an anchor is a name, an arrow or two coordinates from 0 to 1")
    return tuple(anchor)


def _zoom_frames(source, anchor, factor, steps):
    """``steps`` pictures of ``source`` (a Pillow image) going in toward ``anchor``, the last ``factor`` times as large (smoothstep, as in Ironmate's png_zoom_gif)."""
    from PIL import Image
    width, height = source.size
    forward = []
    for i in range(1, steps + 1):
        t = i / steps
        grow = 1 + (factor - 1) * t * t * (3 - 2 * t)
        w, h = max(1, round(width / grow)), max(1, round(height / grow))
        left, top = round((width - w) * anchor[0]), round((height - h) * anchor[1])
        forward.append(source.crop((left, top, left + w, top + h)).resize(source.size, Image.Resampling.LANCZOS))
    return forward


def zoom_shots(png, *, anchors=("center",), factor=3.0, steps=16, frame_ms=60, hold_ms=400, background=(255, 255, 255)):
    """A still picture as the shots of a zoom, for ``encode_gif``: the whole picture, into each of ``anchors`` in turn (1 to 16; a pair
    from 0 to 1, a name or an arrow emoji of ``ZOOM_ANCHORS``) and back out the same way before the next. A frame lasts ``frame_ms``;
    the whole picture and each peak stay ``hold_ms`` longer (pass ``tail_ms=frame_ms + hold_ms`` to ``encode_gif`` for the last one).
    A GIF keeps no partial transparency, so the picture is laid on ``background`` first. (Ironmate's png_zoom_gif; ``GifCamera.zoom``
    is the same zoom on a live page, one way.)"""
    if isinstance(factor, bool) or not isinstance(factor, (int, float)) or not math.isfinite(factor) or not 1 < factor <= 64:
        raise ValueError("factor is greater than 1 and at most 64")
    if type(steps) is not int or not 2 <= steps <= 120:
        raise ValueError("steps is an integer from 2 to 120")
    if not isinstance(anchors, (list, tuple)) or not 1 <= len(anchors) <= 16:
        raise ValueError("anchors holds 1 to 16 anchors")
    route = [_zoom_anchor(anchor) for anchor in anchors]
    if len(background) != 3 or any(type(v) is not int or not 0 <= v <= 255 for v in background):
        raise ValueError("background is three bytes")
    if any(type(v) is not int or not 0 <= v <= 60000 for v in (frame_ms, hold_ms)) or frame_ms < 10:
        raise ValueError("frame_ms is 10 to 60000 and hold_ms 0 to 60000")
    from PIL import Image
    picture = Image.open(io.BytesIO(png)).convert("RGBA")
    if picture.width * picture.height * (steps * len(route) + 1) > 32_000_000:
        raise ValueError("the animation would keep over 32000000 pixels; use a smaller picture or fewer steps")
    source = Image.alpha_composite(Image.new("RGBA", picture.size, tuple(background) + (255,)), picture).convert("RGB")
    frames = [source]
    for anchor in route:
        forward = [source, *_zoom_frames(source, anchor, factor, steps)]
        frames += forward[1:] + forward[-2::-1]
    shots, at = [], 0.0
    for index, frame in enumerate(frames):
        out = io.BytesIO()
        frame.save(out, format="PNG")
        shots.append((at, out.getvalue()))
        at += (frame_ms + (hold_ms if index % steps == 0 else 0)) / 1000
    return shots


def encode_gif(shots, *, width=None, tail_ms=1500, min_ms=20, max_ms=2000, order="forward"):
    """One GIF from (time, png) shots: one shared palette (no dither, so frames never flicker), delays in 10 ms units within
    ``min_ms``..``max_ms`` (browsers stretch shorter ones), the last frame held ``tail_ms``, looping forever, unchanged pixels as deltas.
    ``order`` (``forward``, ``reverse`` or ``pingpong``) plays the shots in that order, each gap as long as it was. ``tail_ms``
    holds the n-th frame shown (n shots): forward and pingpong the original last shot — for pingpong the turnaround, after which the way
    back runs at the real gaps and its last frame lasts as long as the gap back to the first shot, where the loop starts again —
    and reverse the original first shot, the last one it shows."""
    from PIL import Image
    hold = len(shots) - 1                                       # the turnaround (or the end) in every order
    shots = [shots[i] for i in _frame_order(len(shots), order)]
    # Reuse only byte-identical immutable PNGs in this call; keep every occurrence for palette sampling and timing.
    keys = [png if type(png) is bytes else i for i, (_, png) in enumerate(shots)]
    frames = {}
    for key, (_, png) in zip(keys, shots):
        if key not in frames:
            frames[key] = Image.open(io.BytesIO(png)).convert("RGB")
    if width and width != frames[keys[0]].width:
        frames = {key: f.resize((width, round(f.height * width / f.width)), Image.Resampling.LANCZOS) for key, f in frames.items()}
    sample = [frames[key] for key in keys[::max(1, len(keys) // 16)]]
    sheet = Image.new("RGB", (sample[0].width, sample[0].height * len(sample)))
    for i, frame in enumerate(sample):
        sheet.paste(frame, (0, i * frame.height))
    palette = sheet.quantize(colors=255)                        # one slot stays free for Pillow's "unchanged pixel" transparency
    encoded = {key: f.quantize(palette=palette, dither=Image.Dither.NONE) for key, f in frames.items()}
    times = [t for t, _ in shots]
    delays = [min(max_ms, max(min_ms, round(abs(b - a) * 100) * 10)) for a, b in zip(times, times[1:] + times[:1])]
    delays[hold] = tail_ms
    out = io.BytesIO()
    encoded[keys[0]].save(out, format="GIF", save_all=True, append_images=[encoded[key] for key in keys[1:]], duration=delays, loop=0, optimize=True)
    return out.getvalue()


def launch_chromium(pw, chrome=None, extra=()):
    """Chromium for recorders and browser tests: ``PSWB_CHROME`` (or ``chrome``) names an installed Chrome (then run without its sandbox); ``extra`` are more flags."""
    chrome = chrome or os.environ.get("PSWB_CHROME")
    args = ["--no-sandbox", *extra] if chrome else list(extra)
    return pw.chromium.launch(executable_path=chrome, args=args) if chrome else pw.chromium.launch(args=args)
