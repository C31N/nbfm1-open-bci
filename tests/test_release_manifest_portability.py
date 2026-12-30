# SPDX-License-Identifier: AGPL-3.0-only
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import shutil
import subprocess

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def bash_executable() -> str:
    if os.name == "nt":
        git = shutil.which("git")
        if git is not None:
            candidate = Path(git).resolve().parents[1] / "bin" / "bash.exe"
            if candidate.is_file():
                return str(candidate)
        pytest.skip("Git for Windows Bash unavailable")
    bash = shutil.which("bash")
    if bash is None:
        pytest.skip("Bash unavailable")
    return bash


def fixture(root: Path, with_space: bool = True) -> dict[str, bytes]:
    scripts = root / "scripts"
    scripts.mkdir()
    contents = {
        "plain.txt": b"a\r\nb\r\n",
        "binary.dat": b"\x00\xff\r\n\x80",
        "nested file.txt" if with_space else "nested.txt": b"line\n",
    }
    for name in ("generate_release_manifest.sh", "verify_release_manifest.sh"):
        shutil.copyfile(SCRIPTS / name, scripts / name)
        contents[f"scripts/{name}"] = (scripts / name).read_bytes()
    for name, value in contents.items():
        (root / name).write_bytes(value)
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "-c", "core.autocrlf=false", "add", "--", "."], cwd=root, check=True)
    return contents


def run(root: Path, name: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [bash_executable(), f"scripts/{name}.sh"],
        cwd=root, capture_output=True, text=True, encoding="utf-8", check=False,
    )


@pytest.mark.parametrize("with_space", [False, True])
def test_manifest_canonical_raw_bytes_and_native_verification(
    tmp_path: Path, with_space: bool,
) -> None:
    contents = fixture(tmp_path, with_space)
    outcome = run(tmp_path, "generate_release_manifest")
    assert outcome.returncode == 0, outcome.stderr
    manifest = tmp_path / "PUBLICATION_SHA256SUMS"
    expected = "".join(
        f"{hashlib.sha256(contents[name]).hexdigest()}  {name}\n"
        for name in sorted(contents)
    )
    assert manifest.read_bytes() == expected.encode()
    verify = run(tmp_path, "verify_release_manifest")
    assert verify.returncode == 0, verify.stdout + verify.stderr


def test_native_verification_rejects_modified_file(tmp_path: Path) -> None:
    fixture(tmp_path)
    assert run(tmp_path, "generate_release_manifest").returncode == 0
    assert run(tmp_path, "verify_release_manifest").returncode == 0
    (tmp_path / "plain.txt").write_bytes(b"a\nb\n")
    result = run(tmp_path, "verify_release_manifest")
    assert result.returncode != 0
    assert "plain.txt: FAILED" in result.stdout


def test_legacy_binary_marker_and_space_paths_still_verify(tmp_path: Path) -> None:
    contents = fixture(tmp_path)
    manifest = tmp_path / "PUBLICATION_SHA256SUMS"
    manifest.write_bytes("".join(
        f"{hashlib.sha256(contents[name]).hexdigest()} *{name}\n"
        for name in sorted(contents)
    ).encode())
    result = run(tmp_path, "verify_release_manifest")
    assert result.returncode == 0, result.stdout + result.stderr
