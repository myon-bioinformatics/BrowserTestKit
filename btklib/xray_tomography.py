"""Multi-angle X-ray projection and back-projection shadow detector for BrowserTestKit (stdlib only).

Computes 1D luminance projections across multiple angles (Radon-style slices)
and back-projects the difference between reference and observed projections to
localize anomalous visual shadows (x, y) inside a rendered frame.
"""

from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, Tuple

from btklib.element_overlay import _finite_number


def _normalize_angles(angles_deg: Iterable[float]) -> Tuple[float, ...]:
    if isinstance(angles_deg, (str, bytes)) or not hasattr(angles_deg, "__iter__"):
        raise ValueError("angles_deg must be an iterable of finite angles")
    out: List[float] = []
    for a in angles_deg:
        if not _finite_number(a):
            raise ValueError("angles_deg must contain finite numbers")
        out.append(float(a))
    if not out:
        raise ValueError("angles_deg must not be empty")
    return tuple(out)


def multi_angle_projections(
    image,
    *,
    angles_deg: Iterable[float] = (0.0, 45.0, 90.0, 135.0),
    bins: int = 32,
) -> Dict[float, List[float]]:
    """Project an image's normalized luminance along each angle in ``angles_deg``."""
    angles = _normalize_angles(angles_deg)
    if type(bins) is not int or not 4 <= bins <= 256:
        raise ValueError("bins must be an integer in 4..256")
    rgba = image.convert("RGBA") if getattr(image, "mode", None) != "RGBA" else image
    width, height = rgba.size
    if width <= 0 or height <= 0:
        raise ValueError("image dimensions must be positive")

    raw = rgba.tobytes()
    cx = (width - 1) * 0.5
    cy = (height - 1) * 0.5
    half_diag = max(1e-9, 0.5 * math.hypot(width, height))

    # Precompute pixel luminances once
    lums = [0.0] * (width * height)
    for idx in range(width * height):
        off = idx * 4
        lums[idx] = (0.2126 * raw[off] + 0.7152 * raw[off + 1] + 0.0722 * raw[off + 2]) / 255.0

    projections: Dict[float, List[float]] = {}
    for angle in angles:
        rad = math.radians(angle)
        cos_a, sin_a = math.cos(rad), math.sin(rad)
        sums = [0.0] * bins
        counts = [0] * bins
        for y in range(height):
            dy = y - cy
            row_off = y * width
            for x in range(width):
                u = (x - cx) * cos_a + dy * sin_a
                t = (u / half_diag + 1.0) * 0.5  # [0, 1]
                b = min(bins - 1, max(0, int(t * bins)))
                sums[b] += lums[row_off + x]
                counts[b] += 1
        projections[angle] = [round(sums[b] / counts[b], 9) if counts[b] else 0.0 for b in range(bins)]
    return projections


def backproject_shadow_map(
    ref_proj: Dict[float, List[float]],
    obs_proj: Dict[float, List[float]],
    size: Tuple[int, int],
    *,
    grid_step: int = 1,
) -> Dict[str, Any]:
    """Back-project multi-angle projection differences to locate the strongest shadow (x, y)."""
    if not isinstance(ref_proj, dict) or not isinstance(obs_proj, dict) or not ref_proj:
        raise ValueError("ref_proj and obs_proj must be non-empty dicts")
    if set(ref_proj) != set(obs_proj):
        raise ValueError("ref_proj and obs_proj must have matching angles")
    if not isinstance(size, (tuple, list)) or len(size) != 2 or any(type(v) is not int or v <= 0 for v in size):
        raise ValueError("size must be a 2-tuple of positive integers (width, height)")
    if type(grid_step) is not int or grid_step < 1:
        raise ValueError("grid_step must be a positive integer")

    width, height = size
    cx = (width - 1) * 0.5
    cy = (height - 1) * 0.5
    half_diag = max(1e-9, 0.5 * math.hypot(width, height))

    diffs: Dict[float, List[float]] = {}
    bins: int | None = None
    for angle, r_vals in ref_proj.items():
        o_vals = obs_proj[angle]
        if not isinstance(r_vals, list) or not isinstance(o_vals, list) or len(r_vals) != len(o_vals) or not r_vals:
            raise ValueError(f"mismatched projection bins at angle {angle}")
        if bins is None:
            bins = len(r_vals)
        elif len(r_vals) != bins:
            raise ValueError("all angles must have the same bin count")
        if not all(_finite_number(v) for v in r_vals + o_vals):
            raise ValueError("projection values must be finite")
        diffs[float(angle)] = [abs(float(o) - float(r)) for r, o in zip(r_vals, o_vals)]

    assert bins is not None
    n_angles = len(diffs)
    angle_trig = [(math.cos(math.radians(a)), math.sin(math.radians(a)), d) for a, d in diffs.items()]

    peak_xy = (0, 0)
    max_shadow = -1.0
    total_energy = 0.0
    samples = 0
    for y in range(0, height, grid_step):
        dy = y - cy
        for x in range(0, width, grid_step):
            dx = x - cx
            score = 0.0
            for cos_a, sin_a, d_vals in angle_trig:
                u = dx * cos_a + dy * sin_a
                t = (u / half_diag + 1.0) * 0.5
                b = min(bins - 1, max(0, int(t * bins)))
                score += d_vals[b]
            score /= n_angles
            total_energy += score
            samples += 1
            if score > max_shadow:
                max_shadow = score
                peak_xy = (x, y)

    return {
        "peak_xy": peak_xy,
        "max_shadow": round(max_shadow, 9),
        "mean_shadow": round(total_energy / max(1, samples), 9),
        "angles_count": n_angles,
    }
