#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

OUT="PUBLICATION_SHA256SUMS"
[[ -f "$OUT" ]] || {
  printf 'Missing %s\\n' "$OUT" >&2
  exit 1
}

python3 - "$OUT" <<'PY'
import hashlib
import re
import subprocess
import sys
from pathlib import Path

manifest = Path(sys.argv[1])
expected = subprocess.check_output(["git", "ls-files", "-z"]).split(b"\0")
expected = [path for path in expected if path and path != b"PUBLICATION_SHA256SUMS"]
actual = []
digests = {}
rows = manifest.read_bytes().split(b"\n")
if rows and not rows[-1]:
    rows.pop()
for raw in rows:
    if not raw:
        sys.exit("Malformed empty release manifest row.")
    escaped = raw.startswith(b"\\")
    row = raw[1:] if escaped else raw
    if not re.fullmatch(rb"[0-9a-fA-F]{64} [ *].+", row, flags=re.DOTALL):
        sys.exit("Malformed release manifest row.")
    name = row[66:]
    if escaped:
        decoded = bytearray()
        index = 0
        escapes = {ord("\\"): ord("\\"), ord("n"): 10, ord("r"): 13}
        while index < len(name):
            value = name[index]
            index += 1
            if value == ord("\\"):
                if index == len(name) or name[index] not in escapes:
                    sys.exit("Invalid escaped release manifest filename.")
                value = escapes[name[index]]
                index += 1
            decoded.append(value)
        name = bytes(decoded)
    if name.startswith(b"./"):
        name = name[2:]
    if not name or b"\0" in name:
        sys.exit("Invalid release manifest filename.")
    actual.append(name)
    digests[name] = row[:64].lower()
if (len(expected) != len(set(expected)) or len(actual) != len(set(actual))
        or sorted(expected) != sorted(actual)):
    sys.exit("Release manifest file set does not match tracked repository file set.")

# Hash the exact validated paths. Some checksum implementations cannot read
# their own escaped records (such as uutils coreutils 0.10.0).
for name in expected:
    digest = hashlib.sha256()
    try:
        with open(name, "rb") as source:
            for block in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(block)
    except OSError as exc:
        sys.exit(f"Cannot read tracked release file {name!r}: {exc}")
    if digest.hexdigest().encode("ascii") != digests[name]:
        sys.exit(f"Checksum mismatch: {name!r}")
PY

printf 'Release manifest verified: hashes and tracked-file coverage are complete.\\n'
