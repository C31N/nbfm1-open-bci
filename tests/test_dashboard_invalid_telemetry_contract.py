# SPDX-License-Identifier: AGPL-3.0-only
"""Synthetic display-only telemetry; no hardware, listener or actions."""
from __future__ import annotations

from dataclasses import replace
from collections.abc import Iterator
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bin"))
import dashboard as d
import telemetry_ipc as t


def fixture() -> t.Telemetry:
    return t.Telemetry(0, 1.25, 2.5, 0.0, "LOCKED", np.zeros(4, dtype=np.float32),
                       np.zeros(4, dtype=np.float32), 0, 0)


def bad_frames() -> Iterator[tuple[str, t.Telemetry]]:
    value = fixture()
    for number in (float("nan"), float("inf"), float("-inf")):
        for field in ("latency_ms", "p99_ms", "intent_probability"):
            yield field, replace(value, **{field: number})
        for field in ("motor", "motor_std"):
            for i in range(4):
                values = np.zeros(4, dtype=np.float32)
                values[i] = number
                yield f"{field}[{i}]", replace(value, **{field: values})


class FakeTable:
    def __init__(self, title: str) -> None:
        self.rows = []

    def add_column(self, name: str) -> None:
        pass

    def add_row(self, key: str, value: str) -> None:
        self.rows.append((key, value))


class DashboardInvalidTelemetryContract(unittest.TestCase):
    def test_bad_values_are_explicitly_rejected_by_json_transform(self) -> None:
        for name, bad in bad_frames():
            with self.subTest(field=name):
                with self.assertRaisesRegex(ValueError, "non-finite"):
                    d.as_dict(bad)
        self.assertEqual(d.as_dict(fixture())["latency_ms"], 1.25)
        self.assertEqual(d.as_dict(fixture())["motor_std"]["grip"], 0.0)

    def test_terminal_unavailable_and_recovery(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "synthetic-page"
            writer = t.TelemetryWriter(str(path))
            rows = []
            samples = [bad for _, bad in bad_frames()] + [fixture()]
            class FakeLive:
                def __init__(self, initial: FakeTable, refresh_per_second: int) -> None:
                    rows.append(initial.rows)

                def __enter__(self) -> FakeLive:
                    return self

                def update(self, table: FakeTable) -> None:
                    rows.append(table.rows)
                    next_sample()

                def __exit__(self, *args: object) -> None:
                    pass

            def next_sample() -> None:
                if not samples:
                    raise KeyboardInterrupt
                writer.write(samples.pop(0))

            rich = types.ModuleType("rich")
            live = types.ModuleType("rich.live")
            table = types.ModuleType("rich.table")
            live.Live = FakeLive
            table.Table = FakeTable
            try:
                next_sample()
                # The constructor and first update see the first frame, then
                # subsequent updates see every remaining invalid frame.
                with patch.dict(sys.modules, {"rich": rich, "rich.live": live, "rich.table": table}), patch.object(d.time, "sleep"):
                    d.terminal(str(path))
                self.assertEqual(len(rows), 35)
                for row in rows[:-1]:
                    self.assertEqual(row, [("State", "Telemetry unavailable: invalid measurements")])
                self.assertEqual(rows[-1][0], ("State", "LOCKED"))
                self.assertEqual(rows[-1][2], ("Latency", "1.250 ms"))
            finally:
                writer.close()


if __name__ == "__main__":
    unittest.main()
