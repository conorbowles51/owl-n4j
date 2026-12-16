"""The known-file set: hashes of system and program files published by their makers (NSRL) or made for this run.

Reads every ``*.sha256.bin`` (sorted raw 32-byte SHA-256 values, searched on disk) and every ``*.sha256`` and
``*.txt`` (one SHA-256 in hex per line; anything after it is ignored) in one folder. MD5 and SHA-1 are not used: two different files can be made to
share an MD5, so an MD5 match alone must not take a file out of the queue."""
from __future__ import annotations

import mmap
import re
from pathlib import Path


class KnownSet:
    def __init__(self, folder: str | None, say: bool = False):
        self.maps, self.text, self.sources = [], set(), []
        if not folder:
            return
        root = Path(folder)
        if not root.is_dir():
            raise SystemExit(f"The known-file folder {folder} does not exist.")
        for f in sorted(root.glob("*.sha256.bin")):
            size = f.stat().st_size
            if size == 0 or size % 32:
                raise SystemExit(f"{f.name} is damaged: its size is not a whole number of hashes.")
            with open(f, "rb") as h:
                m = mmap.mmap(h.fileno(), 0, access=mmap.ACCESS_READ)
            self._check_sorted(f.name, m)
            self.maps.append((f.name, m, size // 32))
            self.sources.append({"file": f.name, "hashes": size // 32})
        for f in sorted([*root.glob("*.txt"), *root.glob("*.sha256")]):
            n = 0
            with open(f, encoding="utf-8", errors="replace") as h:
                for line in h:
                    m = re.match(r'\s*"?([0-9a-fA-F]{64})\b', line)
                    if m:
                        self.text.add(bytes.fromhex(m.group(1)))
                        n += 1
            if not n and say:
                print(f"Known files: {f.name} holds no SHA-256 hashes and is not used.", flush=True)
            self.sources.append({"file": f.name, "hashes": n})
        if not len(self):
            raise SystemExit(f"The known-file folder {folder} holds no SHA-256 hashes.")

    @staticmethod
    def _check_sorted(name, m):
        """An unsorted file would miss known files without a word, so sample its order before trusting it."""
        n = len(m) // 32
        step, prev = max(1, n // 20000), b""
        for i in range(0, n, step):
            cur = m[i * 32:i * 32 + 32]
            if cur < prev:
                raise SystemExit(f"{name} is not sorted, so lookups in it would miss known files.")
            prev = cur

    def __len__(self):
        return len(self.text) + sum(n for _, _, n in self.maps)

    def __contains__(self, sha256_hex: str) -> bool:
        sha = bytes.fromhex(sha256_hex)
        if sha in self.text:
            return True
        for _, m, n in self.maps:
            lo, hi = 0, n
            while lo < hi:
                mid = (lo + hi) // 2
                cur = m[mid * 32:mid * 32 + 32]
                if cur < sha:
                    lo = mid + 1
                elif cur > sha:
                    hi = mid
                else:
                    return True
        return False
