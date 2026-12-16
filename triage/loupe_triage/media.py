"""Read-only access to the media inside an image: raw files, split raw, E01, or a write-blocked block device.

Every open here is O_RDONLY. Nothing in the tool mounts an image or opens one for writing."""
from __future__ import annotations

import glob
import hashlib
import os
import re
import subprocess
from pathlib import Path

import pytsk3

CHUNK = 4 << 20


def segments(path: str) -> list[str]:
    """Every file of a split image, in order, for its first file."""
    p = str(path)
    if re.search(r"\.[EeLl]x?01$", p):
        import pyewf
        return pyewf.glob(p)
    m = re.search(r"\.(0*[01])$", p)
    if m:
        width, stem = len(m.group(1)), p[: m.start(1)]
        out = sorted(q for q in glob.glob(glob.escape(stem) + "[0-9]" * width))
        start = int(m.group(1))
        numbers = [int(q[-width:]) for q in out if int(q[-width:]) >= start]
        if numbers != list(range(start, start + len(numbers))):
            raise ValueError(f"A part of the split image {p} is missing: found parts {numbers}")
        return [q for q in out if int(q[-width:]) >= start]
    return [p]


class Ewf:
    format = "ewf"

    def __init__(self, files):
        import pyewf
        self.h = pyewf.handle()
        self.h.open(files)
        self.size = self.h.get_media_size()

    def read(self, offset: int, n: int) -> bytes:
        n = min(n, self.size - offset)
        if n <= 0:
            return b""
        self.h.seek(offset)
        return self.h.read(n)

    def stored_hashes(self) -> dict:
        out = {}
        for key in ("MD5", "SHA1", "SHA256"):
            try:
                value = self.h.get_hash_value(key)
            except OSError:
                value = None
            if value:
                out[key.lower()] = value.lower()
        return out


class Raw:
    format = "raw"

    def __init__(self, files):
        self.parts, self.size = [], 0
        for f in files:
            fd = os.open(f, os.O_RDONLY)
            n = os.lseek(fd, 0, os.SEEK_END)       # works for a block device too
            self.parts.append((self.size, n, fd))
            self.size += n

    def read(self, offset: int, n: int) -> bytes:
        out = []
        for start, length, fd in self.parts:
            while n > 0 and start <= offset < start + length:
                got = os.pread(fd, min(n, start + length - offset), offset - start)
                if not got:
                    raise OSError(f"The image ended early at byte {offset}")
                out.append(got)
                offset += len(got)
                n -= len(got)
        return b"".join(out)

    def stored_hashes(self) -> dict:
        return {}


def open_media(path: str):
    files = segments(path)
    return Ewf(files) if re.search(r"\.[EeLl]x?01$", str(path)) else Raw(files)


class TskImage(pytsk3.Img_Info):
    """The Sleuth Kit reading through ``open_media``, so one reader serves every format."""

    def __init__(self, path: str):
        self.media = open_media(path)
        super().__init__(url="", type=pytsk3.TSK_IMG_TYPE_EXTERNAL)

    def read(self, offset, size):
        return self.media.read(offset, size)

    def get_size(self):
        return self.media.size


def hash_media(path: str, progress=None) -> dict:
    """SHA-256 and MD5 of the media. Reading an E01 also checks every chunk's checksum."""
    media = open_media(path)
    sha, md5, sha1, done = hashlib.sha256(), hashlib.md5(), hashlib.sha1(), 0
    stored = media.stored_hashes()
    while done < media.size:
        data = media.read(done, CHUNK)
        if not data:
            raise OSError(f"The image ended early at byte {done} of {media.size}")
        sha.update(data)
        md5.update(data)
        if "sha1" in stored:
            sha1.update(data)
        done += len(data)
        if progress:
            progress(done, media.size)
    return {"sha256": sha.hexdigest(), "md5": md5.hexdigest(), "size": media.size, "format": media.format,
            "stored": stored, **({"sha1": sha1.hexdigest()} if "sha1" in stored else {})}


def tool_versions() -> dict:
    def line(*cmd, pick=0):
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
            text = [x for x in (p.stdout + p.stderr).splitlines() if x.strip()]
            return text[pick].strip()[:120] if text else None
        except (OSError, subprocess.TimeoutExpired):
            return None
    import pyewf
    return {
        "sleuthkit": line("fls", "-V"), "pytsk3": pytsk3.get_version(), "libewf": pyewf.get_version(),
        "exiftool": line("exiftool", "-ver"), "photorec": line("photorec", "/version"),
        "bulk_extractor": line("bulk_extractor", "-V"), "ffprobe": line("ffprobe", "-version"),
        "tesseract": line("tesseract", "--version"), "pdftotext": line("pdftotext", "-v"),
        "readpst": line("readpst", "-V"), "7zip": line("7z", "i"),
        "tika": os.environ.get("TIKA_VERSION") or ("present" if Path("/opt/tika/tika-server.jar").exists() else None),
    }
