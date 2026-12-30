# SPDX-License-Identifier: AGPL-3.0-only
from __future__ import annotations

from pathlib import Path
import subprocess
import sys

import pytest

GATE = Path(__file__).resolve().parents[1] / "scripts" / "check_zero_debt.py"
MARKERS = (
    "TO" + "DO",
    "FIX" + "ME",
    "T" + "BD",
    "PLACE" + "HOLDER",
    "NotImplemented" + "Error",
)


def run_gate(
    root: Path,
    tracked: dict[str, str],
    untracked: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    for paths, tracked_file in ((tracked, True), (untracked or {}, False)):
        for name, value in paths.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(value, encoding="utf-8")
            if tracked_file:
                subprocess.run(["git", "add", "--", name], cwd=root, check=True)
    return subprocess.run(
        [sys.executable, str(GATE)],
        cwd=root,
        text=True,
        encoding="utf-8",
        capture_output=True,
        check=False,
    )


@pytest.mark.parametrize("marker", MARKERS)
@pytest.mark.parametrize("case", ["exact", "lower", "upper"])
def test_standalone_markers_fail_gate(tmp_path: Path, marker: str, case: str) -> None:
    value = {"exact": marker, "lower": marker.lower(), "upper": marker.upper()}[case]
    result = run_gate(tmp_path, {"notes.md": f"clean line\n({value}): repair\n"})
    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr.strip() == f"notes.md:2: forbidden debt marker {value!r}"


def test_separate_words_but_not_substrings(tmp_path: Path) -> None:
    marker = MARKERS[0]
    content = f"embedded{marker}word another_{marker} {marker}Suffix {marker}9"
    result = run_gate(tmp_path, {"notes.md": content})
    assert result.returncode == 0
    assert result.stderr == ""
    assert result.stdout.strip() == "zero-debt scan passed"


def test_literal_backslash_b_is_not_a_boundary(tmp_path: Path) -> None:
    marker = MARKERS[0]
    result = run_gate(tmp_path, {"notes.md": r"\b" + marker + r"\b"})
    assert result.returncode == 0
    assert result.stderr == ""


def test_multiple_markers_report_each_line(tmp_path: Path) -> None:
    first, second = MARKERS[:2]
    result = run_gate(
        tmp_path, {"example.py": f"# clean\n# {first}, {second}\n# {first}\n"}
    )
    assert result.returncode == 1
    assert result.stderr.splitlines() == [
        f"example.py:2: forbidden debt marker {first!r}",
        f"example.py:2: forbidden debt marker {second!r}",
        f"example.py:3: forbidden debt marker {first!r}",
    ]


def test_scope_and_explicit_exclusions_preserved(tmp_path: Path) -> None:
    marker = MARKERS[-1]
    result = run_gate(
        tmp_path,
        {
            "LICENSES/AGPL-3.0-only.txt": marker,
            "LICENSES/CERN-OHL-S-2.0.txt": marker,
            "PUBLICATION_SHA256SUMS": marker,
            "ignored.bin": marker,
            "clean.md": "ordinary note",
        },
        {"untracked.md": marker},
    )
    assert result.returncode == 0
    assert result.stderr == ""


def test_annotation_gate_preserved(tmp_path: Path) -> None:
    result = run_gate(tmp_path, {"example.py": "def f(arg):\n    return arg\n"})
    assert result.returncode == 1
    assert result.stderr.splitlines() == [
        "example.py:1: missing type annotation for arg",
        "example.py:1: missing return type annotation",
    ]
