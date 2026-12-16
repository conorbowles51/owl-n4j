"""Turns the staged files into disk images.

NTFS is written by ntfs-3g and exFAT by exfat-fuse, each under libfaketime with a clock this module sets
before every file. So each file carries its story time in every field the file system keeps, and a second
build writes the same bytes. Files deleted in the story are removed last, so nothing overwrites them.
"""
import datetime as dt
import os
import pathlib
import struct
import subprocess

from .clock import UTC, iso

FAKE = "/usr/lib/x86_64-linux-gnu/faketime/libfaketime.so.1"
START = 2048                      # first sector of the only partition
DRIVES = {"laptop": {"label": "Windows", "type": 7, "sig": 0x5C1D2025, "zone": "UTC0", "shift": 0},
          # exFAT keeps local time. A fixed zone of UTC-4 (Eastern summer time) is used all year.
          "usb": {"label": "DANNY-USB", "type": 7, "sig": 0x0B5E2025, "zone": "EDT4", "shift": -4}}


class Clock:
    def __init__(self, path, shift):
        self.path, self.shift, self.now = path, dt.timedelta(hours=shift), None

    def set(self, when):
        if when != self.now:
            self.path.write_text((when + self.shift).strftime("%Y-%m-%d %H:%M:%S") + "\n")
            self.now = when

    def env(self, zone):
        return {**os.environ, "TZ": zone, "LD_PRELOAD": FAKE, "FAKETIME_NO_CACHE": "1",
                "FAKETIME_TIMESTAMP_FILE": str(self.path)}


def run(*cmd, **kw):
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, **kw)
    if r.returncode:
        raise RuntimeError(f"{cmd[0]} failed ({r.returncode}): {r.stdout[-800:]}{r.stderr[-800:]}")
    return r.stdout


def build(stage, drive, out, work, size):
    """Write <out>/<drive>.raw, a sparse whole-disk image with one partition."""
    spec = DRIVES[drive]
    files = sorted((f for f in stage.files if f.drive == drive), key=lambda f: (f.created, f.path))
    work = pathlib.Path(work).resolve()
    part, mount = work / f"{drive}.part", work / f"mnt-{drive}"
    part.unlink(missing_ok=True)
    mount.mkdir(exist_ok=True)
    with open(part, "wb") as fh:
        fh.truncate(size - START * 512)
    clock = Clock(work / f"{drive}.clock", spec["shift"])
    born = min(f.created for f in files) - dt.timedelta(days=1)
    clock.set(born)
    env, loop = clock.env(spec["zone"]), None
    if drive == "laptop":
        run("mkntfs", "-q", "-F", "-Q", "-s", 512, "-p", START, "-H", 255, "-S", 63, "-L", spec["label"], part, env=env)
        run("ntfs-3g", "-o", "streams_interface=windows,noatime", part, mount, env=env)
    else:
        run("mkfs.exfat", "-L", spec["label"], part, env=env)
        loop = run("losetup", "-f", "--show", part).strip()
        run("blockdev", "--setrw", loop)          # a loop device can keep the read-only flag of whoever used it before
        run("mount.exfat-fuse", "-o", "noatime", loop, mount, env=env)
    try:
        for f in files:
            clock.set(f.created)
            target = mount / f.path
            target.parent.mkdir(parents=True, exist_ok=True)
            with open(target, "wb") as fh:
                fh.write((stage.blobs / f.sha256).read_bytes())
            os.utime(target, (f.modified.timestamp(), f.modified.timestamp()))
        for f in sorted((f for f in files if f.deleted), key=lambda f: (f.deleted, f.path)):
            clock.set(f.deleted)
            (mount / f.path).unlink()
    finally:
        run("umount", mount)
        if loop:
            run("losetup", "-d", loop)
    raw = pathlib.Path(out) / f"{drive}.raw"
    raw.unlink(missing_ok=True)
    with open(raw, "wb") as fh:
        fh.truncate(size)
        fh.seek(0x1B8)
        fh.write(struct.pack("<IH", spec["sig"], 0))
        fh.write(struct.pack("<B3sB3sII", 0, b"\xfe\xff\xff", spec["type"], b"\xfe\xff\xff", START, size // 512 - START))
        fh.seek(510)
        fh.write(b"\x55\xaa")
    run("dd", f"if={part}", f"of={raw}", "bs=1M", "seek=1", "conv=sparse,notrunc")
    part.unlink()
    return raw


def to_e01(raw, name, md5):
    """An EnCase copy beside the raw image. ewfverify checks that the bytes inside still hash the same. A copy that
    already holds these bytes is kept."""
    target = raw.with_suffix("")
    e01 = pathlib.Path(f"{target}.E01")
    if e01.exists() and md5 in subprocess.run(["ewfinfo", e01], capture_output=True, text=True).stdout:
        run("ewfverify", "-q", "-d", "sha256", e01)
        return e01
    for old in raw.parent.glob(f"{raw.stem}.E[0-9][0-9]"):
        old.unlink()
    run("ewfacquire", "-u", "-q", "-t", target, "-f", "encase6", "-c", "deflate:fast", "-S", "4GiB", "-d", "sha256",
        "-C", "LTS-SYNTH-2025", "-D", name, "-E", raw.stem, "-e", "synthetic", "-N", "Synthetic test evidence",
        "-m", "fixed", "-M", "logical", raw, stdin=subprocess.DEVNULL)
    run("ewfverify", "-q", "-d", "sha256", e01)
    return e01


def now_utc():
    return iso(dt.datetime.now(UTC))
