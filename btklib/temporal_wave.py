"""Temporal response-time & event-interval wave sensors for BrowserTestKit (stdlib only).

Normalizes interaction timing sequences (ms) into 1D waves and detects latency
spikes or freeze bursts before triggering full diagnostics.
"""

from __future__ import annotations

import statistics
from typing import Any, Dict, Iterable, List

from btklib.element_overlay import _finite_number


def _validate_samples(samples_ms: Iterable[float]) -> List[float]:
    if isinstance(samples_ms, (str, bytes)) or not hasattr(samples_ms, "__iter__"):
        raise ValueError("samples_ms must be an iterable of finite numbers")
    vals: List[float] = []
    for item in samples_ms:
        if not _finite_number(item) or float(item) < 0.0:
            raise ValueError("samples_ms must contain finite nonnegative numbers")
        vals.append(float(item))
    if not vals:
        raise ValueError("samples_ms must not be empty")
    return vals


def timing_wave(samples_ms: Iterable[float], *, baseline_ms: float | None = None) -> List[float]:
    """Normalize timing samples by ``baseline_ms`` (default: positive median)."""
    vals = _validate_samples(samples_ms)
    if baseline_ms is None:
        base = statistics.median(vals)
        if base <= 0.0:
            base = max(vals) if max(vals) > 0.0 else 1.0
    else:
        if not _finite_number(baseline_ms) or float(baseline_ms) <= 0.0:
            raise ValueError("baseline_ms must be a finite positive number")
        base = float(baseline_ms)
    return [round(v / base, 9) for v in vals]


def spike_gate(
    samples_ms: Iterable[float],
    *,
    max_ratio: float = 3.0,
    min_abs_ms: float = 50.0,
) -> Dict[str, Any]:
    """Detect latency spikes exceeding ``max(min_abs_ms, baseline * max_ratio)``."""
    vals = _validate_samples(samples_ms)
    if not _finite_number(max_ratio) or float(max_ratio) <= 1.0:
        raise ValueError("max_ratio must be > 1.0")
    if not _finite_number(min_abs_ms) or float(min_abs_ms) < 0.0:
        raise ValueError("min_abs_ms must be nonnegative")

    base = statistics.median(vals)
    threshold = max(float(min_abs_ms), base * float(max_ratio))
    spike_indices = [i for i, v in enumerate(vals) if v > threshold]
    return {
        "triggered": bool(spike_indices),
        "spike_indices": spike_indices,
        "baseline_ms": base,
        "threshold_ms": threshold,
        "max_ms": max(vals),
    }
