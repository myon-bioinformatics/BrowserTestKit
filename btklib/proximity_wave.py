"""Lightweight proximity & visual-layout wave sensors for BrowserTestKit (stdlib only).

Extracts 1D numeric wave profiles from DOM bounding boxes so tests can detect
missing/shifted neighboring controls ("this button used to be nearby") or
layout density changes before taking full screenshots. The returned ``list[float]``
profiles are directly compatible with 1D waveform comparators (such as SSIS
``compare_waveforms``).
"""

from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, Tuple, Union

from btklib.element_overlay import _finite_number


def _validate_box(box: Any, name: str = "box") -> Tuple[float, float, float, float]:
    if not isinstance(box, dict):
        raise ValueError(f"{name} must be a dict with x, y, width, height")
    x, y, w, h = box.get("x"), box.get("y"), box.get("width"), box.get("height")
    if not all(_finite_number(v) for v in (x, y, w, h)) or w <= 0 or h <= 0:
        raise ValueError(f"{name} must have finite coordinates and positive width/height")
    return float(x), float(y), float(w), float(h)


def radial_proximity_wave(
    anchor_box: Dict[str, Any],
    neighbors: Iterable[Dict[str, Any]],
    *,
    radius: float = 240.0,
    bins: int = 32,
    sigma_bins: float = 1.2,
) -> List[float]:
    """Encode neighboring boxes around ``anchor_box`` as a circular 1D wave.

    Each neighbor within ``radius`` contributes ``1 - dist / radius`` distributed
    smoothly across angular bins (0..2pi) so missing, moved, or added controls
    appear as localized wave changes.
    """
    ax, ay, aw, ah = _validate_box(anchor_box, "anchor_box")
    if not _finite_number(radius) or float(radius) <= 0.0:
        raise ValueError("radius must be a finite positive number")
    if type(bins) is not int or not 4 <= bins <= 512:
        raise ValueError("bins must be an integer in 4..512")
    if not _finite_number(sigma_bins) or float(sigma_bins) <= 0.0:
        raise ValueError("sigma_bins must be a finite positive number")

    rad = float(radius)
    sig = float(sigma_bins)
    acx, acy = ax + aw * 0.5, ay + ah * 0.5
    wave = [0.0] * bins

    for idx, nbox in enumerate(neighbors):
        nx, ny, nw, nh = _validate_box(nbox, f"neighbors[{idx}]")
        ncx, ncy = nx + nw * 0.5, ny + nh * 0.5
        dx, dy = ncx - acx, ncy - acy
        dist = math.hypot(dx, dy)
        if dist > rad:
            continue
        strength = 1.0 - (dist / rad)
        angle = math.atan2(dy, dx)  # [-pi, pi]
        if angle < 0.0:
            angle += 2.0 * math.pi
        center_bin = (angle / (2.0 * math.pi)) * bins
        for b in range(bins):
            diff = abs(b - center_bin)
            circ = min(diff, bins - diff)
            wave[b] += strength * math.exp(-0.5 * (circ / sig) ** 2)

    return [round(v, 9) for v in wave]


def layout_scan_wave(
    boxes: Iterable[Dict[str, Any]],
    viewport: Union[Tuple[float, float], List[float]],
    *,
    axis: str = "x",
    bins: int = 32,
) -> List[float]:
    """Project element boxes onto ``axis`` ('x' or 'y') across ``viewport`` bins.

    Returns a normalized 1D visual occupancy wave in ``[0, 1+]`` representing
    expected visual distribution across the page without capturing a screenshot.
    """
    if not isinstance(viewport, (tuple, list)) or len(viewport) != 2:
        raise ValueError("viewport must be a 2-tuple (width, height)")
    vw, vh = viewport[0], viewport[1]
    if not _finite_number(vw) or not _finite_number(vh) or vw <= 0 or vh <= 0:
        raise ValueError("viewport dimensions must be finite and positive")
    if axis not in ("x", "y"):
        raise ValueError("axis must be 'x' or 'y'")
    if type(bins) is not int or not 4 <= bins <= 512:
        raise ValueError("bins must be an integer in 4..512")

    span_total = float(vw) if axis == "x" else float(vh)
    other_total = float(vh) if axis == "x" else float(vw)
    bin_width = span_total / bins
    wave = [0.0] * bins

    for idx, box in enumerate(boxes):
        bx, by, bw, bh = _validate_box(box, f"boxes[{idx}]")
        start = bx if axis == "x" else by
        end = start + (bw if axis == "x" else bh)
        cross = bh if axis == "x" else bw
        clipped_start = max(0.0, start)
        clipped_end = min(span_total, end)
        if clipped_end <= clipped_start:
            continue
        weight = min(1.0, cross / other_total)
        for b in range(bins):
            b0 = b * bin_width
            b1 = b0 + bin_width
            overlap = min(clipped_end, b1) - max(clipped_start, b0)
            if overlap > 0.0:
                wave[b] += (overlap / bin_width) * weight

    return [round(v, 9) for v in wave]


def wave_gate(
    reference_wave: Iterable[float],
    observed_wave: Iterable[float],
    *,
    max_l2_eps: float = 0.15,
) -> Dict[str, Any]:
    """Return whether a full screenshot capture should trigger based on 1D wave drift."""
    if not _finite_number(max_l2_eps) or float(max_l2_eps) < 0.0:
        raise ValueError("max_l2_eps must be a finite nonnegative number")
    ref = list(reference_wave)
    obs = list(observed_wave)
    if not ref or len(ref) != len(obs):
        raise ValueError("reference_wave and observed_wave must be non-empty and equal length")
    if not all(_finite_number(v) for v in ref + obs):
        raise ValueError("wave values must be finite real numbers")

    diffs = [float(o) - float(r) for r, o in zip(ref, obs)]
    l2_dist = math.sqrt(sum(d * d for d in diffs))
    max_abs = max(abs(d) for d in diffs)
    return {
        "capture": l2_dist > float(max_l2_eps),
        "l2_distance": l2_dist,
        "max_abs_diff": max_abs,
        "max_l2_eps": float(max_l2_eps),
    }
