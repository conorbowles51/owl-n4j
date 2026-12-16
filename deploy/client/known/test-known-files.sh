#!/usr/bin/env bash
# Tests build-known-files.sh on a small database of the same shape, against SQLite's own answer.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); T=$(mktemp -d); trap 'rm -rf "$T"' EXIT; PY=${PYTHON:-python3}
n=$("$PY" - "$T" <<'P'
import hashlib, random, sqlite3, sys
folder = sys.argv[1]
db = sqlite3.connect(folder + '/t.db')
db.execute('PRAGMA page_size=4096')
db.execute('CREATE TABLE FILE (sha256 VARCHAR, sha1 VARCHAR, md5 VARCHAR, crc32 VARCHAR, file_name VARCHAR, file_size INTEGER, package_id INTEGER, x INTEGER)')
r = random.Random(1)
names = ['a.dll', 'ABCDEF0123', 'deadbeef' * 8, 'é.txt', '', 'x' * 9000, '0' * 5000]
for i in range(20000):
    key = str(r.randrange(13000)).encode()
    sha256, sha1, md5 = (hashlib.new(n, key).hexdigest().upper() for n in ('sha256', 'sha1', 'md5'))
    db.execute('INSERT INTO FILE VALUES (?,?,?,?,?,?,?,?)', (sha256, sha1, md5, md5[:8], r.choice(names if i % 50 == 0 else names[:5]),
               r.choice([0, 1, 200, 70000, 2**33]), r.choice([0, 1, 300, 2**20]), r.choice([1, 300])))
db.commit()
rows = sorted({bytes.fromhex(x) for x, in db.execute('SELECT sha256 FROM FILE')})
open(folder + '/want', 'wb').write(b''.join(rows))
import zipfile
zipfile.ZipFile(folder + '/t.zip', 'w', zipfile.ZIP_DEFLATED).write(folder + '/t.db', 't.db')
print(len(rows))
P
)
sha=$(sha1sum "$T/t.zip" | cut -d' ' -f1)
bash "$here/build-known-files.sh" "$T/t.zip" "$sha" "$n" "$T/got.bin"
cmp "$T/want" "$T/got.bin" && echo "ok   the same hashes SQLite gives"
! bash "$here/build-known-files.sh" "$T/t.zip" "$sha" 5 "$T/no.bin" && [ ! -e "$T/no.bin" ] && echo "ok   another number than published makes no list"
! bash "$here/build-known-files.sh" "$T/t.zip" "${sha/%?/x}" "$n" "$T/no.bin" 2>/dev/null && [ ! -e "$T/no.bin" ] && echo "ok   another zip makes no list"
