"""The disk-image reader: every file The Sleuth Kit finds on a raw, split or E01 image, deleted ones included.

``tsk_loaddb`` writes the list in the same tables an Autopsy case database holds, so this reader can read either."""
from __future__ import annotations

import datetime as dt
import os
import re
import sqlite3
import subprocess
from pathlib import Path

import pytsk3

from .. import media
from ..media import TskImage, segments
from . import Reader

FS_NAMES = {1: "NTFS", 2: "FAT12", 4: "FAT16", 8: "FAT32", 0x10: "UFS1", 0x80: "ext2", 0x100: "ext3", 0x2000: "ext4",
            0x200: "swap", 0x400: "raw", 0x800: "ISO9660", 0x1000: "HFS", 0x4000: "YAFFS2", 0x8000: "exFAT",
            0x10000: "APFS", 0x20000: "logical"}


def iso(epoch) -> str | None:
    if not epoch or epoch < 0:
        return None
    try:
        return dt.datetime.fromtimestamp(int(epoch), dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (OverflowError, ValueError, OSError):
        return None


# --- the list -------------------------------------------------------------------------------------------------------

def make_list(image: dict, folder: Path, timezone: str) -> Path:
    """Run ``tsk_loaddb`` into ``folder``; returns the database. A finished one is reused."""
    out = folder / f"tsk-{image['image_id']}.db"
    if out.exists():
        return out
    tmp = out.with_suffix(".partial")
    for old in folder.glob(tmp.name + "*"):
        old.unlink()
    # -k: no block table (it would be larger than the disk's own file list)
    p = subprocess.run(["tsk_loaddb", "-k", "-z", timezone, "-d", str(tmp), *segments(image["path"])],
                       capture_output=True, text=True)
    if not tmp.exists():
        raise SystemExit(f"The Sleuth Kit could not read {image['name']}: {p.stderr.strip()[:500]}")
    (folder / f"tsk-{image['image_id']}.log").write_text(p.stdout + p.stderr)
    os.replace(tmp, out)
    return out


def _volumes(tsk, media) -> list[dict]:
    """Every partition, with its file system or the reason none could be read."""
    fs = {r["img_offset"]: r for r in tsk.execute("SELECT * FROM tsk_fs_info")}
    sector = (tsk.execute("SELECT ssize FROM tsk_image_info").fetchone() or [512])[0] or 512
    vs = tsk.execute("SELECT img_offset, block_size FROM tsk_vs_info").fetchone()
    out = []
    parts = tsk.execute("SELECT * FROM tsk_vs_parts ORDER BY addr").fetchall() if vs else []
    for p in parts:
        block = vs["block_size"] or sector
        start, length = p["start"] * block, p["length"] * block
        got = fs.pop(start, None)
        row = {"slot": p["addr"], "start": p["start"], "bytes": start, "length": length, "description": p["desc"], "fs": got,
               "error": None}
        if got is None and p["flags"] & 1:                                   # allocated, and no file system found
            head = media.read(start, 4096)
            if head[3:11] == b"-FVE-FS-":
                row["error"] = "Encrypted with BitLocker. Its files cannot be listed without the recovery key."
            elif head[:6] == b"LUKS\xba\xbe":
                row["error"] = "Encrypted with LUKS. Its files cannot be listed without the passphrase."
            elif b"LVM2" in head:
                row["error"] = "An LVM volume. Its logical volumes must be exported and added as images of their own."
            elif not any(head):
                row["error"] = "Holds no file system: its first bytes are empty."
            else:
                row["error"] = "Holds no file system this tool can read."
        out.append(row)
    for offset, got in fs.items():
        out.append({"slot": 0, "start": offset // sector, "bytes": offset, "length": got["block_size"] * got["block_count"],
                    "description": "Whole image" if offset == 0 else "File system outside the partition table", "fs": got,
                    "error": None})
    if not out:
        head = media.read(0, 4096)
        locked = head[3:11] == b"-FVE-FS-"
        out.append({"slot": 0, "start": 0, "bytes": 0, "length": media.size, "description": "Whole image", "fs": None,
                    "error": "Encrypted with BitLocker. Its files cannot be listed without the recovery key." if locked
                    else "No partition table or file system could be read."})
    return out


class DiskImage(Reader):
    kind = "disk image"

    @classmethod
    def accepts(cls, path: str) -> bool:
        return not os.path.isdir(path)

    def fingerprint(self, progress=None) -> dict:
        return media.hash_media(self.path, progress)

    def rows(self, work: Path, zone: str):
        """Yields one row per file; keeps the volumes and unused ranges in ``self.volumes`` and ``self.unused``."""
        tsk = sqlite3.connect(f"file:{make_list({'image_id': self.number, 'path': self.path, 'name': self.name}, work, zone)}?mode=ro", uri=True)
        tsk.row_factory = sqlite3.Row
        counts, by_fs, seen = self.counts, {}, set()
        for v in _volumes(tsk, media.open_media(self.path)):
            partition, fs = f"p{v['slot']}@{v['start']}", v["fs"]
            if fs is not None:
                by_fs[fs["obj_id"]] = (partition, FS_NAMES.get(fs["fs_type"], hex(fs["fs_type"])))
            self.volumes.append({"partition": partition, "start": v["bytes"], "length": v["length"], "description": v["description"],
                                 "fs_type": by_fs[fs["obj_id"]][1] if fs is not None else None,
                                 "block_size": fs["block_size"] if fs is not None else None, "error": v["error"]})
        for r in tsk.execute("SELECT * FROM tsk_files ORDER BY obj_id"):
            if r["type"] == 4:                                                # a run of unallocated blocks
                part = by_fs.get(r["fs_obj_id"], ("p0@0", ""))[0]
                for lay in tsk.execute("SELECT * FROM tsk_file_layout WHERE obj_id = ? ORDER BY sequence", (r["obj_id"],)):
                    self.unused.append((part, lay["byte_start"], lay["byte_len"]))
                    counts["unallocated_bytes"] += lay["byte_len"]
                continue
            if r["type"] != 0:                                                # slack and virtual folders
                counts["slack" if r["type"] == 7 else "virtual"] += 1
                continue
            stream = r["attr_type"] == 128 and ":" in (r["name"] or "")
            if (r["meta_type"] in (2, 11) or r["dir_type"] in (3, 11)) and not stream:
                counts["folders"] += 1
                continue
            partition, fs_name = by_fs[r["fs_obj_id"]]
            address = f"{r['meta_addr']}-{r['attr_type']}-{r['attr_id']}" if fs_name == "NTFS" and r["attr_type"] is not None \
                else str(r["meta_addr"])
            path = (r["parent_path"] or "/") + (r["name"] or "")
            if (partition, address, path) in seen:
                counts["listed_twice"] += 1
                continue
            seen.add((partition, address, path))
            name_gone, meta_live = bool(r["dir_flags"] & 2), bool((r["meta_flags"] or 0) & 1)
            row = {"kind": "deleted" if name_gone or not meta_live else "file", "partition": partition, "fs_address": address,
                   "path": path, "name": r["name"], "deleted": int(name_gone or not meta_live), "size": r["size"],
                   **{t: iso(r[t]) for t in ("mtime", "atime", "ctime", "crtime")}}
            if name_gone and meta_live:
                # The name was deleted but its address is in use: a rename or move, or another file took the space.
                row.update(disposition="set_aside", reason_code="old_name", size=None,
                           reason="An old name only. Its place on the disk now belongs to a file that is listed under its own name.")
            elif r["meta_type"] not in (1, None, 0):
                row.update(disposition="set_aside", reason_code="link", reason="A link or device entry, with no content of its own.")
            elif fs_name == "NTFS" and r["meta_addr"] < 24 or path.startswith("/$Extend/") or \
                    r["name"] in FS_OWN and r["parent_path"] == "/":
                row.update(disposition="set_aside", reason_code="fs_metadata", reason="The file system's own record keeping.")
            yield row

    def read(self, row: dict):
        """Yields the bytes of one file, in order."""
        if not hasattr(self, "_fs"):
            self._fs, self._img = {}, TskImage(self.path)
        sector = int(row["partition"].split("@")[1])
        if sector not in self._fs:
            start = next(v["start"] for v in self.volumes if v["partition"] == row["partition"])
            self._fs[sector] = pytsk3.FS_Info(self._img, offset=start)
        bits = row["fs_address"].split("-")
        f = self._fs[sector].open_meta(inode=int(bits[0]))
        attr = (int(bits[1]), int(bits[2])) if len(bits) == 3 else ()
        done, size = 0, row["size"] or 0
        while done < size:
            data = f.read_random(done, min(1 << 20, size - done), *attr)
            if not data:
                return
            yield data
            done += len(data)


FS_OWN = {"$MBR", "$FAT1", "$FAT2", "$ALLOC_BITMAP", "$UPCASE_TABLE", "$VOLUME_LABEL", "$VOLUME_GUID", "$TEX_FAT", "$ACL_TABLE"}
