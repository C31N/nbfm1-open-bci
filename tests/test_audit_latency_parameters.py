# SPDX-License-Identifier: AGPL-3.0-only
"""Actual CLI preflight only. No acquisition, model, process or device access."""
from __future__ import annotations

from collections.abc import Callable
import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bin"))
import audit_latency


class PhaseReached(Exception):
    pass


class AuditParameterContract(unittest.TestCase):
    def invoke(self, options: list[str], valid: bool = False, latency: float = 12.0, throughput: float = 10.0, hop: int = 16) -> None:
        with tempfile.TemporaryDirectory(prefix="synthetic-audit-parameters-") as directory:
            root = Path(directory)
            (root / "models").mkdir()
            # Presence marker only. No model file is parsed.
            (root / "models/nbfm1.onnx").write_text("synthetic marker")
            json_out, html_out = root / "report.json", root / "report.html"
            argv = ["audit_latency.py", "--root", str(root), "--json", str(json_out),
                    "--html", str(html_out), *options]
            stderr = io.StringIO()
            with (patch.object(sys, "argv", argv),
                  patch.object(audit_latency, "run_phase", side_effect=[{}, PhaseReached] if valid else PhaseReached) as phase,
                  patch.object(audit_latency.ProcessGroup, "start", side_effect=AssertionError("real process forbidden")),
                  patch.object(audit_latency, "TelemetryReader", side_effect=AssertionError("real telemetry forbidden")),
                  contextlib.redirect_stderr(stderr)):
                if valid:
                    with self.assertRaises(PhaseReached):
                        audit_latency.main()
                    self.assertEqual(phase.call_args_list, [call(root, latency, False, hop), call(root, throughput, True, hop)])
                else:
                    with self.assertRaises(SystemExit) as exc:
                        audit_latency.main()
                    self.assertEqual(exc.exception.code, 2)
                    self.assertIn(options[0].split("=")[0], stderr.getvalue())
                    self.assertIn("positive", stderr.getvalue())
                    phase.assert_not_called()
            self.assertFalse(json_out.exists())
            self.assertFalse(html_out.exists())


def invalid_case(flag: str, value: str) -> Callable[[AuditParameterContract], None]:
    def test(self: AuditParameterContract) -> None:
        self.invoke([f"--{flag}={value}"])
    return test


def valid_case(options: list[str], latency: float = 12.0, throughput: float = 10.0, hop: int = 16) -> Callable[[AuditParameterContract], None]:
    def test(self: AuditParameterContract) -> None:
        self.invoke(options, valid=True, latency=latency, throughput=throughput, hop=hop)
    return test


for flag in ("latency-seconds", "throughput-seconds"):
    for index, value in enumerate(("0", "-1", "nan", "inf", "-inf", "1e9999")):
        setattr(AuditParameterContract, f"test_invalid_{flag.replace('-', '_')}_{index}",
                invalid_case(flag, value))
for index, value in enumerate(("0", "-3")):
    setattr(AuditParameterContract, f"test_invalid_hop_{index}", invalid_case("hop-samples", value))
for index, (options, latency, throughput, hop) in enumerate((
        ([], 12.0, 10.0, 16), (["--latency-seconds=.25"], 0.25, 10.0, 16),
        (["--throughput-seconds=.25"], 12.0, 0.25, 16), (["--hop-samples=1"], 12.0, 10.0, 1),
        (["--hop-samples=16"], 12.0, 10.0, 16))):
    setattr(AuditParameterContract, f"test_valid_{index}", valid_case(options, latency, throughput, hop))


if __name__ == "__main__":
    unittest.main(verbosity=2)
