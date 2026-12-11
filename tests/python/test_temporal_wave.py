"""Unit tests for btklib.temporal_wave."""

from __future__ import annotations

import math
import unittest

from btklib.temporal_wave import spike_gate, timing_wave


class TemporalWaveTests(unittest.TestCase):
    def test_timing_wave_and_spike_gate_detect_latency_burst(self) -> None:
        steady = [12.0, 14.0, 13.0, 15.0, 11.0, 13.0]
        w_steady = timing_wave(steady)
        self.assertEqual(len(w_steady), 6)
        gate_ok = spike_gate(steady, max_ratio=3.0, min_abs_ms=50.0)
        self.assertFalse(gate_ok["triggered"])
        self.assertEqual(gate_ok["spike_indices"], [])

        spiked = [12.0, 14.0, 185.0, 13.0, 220.0, 13.0]
        gate_hit = spike_gate(spiked, max_ratio=3.0, min_abs_ms=50.0)
        self.assertTrue(gate_hit["triggered"])
        self.assertEqual(gate_hit["spike_indices"], [2, 4])

    def test_invalid_inputs_rejected(self) -> None:
        with self.assertRaises(ValueError):
            timing_wave([])
        with self.assertRaises(ValueError):
            timing_wave([10.0, math.nan])
        with self.assertRaises(ValueError):
            timing_wave([True, 10.0])  # type: ignore[list-item]
        with self.assertRaises(ValueError):
            timing_wave([10.0], baseline_ms=0.0)
        with self.assertRaises(ValueError):
            spike_gate([10.0], max_ratio=0.5)


if __name__ == "__main__":
    unittest.main()
