# SPDX-License-Identifier: AGPL-3.0-only
"""GNU checksum coverage with fabricated files in disposable Git repositories."""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parents[1]
OUT = "PUBLICATION_SHA256SUMS"


def run(root: Path, *args: str, data: bytes | None = None) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(args, cwd=root, input=data, capture_output=True, check=False, timeout=15)


def add_case(name: str, mutation: str = "none", valid: bool = True) -> None:
    def test(self: ManifestCoverage) -> None:
        self.probe(name, mutation, valid)
    setattr(ManifestCoverage, "test_" + str(len(cases)), test)
    cases.append((name, mutation, valid))


@unittest.skipUnless(os.name == "posix" and shutil.which("git") and shutil.which("sha256sum")
                     and shutil.which("bash"), "native GNU/Linux tools required")
class ManifestCoverage(unittest.TestCase):
    def probe(self, name: str, mutation: str, valid: bool) -> None:
        with tempfile.TemporaryDirectory(prefix="manifest-coverage-fabricated-") as directory:
            root = Path(directory) / "repo"
            root.mkdir()
            (root / "scripts").mkdir()
            (root / "docs").mkdir()
            for script in ("generate_release_manifest.sh", "verify_release_manifest.sh"):
                shutil.copyfile(SOURCE / "scripts" / script, root / "scripts" / script)
            file = root / name
            file.write_bytes(b"fabricated bytes")
            manifest = root / OUT
            manifest.write_bytes(b"")
            self.assertEqual(run(root, "git", "init", "-q").returncode, 0)
            self.assertEqual(run(root, "git", "add", "-A").returncode, 0)
            gen = run(root, "bash", "scripts/generate_release_manifest.sh")
            self.assertEqual(gen.returncode, 0, gen.stderr)
            # The genuine generator must produce a valid checksum file.
            generated = run(root, "sha256sum", "--check", "--strict", OUT)
            self.assertEqual(generated.returncode, 0,
                             f"{name!r}: {run(root, 'sha256sum', '--version').stdout!r}; "
                             f"manifest={manifest.read_bytes()!r}; "
                             f"stderr={generated.stderr!r}; stdout={generated.stdout!r}")
            if mutation in ("binary", "prefix"):
                # Generate real GNU checksum record for the same tracked path.
                line = run(root, "sha256sum", *(("-b",) if mutation == "binary" else ()),
                           "--", ("./" if mutation == "prefix" else "") + name).stdout
                original = run(root, "sha256sum", "--", name).stdout
                raw = manifest.read_bytes()
                self.assertEqual(raw.count(original), 1)
                manifest.write_bytes(raw.replace(original, line))
            elif mutation != "none":
                raw = manifest.read_bytes()
                line = run(root, "sha256sum", "--", name).stdout
                if mutation == "wrong_digest":
                    raw = raw.replace(line, (b"0" if line[:1] != b"0" else b"1") + line[1:])
                elif mutation == "missing":
                    raw = raw.replace(line, b"")
                elif mutation == "extra":
                    (root / "not-tracked").write_bytes(b"another fabricated file")
                    raw += run(root, "sha256sum", "--", "not-tracked").stdout
                elif mutation == "duplicate":
                    raw += line
                elif mutation == "duplicate_prefix":
                    raw += run(root, "sha256sum", "--", "./" + name).stdout
                elif mutation == "malformed":
                    raw += b"not a checksum row\n"
                elif mutation == "unknown_escape":
                    raw += b"\\" + b"0" * 64 + b"  fabricated\\q\n"
                elif mutation == "outside":
                    (root.parent / "outside").write_bytes(b"fabricated outside repo")
                    raw += run(root, "sha256sum", "--", "../outside").stdout
                else:
                    self.fail(f"Unknown synthetic mutation {mutation}")
                manifest.write_bytes(raw)
            result = run(root, "bash", "scripts/verify_release_manifest.sh")
            self.assertEqual(result.returncode == 0, valid,
                             f"{name!r} {mutation}: {result.stderr!r} {result.stdout!r}")
            if valid:
                self.assertIn(b"Release manifest verified", result.stdout)


cases = []
for name in ("ordinary.md", "docs/Quick Start.md", " leading.md", "trailing.md ",
             "docs/Übersicht.md", "docs/tab\tname", "docs/new\nline",
             "docs/carriage\rreturn", "docs/back\\slash"):
    add_case(name)
for mutation in ("binary", "prefix"):
    add_case("docs/Quick Start.md", mutation)
for mutation in ("wrong_digest", "missing", "extra", "duplicate", "duplicate_prefix",
                 "malformed", "unknown_escape", "outside"):
    add_case("ordinary.md", mutation, False)


if __name__ == "__main__":
    unittest.main(verbosity=2)
