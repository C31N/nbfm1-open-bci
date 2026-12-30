# SPDX-License-Identifier: AGPL-3.0-only
"""Read-only dashboard snapshot age contract on synthetic mmap files."""
from __future__ import annotations

from dataclasses import replace
import importlib.util
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch
from typing import Any

import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bin"))
import dashboard as d
import telemetry_ipc as t

NOW = 1_800_000_000_000_000_000

def fixture(ts: int) -> t.Telemetry:
    return t.Telemetry(ts, 1.0, 2.0, 0.5, "LOCKED",
                       np.zeros(4, dtype=np.float32), np.zeros(4, dtype=np.float32), 1, 0)

class SnapshotAge(unittest.TestCase):
    def test_age_boundaries(self) -> None:
        for ts, status, age in (
            (NOW, "fresh", 0.0),
            (NOW-1_000_000, "fresh", 1.0),
            (NOW-5_000_000_000, "fresh", 5000.0),
            (NOW-5_000_000_001, "stale", 5000.000001),
            (NOW-60_000_000_000, "stale", 60000.0),
            (0, "timestamp_unknown", None),
            (NOW+1, "clock_invalid", None),
            (NOW+10**10, "clock_invalid", None),
        ):
            with self.subTest(status=status, ts=ts), patch.object(d.time, "time_ns", return_value=NOW):
                item = d.as_dict(fixture(ts))
                self.assertEqual(item["snapshot_status"], status)
                self.assertEqual(item["snapshot_age_ms"], age)
                self.assertEqual(item["state"], "LOCKED")

    def test_real_mmap_no_new_frame_becomes_stale_then_recovers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = str(Path(tmp)/"page")
            writer, reader = t.TelemetryWriter(p), t.TelemetryReader(p)
            try:
                writer.write(fixture(NOW))
                for now, expected in ((NOW, "fresh"), (NOW+5_000_000_001, "stale")):
                    with patch.object(d.time, "time_ns", return_value=now):
                        self.assertEqual(d.as_dict(reader.read())["snapshot_status"], expected)
                writer.write(replace(fixture(NOW+6_000_000_000), frame_sequence=2))
                with patch.object(d.time, "time_ns", return_value=NOW+6_000_000_000):
                    result=d.as_dict(reader.read())
                    self.assertEqual(result["snapshot_status"], "fresh")
                    self.assertEqual(result["frame_sequence"], 2)
            finally:
                reader.close()
                writer.close()

    @unittest.skipUnless(all(importlib.util.find_spec(name) for name in ("fastapi", "httpx", "uvicorn")), "optional web test dependencies unavailable")
    def test_real_web_route_stale_then_recovers(self) -> None:
        from fastapi.testclient import TestClient
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "page")
            writer = t.TelemetryWriter(path)
            readers: list[t.TelemetryReader] = []
            seen: list[tuple[int, dict[str, Any]]] = []

            def factory(p: str) -> t.TelemetryReader:
                reader = t.TelemetryReader(p)
                readers.append(reader)
                return reader

            def receive(app: Any, **kwargs: object) -> None:
                with TestClient(app) as client:
                    writer.write(fixture(NOW))
                    for now in (NOW, NOW+5_000_000_001):
                        with patch.object(d.time, "time_ns", return_value=now):
                            response = client.get("/api/telemetry")
                            seen.append((response.status_code, response.json()))
                    writer.write(fixture(NOW+6_000_000_000))
                    with patch.object(d.time, "time_ns", return_value=NOW+6_000_000_000):
                        response = client.get("/api/telemetry")
                        seen.append((response.status_code, response.json()))

            try:
                with patch.object(d, "TelemetryReader", side_effect=factory), patch("uvicorn.run", side_effect=receive):
                    d.web(path, "127.0.0.1", 0)
                self.assertEqual([status for status, _ in seen], [200, 200, 200])
                self.assertEqual([value["snapshot_status"] for _, value in seen], ["fresh", "stale", "fresh"])
                self.assertEqual([value["snapshot_age_ms"] for _, value in seen], [0.0, 5000.000001, 0.0])
            finally:
                for reader in readers:
                    reader.close()
                writer.close()

    def test_terminal_marks_stale_snapshot_in_title_and_row(self) -> None:
        seen: list[Any] = []
        class Table:
            def __init__(self, title: str) -> None:
                self.title = title
                self.rows: list[tuple[str, str]] = []
            def add_column(self, name: str) -> None: pass
            def add_row(self, k: str, v: str) -> None: self.rows.append((k,v))
        class Live:
            def __init__(self, table: Table, **kw: object) -> None: seen.append(table)
            def __enter__(self) -> Live: return self
            def __exit__(self, *exc: object) -> None: pass
            def update(self, table: Table) -> None:
                seen.append(table)
                raise KeyboardInterrupt
        rich=types.ModuleType("rich")
        live = types.ModuleType("rich.live")
        live.Live = Live
        table = types.ModuleType("rich.table")
        table.Table = Table
        with tempfile.TemporaryDirectory() as tmp:
            path=str(Path(tmp)/"page")
            writer=t.TelemetryWriter(path)
            try:
                writer.write(fixture(NOW-6_000_000_000))
                with patch.object(d.time, "time_ns", return_value=NOW),patch.dict(sys.modules, {"rich":rich,"rich.live":live,"rich.table":table}):
                    d.terminal(path)
            finally:
                writer.close()
        self.assertIn("STALE", seen[0].title)
        self.assertIn(("Snapshot", "STALE (6000 ms old)"), seen[0].rows)

if __name__=="__main__":
    unittest.main()
