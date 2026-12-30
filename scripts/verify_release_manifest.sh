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

expected="$(mktemp)"
actual="$(mktemp)"
binary_manifest="$(mktemp)"
trap 'rm -f "$expected" "$actual" "$binary_manifest"' EXIT

# Check raw bytes regardless of the native sha256sum text-mode default.
sed 's/^\([0-9a-f]\{64\}\) [ *]/\1 */' "$OUT" > "$binary_manifest"
sha256sum --check --strict "$binary_manifest"

git ls-files \
  | grep -vxF "$OUT" \
  | LC_ALL=C sort > "$expected"

cut -c67- "$OUT" \
  | sed 's#^\\./##' \
  | LC_ALL=C sort > "$actual"

if ! diff -u "$expected" "$actual"; then
  printf 'Release manifest file set does not match tracked repository file set.\\n' >&2
  exit 1
fi

printf 'Release manifest verified: hashes and tracked-file coverage are complete.\\n'
