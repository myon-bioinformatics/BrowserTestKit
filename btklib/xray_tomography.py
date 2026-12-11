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
        out.append(float(a) % 180.0)
    if not out:
        raise ValueError("angles_deg must not be empty")
    if len(set(out)) != len(out):
        raise ValueError("projection axes must be distinct modulo 180 degrees")
    return tuple(out)


def multi_angle_projections(
    image,
    *,
    angles_deg: Iterable[float] = (0.0, 45.0, 90.0, 135.0),
    bins: int = 32,
) -> Dict[str, Any]:
    """Return image size and RGB luminance projections; None marks empty bins.

    Angles are normalized modulo 180 degrees. This is a lossy diagnostic,
    not a pixel equality or alpha-channel comparison.
    """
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

    projections: Dict[float, List[float | None]] = {}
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
        projections[angle] = [round(sums[b] / counts[b], 9) if counts[b] else None for b in range(bins)]
    return {"size": (width, height), "projections": projections}


def backproject_shadow_map(
    reference: Dict[str, Any],
    observed: Dict[str, Any],
    *,
    grid_step: int = 1,
) -> Dict[str, Any]:
    """Back-project matching projection evidence on its declared pixel grid.

    A zero result means no sampled projection difference, not image equality.
    A coarse grid samples only the reported number of points.
    """
    for receipt in (reference, observed):
        if not isinstance(receipt, dict) or set(receipt) != {"size", "projections"}:
            raise ValueError("projection evidence requires size and projections")
        size = receipt["size"]
        if not isinstance(size, (tuple, list)) or len(size) != 2 or any(type(v) is not int or v <= 0 for v in size):
            raise ValueError("size must contain positive integer dimensions")
        values = receipt["projections"]
        if not isinstance(values, dict) or not values:
            raise ValueError("projections must be non-empty")
        if any(not _finite_number(a) or not 0 <= a < 180 for a in values):
            raise ValueError("projection axes must be finite and canonical")
    size = reference["size"]
    if tuple(size) != tuple(observed["size"]):
        raise ValueError("projection image dimensions must match")
    ref_proj, obs_proj = reference["projections"], observed["projections"]
    if set(ref_proj) != set(obs_proj):
        raise ValueError("projections must have matching angles")
    if type(grid_step) is not int or grid_step < 1:
        raise ValueError("grid_step must be a positive integer")

    width, height = size
    cx = (width - 1) * 0.5
    cy = (height - 1) * 0.5
    half_diag = max(1e-9, 0.5 * math.hypot(width, height))

    diffs: Dict[float, List[float | None]] = {}
    bins: int | None = None
    for angle, r_vals in ref_proj.items():
        o_vals = obs_proj[angle]
        if not isinstance(r_vals, list) or not isinstance(o_vals, list) or len(r_vals) != len(o_vals) or not 4 <= len(r_vals) <= 256:
            raise ValueError(f"mismatched projection bins at angle {angle}")
        if bins is None:
            bins = len(r_vals)
        elif len(r_vals) != bins:
            raise ValueError("all angles must have the same bin count")
        differences: List[float | None] = []
        for r, o in zip(r_vals, o_vals, strict=True):
            if r is None or o is None:
                if r is not None or o is not None:
                    raise ValueError("projection observation masks must match")
                differences.append(None)
            else:
                if not all(_finite_number(v) and 0 <= v <= 1 for v in (r, o)):
                    raise ValueError("projection values must be finite normalized luminance")
                differences.append(abs(float(o) - float(r)))
        if all(v is None for v in differences):
            raise ValueError("projection axis has no observations")
        diffs[float(angle)] = differences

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
                delta = d_vals[b]
                if delta is None:
                    raise ValueError("missing projection observation for sampled pixel")
                score += delta
            score /= n_angles
            total_energy += score
            samples += 1
            if score > max_shadow:
                max_shadow = score
                peak_xy = (x, y)

    return {
        "peak_xy": peak_xy if max_shadow > 0 else None,
        "max_shadow": round(max_shadow, 9),
        "mean_shadow": round(total_energy / max(1, samples), 9),
        "angles_count": n_angles,
        "sampled_points": samples,
        "grid_step": grid_step,
    }
