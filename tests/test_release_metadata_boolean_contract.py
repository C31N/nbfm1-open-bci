# SPDX-License-Identifier: AGPL-3.0-only
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "update_release_metadata.py"


def run_fixture(root: Path, payload: object) -> tuple[subprocess.CompletedProcess[str], Path, Path]:
    scripts = root / "scripts"
    scripts.mkdir()
    script = scripts / SCRIPT.name
    shutil.copyfile(SCRIPT, script)
    status = root / "hardware" / "eeg128-tdm" / "RELEASE_STATUS.json"
    status.parent.mkdir(parents=True)
    status.write_text(json.dumps(payload), encoding="utf-8")
    citation = root / "CITATION.cff"
    notice = root / "NOTICE.md"
    citation.write_bytes(b'version: "old"\n')
    notice.write_bytes(b"Previous notice\n")
    result = subprocess.run(
        [sys.executable, str(script), "--version", "test-only", "--date", "2000-01-01"],
        capture_output=True, text=True, encoding="utf-8", check=False,
    )
    return result, citation, notice


@pytest.mark.parametrize("value", [
    "false", "true", "0", "1", "", "yes", 0, 1, -1, 0.0, 1.0,
    None, [], [False], {}, {"value": False},
])
def test_malformed_flag_refuses_to_change_metadata(tmp_path: Path, value: object) -> None:
    result, citation, notice = run_fixture(
        tmp_path, {"revision": "TEST-ONLY", "fabrication_release": value},
    )
    assert result.returncode != 0
    assert "fabrication_release must be a JSON boolean" in result.stderr
    assert citation.read_bytes() == b'version: "old"\n'
    assert notice.read_bytes() == b"Previous notice\n"


@pytest.mark.parametrize("payload", [{}, [], None, "false"])
def test_missing_or_invalid_status_refuses_to_change_metadata(
    tmp_path: Path, payload: object,
) -> None:
    result, citation, notice = run_fixture(tmp_path, payload)
    assert result.returncode != 0
    assert "fabrication_release must be a JSON boolean" in result.stderr
    assert citation.read_bytes() == b'version: "old"\n'
    assert notice.read_bytes() == b"Previous notice\n"


@pytest.mark.parametrize(
    ("released", "expected"),
    [(False, "NOT RELEASED FOR FABRICATION"), (True, "FABRICATION RELEASED")],
)
def test_literal_boolean_retains_label_contract(
    tmp_path: Path, released: bool, expected: str,
) -> None:
    result, citation, notice = run_fixture(
        tmp_path, {"revision": "TEST-ONLY", "fabrication_release": released},
    )
    assert result.returncode == 0, result.stderr
    assert f"- Hardware status: TEST-ONLY {expected}" in notice.read_text(encoding="utf-8")
    assert 'version: "test-only"' in citation.read_text(encoding="utf-8")
