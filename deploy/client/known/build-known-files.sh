#!/usr/bin/env bash
# Makes the known-file list the triage tool reads, from the zip NIST publishes (National Software Reference Library).
#
#   bash build-known-files.sh RDS_2026.03.1_modern_minimal.zip SHA1 DISTINCT OUT.sha256.bin
#
# SHA1 and DISTINCT (how many different files it holds) are the numbers NIST publishes for that zip. The list is made
# only when both agree. OUT holds sorted raw SHA-256 values, 32 bytes each, for a binary search. Needs gcc, unzip
# and numpy (PYTHON names the interpreter that has it). With SHA1_CHECKED=1 the zip's hash is not read again.
set -euo pipefail
[ $# = 4 ] || { sed -n '2,9p' "$0"; exit 2; }
zip=$1; sha1=$2; distinct=$3; out=$4
here=$(cd "$(dirname "$0")" && pwd); work=$(mktemp -d "$(dirname "$(realpath -m "$out")")/nsrl.XXXXXX"); trap 'rm -rf "$work"' EXIT
[ -n "${SHA1_CHECKED:-}" ] || echo "$sha1  $zip" | sha1sum --check --quiet
gcc -O2 -o "$work/rows" "$here/nsrl_hashes.c"
mkdir "$work/parts"
echo "Rows read: $(unzip -p "$zip" '*.db' | "$work/rows" "$work/parts")"
"${PYTHON:-python3}" - "$work/parts" "$work/list" "$distinct" <<'P'
import pathlib, sys
import numpy
parts, out, expected = pathlib.Path(sys.argv[1]), sys.argv[2], int(sys.argv[3])
total = 0


def different(rows):
    """Each row once, in order. Sorting on the first eight bytes is enough unless two files share them, which is checked."""
    rows = rows[numpy.argsort(rows[:, 0])]
    rows = rows[numpy.concatenate(([True], (rows[1:] != rows[:-1]).any(axis=1)))] if len(rows) else rows
    return rows if (rows[1:, 0] > rows[:-1, 0]).all() else numpy.unique(rows, axis=0)


with open(out, 'wb') as f:
    for part in sorted(parts.iterdir()):
        rows = different(numpy.fromfile(part, dtype='>u8').reshape(-1, 4).astype('u8')).astype('>u8')
        total += len(rows)
        f.write(rows.tobytes())
print(f'Different files: {total:,}')
if total != expected:
    sys.exit(f'STOPPED: NIST publishes {expected:,}. The list was not made.')
P
mv "$work/list" "$out"; chmod 644 "$out"; sha256sum "$out"
