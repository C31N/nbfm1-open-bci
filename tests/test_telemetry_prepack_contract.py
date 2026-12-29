# SPDX-License-Identifier: AGPL-3.0-only
"""Synthetic mmap only: a rejected frame must not invalidate prior bytes."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"bin"))
import telemetry_ipc as t


def fixture(sequence: int = 0) -> t.Telemetry:
    return t.Telemetry(123456789 + sequence, 1.25, 2.5, 0.0, "LOCKED",
                       np.zeros(4,dtype=np.float32), np.zeros(4,dtype=np.float32),
                       sequence, 0)


def invalid_frames() -> list[tuple[str,t.Telemetry]]:
    valid=fixture(1)
    return [
        ("motor shape",replace(valid,motor=np.zeros(3,dtype=np.float32))),
        ("std shape",replace(valid,motor_std=np.zeros(5,dtype=np.float32))),
        ("unknown state",replace(valid,state="INVALID")),
        ("timestamp range",replace(valid,timestamp_ns=-1)),
        ("frame count range",replace(valid,frame_sequence=2**64)),
        ("trigger count range",replace(valid,trigger_count=-1)),
        ("scalar overflow",replace(valid,latency_ms=1e100)),
        ("second scalar overflow",replace(valid,p99_ms=1e100)),
    ]


class TelemetryPrepackContract(unittest.TestCase):
    def assert_frame(self, reader: t.TelemetryReader, expected: t.Telemetry) -> None:
        actual=reader.read()
        self.assertEqual(actual.timestamp_ns,expected.timestamp_ns)
        self.assertEqual(actual.latency_ms,expected.latency_ms)
        self.assertEqual(actual.p99_ms,expected.p99_ms)
        self.assertEqual(actual.intent_probability,expected.intent_probability)
        self.assertEqual(actual.state,expected.state)
        self.assertEqual(actual.frame_sequence,expected.frame_sequence)
        self.assertEqual(actual.trigger_count,expected.trigger_count)
        np.testing.assert_array_equal(actual.motor,expected.motor)
        np.testing.assert_array_equal(actual.motor_std,expected.motor_std)

    def test_rejected_frame_preserves_existing_snapshot(self) -> None:
        for name,bad in invalid_frames():
            with self.subTest(case=name), tempfile.TemporaryDirectory() as tmp:
                p=Path(tmp)/"synthetic-page"
                writer=t.TelemetryWriter(str(p));reader=t.TelemetryReader(str(p))
                try:
                    valid=fixture(0);writer.write(valid);before=p.read_bytes()
                    with self.assertRaises((ValueError,TypeError,KeyError,OverflowError,struct.error)):
                        writer.write(bad)
                    self.assertEqual(p.read_bytes(),before)
                    self.assert_frame(reader,valid)
                    self.assertEqual(t.PREFIX_STRUCT.unpack_from(before,0)[1],2)
                    next_frame=fixture(2);writer.write(next_frame)
                    self.assertEqual(t.PREFIX_STRUCT.unpack_from(p.read_bytes(),0)[1],4)
                    self.assert_frame(reader,next_frame)
                finally:
                    reader.close();writer.close()

    def test_rejected_first_frame_never_changes_prefix(self) -> None:
        for name,bad in invalid_frames():
            with self.subTest(case=name), tempfile.TemporaryDirectory() as tmp:
                p=Path(tmp)/"synthetic-page"
                writer=t.TelemetryWriter(str(p))
                try:
                    before=p.read_bytes()
                    self.assertEqual(t.PREFIX_STRUCT.unpack_from(before,0)[1],0)
                    with patch.object(t.struct,"pack_into",wraps=t.struct.pack_into) as marker:
                        with self.assertRaises((ValueError,TypeError,KeyError,OverflowError,struct.error)):
                            writer.write(bad)
                    marker.assert_not_called()
                    self.assertEqual(p.read_bytes(),before)
                finally:
                    writer.close()

    def test_valid_wire_body_and_even_sequence_unchanged(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"synthetic-page"
            writer=t.TelemetryWriter(str(p));reader=t.TelemetryReader(str(p))
            try:
                for i in range(3):
                    value=fixture(i);writer.write(value)
                    raw=p.read_bytes()
                    self.assertEqual(len(raw),t.PAGE_BYTES)
                    self.assertEqual(raw[:16],t.PREFIX_STRUCT.pack(t.MAGIC,2*(i+1)))
                    expect=t.BODY_STRUCT.pack(value.timestamp_ns,1.25,2.5,0.0,0,
                                              0,0,0,0,0,0,0,0,i,0)
                    self.assertEqual(raw[16:16+len(expect)],expect)
                    self.assertEqual(raw[16+len(expect):],b"\0"*(t.PAGE_BYTES-16-len(expect)))
                    self.assert_frame(reader,value)
            finally:
                reader.close();writer.close()

    def test_existing_odd_sequence_recovery_unchanged(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"synthetic-page";writer=t.TelemetryWriter(str(p))
            reader=t.TelemetryReader(str(p))
            try:
                writer.write(fixture(0))
                # Simulated interrupted writer marker, no external process.
                struct.pack_into("<Q",writer.mm,8,3)
                with self.assertRaises(RuntimeError):reader.read(1)
                valid=fixture(1);writer.write(valid)
                self.assertEqual(t.PREFIX_STRUCT.unpack_from(p.read_bytes(),0)[1],6)
                self.assert_frame(reader,valid)
            finally:
                reader.close();writer.close()

    def test_sequence_exhaustion_preserves_even_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"synthetic-page";writer=t.TelemetryWriter(str(p))
            reader=t.TelemetryReader(str(p))
            try:
                valid=fixture(0);writer.write(valid)
                struct.pack_into("<Q",writer.mm,8,2**64-2)
                before=p.read_bytes()
                with self.assertRaises((OverflowError,struct.error)):
                    writer.write(fixture(1))
                self.assertEqual(p.read_bytes(),before)
                self.assert_frame(reader,valid)
            finally:
                reader.close();writer.close()


if __name__=="__main__":unittest.main()
