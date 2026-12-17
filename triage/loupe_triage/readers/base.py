"""The interface of a source reader, and which reader opens a source. READERS.md describes it.

The rest of the tool sees records, never disks or folders, so a new kind of collection needs a reader and nothing else."""
from __future__ import annotations

import collections
from pathlib import Path


class Reader:
    kind = ""                       # shown to people, such as "disk image"

    def __init__(self, path: str, number: int):
        self.path, self.number, self.name = str(path), number, Path(path).name
        self.volumes: list[dict] = []          # partition, start, length, description, fs_type, block_size, error
        self.unused: list[tuple] = []          # (partition, first byte, length) of space no file uses
        self.counts: collections.Counter = collections.Counter()

    @classmethod
    def accepts(cls, path: str) -> bool:
        raise NotImplementedError

    def fingerprint(self, progress=None) -> dict:
        """``sha256``, ``md5``, ``size``, ``format`` and ``stored`` (hashes kept in the source). Called before and after."""
        raise NotImplementedError

    def rows(self, work: Path, zone: str):
        """Yield every item as a dict of ``record`` columns. Leave none out: an item that cannot be read still gets a row."""
        raise NotImplementedError

    def read(self, row: dict):
        """Yield the bytes of one listed item, in order. Runs in several processes at once."""
        raise NotImplementedError

    def fresh(self, con) -> "Reader":
        """A copy that can be sent to another process, with the volumes found when the source was listed."""
        new = type(self)(self.path, self.number)
        new.volumes = [dict(v) for v in con.execute("SELECT * FROM volume WHERE image_id = ?", (self.number,))]
        return new


_extra: list[type[Reader]] = []


def register(reader: type[Reader]) -> None:
    """Add a reader. A later one is asked first."""
    _extra.insert(0, reader)


def reader_for(path: str, number: int) -> Reader:
    from .disk import DiskImage
    for cls in [*_extra, DiskImage]:
        if cls.accepts(path):
            return cls(path, number)
    raise SystemExit(f"No reader knows what {path} is.")
