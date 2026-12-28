# SPDX-License-Identifier: AGPL-3.0-only
"""Pure local authenticated synthetic envelope sequence checks."""
import os,sys,struct
from pathlib import Path
import numpy as np
import pytest
from cryptography.exceptions import InvalidTag
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'bin'))
import secure_stream as s

def frame() -> 's.DecoderFrame':
    return s.DecoderFrame(123,0.5,np.zeros(4,dtype=np.float32),np.zeros(4,dtype=np.float32),np.zeros((1,2),dtype=np.float32))
def pair() -> 'tuple[s.SecureFrameDecoder, s.SecureFrameExporter, s.SecureFrameExporter]':
    key=os.urandom(32)
    return s.SecureFrameDecoder(key),s.SecureFrameExporter(key),s.SecureFrameExporter(key)
def state(decoder: 's.SecureFrameDecoder') -> 'tuple[bytes | None, bytes | None, int, s.AESGCM | None]':return decoder.session_id,decoder.stream_prefix,decoder.last_sequence,decoder.aead

def test_accepted_retired_session_cannot_return() -> 'None':
    d,a,b=pair();a0=a.encrypt_frame(frame());b0=b.encrypt_frame(frame())
    assert d.decode(a0).sequence==0 and d.decode(b0).sequence==0
    before=state(d)
    with pytest.raises(ValueError):d.decode(a0)
    assert state(d)==before and d.decode(b.encrypt_frame(frame())).sequence==1

def test_unaccepted_later_frame_from_retired_session_is_rejected() -> 'None':
    d,a,b=pair();d.decode(a.encrypt_frame(frame()));a1=a.encrypt_frame(frame());d.decode(b.encrypt_frame(frame()))
    with pytest.raises(ValueError):d.decode(a1)
    assert d.decode(b.encrypt_frame(frame())).sequence==1

def test_invalid_foreign_authentication_cannot_reset_current_sequence() -> 'None':
    d,a,b=pair();a0=a.encrypt_frame(frame());d.decode(a0);before=state(d)
    packet=bytearray(b.encrypt_frame(frame()));packet[-1]^=1
    with pytest.raises(InvalidTag):d.decode(bytes(packet))
    assert state(d)==before
    with pytest.raises(ValueError):d.decode(a0)
    assert d.decode(a.encrypt_frame(frame())).sequence==1

def test_invalid_foreign_nonce_metadata_cannot_reset_state() -> 'None':
    d,a,b=pair();a0=a.encrypt_frame(frame());d.decode(a0);before=state(d)
    packet=bytearray(b.encrypt_frame(frame()));fields=list(s.ENVELOPE_STRUCT.unpack_from(packet));nonce=bytearray(fields[6]);nonce[-1]^=1;fields[6]=bytes(nonce);s.ENVELOPE_STRUCT.pack_into(packet,0,*fields)
    with pytest.raises(ValueError):d.decode(bytes(packet))
    assert state(d)==before
    with pytest.raises(ValueError):d.decode(a0)

def test_authenticated_malformed_new_payload_does_not_commit_session() -> 'None':
    d,a,b=pair();a0=a.encrypt_frame(frame());d.decode(a0);before=state(d)
    nonce=b._next_nonce();plain=b'\0';envelope=s.ENVELOPE_STRUCT.pack(s.ENVELOPE_MAGIC,s.ENVELOPE_VERSION,0,0,123,b.session_id,nonce,len(plain));packet=envelope+b.aead.encrypt(nonce,plain,envelope)
    with pytest.raises((ValueError,struct.error)):d.decode(packet)
    assert state(d)==before
    with pytest.raises(ValueError):d.decode(a0)

def test_unauthenticated_first_frame_does_not_pin_prefix_or_session() -> 'None':
    d,a,b=pair();packet=bytearray(b.encrypt_frame(frame()));packet[-1]^=1
    with pytest.raises(InvalidTag):d.decode(bytes(packet))
    assert d.session_id is None and d.stream_prefix is None and d.last_sequence==-1 and d.aead is None
    assert d.decode(a.encrypt_frame(frame())).sequence==0

def test_genuine_switch_and_same_session_gaps_preserved() -> 'None':
    d,a,b=pair();a0=a.encrypt_frame(frame());a1=a.encrypt_frame(frame());a2=a.encrypt_frame(frame())
    assert d.decode(a0).sequence==0 and d.decode(a2).sequence==2
    with pytest.raises(ValueError):d.decode(a1)
    b0=b.encrypt_frame(frame());assert d.decode(b0).sequence==0
    with pytest.raises(ValueError):d.decode(b0)
    assert d.decode(b.encrypt_frame(frame())).sequence==1

def test_retired_history_bound_fails_closed_without_evicting(monkeypatch: 'pytest.MonkeyPatch') -> 'None':
    monkeypatch.setattr(s,'MAX_RETIRED_SESSIONS',1,raising=False)
    key=os.urandom(32);d=s.SecureFrameDecoder(key);a,b,c=[s.SecureFrameExporter(key) for _ in range(3)]
    a0=a.encrypt_frame(frame());d.decode(a0);d.decode(b.encrypt_frame(frame()));before=state(d)
    with pytest.raises(ValueError):d.decode(c.encrypt_frame(frame()))
    assert state(d)==before
    with pytest.raises(ValueError):d.decode(a0)
    assert d.decode(b.encrypt_frame(frame())).sequence==1
