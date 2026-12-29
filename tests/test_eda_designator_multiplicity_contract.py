# SPDX-License-Identifier: AGPL-3.0-only
from __future__ import annotations

import csv
from pathlib import Path
import tempfile
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hardware/eeg128-tdm"))
import validate_eda


# Generated only from the validator's declared reference-count contract.
# Test names/values are not actual BOM or placement records.
REFERENCES = [
    *(f"U{i}" for i in range(1, 28)),
    *(f"J{i}" for i in range(1, 12)), "Y1",
    *(f"R{i}" for i in range(1, 540)),
    *(f"C{i}" for i in range(1, 65)),
]
BOM_FIELDS = ("Designator", "Qty", "LCSC Part #", "Manufacturer Part #", "Footprint")


def fixtures() -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    bom = [
        # The validator explicitly requires these literals for its special row.
        {"Designator": "U1", "Qty": "1", "LCSC Part #": "C2862610",
         "Manufacturer Part #": "ADS131M08IPBSR", "Footprint": "TQFP-32_5x5mm_P0.5mm"},
        {"Designator": ", ".join(REFERENCES[1:]), "Qty": str(len(REFERENCES) - 1),
         "LCSC Part #": "C1", "Manufacturer Part #": "synthetic-only",
         "Footprint": "synthetic-only"},
    ]
    cpl = [{"Designator": ref} for ref in REFERENCES]
    return bom, cpl


class DesignatorMultiplicityContract(unittest.TestCase):
    def validate(self, bom: list[dict[str, str]], cpl: list[dict[str, str]]) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for name, fields, records in (("BOM.csv", BOM_FIELDS, bom),
                                           ("CPL.csv", ("Designator",), cpl)):
                with (root / name).open("w", newline="", encoding="utf-8") as file:
                    writer = csv.DictWriter(file, fieldnames=fields)
                    writer.writeheader()
                    writer.writerows(records)
            with (patch.object(validate_eda, "ROOT", root),
                  patch.object(validate_eda.subprocess, "run",
                               side_effect=AssertionError("real EDA forbidden")),
                  patch.object(validate_eda.subprocess, "check_output",
                               side_effect=AssertionError("real EDA forbidden"))):
                validate_eda.validate_bom_cpl()

    def test_existing_group_parser_preserves_trim_empty_and_literal_range(self) -> None:
        self.assertEqual(validate_eda.expand_designators(" R1, , R2, R3-R5,"),
                         {"R1", "R2", "R3-R5"})
        self.assertEqual(validate_eda.expand_designators(""), set())
        self.assertEqual(validate_eda.cpl_designators(iter([
            {"Designator": " R1 "}, {"Designator": "R2"}])), {"R1", "R2"})

    def test_duplicate_tokens_in_one_bom_group_are_rejected(self) -> None:
        for text in ("R1,R1", "R1, R2, R1", " R1, R1 ", "R1,,R1,"):
            with self.subTest(text=text):
                with self.assertRaisesRegex(RuntimeError, "duplicate BOM designator"):
                    validate_eda.expand_designators(text)

    def test_duplicate_cpl_rows_are_rejected(self) -> None:
        for ref in ("R1", " R1 ", "R1 "):
            with self.subTest(ref=ref):
                with self.assertRaisesRegex(RuntimeError, "duplicate CPL designator"):
                    validate_eda.cpl_designators(iter([
                        {"Designator": "R1"}, {"Designator": "R2"}, {"Designator": ref}]))

    def test_complete_fabricated_reference_census_passes(self) -> None:
        bom, cpl = fixtures()
        self.assertEqual(len(cpl), 642)
        self.validate(bom, list(reversed(cpl)))
        bom[1]["Designator"] += ", "
        cpl[0]["Designator"] = " U1 "
        self.validate(bom, cpl)

    def test_complete_census_cannot_hide_duplicate_bom_token(self) -> None:
        for ref in ("U1", " R1 ", " C64"):
            with self.subTest(ref=ref):
                bom, cpl = fixtures()
                index = 0 if ref.strip() == "U1" else 1
                bom[index]["Designator"] += "," + ref
                # Qty remains the unique count; old set comparison accepted it.
                with self.assertRaisesRegex(RuntimeError, "duplicate BOM designator"):
                    self.validate(bom, cpl)

    def test_complete_census_cannot_hide_duplicate_cpl_record(self) -> None:
        for ref in ("U1", " R1 ", "C64"):
            with self.subTest(ref=ref):
                bom, cpl = fixtures()
                cpl.append({"Designator": ref})
                with self.assertRaisesRegex(RuntimeError, "duplicate CPL designator"):
                    self.validate(bom, cpl)

    def test_previous_cross_group_and_quantity_and_reference_checks_preserved(self) -> None:
        bom, cpl = fixtures()
        duplicate = dict(bom[1], Designator="R1", Qty="1")
        with self.assertRaisesRegex(RuntimeError, "duplicate BOM designator"):
            self.validate(bom + [duplicate], cpl)
        bom[1]["Qty"] = "1"
        with self.assertRaisesRegex(RuntimeError, "BOM quantity mismatch"):
            self.validate(bom, cpl)
        bom, cpl = fixtures()
        with self.assertRaisesRegex(RuntimeError, "BOM/CPL designator mismatch"):
            self.validate(bom, cpl[:-1])
        with self.assertRaisesRegex(RuntimeError, "BOM/CPL designator mismatch"):
            self.validate(bom, cpl + [{"Designator": "synthetic extra"}])


if __name__ == "__main__":
    unittest.main()
