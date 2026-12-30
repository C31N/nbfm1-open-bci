# SPDX-License-Identifier: AGPL-3.0-only
from __future__ import annotations

import argparse
import math
import time
from typing import Any

from telemetry_ipc import Telemetry, TelemetryNotReady, TelemetryReader, TelemetrySnapshotUnstable


class TelemetryValuesInvalid(ValueError):
    """The snapshot contains values that cannot be displayed reliably."""


def validate_display_values(item: Telemetry) -> None:
    values = (item.latency_ms, item.p99_ms, item.intent_probability, *item.motor, *item.motor_std)
    if not all(math.isfinite(value) for value in values):
        raise TelemetryValuesInvalid("Telemetry contains non-finite measurements")
    # Finite values can still be physically meaningless: never display a
    # negative duration/dispersion or a probability outside its domain.
    # Signed motor components remain valid; no actuator path is involved.
    if item.latency_ms < 0 or item.p99_ms < 0:
        raise TelemetryValuesInvalid("Telemetry contains out-of-range latency")
    if not 0 <= item.intent_probability <= 1:
        raise TelemetryValuesInvalid("Telemetry contains out-of-range intent probability")
    if any(value < 0 for value in item.motor_std):
        raise TelemetryValuesInvalid("Telemetry contains negative uncertainty")


# The runtime publishes a Unix wall-clock timestamp with each frame.
# This is only a display freshness hint, not a device or control watchdog.
SNAPSHOT_FRESHNESS_NS = 5_000_000_000


def snapshot_age(item: Telemetry) -> tuple[str, float | None]:
    stamp = int(item.timestamp_ns)
    if stamp <= 0:
        return "timestamp_unknown", None
    age = time.time_ns() - stamp
    if age < 0:
        return "clock_invalid", None
    status = "fresh" if age <= SNAPSHOT_FRESHNESS_NS else "stale"
    return status, age / 1e6


def as_dict(item: Telemetry) -> dict[str, Any]:
    validate_display_values(item)
    status, age_ms = snapshot_age(item)
    return {
        "snapshot_status": status,
        "snapshot_age_ms": age_ms,
        "timestamp_ns": int(item.timestamp_ns),
        "latency_ms": float(item.latency_ms),
        "p99_ms": float(item.p99_ms),
        "intent_probability": float(item.intent_probability),
        "state": item.state,
        "motor": {
            "vx": float(item.motor[0]),
            "vy": float(item.motor[1]),
            "vz": float(item.motor[2]),
            "grip": float(item.motor[3]),
        },
        "motor_std": {
            "vx": float(item.motor_std[0]),
            "vy": float(item.motor_std[1]),
            "vz": float(item.motor_std[2]),
            "grip": float(item.motor_std[3]),
        },
        "frame_sequence": int(item.frame_sequence),
        "trigger_count": int(item.trigger_count),
    }


def terminal(path: str) -> None:
    from rich.live import Live
    from rich.table import Table

    reader = TelemetryReader(path)

    def render() -> Table:
        table = Table(title="NBFM-1 BCI Telemetry")
        table.add_column("Metric")
        table.add_column("Value")
        try:
            item = reader.read()
            validate_display_values(item)
        except TelemetryNotReady:
            table.add_row("State", "Waiting for first telemetry frame")
            return table
        except TelemetrySnapshotUnstable:
            table.add_row("State", "Telemetry temporarily unavailable: unstable snapshot")
            return table
        except TelemetryValuesInvalid:
            table.add_row("State", "Telemetry unavailable: invalid measurements")
            return table
        table.add_row("State", item.state)
        table.add_row("P(intent)", f"{item.intent_probability:.3f}")
        table.add_row("Latency", f"{item.latency_ms:.3f} ms")
        table.add_row("P99", f"{item.p99_ms:.3f} ms")
        table.add_row("Motor", f"{item.motor.tolist()}")
        status, age_ms = snapshot_age(item)
        label = status.upper().replace("_", " ")
        if status != "fresh":
            table.title = f"NBFM-1 BCI Telemetry — {label} SNAPSHOT"
        if age_ms is not None:
            label += f" ({age_ms:.0f} ms old)"
        table.add_row("Snapshot", label)
        return table

    with Live(render(), refresh_per_second=10) as live:
        try:
            while True:
                live.update(render())
                time.sleep(0.1)
        except KeyboardInterrupt:
            pass
        finally:
            reader.close()


def web(path: str, host: str, port: int) -> None:
    from fastapi import FastAPI, HTTPException
    import uvicorn

    reader = TelemetryReader(path)
    app = FastAPI(title="BCI Telemetry", docs_url=None, redoc_url=None)

    @app.get("/api/telemetry")
    def telemetry() -> dict[str, Any]:
        try:
            return as_dict(reader.read())
        except TelemetryNotReady as exc:
            raise HTTPException(status_code=503, detail="Telemetry not yet published") from exc
        except TelemetrySnapshotUnstable as exc:
            raise HTTPException(status_code=503, detail="Telemetry temporarily unavailable: unstable snapshot") from exc
        except TelemetryValuesInvalid as exc:
            raise HTTPException(status_code=503, detail="Telemetry contains invalid measurements") from exc

    @app.get("/")
    def root() -> dict[str, str]:
        return {"service": "NBFM-1 BCI telemetry", "endpoint": "/api/telemetry"}

    uvicorn.run(app, host=host, port=port, access_log=False)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--telemetry", default="/dev/shm/bci/telemetry")
    parser.add_argument("--mode", choices=["terminal", "web"], default="terminal")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8088)
    args = parser.parse_args()
    if args.mode == "web":
        web(args.telemetry, args.host, args.port)
    else:
        terminal(args.telemetry)


if __name__ == "__main__":
    main()
