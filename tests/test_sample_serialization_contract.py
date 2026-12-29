# SPDX-License-Identifier: AGPL-3.0-only
"""Pure synthetic fixed-width packet serialization contract."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'bin'))
import ring_protocol as r

def signal() -> np.ndarray:
    return np.zeros(128,dtype=np.int32)

def long_frame() -> np.ndarray:
    return np.zeros((128,2),dtype=np.uint32)

def short_frame() -> np.ndarray:
    return np.zeros((32,2),dtype=np.uint32)

def value_array(shape: tuple[int,...],value: object,dtype: str) -> np.ndarray:
    a=np.zeros(shape,dtype=dtype)
    a.flat[0]=value
    return a

def invalid_cases() -> list[tuple[str,np.ndarray]]:
    i=(128,);l=(128,2);s=(32,2)
    return [
        ('eeg',value_array(i,2**31,'int64')),('meg',value_array(i,-2**31-1,'int64')),
        ('eeg',value_array(i,2**64-1,'uint64')),('meg',value_array(i,-.5,'float64')),
        ('eeg',value_array(i,1.25,'float64')),('meg',value_array(i,float('nan'),'float64')),
        ('eeg',value_array(i,float('inf'),'float64')),('meg',value_array(i,float('-inf'),'float64')),
        ('eeg',value_array(i,2**31,'float64')),('meg',value_array(i,-2**31-1,'float64')),
        ('fnirs_long',value_array(l,-1,'int64')),('fnirs_short',value_array(s,2**32,'uint64')),
        ('fnirs_long',value_array(l,2**64-1,'uint64')),('fnirs_short',value_array(s,2**32,'float32')),
        ('fnirs_long',value_array(l,-1.0,'float64')),('fnirs_short',value_array(s,.5,'float64')),
        ('fnirs_long',value_array(l,float('nan'),'float64')),('fnirs_short',value_array(s,float('inf'),'float64')),
        ('eeg',value_array(i,1+2j,'complex128')),('fnirs_long',value_array(l,3+1j,'complex128')),
        ('meg',value_array(i,1,'object')),('fnirs_short',value_array(s,2**80,'object')),
        ('eeg',np.full(i,'1',dtype='U1')),('meg',np.zeros(127,dtype=np.int32)),
        ('fnirs_long',np.zeros((127,2),dtype=np.uint32)),
    ]

def inputs(name: str,value: np.ndarray) -> dict:
    args={'sequence':7,'timestamp_ns':123456789,'eeg':signal(),'meg':signal(),
          'fnirs_long':long_frame(),'fnirs_short':short_frame()}
    args[name]=value
    return args

class SampleSerializationContract(unittest.TestCase):
    def test_signed_unsigned_exact_wire_endpoints(self) -> None:
        eeg=np.zeros(128,dtype='int64');eeg[:3]=[-2**31,2**31-1,0]
        meg=np.zeros(128,dtype='uint64');meg[:2]=[0,2**31-1]
        long=np.zeros((128,2),dtype='uint64');long[0]=[0,2**32-1]
        short=np.zeros((32,2),dtype='int64');short[0]=[0,2**32-1]
        packet=r.build_packet(7,123456789,eeg,meg,long,short,3)
        r.validate_packet(packet)
        np.testing.assert_array_equal(np.frombuffer(packet,dtype='<i4',count=128,offset=128),eeg)
        np.testing.assert_array_equal(np.frombuffer(packet,dtype='<i4',count=128,offset=640),meg)
        decoded=r.parse_slot(packet)
        np.testing.assert_array_equal(decoded.fnirs_long,long)
        np.testing.assert_array_equal(decoded.fnirs_short,short)

    def test_integral_float_lists_boolean_and_reshaped_values_unchanged(self) -> None:
        eeg=np.arange(128,dtype=np.float64).reshape(16,8)
        meg=list(range(128))
        long=np.zeros((128,2),dtype=np.float64);long[0]=[2**32-1,0]
        short=np.ones((32,2),dtype=bool)
        actual=r.build_packet(0,123,eeg,meg,long,short)
        expected=r.build_packet(0,123,eeg.astype(np.int32),np.asarray(meg,dtype=np.int32),
                                long.astype(np.uint32),short.astype(np.uint32))
        self.assertEqual(actual,expected)
        r.validate_packet(actual)

    def test_big_endian_values_equal_little_endian_wire_bytes(self) -> None:
        eeg=np.arange(128,dtype='>i4')
        meg=-np.arange(128,dtype='>i4')
        long=np.arange(256,dtype='>u4').reshape(128,2)
        short=np.arange(64,dtype='>u4').reshape(32,2)
        self.assertEqual(r.build_packet(4,456,eeg,meg,long,short),
                         r.build_packet(4,456,eeg.astype('<i4'),meg.astype('<i4'),
                                        long.astype('<u4'),short.astype('<u4')))

    def test_invalid_sample_values_never_emit_packet(self) -> None:
        for i,(name,value) in enumerate(invalid_cases()):
            with self.subTest(case=i,field=name,dtype=str(value.dtype)):
                with self.assertRaises((ValueError,TypeError)):
                    r.build_packet(**inputs(name,value))

    def test_invalid_sample_values_fail_before_wire_slot_allocation(self) -> None:
        for i,(name,value) in enumerate(invalid_cases()):
            with self.subTest(case=i,field=name,dtype=str(value.dtype)):
                with patch.object(r,'bytearray',create=True,
                                  side_effect=AssertionError('wire slot allocated before validation')):
                    with self.assertRaises((ValueError,TypeError)):
                        r.build_packet(**inputs(name,value))

    def test_fast_packet_invalid_value_not_downgraded(self) -> None:
        bad=value_array((128,),2**31,'int64')
        with self.assertRaises((ValueError,TypeError)):
            r.build_packet(7,123,bad,signal())

if __name__=='__main__':unittest.main()