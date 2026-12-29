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

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hardware/eeg128-tdm"))
import validate_eda


GATES = (
    "schematic_complete", "routing_completed", "copper_zones_completed",
    "ground_strategy_resolved", "footprints_verified", "erc_passed", "drc_passed",
    "schematic_parity_passed", "bom_cpl_crosscheck_passed",
    "gerber_visual_review_passed", "isolated_bench_bringup_passed",
    "noise_settling_validation_passed",
)
FLAGS = ("fabrication_release", "human_connected_use_authorized", *GATES)
# Fabricated threshold-only metadata; no actual geometry or EDA evidence.
METRICS = {
    "schematic_instantiated_symbols": 30, "schematic_wires": 30,
    "pcb_segments": 100, "pcb_vias": 1, "pcb_zones": 1,
}
MALFORMED = ("false", "true", 1, 0, [True], {"flag": True}, None, "")


def synthetic_status(value: bool = True) -> dict[str, object]:
    return {"revision": "synthetic-only", "fabrication_release": False,
            "human_connected_use_authorized": False, **{key: value for key in GATES}}


class ReleaseBooleanContract(unittest.TestCase):
    def run_main(self, status: object, args: list[str], *,
                 expect_error: bool = False, native_expected: bool = False) -> dict:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "RELEASE_STATUS.json").write_text(json.dumps(status))
            stdout = io.StringIO()
            with (patch.object(sys, "argv", ["validate_eda.py", *args]),
                  patch.object(validate_eda, "ROOT", root),
                  patch.object(validate_eda, "validate_required_files"),
                  patch.object(validate_eda, "validate_bom_cpl"),
                  patch.object(validate_eda, "validate_netlist"),
                  patch.object(validate_eda, "validate_kicad_sources", return_value=METRICS),
                  patch.object(validate_eda, "run_kicad_release_checks") as native,
                  patch.object(validate_eda.subprocess, "run",
                               side_effect=AssertionError("real EDA forbidden")),
                  patch.object(validate_eda.subprocess, "check_output",
                               side_effect=AssertionError("real EDA forbidden")),
                  contextlib.redirect_stdout(stdout)):
                if expect_error:
                    with self.assertRaises(RuntimeError):
                        validate_eda.main()
                    self.assertEqual(stdout.getvalue(), "")
                    native.assert_not_called()
                    return {}
                self.assertEqual(validate_eda.main(), 0)
                self.assertEqual(native.call_count, int(native_expected))
            return json.loads(stdout.getvalue())

    def test_literal_true_is_only_satisfying_gate(self) -> None:
        for key in GATES:
            for bad in MALFORMED + (False,):
                with self.subTest(gate=key, bad=bad):
                    status = synthetic_status()
                    status[key] = bad
                    self.assertIn(key, validate_eda.release_gate_failures(status, METRICS))
            with self.subTest(gate=key, missing=True):
                status = synthetic_status()
                del status[key]
                self.assertIn(key, validate_eda.release_gate_failures(status, METRICS))

    def test_main_malformed_gate_and_authorization_values_rejected(self) -> None:
        for key in FLAGS:
            for bad in MALFORMED:
                with self.subTest(flag=key, bad=bad):
                    status = synthetic_status()
                    status[key] = bad
                    self.run_main(status, ["--kicad-release-checks"], expect_error=True)

    def test_main_missing_gate_and_authorization_values_rejected(self) -> None:
        for key in FLAGS:
            with self.subTest(flag=key):
                status = synthetic_status()
                del status[key]
                self.run_main(status, [], expect_error=True)

    def test_main_nonobject_status_rejected(self) -> None:
        for bad in (None, [], "false", 1):
            with self.subTest(value=bad):
                self.run_main(bad, [], expect_error=True)

    def test_false_gates_remain_blocked_and_display_false(self) -> None:
        status = synthetic_status(False)
        report = self.run_main(status, [])
        self.assertFalse(report["fabrication_release"])
        self.assertFalse(report["human_connected_use_authorized"])
        self.assertEqual(set(report["release_gate_failures"]), set(GATES))
        self.run_main(status, ["--fabrication-ready", "--kicad-release-checks"],
                      expect_error=True)

    def test_true_gates_do_not_waive_required_native_check(self) -> None:
        status = synthetic_status()
        self.assertEqual(validate_eda.release_gate_failures(status, METRICS), [])
        self.run_main(status, ["--fabrication-ready"], expect_error=True)
        report = self.run_main(status, ["--fabrication-ready", "--kicad-release-checks"],
                               native_expected=True)
        self.assertFalse(report["fabrication_release"])
        self.assertFalse(report["human_connected_use_authorized"])

    def test_source_metric_gates_unchanged(self) -> None:
        low = {key: 0 for key in METRICS}
        self.assertEqual(set(validate_eda.release_gate_failures(synthetic_status(), low)), {
            "schematic_has_too_few_instantiated_symbols", "schematic_has_too_few_wires",
            "pcb_has_too_few_routed_segments", "pcb_has_no_vias", "pcb_has_no_copper_zones",
        })


if __name__ == "__main__":
    unittest.main()
