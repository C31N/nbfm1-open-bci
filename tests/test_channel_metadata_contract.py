# SPDX-License-Identifier: AGPL-3.0-only
"""Synthetic fixed-layout metadata checks. No device or model."""
import sys,struct
from pathlib import Path
import numpy as np
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'bin'))
import ring_protocol as r

FULL=(0xffffffff,)*4
ZERO=(0,)*4
BRIDGE=(0xff,0,0,0)

def frame(layout: 'str') -> 'bytes':
    x=np.arange(128,dtype=np.int32)+1
    if layout=='full':return r.build_packet(7,123456789,x,-x,np.arange(256,dtype=np.uint32).reshape(128,2),np.arange(64,dtype=np.uint32).reshape(32,2))
    b=r.build_packet(7,123456789,x,-x)
    if layout=='bridge':
        data=bytearray(b);r.BRIDGE_PAYLOAD_STRUCT.pack_into(data,128,*range(1,9),9,10)
        # Public bridge producer 7d5deda...: eight EEG analog fields, no MEG.
        return mutate(data,{3:168,6:r.BCI_FLAG_BRIDGE_PAYLOAD|r.BCI_FLAG_EEG_PRESENT|r.BCI_FLAG_TIMESTAMP_VALID|r.BCI_FLAG_CALIBRATED,**dict(zip(range(8,12),BRIDGE)),**dict(zip(range(12,16),ZERO)),16:8,17:0})
    if layout=='meg-absent':return mutate(b,{6:r.BCI_FLAG_EEG_PRESENT|r.BCI_FLAG_TIMESTAMP_VALID|r.BCI_FLAG_CALIBRATED,**dict(zip(range(12,16),ZERO)),17:0})
    return b

def mutate(slot: 'bytes | bytearray',fields: 'dict[int, int]',subfields: 'dict[int, int] | None'=None) -> 'bytes':
    b=bytearray(slot);f=list(r.HEADER_STRUCT.unpack_from(b))
    for i,v in fields.items():f[i]=v
    if subfields:
        h=list(r.FNIRS_HEADER_STRUCT.unpack_from(b,1152))
        for i,v in subfields.items():h[i]=v
        r.FNIRS_HEADER_STRUCT.pack_into(b,1152,*h)
    f[-2]=r.crc32c(memoryview(b)[128:f[3]]);f[-1]=0
    r.HEADER_STRUCT.pack_into(b,0,*f);struct.pack_into('<I',b,124,r.crc32c(memoryview(b)[:124]))
    return bytes(b)

@pytest.mark.parametrize('layout,fields',[
 ('fast',{8:0xfffffffe}),('fast',{11:0}),('fast',{16:127}),('fast',{16:129}),('fast',{16:0}),
 ('fast',{6:r.BCI_FLAG_MEG_PRESENT}),('fast',{12:0xfffffffe}),('fast',{15:0}),('fast',{17:127}),('fast',{17:129}),
 ('fast',{21:0}),('fast',{21:2}),('fast',{18:128}),('fast',{19:32}),('fast',{20:2}),
 ('full',{18:127}),('full',{19:31}),('full',{20:1}),('full',{21:2}),
 ('bridge',{8:0x7f}),('bridge',{9:1}),('bridge',{16:128}),('bridge',{12:1}),('bridge',{17:1}),
 ('bridge',{6:r.BCI_FLAG_EEG_PRESENT|r.BCI_FLAG_MEG_PRESENT|r.BCI_FLAG_BRIDGE_PAYLOAD}),('bridge',{21:2}),
 ('meg-absent',{12:0xffffffff}),('meg-absent',{17:128})])
def test_unsupported_header_metadata_rejected_with_valid_crc(layout: 'str',fields: 'dict[int, int]') -> 'None':
    packet=mutate(frame(layout),fields)
    with pytest.raises(ValueError):r.validate_packet(packet)
    with pytest.raises(ValueError):r.parse_slot(packet)

@pytest.mark.parametrize('subfields',[{2:127},{3:31},{4:1},{5:0},{5:2}])
def test_unsupported_full_subframe_count_or_format_rejected(subfields: 'dict[int, int]') -> 'None':
    packet=mutate(frame('full'),{},subfields)
    with pytest.raises(ValueError):r.validate_packet(packet)
    with pytest.raises(ValueError):r.parse_slot(packet)

@pytest.mark.parametrize('layout',['fast','full','bridge','meg-absent'])
def test_supported_payload_exact_and_dma(layout: 'str') -> 'None':
    b=frame(layout);n=struct.unpack_from('<I',b,8)[0]
    for frame_bytes in (b[:n],b,b[:n]+b'\x9a'*(4096-n)):
        pkt=r.parse_slot(frame_bytes)
        if layout=='bridge':
            np.testing.assert_array_equal(pkt.eeg[:8],np.arange(1,9));assert not np.any(pkt.eeg[8:]);assert not np.any(pkt.meg);assert pkt.digital_bits==9 and pkt.bridge_sample_counter==10
        else:
            np.testing.assert_array_equal(pkt.eeg,np.arange(1,129));np.testing.assert_array_equal(pkt.meg,np.zeros(128) if layout=='meg-absent' else -np.arange(1,129))
        if layout=='full':
            np.testing.assert_array_equal(pkt.fnirs_long,np.arange(256).reshape(128,2));np.testing.assert_array_equal(pkt.fnirs_short,np.arange(64).reshape(32,2))
        else:assert pkt.fnirs_long is None and pkt.fnirs_short is None
