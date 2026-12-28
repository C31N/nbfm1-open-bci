# SPDX-License-Identifier: AGPL-3.0-only
"""Pure synthetic packet builder must not silently discard a partial subframe."""
from pathlib import Path
import sys

import numpy as np
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'bin'))
import ring_protocol as r

def signal()->np.ndarray:
    return np.zeros(128,dtype=np.int32)

def long_array()->np.ndarray:
    return np.arange(256,dtype=np.uint32).reshape(128,2)

def short_array()->np.ndarray:
    return np.arange(64,dtype=np.uint32).reshape(32,2)+1000

@pytest.mark.parametrize('which',['long','short'])
def test_partial_subframe_is_not_silently_discarded(which:str)->None:
    long=long_array() if which=='long' else None
    short=short_array() if which=='short' else None
    with pytest.raises(ValueError,match='subframe.*both'):
        r.build_packet(7,123,signal(),signal(),fnirs_long=long,fnirs_short=short)

def test_complete_subframe_roundtrip_preserved()->None:
    long=long_array();short=short_array()
    packet=r.build_packet(7,123,signal(),signal(),fnirs_long=long,fnirs_short=short,fnirs_sample_index=4)
    parsed=r.parse_slot(packet)
    assert parsed.flags&r.BCI_FLAG_FNIRS_PRESENT
    assert np.array_equal(parsed.fnirs_long,long)
    assert np.array_equal(parsed.fnirs_short,short)
    assert len(packet)==r.BCI_DMA_SLOT_BYTES

def test_absent_pair_is_unchanged_fast_layout()->None:
    packet=r.build_packet(7,123,signal(),signal())
    parsed=r.parse_slot(packet)
    assert not parsed.flags&r.BCI_FLAG_FNIRS_PRESENT
    assert parsed.fnirs_long is None and parsed.fnirs_short is None
    assert r.validate_packet(packet)[3]==r.BCI_FAST_PACKET_BYTES
