# SPDX-License-Identifier: AGPL-3.0-only
"""Synthetic timestamp and pacing contract; only disposable generated rings."""
from __future__ import annotations

from collections import Counter
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bin"))
import bci_signal_simulator as sim
from ring_protocol import RawRingReader, parse_slot


class SimulatorTimestampContract(unittest.TestCase):
    def assert_cli_timing(self, fs: int, seconds: str, expected: int) -> None:
        with tempfile.TemporaryDirectory(prefix="synthetic-timing-") as tmp:
            ring = Path(tmp) / "ring"
            proc = subprocess.run(
                [sys.executable, "-B", str(ROOT / "bin/bci_signal_simulator.py"),
                 "--ring", str(ring), "--slot-count", "64", "--fs", str(fs),
                 "--seconds", seconds, "--seed", "7", "--no-realtime"],
                capture_output=True, timeout=15, check=False,
                env={**os.environ, "OPENBLAS_NUM_THREADS": "1"},
            )
            self.assertEqual(proc.returncode, 0, proc.stderr.decode(errors="replace"))
            reader = RawRingReader(str(ring))
            try:
                packets = []
                while True:
                    slot = reader.pop(0)
                    if slot is None:
                        break
                    packets.append(parse_slot(slot))
            finally:
                reader.close()
            self.assertEqual(len(packets), expected)
            self.assertEqual([p.sequence for p in packets], list(range(expected)))
            origin = packets[0].timestamp_ns
            offsets = [p.timestamp_ns - origin for p in packets]
            exact = [i * 1_000_000_000 // fs for i in range(expected)]
            self.assertEqual(offsets, exact)
            self.assertEqual([p.sequence for p in packets if p.fnirs_long is not None],
                             list(range(0, expected, fs // 20)))

    def test_fractional_60hz(self) -> None:
        self.assert_cli_timing(60, "0.1", 6)

    def test_fractional_3000hz(self) -> None:
        self.assert_cli_timing(3000, "0.003", 9)

    def test_fractional_44100hz(self) -> None:
        self.assert_cli_timing(44100, "0.00015", 7)

    def test_integral_default_rate(self) -> None:
        self.assert_cli_timing(1000, "0.006", 6)

    def test_integral_maximum_rate(self) -> None:
        self.assert_cli_timing(1_000_000_000, "0.000000006", 6)

    def test_realtime_wait_uses_same_exact_timeline(self) -> None:
        fs = 60
        packets = []
        checks: Counter[int] = Counter()
        closed = []

        class Writer:
            def __init__(self, *args: object) -> None:
                pass

            def push(self, slot: bytes) -> None:
                packets.append(parse_slot(slot))

            def close(self) -> None:
                closed.append(True)

        def fake_clock() -> int:
            count = len(packets)
            if count == 0:
                return 0
            checks[count] += 1
            exact = count * 1_000_000_000 // fs
            return exact - 1 if checks[count] == 1 else exact

        with (patch.object(sys, "argv", ["simulator", "--ring", "NEVER-OPENED",
                                         "--fs", str(fs), "--seconds", "0.05"]),
              patch.object(sim, "RawRingWriter", Writer),
              patch.object(sim.time, "perf_counter_ns", side_effect=fake_clock),
              patch.object(sim.time, "time_ns", return_value=10_000_000_000),
              patch.object(sim.time, "sleep", side_effect=AssertionError("unexpected sleep"))):
            sim.main()
        self.assertEqual(len(packets), 3)
        self.assertEqual(checks, {1: 2, 2: 2, 3: 2})
        self.assertEqual(closed, [True])
        self.assertEqual([p.timestamp_ns for p in packets],
                         [10_000_000_000 + i * 1_000_000_000 // fs for i in range(3)])

    def test_timestamp_now_preserves_wall_clock_values(self) -> None:
        packets = []

        class Writer:
            def __init__(self, *args: object) -> None:
                pass

            def push(self, slot: bytes) -> None:
                packets.append(parse_slot(slot))

            def close(self) -> None:
                pass

        with (patch.object(sys, "argv", ["simulator", "--ring", "NEVER-OPENED",
                                         "--fs", "60", "--seconds", "0.05",
                                         "--no-realtime", "--timestamp-now"]),
              patch.object(sim, "RawRingWriter", Writer),
              patch.object(sim.time, "time_ns",
                           side_effect=[1000, 1001, 2007, 5013])):
            sim.main()
        self.assertEqual([p.timestamp_ns for p in packets], [1001, 2007, 5013])


if __name__ == "__main__":
    unittest.main()
