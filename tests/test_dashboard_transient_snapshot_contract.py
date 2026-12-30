# SPDX-License-Identifier: AGPL-3.0-only
"""Display-only retry exhaustion on fabricated mmap pages."""
from __future__ import annotations

from pathlib import Path
import struct
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bin"))
import dashboard as d
import telemetry_ipc as t


def sample() -> t.Telemetry:
    z = np.zeros(4, dtype=np.float32)
    return t.Telemetry(0, 1.0, 2.0, 0.0, "LOCKED", z, z, 0, 0)


class FakeTable:
    def __init__(self, title: str) -> None:
        self.rows = []

    def add_column(self, name: str) -> None:
        pass

    def add_row(self, key: str, value: str) -> None:
        self.rows.append((key, value))


class SnapshotDisplayTest(unittest.TestCase):
    def test_reader_retry_exhausted_is_distinct_from_corruption(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = str(Path(tmp) / "fixture")
            w = t.TelemetryWriter(p)
            r = t.TelemetryReader(p)
            try:
                struct.pack_into("<Q", w.mm, 8, 1)
                with self.assertRaises(RuntimeError) as caught:
                    r.read(retries=2)
                self.assertEqual(type(caught.exception).__name__, "TelemetrySnapshotUnstable")
                w.write(sample())
                self.assertEqual(r.read().latency_ms, 1)
                w.mm[:8] = b"INVALID!"
                with self.assertRaisesRegex(RuntimeError, "invalid telemetry magic") as corrupt:
                    r.read()
                self.assertNotEqual(type(corrupt.exception).__name__, "TelemetrySnapshotUnstable")
            finally:
                r.close()
                w.close()

    def test_terminal_waits_then_recovers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = str(Path(tmp) / "fixture")
            w = t.TelemetryWriter(p)
            rows = []
            struct.pack_into("<Q", w.mm, 8, 1)

            class FakeLive:
                def __init__(self, table: FakeTable, refresh_per_second: int) -> None:
                    rows.append(table.rows)

                def __enter__(self) -> FakeLive:
                    return self

                def update(self, table: FakeTable) -> None:
                    rows.append(table.rows)
                    if len(rows) == 2:
                        w.write(sample())
                    else:
                        raise KeyboardInterrupt

                def __exit__(self, *args: object) -> None:
                    pass

            rich = types.ModuleType("rich")
            live = types.ModuleType("rich.live")
            table = types.ModuleType("rich.table")
            live.Live = FakeLive
            table.Table = FakeTable
            readers = []

            def factory(path: str) -> t.TelemetryReader:
                reader = t.TelemetryReader(path)
                readers.append(reader)
                return reader

            try:
                with patch.dict(sys.modules, {"rich": rich, "rich.live": live, "rich.table": table}), patch.object(d.time, "sleep"), patch.object(d, "TelemetryReader", side_effect=factory):
                    d.terminal(p)
                self.assertEqual(rows[0], [("State", "Telemetry temporarily unavailable: unstable snapshot")])
                self.assertEqual(rows[1], rows[0])
                self.assertEqual(rows[2][0], ("State", "LOCKED"))
                self.assertTrue(readers[0].mm.closed)
            finally:
                for reader in readers:
                    if not reader.mm.closed:
                        reader.close()
                w.close()


if __name__ == "__main__":
    unittest.main()
