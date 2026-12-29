# SPDX-License-Identifier: AGPL-3.0-only
from __future__ import annotations

import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bin"))
import audit_latency


class AuditOutputAliasContract(unittest.TestCase):
    def assert_rejected(self, root: Path, first: Path, second: Path) -> None:
        # Keep existing bytes, or verify no new file is created.
        before = first.read_bytes() if first.exists() else None
        args = ["audit_latency.py", "--root", str(root), "--json", str(first),
                "--html", str(second)]
        phase = {"latencies_ms": [2.0], "frames": 2, "elapsed_s": 1.0, "fps": 2.0}
        stderr = io.StringIO()
        with (patch.object(sys, "argv", args),
              patch.object(audit_latency, "run_phase", return_value=phase) as phases,
              patch.object(audit_latency.ProcessGroup, "start",
                           side_effect=AssertionError("actual process forbidden")),
              contextlib.redirect_stderr(stderr), contextlib.redirect_stdout(io.StringIO())):
            with self.assertRaises(SystemExit) as caught:
                audit_latency.main()
            self.assertEqual(caught.exception.code, 2)
            phases.assert_not_called()
        self.assertIn("distinct output files", stderr.getvalue())
        self.assertEqual(first.read_bytes() if first.exists() else None, before)

    def test_existing_identical_destination(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "models").mkdir()
            (root / "models/nbfm1.onnx").write_text("presence-only fixture")
            output = root / "report"
            output.write_bytes(b"keep this")
            self.assert_rejected(root, output, output)

    def test_nonexisting_normalized_alias(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "models").mkdir()
            (root / "models/nbfm1.onnx").write_text("presence-only fixture")
            (root / "sub").mkdir()
            self.assert_rejected(root, root / "report", root / "sub" / ".." / "report")

    def test_relative_absolute_alias(self) -> None:
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as td:
            root = Path(td)
            (root / "models").mkdir()
            (root / "models/nbfm1.onnx").write_text("presence-only fixture")
            output = root / "report"
            self.assert_rejected(root, output.relative_to(Path.cwd()), output)

    def test_symlink_alias_existing_and_missing_target(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "models").mkdir()
            (root / "models/nbfm1.onnx").write_text("presence-only fixture")
            out = root / "report"
            link = root / "alias"
            try:
                link.symlink_to(out)
            except OSError as exc:
                self.skipTest(f"symlink unavailable: {exc}")
            self.assert_rejected(root, out, link)
            out.write_bytes(b"keep")
            self.assert_rejected(root, out, link)
            self.assertTrue(link.is_symlink())

    def test_hardlink_alias_preserves_both_names(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "models").mkdir()
            (root / "models/nbfm1.onnx").write_text("presence-only fixture")
            out = root / "report"
            out.write_bytes(b"keep")
            link = root / "alias"
            try:
                os.link(out, link)
            except OSError as exc:
                self.skipTest(f"hardlink unavailable: {exc}")
            self.assert_rejected(root, out, link)
            self.assertTrue(out.samefile(link))
            self.assertEqual(link.read_bytes(), b"keep")

    def test_distinct_outputs_preserve_existing_contract(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "models").mkdir()
            (root / "models/nbfm1.onnx").write_text("presence-only fixture")
            (root / "json").mkdir()
            (root / "html").mkdir()
            first, second = root / "json/report", root / "html/report"
            first.write_bytes(b"old JSON")
            second.write_bytes(b"old HTML")
            args = ["audit_latency.py", "--root", str(root), "--json", str(first),
                    "--html", str(second)]
            phase = {"latencies_ms": [2.0], "frames": 2, "elapsed_s": 1.0, "fps": 2.0}
            printed = io.StringIO()
            with (patch.object(sys, "argv", args),
                  patch.object(audit_latency, "run_phase", return_value=phase) as phases,
                  patch.object(audit_latency.ProcessGroup, "start",
                               side_effect=AssertionError("actual process forbidden")),
                  contextlib.redirect_stdout(printed)):
                audit_latency.main()
                self.assertEqual(phases.call_count, 2)
            self.assertEqual(json.loads(first.read_text()), json.loads(printed.getvalue()))
            self.assertIn("<!doctype html>", second.read_text())
            self.assertTrue(json.loads(first.read_text())["sub_5ms_p99_pass"])


if __name__ == "__main__":
    unittest.main()
