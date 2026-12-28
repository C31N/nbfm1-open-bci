# SPDX-License-Identifier: AGPL-3.0-only
"""Pure synthetic ring timeout validation, no live stream or device."""
from pathlib import Path
import math
import sys

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'bin'))
import ring_protocol as r

INVALID_TIMEOUTS=(math.nan,math.inf,-math.inf,-.01)

def safe_stop(_seconds:float)->None:
    raise RuntimeError("test safety stop: invalid timeout entered the wait loop")

@pytest.mark.parametrize('timeout',INVALID_TIMEOUTS)
def test_invalid_timeout_empty_ring_rejected_before_wait(tmp_path:Path,monkeypatch:pytest.MonkeyPatch,timeout:float)->None:
    path=str(tmp_path/'synthetic-ring')
    w=r.RawRingWriter(path,2);reader=r.RawRingReader(path)
    try:
        # Keep actual empty-ring counter reads, but never let old NaN/infinity
        # wait forever in the regression. No actual external process or device.
        with monkeypatch.context() as m:
            m.setattr(r.time,'monotonic',lambda:10.)
            m.setattr(r.time,'sleep',safe_stop)
            with pytest.raises(ValueError,match='timeout.*finite.*nonnegative'):
                reader.pop(timeout)
    finally:
        reader.close();w.close()

@pytest.mark.parametrize('timeout',INVALID_TIMEOUTS)
def test_invalid_timeout_cannot_consume_queued_slot(tmp_path:Path,timeout:float)->None:
    path=str(tmp_path/'synthetic-ring')
    w=r.RawRingWriter(path,2);reader=r.RawRingReader(path)
    payload=bytes([17])*r.BCI_DMA_SLOT_BYTES
    try:
        assert w.push(payload)
        with pytest.raises(ValueError,match='timeout.*finite.*nonnegative'):
            reader.pop(timeout)
        assert reader.pop(0)==payload
        assert reader.pop(0) is None
    finally:
        reader.close();w.close()

def test_zero_and_finite_empty_and_fifo_preserved(tmp_path:Path)->None:
    path=str(tmp_path/'synthetic-ring')
    w=r.RawRingWriter(path,2);reader=r.RawRingReader(path)
    a=bytes([1])*r.BCI_DMA_SLOT_BYTES;b=bytes([2])*r.BCI_DMA_SLOT_BYTES
    try:
        assert reader.pop(0) is None and reader.pop(.002) is None
        assert w.push(a) and w.push(b)
        assert reader.pop(-0.)==a
        assert reader.pop(.005)==b
        assert reader.pop(0) is None
    finally:
        reader.close();w.close()
