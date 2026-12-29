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


HEADERS = ("Net", "Endpoint A", "Endpoint B", "Function")
CHANNEL_NETS = tuple(
    f"CH{index:03d}_{polarity}_{kind}"
    for index in range(128) for polarity in ("P", "N") for kind in ("ELECTRODE", "MUX")
)
SYSTEM_NETS = (
    "MUX_S0", "MUX_S1", "MUX_S2", "MUX_S3", "MUX_EN", "ADC_SCLK", "ADC_DIN",
    "ADC_DOUT", "ADC_CS", "ADC_DRDY", "ADC_SYNC_RESET", "ADC_CLKIN", "ADC_REFIN",
    "VCM", "DRL", "CMS1", "CMS2", "3V3A", "3V3D", "AGND", "DGND",
)
SAMPLE = CHANNEL_NETS[:4] + CHANNEL_NETS[-4:]


def rows() -> list[tuple[str, ...]]:
    # All endpoint names and row content are fabricated; no real board data.
    return [(net, "synthetic A", "synthetic B", "synthetic function")
            for net in (*CHANNEL_NETS, *SYSTEM_NETS)]


class NetlistMembershipContract(unittest.TestCase):
    def validate(self, data: list[tuple[str, ...]], *,
                 headers: tuple[str, ...] = HEADERS) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            with (root / "NETLIST.csv").open("w", newline="", encoding="utf-8") as file:
                writer = csv.writer(file)
                if headers:
                    writer.writerow(headers)
                writer.writerows(data)
            with (patch.object(validate_eda, "ROOT", root),
                  patch.object(validate_eda.subprocess, "run",
                               side_effect=AssertionError("real EDA forbidden")),
                  patch.object(validate_eda.subprocess, "check_output",
                               side_effect=AssertionError("real EDA forbidden"))):
                validate_eda.validate_netlist()

    def test_exact_complete_net_names_and_duplicate_connection_rows(self) -> None:
        data = rows()
        data += [(CHANNEL_NETS[0], "synthetic, quoted endpoint", "", "µ test\nsecond line"),
                 ("UNRELATED_NET", "", "", "optional")]
        self.validate(data)

    def test_suffix_prefix_and_case_or_whitespace_lookalikes_rejected(self) -> None:
        for target in SAMPLE:
            for replacement in (target + "_EXTRA", "PREFIX_" + target,
                                target + " ", target.lower()):
                with self.subTest(target=target, replacement=replacement):
                    data = [row for row in rows() if row[0] != target]
                    data.append((replacement, "", "", "synthetic"))
                    with self.assertRaisesRegex(RuntimeError, "missing .* net"):
                        self.validate(data)

    def test_net_name_in_another_column_cannot_satisfy_requirement(self) -> None:
        for target in SAMPLE:
            for column in (1, 2, 3):
                with self.subTest(target=target, column=column):
                    data = [row for row in rows() if row[0] != target]
                    row = ["UNRELATED_NET", "", "", ""]
                    row[column] = target
                    data.append(tuple(row))
                    with self.assertRaisesRegex(RuntimeError, "missing .* net"):
                        self.validate(data)

    def test_system_net_and_plain_missing_channel_still_rejected(self) -> None:
        for target in ("MUX_S0", SAMPLE[0], SAMPLE[-1]):
            with self.subTest(target=target):
                with self.assertRaisesRegex(RuntimeError, "missing"):
                    self.validate([row for row in rows() if row[0] != target])

    def test_missing_duplicate_or_empty_net_header_rejected(self) -> None:
        for headers in (("Name", *HEADERS[1:]), ("Net", "Net", "Endpoint B", "Function"), ()):
            with self.subTest(headers=headers):
                data = rows() if headers else []
                with self.assertRaisesRegex(RuntimeError, "Net column"):
                    self.validate(data, headers=headers)

    def test_ragged_csv_record_cannot_supply_required_net(self) -> None:
        target = SAMPLE[0]
        for record in ((target,), (target, "", "", "", "unexpected")):
            with self.subTest(record=record):
                data = [row for row in rows() if row[0] != target]
                with self.assertRaisesRegex(RuntimeError, "malformed netlist CSV"):
                    self.validate([*data, record])


    def test_unclosed_quoted_csv_record_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            with (root / "NETLIST.csv").open("w", newline="", encoding="utf-8") as file:
                writer = csv.writer(file)
                writer.writerow(HEADERS)
                writer.writerows(rows())
                file.write('UNRELATED_NET,"unterminated')
            with (patch.object(validate_eda, "ROOT", root),
                  patch.object(validate_eda.subprocess, "run",
                               side_effect=AssertionError("real EDA forbidden")),
                  patch.object(validate_eda.subprocess, "check_output",
                               side_effect=AssertionError("real EDA forbidden"))):
                with self.assertRaisesRegex(RuntimeError, "malformed netlist CSV"):
                    validate_eda.validate_netlist()


if __name__ == "__main__":
    unittest.main()
