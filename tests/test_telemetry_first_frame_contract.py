# SPDX-License-Identifier: AGPL-3.0-only
"""Synthetic mmap only; renderer/handler callbacks and clock are isolated."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import struct
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"bin"))
import telemetry_ipc as t
import audit_latency as audit
import dashboard


class ExpectedNotReady(RuntimeError):
    """Baseline fallback only; the new type exists in the candidate."""


NOT_READY=getattr(t,"TelemetryNotReady",ExpectedNotReady)


def fixture() -> t.Telemetry:
    return t.Telemetry(0,1.25,2.5,0.0,"LOCKED",np.zeros(4,dtype=np.float32),
                       np.zeros(4,dtype=np.float32),0,0)


class FakeClock:
    def __init__(self,writer: t.TelemetryWriter,commit: bool) -> None:
        self.now=0.0
        self.calls=0
        self.sleeps=[]
        self.writer=writer
        self.commit=commit

    def monotonic(self) -> float:
        self.calls+=1
        if self.calls>100:raise AssertionError("unbounded/busy polling")
        return self.now

    def sleep(self,delay: float) -> None:
        if delay<=0:raise AssertionError("busy polling")
        self.sleeps.append(delay)
        self.now+=delay
        if self.commit and len(self.sleeps)==1:self.writer.write(fixture())


class FakeTable:
    def __init__(self,title: str) -> None:
        self.title=title
        self.rows=[]

    def add_column(self,name: str) -> None:
        pass

    def add_row(self,metric: str,value: str) -> None:
        self.rows.append((metric,value))


class FakeHTTPException(Exception):
    def __init__(self,status_code: int,detail: str) -> None:
        super().__init__(detail)
        self.status_code=status_code
        self.detail=detail


class FakeFastAPI:
    def __init__(self,**kwargs: object) -> None:
        self.handlers={}

    def get(self,path: str) -> object:
        def register(fn: object) -> object:
            self.handlers[path]=fn
            return fn
        return register


class TelemetryFirstFrameContract(unittest.TestCase):
    def test_only_committed_sequence_is_ready_even_when_timestamp_and_frame_zero(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"page";writer=t.TelemetryWriter(str(p));reader=t.TelemetryReader(str(p))
            try:
                with self.assertRaises(NOT_READY):reader.read()
                writer.write(fixture())
                item=reader.read()
                self.assertEqual(item.timestamp_ns,0)
                self.assertEqual(item.frame_sequence,0)
                self.assertEqual(item.latency_ms,1.25)
            finally:reader.close();writer.close()

    def test_first_commit_between_prefix_reads_is_retried_not_waiting(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"page";writer=t.TelemetryWriter(str(p));reader=t.TelemetryReader(str(p))
            original=t.PREFIX_STRUCT
            class PrefixRace:
                size=original.size
                def __init__(self) -> None:
                    self.reader_calls=0

                def unpack_from(self,buffer: object,offset: int) -> tuple:
                    if buffer is reader.mm:
                        self.reader_calls+=1
                        if self.reader_calls==2:
                            writer.write(fixture())
                    return original.unpack_from(buffer,offset)
            race=PrefixRace()
            try:
                with patch.object(t,"PREFIX_STRUCT",race):
                    item=reader.read(2)
                self.assertEqual(race.reader_calls,4)
                self.assertEqual(item.frame_sequence,0)
                self.assertEqual(item.latency_ms,1.25)
            finally:reader.close();writer.close()

    def test_corrupt_zero_body_invalid_magic_and_unstable_not_reported_as_waiting(self) -> None:
        for mode in ("zero marker nonzero body","invalid magic","odd marker"):
            with self.subTest(mode=mode),tempfile.TemporaryDirectory() as tmp:
                p=Path(tmp)/"page";writer=t.TelemetryWriter(str(p));reader=t.TelemetryReader(str(p))
                try:
                    if mode=="zero marker nonzero body":writer.mm[t.PREFIX_STRUCT.size]=1
                    elif mode=="invalid magic":writer.mm[:8]=b"BADMAGIC"
                    else:struct.pack_into("<Q",writer.mm,8,1)
                    with self.assertRaises(RuntimeError) as exc:reader.read(1)
                    self.assertNotIsInstance(exc.exception,NOT_READY)
                finally:reader.close();writer.close()

    def collect(self,commit: bool) -> tuple[list[float],list[float]]:
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"page";writer=t.TelemetryWriter(str(p))
            try:
                clock=FakeClock(writer,commit)
                with patch.object(audit.time,"monotonic",side_effect=clock.monotonic),patch.object(audit.time,"sleep",side_effect=clock.sleep):
                    values,_,_,_=audit.collect_telemetry(p,duration=.003,warmup=0)
                self.assertTrue(clock.sleeps)
                self.assertLessEqual(len(clock.sleeps),7)
                return values,clock.sleeps
            finally:writer.close()

    def test_audit_no_commit_is_empty_never_zero_latency_pass(self) -> None:
        values,_=self.collect(False)
        self.assertEqual(values,[])
        stats=audit.latency_stats(values)
        self.assertEqual(stats.samples,0)
        self.assertIsNone(stats.p99_ms)

    def test_audit_first_real_frame_zero_sequence_is_not_discarded(self) -> None:
        values,_=self.collect(True)
        self.assertEqual(values,[1.25])

    def test_audit_duplicate_real_frame_zero_deduplicated_next_frame_accepted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"page";writer=t.TelemetryWriter(str(p))
            class DuplicateClock(FakeClock):
                def sleep(self,delay: float) -> None:
                    super().sleep(delay)
                    if len(self.sleeps)==2:
                        writer.write(replace(fixture(),latency_ms=2.5))
                    elif len(self.sleeps)==3:
                        writer.write(replace(fixture(),frame_sequence=1,latency_ms=3.0))
            try:
                clock=DuplicateClock(writer,True)
                with patch.object(audit.time,"monotonic",side_effect=clock.monotonic),patch.object(audit.time,"sleep",side_effect=clock.sleep):
                    values,first,last,_=audit.collect_telemetry(p,duration=.003,warmup=0)
                self.assertEqual(values,[1.25,3.0])
                self.assertEqual((first,last),(0,1))
                self.assertLessEqual(len(clock.sleeps),7)
            finally:writer.close()

    def test_audit_corruption_still_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"page";writer=t.TelemetryWriter(str(p))
            try:
                writer.mm[:8]=b"BADMAGIC"
                clock=FakeClock(writer,False)
                with patch.object(audit.time,"monotonic",side_effect=clock.monotonic),patch.object(audit.time,"sleep",side_effect=clock.sleep):
                    with self.assertRaisesRegex(RuntimeError,"invalid telemetry magic"):
                        audit.collect_telemetry(p,duration=.003,warmup=0)
            finally:writer.close()

    def test_terminal_renderer_waiting_then_normal_frame(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"page";writer=t.TelemetryWriter(str(p));renders=[]
            class FakeLive:
                def __init__(self,initial: FakeTable,refresh_per_second: int) -> None:
                    renders.append(initial.rows)

                def __enter__(self) -> FakeLive:
                    writer.write(fixture())
                    return self

                def update(self,table: FakeTable) -> None:
                    renders.append(table.rows)
                    raise KeyboardInterrupt

                def __exit__(self,*args: object) -> None:
                    pass
            rich=types.ModuleType("rich");live=types.ModuleType("rich.live");table=types.ModuleType("rich.table")
            live.Live=FakeLive;table.Table=FakeTable
            try:
                with patch.dict(sys.modules,{"rich":rich,"rich.live":live,"rich.table":table}):
                    dashboard.terminal(str(p))
                self.assertEqual(renders[0],[("State","Waiting for first telemetry frame")])
                self.assertEqual(renders[1],[("State","LOCKED"),("P(intent)","0.000"),
                                             ("Latency","1.250 ms"),("P99","2.500 ms"),
                                             ("Motor","[0.0, 0.0, 0.0, 0.0]"),
                                             ("Snapshot","TIMESTAMP UNKNOWN")])
            finally:writer.close()

    def test_web_handler_waiting_503_then_normal_dict_no_listener(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"page";writer=t.TelemetryWriter(str(p));captured=[];readers=[]
            fastapi=types.ModuleType("fastapi");fastapi.FastAPI=FakeFastAPI;fastapi.HTTPException=FakeHTTPException
            uvicorn=types.ModuleType("uvicorn")
            def fake_run(app: FakeFastAPI,**kwargs: object) -> None:
                fn=app.handlers["/api/telemetry"]
                try:captured.append(fn())
                except FakeHTTPException as e:captured.append((e.status_code,e.detail))
                writer.write(fixture())
                captured.append(fn())
                writer.mm[:8]=b"BADMAGIC"
                with self.assertRaisesRegex(RuntimeError,"invalid telemetry magic"):fn()
            def reader_factory(path: str) -> t.TelemetryReader:
                reader=t.TelemetryReader(path);readers.append(reader);return reader
            uvicorn.run=fake_run
            try:
                with patch.dict(sys.modules,{"fastapi":fastapi,"uvicorn":uvicorn}),patch.object(dashboard,"TelemetryReader",side_effect=reader_factory):
                    dashboard.web(str(p),"fixture-no-listener",0)
                self.assertEqual(captured[0],(503,"Telemetry not yet published"))
                self.assertEqual(captured[1],dashboard.as_dict(fixture()))
                self.assertEqual(captured[1]["snapshot_status"],"timestamp_unknown")
                self.assertIsNone(captured[1]["snapshot_age_ms"])
            finally:
                for reader in readers:reader.close()
                writer.close()


if __name__=="__main__":unittest.main()
