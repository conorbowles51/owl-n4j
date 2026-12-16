"""The files of both drives before any image exists: content, place and times."""
import dataclasses
import datetime as dt
import hashlib
import pathlib
import random

from . import marker

USER = "Users/Danny"
SID = "S-1-5-21-2025061400-1406202500-0614202500-1001"


@dataclasses.dataclass
class File:
    drive: str            # "laptop" or "usb"
    path: str
    sha256: str
    md5: str
    size: int
    created: dt.datetime
    modified: dt.datetime
    deleted: dt.datetime | None
    cls: str              # planted, decoy, trap, noise, system
    item: str | None
    known: bool           # goes into the known-file hash set


class Stage:
    def __init__(self, root, seed, scale):
        self.blobs = pathlib.Path(root) / "blobs"
        self.blobs.mkdir(parents=True, exist_ok=True)
        self.seed, self.scale = seed, scale
        self.files, self._paths = [], set()

    def rng(self, name):
        """A separate random stream per part, so adding to one part does not change the others."""
        return random.Random(f"{self.seed}:{name}")

    def add(self, drive, path, data, created, modified=None, deleted=None, cls="noise", item=None, known=False):
        data = marker.apply(path.rsplit("/", 1)[-1], data)
        key = (drive, path.lower())
        if key in self._paths:
            raise ValueError(f"two files at {path} on {drive}")
        self._paths.add(key)
        sha = hashlib.sha256(data).hexdigest()
        blob = self.blobs / sha
        if not blob.exists():
            blob.write_bytes(data)
        f = File(drive, path, sha, hashlib.md5(data).hexdigest(), len(data), created, modified or created, deleted,
                 cls, item, known)
        self.files.append(f)
        return f

    def recycle(self, path, data, created, deleted, code, cls="noise", item=None, modified=None):
        """A file in the Recycle Bin: the $I record of its old place and the $R file with its content."""
        from .clock import filetime
        ext = path.rsplit(".", 1)[-1]
        old = "C:\\" + path.replace("/", "\\") + "\0"
        folder = f"$Recycle.Bin/{SID}"
        content = marker.apply(path.rsplit("/", 1)[-1], data)
        info = (2).to_bytes(8, "little") + len(content).to_bytes(8, "little") + filetime(deleted).to_bytes(8, "little")
        info += len(old).to_bytes(4, "little") + old.encode("utf-16-le")
        self.add("laptop", f"{folder}/$I{code}.{ext}", info, deleted, cls="noise" if cls == "noise" else "trap")
        return self.add("laptop", f"{folder}/$R{code}.{ext}", content, created, modified, cls=cls, item=item)
