# SPDX-License-Identifier: AGPL-3.0-only
from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import tempfile
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bin"))
import audit_latency


def reject_constant(token: str) -> None:
    raise ValueError(f"non-standard JSON constant: {token}")


class LatencyReportContract(unittest.TestCase):
    def generate_report(self, values: list[float], *, fps: float = 25.0) -> tuple[dict, str]:
        with tempfile.TemporaryDirectory(prefix="synthetic-report-") as tmp:
            root = Path(tmp)
            (root / "models").mkdir()
            # Presence-only marker. All phases are replaced; no model is loaded.
            (root / "models/nbfm1.onnx").write_text("synthetic marker")
            output = root / "report.json"
            html = root / "report.html"
            args = ["audit_latency.py", "--root", str(root), "--json", str(output),
                    "--html", str(html)]
            latency = {"latencies_ms": values, "frames": len(values), "elapsed_s": 1.0,
                       "fps": float(len(values))}
            load = {"latencies_ms": [], "frames": 25, "elapsed_s": 1.0, "fps": fps}
            printed = io.StringIO()
            with (patch.object(sys, "argv", args),
                  patch.object(audit_latency, "run_phase", side_effect=[latency, load]) as phases,
                  patch.object(audit_latency.ProcessGroup, "start",
                               side_effect=AssertionError("actual process forbidden")),
                  contextlib.redirect_stdout(printed)):
                try:
                    audit_latency.main()
                except ValueError:
                    self.assertFalse(output.exists())
                    self.assertFalse(html.exists())
                    raise
            self.assertEqual(phases.call_count, 2)
            try:
                result = json.loads(output.read_text(), parse_constant=reject_constant)
                self.assertEqual(result, json.loads(printed.getvalue(), parse_constant=reject_constant))
            except ValueError as exc:
                self.fail(f"invalid JSON was already written: {exc}")
            return result, html.read_text()

    def test_empty_report_is_standard_json_and_unavailable(self) -> None:
        report, html = self.generate_report([])
        self.assertEqual(report["latency"]["samples"], 0)
        self.assertFalse(report["sub_5ms_p99_pass"])
        self.assertTrue(all(v is None for k, v in report["latency"].items() if k != "samples"))
        self.assertTrue(all(v is None for v in report["jitter"].values()))
        self.assertEqual(html.count("Not available"), 4)
        self.assertNotIn("nan ms", html.lower())
        self.assertIn("FAIL", html)

    def test_normal_report_preserves_real_values(self) -> None:
        report, html = self.generate_report([1.0, 2.0, 3.0])
        self.assertEqual(report["latency"]["samples"], 3)
        self.assertEqual(report["latency"]["p50_ms"], 2.0)
        self.assertAlmostEqual(report["latency"]["p99_ms"], 2.98)
        self.assertEqual(report["latency"]["mean_ms"], 2.0)
        self.assertEqual(report["latency"]["max_ms"], 3.0)
        self.assertEqual(report["latency"]["sub_5ms_fraction"], 1.0)
        self.assertEqual(report["jitter"]["median_wall_minus_hardware_ms"], 2.0)
        self.assertEqual(report["jitter"]["p99_abs_jitter_ms"], 1.0)
        self.assertTrue(report["sub_5ms_p99_pass"])
        self.assertIn("2.9800 ms", html)
        self.assertNotIn("Not available", html)

    def test_exact_p99_threshold_remains_failure(self) -> None:
        report, _ = self.generate_report([5.0])
        self.assertFalse(report["sub_5ms_p99_pass"])
        self.assertEqual(report["latency"]["sub_5ms_fraction"], 0.0)

    def test_zero_latency_is_measured_not_missing(self) -> None:
        report, html = self.generate_report([0.0])
        self.assertTrue(report["sub_5ms_p99_pass"])
        self.assertEqual(report["latency"]["p99_ms"], 0.0)
        self.assertIn("0.0000 ms", html)
        self.assertNotIn("Not available", html)

    def test_invalid_evidence_rejected_by_both_statistics(self) -> None:
        for bad in (float("nan"), float("inf"), -float("inf"), -1.0):
            for fn in (audit_latency.latency_stats, audit_latency.jitter_stats):
                with self.subTest(value=bad, fn=fn.__name__):
                    with self.assertRaisesRegex(ValueError, "finite and nonnegative"):
                        fn([1.0, bad])

    def test_invalid_evidence_cannot_write_reports(self) -> None:
        for bad in (float("nan"), float("inf"), -float("inf"), -1.0):
            with self.subTest(value=bad), self.assertRaises(ValueError):
                self.generate_report([bad])

    def test_nonfinite_throughput_rejected_before_outputs(self) -> None:
        for bad in (float("nan"), float("inf"), -float("inf")):
            with self.subTest(value=bad), self.assertRaises(ValueError):
                self.generate_report([1.0], fps=bad)

if __name__ == "__main__":
    unittest.main()
