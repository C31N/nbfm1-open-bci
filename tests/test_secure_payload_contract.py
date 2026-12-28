# SPDX-License-Identifier: AGPL-3.0-only
"""Authenticated synthetic producer/consumer payload agreement checks."""
from pathlib import Path
import os
import sys

import numpy as np
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'bin'))
import secure_stream as s

def frame(probability:float=.50)->s.DecoderFrame:
    return s.DecoderFrame(123,probability,np.zeros(4,dtype=np.float32),np.zeros(4,dtype=np.float32),np.ones((2,3),dtype=np.float32))

def state(d:s.SecureFrameDecoder)->tuple[bytes|None,bytes|None,int,s.AESGCM|None,frozenset[bytes]]:
    return d.session_id,d.stream_prefix,d.last_sequence,d.aead,frozenset(d.retired_sessions)

def lab_packet(exporter:s.SecureFrameExporter,flags:int,speech_valid:int,nonzero:bool)->bytes:
    # Generated lab key/session only. Unique sequence even on invalid payload.
    words=np.ones((2,3),dtype='<f4') if nonzero else np.zeros((2,3),dtype='<f4')
    plain=s.PAYLOAD_HEADER_STRUCT.pack(.5,speech_valid,*([0.]*8),2,3)+words.tobytes()
    nonce=exporter._next_nonce()
    envelope=s.ENVELOPE_STRUCT.pack(s.ENVELOPE_MAGIC,s.ENVELOPE_VERSION,flags,exporter.sequence,123,exporter.session_id,nonce,len(plain))
    packet=envelope+exporter.aead.encrypt(nonce,plain,envelope)
    exporter.sequence+=1
    return packet

@pytest.mark.parametrize('flags,speech_valid,nonzero',[(0,0,True),(0,1,False),(1,0,False),(1,2,True),(2,0,False)])
def test_malformed_same_session_payload_rejected_without_advancing(flags:int,speech_valid:int,nonzero:bool)->None:
    key=os.urandom(32);e=s.SecureFrameExporter(key);d=s.SecureFrameDecoder(key)
    assert d.decode(e.encrypt_frame(frame())).sequence==0
    before=state(d)
    with pytest.raises(ValueError):d.decode(lab_packet(e,flags,speech_valid,nonzero))
    assert state(d)==before
    assert d.decode(e.encrypt_frame(frame())).sequence==2

def test_malformed_foreign_denied_payload_cannot_retire_current()->None:
    key=os.urandom(32);a,b=s.SecureFrameExporter(key),s.SecureFrameExporter(key);d=s.SecureFrameDecoder(key)
    d.decode(a.encrypt_frame(frame()));before=state(d)
    with pytest.raises(ValueError):d.decode(lab_packet(b,0,0,True))
    assert state(d)==before
    assert d.decode(a.encrypt_frame(frame())).sequence==1

def test_genuine_allowed_denied_preserve_values_and_sequence()->None:
    key=os.urandom(32);e=s.SecureFrameExporter(key);d=s.SecureFrameDecoder(key)
    below=d.decode(e.encrypt_frame(frame(.1)))
    above=d.decode(e.encrypt_frame(frame(.99)))
    assert not below.speech_allowed and np.count_nonzero(below.speech_logits)==0
    assert above.speech_allowed and np.array_equal(above.speech_logits,np.ones((2,3),dtype=np.float32))
    assert [below.sequence,above.sequence]==[0,1]

def test_genuine_empty_denied_tensor_is_valid()->None:
    key=os.urandom(32);e=s.SecureFrameExporter(key);d=s.SecureFrameDecoder(key)
    f=s.DecoderFrame(123,.5,np.zeros(4,dtype=np.float32),np.zeros(4,dtype=np.float32),np.zeros((0,3),dtype=np.float32))
    answer=d.decode(e.encrypt_frame(f))
    assert not answer.speech_allowed and answer.speech_logits.shape==(0,3)
