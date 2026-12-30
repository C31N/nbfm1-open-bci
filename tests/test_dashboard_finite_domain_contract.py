# SPDX-License-Identifier: AGPL-3.0-only
"""Synthetic display-only telemetry range tests; no devices or listeners."""
from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import replace
from typing import Any
from pathlib import Path
import importlib.util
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
    return t.Telemetry(0, 1.0, 2.0, 0.5, "LOCKED",
                       np.array([-1, 0, 1, -0.25], dtype=np.float32),
                       np.zeros(4, dtype=np.float32), 0, 0)


def invalid_frames() -> Iterator[tuple[str, t.Telemetry]]:
    value = sample()
    yield "latency", replace(value, latency_ms=-0.125)
    yield "p99", replace(value, p99_ms=-1.0)
    yield "probability below", replace(value, intent_probability=-0.125)
    yield "probability above", replace(value, intent_probability=1.125)
    for i in range(4):
        std = np.zeros(4, dtype=np.float32)
        std[i] = -0.01
        yield f"negative std {i}", replace(value, motor_std=std)


class FakeTable:
    def __init__(self, title: str) -> None: self.rows = []
    def add_column(self, name: str) -> None: pass
    def add_row(self, key: str, value: str) -> None: self.rows.append((key, value))


class DisplayDomain(unittest.TestCase):
    def test_domain_transform_rejects_each_finite_invalid_measurement(self) -> None:
        for name, value in invalid_frames():
            with self.subTest(field=name), self.assertRaises(d.TelemetryValuesInvalid):
                d.as_dict(value)

    def test_valid_boundaries_and_negative_velocity(self) -> None:
        for p in (0.0, 0.5, 1.0):
            value = replace(sample(), latency_ms=-0.0, p99_ms=1e6,
                            intent_probability=p, motor_std=np.array([0, 1, 2, 1e6], dtype=np.float32))
            result = d.as_dict(value)
            self.assertEqual(result["intent_probability"], p)
            self.assertEqual(result["motor"]["vx"], -1)
            self.assertEqual(result["motor_std"]["grip"], 1e6)

    def test_real_mmap_web_handler_without_optional_dependencies(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "fixture")
            writer = t.TelemetryWriter(path)
            readers = []
            seen = []
            class FakeHTTPException(Exception):
                def __init__(self, status_code: int, detail: str) -> None:
                    self.status_code, self.detail = status_code, detail
            class FakeFastAPI:
                def __init__(self, **kwargs: object) -> None: self.routes = {}
                def get(self, route: str) -> Callable[[Callable[[], dict[str, Any]]], Callable[[], dict[str, Any]]]:
                    def register(fn: Callable[[], dict[str, Any]]) -> Callable[[], dict[str, Any]]:
                        self.routes[route] = fn
                        return fn
                    return register
            def receiver(app: Any, **kwargs: object) -> None:
                handler = app.routes["/api/telemetry"]
                for name, bad in invalid_frames():
                    writer.write(bad)
                    try:
                        value = handler()
                        seen.append((name, 200, value))
                    except FakeHTTPException as exc:
                        seen.append((name, exc.status_code, {"detail": exc.detail}))
                writer.write(sample())
                seen.append(("recovered", 200, handler()))
            def factory(p: str) -> t.TelemetryReader:
                reader = t.TelemetryReader(p)
                readers.append(reader)
                return reader
            fastapi = types.ModuleType("fastapi")
            fastapi.FastAPI, fastapi.HTTPException = FakeFastAPI, FakeHTTPException
            uvicorn = types.ModuleType("uvicorn")
            uvicorn.run = receiver
            try:
                with patch.object(d, "TelemetryReader", side_effect=factory), patch.dict(sys.modules, {"fastapi": fastapi, "uvicorn": uvicorn}):
                    d.web(path, "127.0.0.1", 0)
                for name, status, result in seen[:-1]:
                    with self.subTest(field=name):
                        self.assertEqual(status, 503)
                        self.assertEqual(result, {"detail": "Telemetry contains invalid measurements"})
                self.assertEqual(seen[-1][1], 200)
                self.assertEqual(seen[-1][2]["state"], "LOCKED")
            finally:
                for reader in readers:
                    reader.close()
                writer.close()

    @unittest.skipUnless(all(importlib.util.find_spec(name) for name in ("fastapi", "httpx", "uvicorn")), "optional web test dependencies unavailable")
    def test_real_mmap_web_route_rejects_invalid_and_recovers(self) -> None:
        from fastapi.testclient import TestClient
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "fixture")
            writer = t.TelemetryWriter(path)
            readers = []
            seen = []

            def receiver(app: Any, **kwargs: object) -> None:
                with TestClient(app) as client:
                    for name, bad in invalid_frames():
                        writer.write(bad)
                        response = client.get("/api/telemetry")
                        seen.append((name, response.status_code, response.json()))
                    writer.write(sample())
                    response = client.get("/api/telemetry")
                    seen.append(("recovered", response.status_code, response.json()))

            def factory(p: str) -> t.TelemetryReader:
                reader = t.TelemetryReader(p)
                readers.append(reader)
                return reader

            try:
                with patch.object(d, "TelemetryReader", side_effect=factory), patch("uvicorn.run", side_effect=receiver):
                    d.web(path, "127.0.0.1", 0)
                for name, status, result in seen[:-1]:
                    with self.subTest(field=name):
                        self.assertEqual(status, 503)
                        self.assertEqual(result, {"detail": "Telemetry contains invalid measurements"})
                self.assertEqual(seen[-1][1], 200)
                self.assertEqual(seen[-1][2]["state"], "LOCKED")
            finally:
                for reader in readers:
                    reader.close()
                writer.close()

    def test_real_mmap_terminal_rejects_invalid_and_recovers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "fixture")
            writer = t.TelemetryWriter(path)
            frames = [value for _, value in invalid_frames()] + [sample()]
            rows = []
            class FakeLive:
                def __init__(self, table: FakeTable, refresh_per_second: int) -> None: rows.append(table.rows)
                def __enter__(self) -> FakeLive: return self
                def __exit__(self, *args: object) -> None: pass
                def update(self, table: FakeTable) -> None:
                    rows.append(table.rows)
                    if not frames: raise KeyboardInterrupt
                    writer.write(frames.pop(0))
            rich = types.ModuleType("rich")
            live = types.ModuleType("rich.live")
            table = types.ModuleType("rich.table")
            live.Live = FakeLive
            table.Table = FakeTable
            try:
                writer.write(frames.pop(0))
                with patch.dict(sys.modules, {"rich": rich, "rich.live": live, "rich.table": table}), patch.object(d.time, "sleep"):
                    d.terminal(path)
                for row in rows[:-1]:
                    self.assertEqual(row, [("State", "Telemetry unavailable: invalid measurements")])
                self.assertEqual(rows[-1][0], ("State", "LOCKED"))
            finally:
                writer.close()


if __name__ == "__main__":
    unittest.main()
