# SPDX-License-Identifier: AGPL-3.0-only
"""Actual CLI report publication failures, synthetic files and mocked phases only."""
from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bin"))
import audit_latency


class ReportPairContract(unittest.TestCase):
    def probe(self, scenario: str) -> None:
        with tempfile.TemporaryDirectory(prefix="synthetic-report-pair-") as directory:
            root = Path(directory)
            (root / "models").mkdir()
            (root / "models/nbfm1.onnx").write_text("presence-only fixture")
            jp, hp = root / "report.json", root / "report.html"
            jp.write_text('{"generated_at_ns":42}', encoding="utf-8")
            hp.write_text("Generation ID: 42", encoding="utf-8")
            oldj, oldh = jp.read_bytes(), hp.read_bytes()
            args = ["audit_latency.py", "--root", str(root), "--json", str(jp), "--html", str(hp)]
            phase = {"latencies_ms": [1.0, 2.0], "frames": 2, "elapsed_s": 1.0, "fps": 2.0}
            printed = io.StringIO()
            original_write = Path.write_text
            original_render = audit_latency.html_report

            def write(path: Path, text: str, *args: object, **kwargs: object) -> int:
                if ((scenario == "html-write" and path == hp)
                        or (scenario == "json-write" and path == jp)):
                    raise OSError("fabricated write failure before writing")
                return original_write(path, text, *args, **kwargs)

            def render(report: dict) -> str:
                if scenario == "render":
                    raise ValueError("fabricated render failure")
                return original_render(report)

            error = None
            with (patch.object(sys, "argv", args),
                  patch.object(audit_latency, "run_phase", return_value=phase),
                  patch.object(audit_latency.ProcessGroup, "start", side_effect=AssertionError("real process forbidden")),
                  patch.object(audit_latency, "TelemetryReader", side_effect=AssertionError("real telemetry forbidden")),
                  patch.object(Path, "write_text", write),
                  patch.object(audit_latency, "html_report", side_effect=render),
                  patch.object(audit_latency.time, "time_ns", return_value=12345),
                  contextlib.redirect_stdout(printed)):
                try:
                    audit_latency.main()
                except (OSError, RuntimeError, ValueError) as exc:
                    error = exc
            if scenario == "success":
                self.assertIsNone(error)
                self.assertEqual(json.loads(jp.read_text())["generated_at_ns"], 12345)
                self.assertIn("Generation ID: 12345", hp.read_text())
                self.assertEqual(json.loads(printed.getvalue()), json.loads(jp.read_text()))
            elif scenario == "render":
                self.assertIsInstance(error, ValueError)
                self.assertEqual(jp.read_bytes(), oldj)
                self.assertEqual(hp.read_bytes(), oldh)
                self.assertEqual(printed.getvalue(), "")
            elif scenario == "html-write":
                self.assertIsInstance(error, RuntimeError)
                self.assertIn("may be incomplete", str(error))
                self.assertEqual(jp.read_bytes(), oldj)
                self.assertEqual(hp.read_bytes(), oldh)
                self.assertEqual(printed.getvalue(), "")
            elif scenario == "json-write":
                self.assertIsInstance(error, RuntimeError)
                self.assertIn("may be incomplete", str(error))
                self.assertEqual(jp.read_bytes(), oldj)
                self.assertIn("Generation ID: 12345", hp.read_text())
                self.assertEqual(printed.getvalue(), "")

    def test_success_matching_generation(self) -> None:
        self.probe("success")

    def test_render_failure_preserves_both(self) -> None:
        self.probe("render")

    def test_html_write_failure_preserves_canonical_json(self) -> None:
        self.probe("html-write")

    def test_json_write_failure_explicit_generation_mismatch(self) -> None:
        self.probe("json-write")


if __name__ == "__main__":
    unittest.main(verbosity=2)
