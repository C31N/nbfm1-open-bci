# SPDX-License-Identifier: AGPL-3.0-only
"""Pure synthetic file geometry checks; no device or real ring."""
import sys
from pathlib import Path
from unittest.mock import patch
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'bin'))
import ring_protocol as r

@pytest.mark.parametrize('bad',[0,-1,-2,True,False,1.5,'2',None,65537])
def test_invalid_writer_does_not_touch_existing_path(tmp_path: 'Path',bad: 'int | float | str | None') -> 'None':
    target=tmp_path/'existing-synthetic.ring';data=b'unrelated local fixture';target.write_bytes(data)
    # Prevent any accidental large/invalid allocation in the baseline when
    # testing unsupported upper bound. Real small invalid cases use temp files.
    if bad==65537:
        with patch.object(r.os,'ftruncate',side_effect=AssertionError('invalid count reached file mutation')):
            with pytest.raises(ValueError):r.RawRingWriter(str(target),bad)
    else:
        with pytest.raises(ValueError):r.RawRingWriter(str(target),bad)
    assert target.read_bytes()==data

@pytest.mark.parametrize('bad',[0,-1,-2,True,1.5,'2',65537])
def test_invalid_writer_does_not_create_directory(tmp_path: 'Path',bad: 'int | float | str | None') -> 'None':
    parent=tmp_path/'not-created';target=parent/'ring'
    with patch.object(r.os,'ftruncate',side_effect=AssertionError('invalid count reached file mutation')):
        with pytest.raises(ValueError):r.RawRingWriter(str(target),bad)
    assert not parent.exists()

def write_ring(path: 'Path',count: 'int',actual_size: 'int',magic: 'bytes | None'=None,version: 'int | None'=None,slot_bytes: 'int | None'=None) -> 'None':
    data=bytearray(actual_size)
    if actual_size>=r.RING_STRUCT.size:
        r.RING_STRUCT.pack_into(data,0,magic or r.RING_MAGIC,version if version is not None else r.RING_VERSION,
            count,slot_bytes if slot_bytes is not None else r.BCI_DMA_SLOT_BYTES,0,0,0,0,1)
    path.write_bytes(data)

@pytest.mark.parametrize('count,actual_size',[(0,8192),(2,8192),(1,8193),(1,4096),(65537,8192),(1,0),(1,10)])
def test_reader_rejects_bad_geometry_without_mutation(tmp_path: 'Path',count: 'int',actual_size: 'int') -> 'None':
    target=tmp_path/'synthetic.ring';write_ring(target,count,actual_size);prior=target.read_bytes()
    with pytest.raises((ValueError,RuntimeError)):r.RawRingReader(str(target))
    assert target.read_bytes()==prior

@pytest.mark.parametrize('field,value',[('magic',b'INVALID!'),('version',2),('slot_bytes',8192)])
def test_reader_closes_mapping_on_invalid_header(tmp_path: 'Path',field: 'str',value: 'bytes | int') -> 'None':
    target=tmp_path/'synthetic.ring';write_ring(target,1,8192,**{field:value})
    real=r.mmap.mmap;maps=[]
    def track(*args: 'object',**kwargs: 'object') -> 'r.mmap.mmap':
        m=real(*args,**kwargs);maps.append(m);return m
    try:
        with patch.object(r.mmap,'mmap',side_effect=track):
            with pytest.raises(RuntimeError):r.RawRingReader(str(target))
        assert maps and all(m.closed for m in maps)
    finally:
        for m in maps:
            if not m.closed:m.close()

def test_writer_closes_mapping_if_initialization_fails(tmp_path: 'Path') -> 'None':
    target=tmp_path/'synthetic.ring';real=r.mmap.mmap;maps=[]
    def track(*args: 'object',**kwargs: 'object') -> 'r.mmap.mmap':
        m=real(*args,**kwargs);maps.append(m);return m
    try:
        with patch.object(r.mmap,'mmap',side_effect=track),patch.object(r.os,'chmod',side_effect=OSError('synthetic initialization error')):
            with pytest.raises(OSError):r.RawRingWriter(str(target),1)
        assert maps and all(m.closed for m in maps)
    finally:
        for m in maps:
            if not m.closed:m.close()

@pytest.mark.parametrize('overwrite',[False,True])
def test_valid_fifo_full_overwrite_and_wrap(tmp_path: 'Path',overwrite: 'bool') -> 'None':
    target=tmp_path/'synthetic.ring';writer=r.RawRingWriter(str(target),2,overwrite)
    reader=r.RawRingReader(str(target))
    try:
        a,b,c,d=(bytes([k])*r.BCI_DMA_SLOT_BYTES for k in (1,2,3,4))
        assert writer.push(a) and writer.push(b)
        assert writer.push(c) is overwrite
        assert reader.pop(0)==(b if overwrite else a)
        assert reader.pop(0)==(c if overwrite else b)
        assert reader.pop(0) is None
        assert writer.push(d);assert reader.pop(0)==d
        assert writer._counter(r.RING_DROPPED_OFFSET)==1
    finally:
        reader.close();writer.close()

def test_simulator_cli_bad_count_preserves_existing_synthetic_file(tmp_path: 'Path') -> 'None':
    import bci_signal_simulator as sim
    target=tmp_path/'existing-synthetic.ring';data=b'unrelated fixture';target.write_bytes(data)
    args=['sim','--ring',str(target),'--slot-count','0','--fs','20','--seconds','0.05','--seed','7','--no-realtime']
    with patch.object(sys,'argv',args):
        with pytest.raises(ValueError):sim.main()
    assert target.read_bytes()==data
