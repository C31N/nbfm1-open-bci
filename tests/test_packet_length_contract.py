# SPDX-License-Identifier: AGPL-3.0-only
"""Pure synthetic framing checks: no device, physiological data or inference."""
import sys
import struct
from pathlib import Path
import numpy as np
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'bin'))
import ring_protocol as r

def valid(layout: 'str') -> 'bytes':
    eeg=np.arange(128,dtype=np.int32)
    meg=-eeg
    if layout=='full':
        return r.build_packet(7,123456789,eeg,meg,np.arange(256,dtype=np.uint32).reshape(128,2),np.arange(64,dtype=np.uint32).reshape(32,2))
    slot=r.build_packet(7,123456789,eeg,meg)
    if layout=='bridge':
        b=bytearray(slot)
        r.BRIDGE_PAYLOAD_STRUCT.pack_into(b,128,*range(8),9,10)
        # Match the public bridge producer (eight analog fields, no MEG),
        # not the 128-channel header inherited from the fast-frame fixture.
        struct.pack_into('<4I4IHH',b,32,0xff,0,0,0,0,0,0,0,8,0)
        return reframe(b,168,r.BCI_FLAG_BRIDGE_PAYLOAD|r.BCI_FLAG_EEG_PRESENT|r.BCI_FLAG_TIMESTAMP_VALID)
    return slot

def reframe(data: 'bytes | bytearray',declared: 'int',flags: 'int | None'=None) -> 'bytes':
    """Recalculate CRC for exactly the declared/available synthetic bytes."""
    b=bytearray(data)
    struct.pack_into('<I',b,8,declared)
    if flags is not None:struct.pack_into('<I',b,24,flags)
    struct.pack_into('<I',b,120,r.crc32c(memoryview(b)[128:declared]))
    struct.pack_into('<I',b,124,r.crc32c(memoryview(b)[:124]))
    return bytes(b)

@pytest.mark.parametrize('layout,declared',[('fast',0),('fast',128),('fast',1151),('fast',1153),('fast',2456),('fast',4097),
    ('full',128),('full',1152),('full',2455),('full',2457),('bridge',128),('bridge',167),('bridge',169)])
def test_wrong_declared_layout_with_matching_crc(layout: 'str',declared: 'int') -> 'None':
    packet=reframe(valid(layout),declared)
    with pytest.raises(ValueError):r.validate_packet(packet)
    with pytest.raises(ValueError):r.parse_slot(packet)

@pytest.mark.parametrize('layout',['fast','full','bridge'])
def test_exact_and_dma_buffers_preserve_valid_payload(layout: 'str') -> 'None':
    slot=valid(layout);n=struct.unpack_from('<I',slot,8)[0]
    compact=r.parse_slot(slot[:n]);dma=r.parse_slot(slot)
    # Padding is not payload: changing it must not affect decoded values.
    padded=r.parse_slot(slot[:n]+b'\x91'*(r.BCI_DMA_SLOT_BYTES-n))
    for other in (dma,padded):
        assert (other.sequence,other.timestamp_ns,other.flags,other.digital_bits,other.bridge_sample_counter)==(compact.sequence,compact.timestamp_ns,compact.flags,compact.digital_bits,compact.bridge_sample_counter)
        np.testing.assert_array_equal(other.eeg,compact.eeg);np.testing.assert_array_equal(other.meg,compact.meg)
        if layout=='full':
            np.testing.assert_array_equal(other.fnirs_long,compact.fnirs_long)
            np.testing.assert_array_equal(other.fnirs_short,compact.fnirs_short)
    if layout=='bridge':assert compact.digital_bits==9 and compact.bridge_sample_counter==10
    else:
        np.testing.assert_array_equal(compact.eeg,np.arange(128,dtype=np.float32))
        np.testing.assert_array_equal(compact.meg,-np.arange(128,dtype=np.float32))

@pytest.mark.parametrize('layout',['fast','full','bridge'])
def test_truncated_crc_matching_available_bytes(layout: 'str') -> 'None':
    slot=valid(layout);n=struct.unpack_from('<I',slot,8)[0]
    packet=reframe(slot[:n-1],n)
    with pytest.raises(ValueError):r.validate_packet(packet)
    with pytest.raises(ValueError):r.parse_slot(packet)

@pytest.mark.parametrize('layout',['fast','full','bridge'])
def test_partial_or_oversized_padding_rejected(layout: 'str') -> 'None':
    slot=valid(layout);n=struct.unpack_from('<I',slot,8)[0]
    for packet in (slot[:n+1],slot+b'\0'):
        with pytest.raises(ValueError):r.validate_packet(packet)
        with pytest.raises(ValueError):r.parse_slot(packet)

def test_conflicting_bridge_and_fnirs_layout_rejected() -> 'None':
    layout=valid('bridge')
    packet=reframe(layout,168,r.BCI_FLAG_BRIDGE_PAYLOAD|r.BCI_FLAG_FNIRS_PRESENT)
    with pytest.raises(ValueError):r.validate_packet(packet)
    with pytest.raises(ValueError):r.parse_slot(packet)

@pytest.mark.parametrize('length',[0,1,127])
def test_short_header_raises_value_error(length: 'int') -> 'None':
    packet=valid('fast')[:length]
    with pytest.raises(ValueError):r.validate_packet(packet)
    with pytest.raises(ValueError):r.parse_slot(packet)

def test_corrupt_valid_payload_crc_rejected() -> 'None':
    packet=bytearray(valid('fast'));packet[128]^=1
    with pytest.raises(ValueError,match='CRC32C'):r.validate_packet(packet)
