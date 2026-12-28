# SPDX-License-Identifier: AGPL-3.0-only
"""Synthetic stable counter integrity and unlocked read interleaving checks."""
import sys
from pathlib import Path
from unittest.mock import patch
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'bin'))
import ring_protocol as r

@pytest.mark.parametrize('p,c',[(1,2),(3,0),(8,1)])
def test_open_rejects_stable_corrupt_counters_and_closes_mapping(tmp_path: 'Path',p: 'int',c: 'int') -> 'None':
    path=tmp_path/'synthetic.ring';writer=r.RawRingWriter(str(path),2)
    writer._set_counter(r.RING_PRODUCER_OFFSET,p);writer._set_counter(r.RING_CONSUMER_OFFSET,c)
    before=bytes(writer.mm);real=r.mmap.mmap;maps=[]
    def track(*args: 'object',**kwargs: 'object') -> 'r.mmap.mmap':
        m=real(*args,**kwargs);maps.append(m);return m
    try:
        with patch.object(r.mmap,'mmap',side_effect=track):
            with pytest.raises(RuntimeError):r.RawRingReader(str(path))
        assert maps and all(m.closed for m in maps)
        assert bytes(writer.mm)==before
    finally:
        for m in maps:
            if not m.closed:m.close()
        writer.close()

@pytest.mark.parametrize('p,c',[(1,2),(3,0),(100,1)])
def test_open_reader_later_stable_corruption_rejected_without_consume(tmp_path: 'Path',p: 'int',c: 'int') -> 'None':
    path=tmp_path/'synthetic.ring';writer=r.RawRingWriter(str(path),2);reader=r.RawRingReader(str(path))
    try:
        writer._set_counter(r.RING_PRODUCER_OFFSET,p);writer._set_counter(r.RING_CONSUMER_OFFSET,c)
        before=bytes(writer.mm)
        with pytest.raises(RuntimeError):reader.pop(0)
        assert bytes(writer.mm)==before
    finally:reader.close();writer.close()

@pytest.mark.parametrize('overwrite',[False,True])
@pytest.mark.parametrize('p,c',[(1,2),(3,0),(100,1)])
def test_writer_rejects_corruption_without_drop_or_slot_change(tmp_path: 'Path',overwrite: 'bool',p: 'int',c: 'int') -> 'None':
    path=tmp_path/'synthetic.ring';writer=r.RawRingWriter(str(path),2,overwrite)
    try:
        writer._set_counter(r.RING_PRODUCER_OFFSET,p);writer._set_counter(r.RING_CONSUMER_OFFSET,c)
        before=bytes(writer.mm)
        with pytest.raises(RuntimeError):writer.push(b'x'*r.BCI_DMA_SLOT_BYTES)
        assert bytes(writer.mm)==before
    finally:writer.close()

def test_transient_consumer_advance_during_snapshot_retries_without_false_rejection(tmp_path: 'Path') -> 'None':
    path=tmp_path/'synthetic.ring';writer=r.RawRingWriter(str(path),2,True);reader=r.RawRingReader(str(path))
    try:
        for k in range(1,5):writer.push(bytes([k])*r.BCI_DMA_SLOT_BYTES)
        # Actual current counters p=4,c=2. Simulate first consumer read just
        # before two overwrite publications, then observe current producer and
        # new consumer. A stale c=0 paired with p=4 is not true corruption.
        original=reader._counter;first=True
        def interleave(offset: 'int') -> 'int':
            nonlocal first
            if offset==r.RING_CONSUMER_OFFSET and first:first=False;return 0
            return original(offset)
        with patch.object(reader,'_counter',side_effect=interleave):
            assert reader.pop(.05)==bytes([3])*r.BCI_DMA_SLOT_BYTES
        assert reader.pop(0)==bytes([4])*r.BCI_DMA_SLOT_BYTES
        assert reader.pop(0) is None
    finally:reader.close();writer.close()

def test_transient_snapshot_zero_timeout_does_not_consume(tmp_path: 'Path') -> 'None':
    path=tmp_path/'synthetic.ring';writer=r.RawRingWriter(str(path),2,True);reader=r.RawRingReader(str(path))
    try:
        for k in range(1,5):writer.push(bytes([k])*r.BCI_DMA_SLOT_BYTES)
        original=reader._counter;first=True
        def interleave(offset: 'int') -> 'int':
            nonlocal first
            if offset==r.RING_CONSUMER_OFFSET and first:first=False;return 0
            return original(offset)
        with patch.object(reader,'_counter',side_effect=interleave):assert reader.pop(0) is None
        assert reader._counter(r.RING_CONSUMER_OFFSET)==2
        assert reader.pop(0)==bytes([3])*r.BCI_DMA_SLOT_BYTES
    finally:reader.close();writer.close()

@pytest.mark.parametrize('overwrite',[False,True])
def test_exact_full_and_empty_are_valid_boundaries(tmp_path: 'Path',overwrite: 'bool') -> 'None':
    path=tmp_path/'synthetic.ring';writer=r.RawRingWriter(str(path),1,overwrite);reader=r.RawRingReader(str(path))
    try:
        assert reader.pop(0) is None;assert writer.push(b'a'*r.BCI_DMA_SLOT_BYTES)
        assert writer.push(b'b'*r.BCI_DMA_SLOT_BYTES) is overwrite
        assert reader.pop(0)==(b'b' if overwrite else b'a')*r.BCI_DMA_SLOT_BYTES
        assert reader.pop(0) is None and writer._counter(r.RING_DROPPED_OFFSET)==1
    finally:reader.close();writer.close()
