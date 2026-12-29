# SPDX-License-Identifier: AGPL-3.0-only
"""Synthetic simulator CLI contract: no real ring/device or observation data."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import contextlib
import io
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'bin'))
import bci_signal_simulator as sim
from ring_protocol import parse_slot

class SimulatorInputContract(unittest.TestCase):
    def invalid(self,*args: 'str') -> 'None':
        calls=[]
        def writer(*a: 'object',**kw: 'object') -> 'None':
            calls.append(a);raise AssertionError('invalid invocation opened ring')
        with patch.object(sys,'argv',['simulator','--ring','NEVER-OPENED-SYNTHETIC',*args]),patch.object(sim,'RawRingWriter',writer),contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as exc:sim.main()
        self.assertNotEqual(exc.exception.code,0)
        self.assertEqual(calls,[])
    def test_invalid_duration_negative(self) -> 'None':self.invalid('--seconds','-1')
    def test_invalid_duration_nan(self) -> 'None':self.invalid('--seconds','nan')
    def test_invalid_duration_positive_infinity(self) -> 'None':self.invalid('--seconds','inf')
    def test_invalid_duration_negative_infinity(self) -> 'None':self.invalid('--seconds=-inf')
    def test_invalid_seed(self) -> 'None':self.invalid('--seed','-1')
    def test_invalid_rate_zero_period(self) -> 'None':self.invalid('--fs','1000000020')
    def test_invalid_rate_zero(self) -> 'None':self.invalid('--fs','0')
    def test_invalid_rate_not_multiple(self) -> 'None':self.invalid('--fs','21')
    def test_source_init_failure_does_not_open_writer(self) -> 'None':
        calls=[]
        def writer(*a: 'object',**kw: 'object') -> 'None':calls.append(a);raise AssertionError('opened writer before source setup')
        with patch.object(sys,'argv',['simulator','--ring','NEVER-OPENED-SYNTHETIC']),patch.object(sim,'RawRingWriter',writer),patch.object(sim,'SyntheticBCI',side_effect=ValueError('synthetic initialization fault')):
            with self.assertRaises(ValueError):sim.main()
        self.assertEqual(calls,[])
    def valid(self,seconds: 'str',fs: 'int',expected: 'int',stop_after: 'int | None'=None) -> 'None':
        packets=[];closed=[]
        class Writer:
            def __init__(self,*args: 'object') -> 'None':pass
            def push(self,slot: 'bytes') -> 'None':
                packets.append(parse_slot(slot))
                if stop_after and len(packets)>=stop_after:raise KeyboardInterrupt
            def close(self) -> 'None':closed.append(True)
        with patch.object(sys,'argv',['simulator','--ring','SYNTHETIC-NOT-OPENED','--seconds',seconds,'--fs',str(fs),'--seed','0','--no-realtime']),patch.object(sim,'RawRingWriter',Writer),patch.object(sim.time,'time_ns',return_value=1_000_000_000_000):sim.main()
        self.assertEqual(len(packets),expected);self.assertEqual(closed,[True])
        self.assertEqual([x.sequence for x in packets],list(range(expected)))
        self.assertEqual([x.timestamp_ns for x in packets],[1_000_000_000_000+(i*1_000_000_000)//fs for i in range(expected)])
        self.assertTrue(all(x.eeg.shape==(128,) and x.meg.shape==(128,) for x in packets))
    def test_valid_bounded_demo(self) -> 'None':self.valid('0.003',1000,3)
    def test_valid_zero_duration_explicit_unbounded(self) -> 'None':self.valid('0',1000,3,stop_after=3)
    def test_valid_minimum_rate(self) -> 'None':self.valid('0.1',20,2)
    def test_valid_period_boundary(self) -> 'None':self.valid('0.000000002',1_000_000_000,2)
if __name__=='__main__':unittest.main()
