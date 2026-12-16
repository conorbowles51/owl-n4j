"""Stage 2a: open what holds other files. Archives, mailboxes, mail, chats, phone and browser databases, Office files.

Everything found inside becomes a record of its own, with its parent, and is opened in turn down to a depth limit.
Copies of the same container are opened once."""
from __future__ import annotations

import collections
import hashlib
import io
import json
import os
import posixpath
import re
import shutil
import sqlite3
import struct
import subprocess
import tempfile
import zipfile
from pathlib import Path
from zoneinfo import ZoneInfo

from . import db, guard, messages
from .filetypes import content_class, decode_text
from .known import KnownSet
from .listing import keep, record_id, settle

MAX_DEPTH = 6
MAX_MEMBERS = 200_000
MAX_BYTES = 50 << 30            # unpacked size of one archive
MAX_RATIO = 2000                # unpacked size over packed size, above 100 MB

_RANK = """CASE kind WHEN 'file' THEN 0 WHEN 'member' THEN 1 WHEN 'deleted' THEN 3 WHEN 'carved' THEN 4 ELSE 2 END"""


def dedupe(con) -> int:
    """Mark every later copy of the same bytes. The copy that stays: already opened, then described by its source, then on the disk, then inside an
    archive, then deleted, then carved; then the shorter path."""
    n = 0
    shas = con.execute("""SELECT sha256 FROM record WHERE sha256 IS NOT NULL AND disposition IN ('read', 'container', 'queued')
                          GROUP BY sha256 HAVING count(*) > 1""").fetchall()
    for (sha,) in shas:
        rows = con.execute(f"""SELECT record_id, path, image_id, disposition FROM record WHERE sha256 = ? AND disposition
                               IN ('read', 'container', 'queued') ORDER BY disposition = 'read', expanded DESC,
                               NOT EXISTS (SELECT 1 FROM entry e WHERE e.record_id = record.record_id), {_RANK},
                               length(path), path, record_id""", (sha,)).fetchall()
        first = rows[0]
        for r in rows[1:]:
            where = "" if r["image_id"] == first["image_id"] else " on another image"
            db.update(con, r["record_id"], disposition="duplicate", reason_code="duplicate", duplicate_of=first["record_id"],
                      reason=f"Exact copy of {first['path']}{where}.")
            n += 1
    con.commit()
    return n


def count(n: int, one: str, many: str | None = None) -> str:
    return f"{n:,} {one if n == 1 else many or one + 's'}"


class Opener:
    def __init__(self, con, run: Path, known_dir, zone: str):
        self.con, self.run, self.store = con, run, run / "store"
        self.known, self.zone = KnownSet(known_dir), ZoneInfo(zone)
        self.tmp = run / "tmp"
        self.tmp.mkdir(exist_ok=True)
        self.counts = collections.Counter()
        self.contacts: list[tuple] = []          # (image, path of the contact database, {number: name})

    def blob(self, sha: str) -> Path:
        return self.store / sha[:2] / sha

    # -- adding records --

    def child(self, parent, kind: str, inner: str, locator: str, name: str, **cols) -> str:
        path = f"{parent['path']}!/{inner}"
        rid = record_id(parent["image_hash"], parent["partition"], parent["fs_address"], path, locator)
        row = {"record_id": rid, "kind": kind, "image_id": parent["image_id"], "image_hash": parent["image_hash"],
               "partition": parent["partition"], "fs_address": parent["fs_address"], "path": path, "name": name,
               "deleted": parent["deleted"], "parent": parent["record_id"], "locator": locator, "depth": parent["depth"] + 1}
        row.update(cols)
        db.put(self.con, "record", row, replace=True)
        self.counts[kind] += 1
        return rid

    def member(self, parent, inner: str, data, locator: str | None = None, **cols) -> str:
        """One file inside another. ``data``: bytes or an open binary file."""
        source = io.BytesIO(data) if isinstance(data, bytes) else data
        size = source.seek(0, os.SEEK_END)
        source.seek(0)
        sha, md5 = hashlib.sha256(), hashlib.md5()
        while chunk := source.read(4 << 20):
            sha.update(chunk)
            md5.update(chunk)
        name = posixpath.basename(inner) or inner
        out = settle(name, source, size, sha.hexdigest(), md5.hexdigest(), self.known, self.store)
        kind = cols.pop("kind", "member")
        return self.child(parent, kind, inner, locator or inner, name, **{**out, **cols})

    def text_record(self, parent, kind, inner, locator, name, text, true_type, entries, **cols) -> str:
        data = text.encode("utf-8", "replace")
        sha = hashlib.sha256(data).hexdigest()
        keep(self.store, sha, io.BytesIO(data))
        rid = self.child(parent, kind, inner, locator, name, sha256=sha, md5=hashlib.md5(data).hexdigest(), size=len(data),
                         true_type=true_type, disposition="read", expanded=1, **cols)
        db.put(self.con, "extract", {"sha256": sha, "kind": "text", "text": text, "extractor": "loupe-triage",
                                     "extractor_version": "1"}, replace=True)
        self.entries(rid, parent["record_id"], entries)
        return rid

    def entries(self, rid, container_id, entries):
        for i, e in enumerate(entries):
            db.put(self.con, "entry", {"entry_id": hashlib.sha256(f"{rid}|{i}|{e.get('locator')}".encode()).hexdigest()[:20],
                                       "record_id": rid, "container_id": container_id, "seq": i,
                                       **{k: v for k, v in e.items() if k != "subject"}}, replace=True)

    # -- kinds of container --

    def named(self, who, names: dict):
        """A number with the name this phone's contacts give it. The number stays visible."""
        name = names.get(messages.number_key(who)) if who else None
        return f"{name} ({str(who).split('@')[0]})" if name and name != who else who

    def names_for(self, rec) -> dict:
        """The contacts stored nearest to a chat database on the same image, so two phones do not share names."""
        near = [(len(os.path.commonpath([rec["path"], p])), names) for i, p, names in self.contacts if i == rec["image_id"]]
        best = max((n for n, _ in near), default=0)
        pick = [names for n, names in near if n == best]
        return pick[0] if len(pick) == 1 else {}

    def conversations(self, parent, entries: list[dict], source: str, note: str | None = None) -> int:
        """One record per conversation per day, in the run's time zone."""
        import datetime as dt
        days, names = collections.defaultdict(list), self.names_for(parent)
        chat = Path(parent["path"]).stem
        if chat == "_chat" and "!/" in parent["path"]:              # a WhatsApp export names its zip, not the text inside
            chat = Path(parent["path"].rsplit("!/", 1)[0]).stem
        if names:
            for e in entries:
                if e["kind"] not in ("message", "call"):
                    continue
                thread, sender = self.named(e.get("thread"), names), self.named(e.get("sender"), names)
                if (thread, sender) != (e.get("thread"), e.get("sender")):
                    e["named"] = True
                    if e["kind"] == "call" and sender != e["sender"]:
                        e["text"] = e["text"].replace(str(e["sender"]), sender, 1)
                    e["thread"], e["sender"] = thread, sender
        for e in entries:
            day, when = "undated", None
            if e.get("sent_at"):
                when = dt.datetime.strptime(e["sent_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=messages.UTC).astimezone(self.zone)
                day = when.strftime("%Y-%m-%d")
            group = {"call": "calls", "visit": "browsing", "search": "browsing"}.get(e["kind"], "conversation")
            days[(group, str(e.get("thread") or chat), day)].append((when, e))
        for (group, thread, day), rows in sorted(days.items()):
            lines = [f"{source}: {thread}", f"Date: {day}" + (f" ({self.zone.key} time)" if day != "undated" else "")]
            if note:
                lines.append(f"Note: {note}")
            if any([e.pop("named", False) for _, e in rows]):
                lines.append("Note: Names before a number in brackets come from this phone's contacts.")
            lines.append("")
            for when, e in rows:
                stamp = when.strftime("%H:%M:%S") if when else e.get("sent_raw") or "no time"
                bits = [e.get("text") or ""]
                if e.get("url"):
                    bits.append(e["url"])
                if e.get("attachment_name") and e["attachment_name"] not in bits[0]:
                    bits.append(f"[attachment: {e['attachment_name']}]")
                verb = {"search": "Searched for: "}.get(e["kind"], "")
                who = f"{e['sender']}: " if e.get("sender") and group == "conversation" else ""
                gone = " (recovered from deleted space)" if e.get("deleted") and not e.get("sent_at") else \
                    " (deleted)" if e.get("deleted") else ""
                lines.append(f"[{stamp}]{gone} {who}{verb}{' '.join(b for b in bits if b)}")
            times = [e["sent_at"] for _, e in rows if e.get("sent_at")]
            safe = re.sub(r"[/\x00]", "_", thread)[:120]
            self.text_record(parent, group, f"{safe}/{day}", f"{safe}|{day}", f"{thread}, {day}", "\n".join(lines),
                             f"text/x-{group}", [e for _, e in rows], internal_at=min(times) if times else None,
                             times={"first": min(times), "last": max(times)} if times else None,
                             deleted=int(bool(parent["deleted"]) or all(e.get("deleted") for _, e in rows)))
        return len(days)

    def mail(self, rec, raw: bytes) -> dict:
        m = messages.read_mail(raw)
        text = messages.mail_text(m)
        db.put(self.con, "extract", {"sha256": rec["sha256"], "kind": "text", "text": text, "extractor": "python-email",
                                     "extractor_version": "1"}, replace=True)
        self.entries(rec["record_id"], rec["parent"] or rec["record_id"],
                     [{"kind": "mail", "sent_at": m["sent_at"], "sent_raw": m["sent_raw"], "sender": m["from"],
                       "recipients": m["to"], "thread": m["subject"], "text": m["body"], "locator": rec["locator"]}])
        db.update(self.con, rec["record_id"], internal_at=m["sent_at"], times={"mail:Date": m["sent_raw"]}, expanded=1)
        used = set()
        for i, (name, data) in enumerate(m["files"]):
            name = re.sub(r"[/\\\x00]", "_", name)
            inner = name if name not in used else f"{i}-{name}"
            used.add(inner)
            self.member(rec, inner, data, locator=f"attachment {i + 1}")
        return m

    def add_mail(self, parent, raw: bytes, locator: str, folder: str = "") -> None:
        m = messages.read_mail(raw)
        subject = m["subject"] or "(no subject)"
        inner = f"{folder}{locator.split('@')[-1]} {re.sub(r'[/\x00]', '_', subject)[:80]}"
        rid = self.member(parent, inner, raw, locator=locator, kind="mail")
        self.con.execute("UPDATE record SET name = ?, true_type = 'message/rfc822', ext_mismatch = 0 WHERE record_id = ?",
                         (subject, rid))
        rec = self.con.execute("SELECT * FROM record WHERE record_id = ?", (rid,)).fetchone()
        if rec["disposition"] == "set_aside":
            self.con.execute("UPDATE record SET disposition = 'read', reason = NULL, reason_code = NULL WHERE record_id = ?", (rid,))
            keep(self.store, rec["sha256"], io.BytesIO(raw))
        self.mail(rec, raw)

    def archive(self, rec, path: Path) -> dict:
        p = subprocess.run(["7z", "l", "-slt", "-ba", "-p", "--", str(path)], capture_output=True, timeout=3600)
        listing = p.stdout.decode("utf-8", "replace")
        items = []
        for block in re.split(r"\n\s*\n", listing):
            d = dict(line.split(" = ", 1) for line in block.splitlines() if " = " in line)
            if d.get("Path") and d.get("Folder") != "+" and "D" not in d.get("Attributes", "").split(" ")[0]:
                items.append(d)
        if not items:
            if b"encrypted" in p.stderr + p.stdout:
                return {"disposition": "flagged", "reason_code": "encrypted", "encrypted": 1,
                        "reason": "Locked with a password, names included. It needs the password to open."}
            if p.returncode == 0:
                return {"disposition": "container", "reason_code": "opened", "reason": "An archive that holds no files."}
            return {"disposition": "flagged", "reason_code": "damaged", "error": p.stderr.decode("utf-8", "replace").strip()[:400],
                    "reason": "A damaged archive. It could not be opened."}
        total = sum(int(d.get("Size") or 0) for d in items)
        packed = max(1, path.stat().st_size)
        if len(items) > MAX_MEMBERS or total > MAX_BYTES or (total > 100 << 20 and total / packed > MAX_RATIO) \
                or total * 2 > shutil.disk_usage(self.run).free:
            return {"disposition": "flagged", "reason_code": "too_large",
                    "reason": f"Not opened: it would unpack to {len(items):,} files and {total / 1e9:,.1f} GB, over the limit."}
        single = len(items) == 1 and rec["true_type"] in ("application/gzip", "application/x-bzip2", "application/x-xz",
                                                         "application/x-lzma", "application/zstd")
        out = Path(tempfile.mkdtemp(dir=self.tmp))
        try:
            x = subprocess.run(["7z", "x", "-y", "-aou", "-p", f"-o{out}", "--", str(path)], capture_output=True, timeout=6 * 3600)
            found = {}
            for root, dirs, files in os.walk(out):
                for f in files:
                    full = Path(root, f)
                    if full.is_symlink() or not full.is_file():
                        continue
                    found[os.path.relpath(full, out)] = full
            locked = {d["Path"] for d in items if d.get("Encrypted") == "+"}
            when = {d["Path"]: d.get("Modified") for d in items}
            for inner, full in sorted(found.items()):
                if inner in locked:
                    continue
                shown = inner
                if single:
                    shown = re.sub(r"\.(gz|bz2|xz|lzma|zst)$", "", rec["name"] or "", flags=re.I)
                    shown = re.sub(r"\.tgz$", ".tar", shown, flags=re.I) or "content"
                with open(full, "rb") as f:
                    self.member(rec, shown, f, times={"archive:modified": when.get(inner)} if when.get(inner) else None)
            lost = [d["Path"] for d in items if d["Path"] not in found and d["Path"] not in locked] if not single else []
            for name in sorted(lost):
                self.child(rec, "member", name, name, posixpath.basename(name), disposition="unreadable", reason_code="no_content",
                           reason="Listed in the archive, but it could not be unpacked.",
                           error=x.stderr.decode("utf-8", "replace").strip()[:300] or "not unpacked")
            for name in sorted(locked):
                self.child(rec, "member", name, name, posixpath.basename(name), disposition="flagged", reason_code="encrypted",
                           encrypted=1, reason="Locked with a password inside its archive. It needs the password to open.")
        finally:
            shutil.rmtree(out, ignore_errors=True)
        if locked and len(locked) == len(items):
            return {"disposition": "flagged", "reason_code": "encrypted", "encrypted": 1,
                    "reason": f"Locked with a password. It holds {count(len(locked), 'file')}, listed by name."}
        return {"disposition": "container", "reason_code": "opened", "reason": f"An archive. {count(len(items), 'file')}, each listed on its own."}

    def pst(self, rec, path: Path) -> dict:
        out = Path(tempfile.mkdtemp(dir=self.tmp))
        try:
            p = subprocess.run(["readpst", "-e", "-D", "-j", "0", "-q", "-o", str(out), str(path)], capture_output=True, timeout=12 * 3600)
            files = sorted(f for f in out.rglob("*") if f.is_file())
            for f in files:
                inner = str(f.relative_to(out))
                raw = f.read_bytes()
                if f.suffix == ".eml":
                    self.add_mail(rec, raw, f"pst@{f.stem}", folder=str(f.relative_to(out).parent) + "/")
                else:
                    self.member(rec, inner, raw)
        finally:
            shutil.rmtree(out, ignore_errors=True)
        if not files:
            return {"disposition": "flagged", "reason_code": "damaged", "error": p.stderr.decode("utf-8", "replace")[:400],
                    "reason": "An Outlook mailbox that could not be opened."}
        return {"disposition": "container", "reason_code": "opened", "reason": f"An Outlook mailbox. {count(len(files), 'item')}, each listed on its own."}

    def database(self, rec, path: Path) -> dict:
        """A known app's database becomes conversations, calls or browsing. Others stay documents."""
        work = Path(tempfile.mkdtemp(dir=self.tmp))
        try:
            copy = work / "db"
            shutil.copy(path, copy)
            os.chmod(copy, 0o600)
            wal = self.con.execute("SELECT * FROM record WHERE image_id = ? AND partition = ? AND path = ? AND sha256 IS NOT NULL "
                                   "AND kind = ?", (rec["image_id"], rec["partition"], rec["path"] + "-wal", rec["kind"])).fetchone()
            if wal and self.blob(wal["sha256"]).exists() and wal["size"]:
                shutil.copy(self.blob(wal["sha256"]), work / "db-wal")
                os.chmod(work / "db-wal", 0o600)
                # Fold the journal in, on the copy, so the newest rows are read.
                j = sqlite3.connect(copy)
                try:
                    j.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                finally:
                    j.close()
            con = messages.open_db(copy)
            tables = messages._tables(con)
            if "Files" in tables and {"fileid", "domain", "relativepath"} <= tables["Files"]:
                folder = posixpath.dirname(rec["path"])
                n = 0
                for r in con.execute("SELECT fileID, domain, relativePath FROM Files WHERE flags = 1 OR flags IS NULL"):
                    cur = self.con.execute("UPDATE record SET alias = ?, ext_mismatch = 0 WHERE image_id = ? AND partition = ? "
                                           "AND path IN (?, ?)", (f"{r[1]}/{r[2]}", rec["image_id"], rec["partition"],
                                                                  f"{folder}/{r[0]}", f"{folder}/{r[0][:2]}/{r[0]}"))
                    n += cur.rowcount
                con.close()
                return {"disposition": "set_aside", "reason_code": "backup_index",
                        "reason": f"The index of a phone backup. It names {count(n, 'file')} beside it."}
            con.close()
            names, entries = messages.read_db(copy)
            if not names:
                return {}
            gone = messages.recover_deleted(copy)
            if wal and self.blob(wal["sha256"]).exists() and wal["size"]:
                # The database as it was stored can hold deleted text the folded copy has overwritten.
                seen = {g["text"] for g in gone}
                gone += [g for g in messages.recover_deleted(path) if g["text"] not in seen]
            if "Chrome history" in names or "Firefox history" in names or "Safari history" in names:
                for g in gone:
                    g["thread"], g["kind"] = "Browsing, recovered from deleted space", "visit"
            n = self.conversations(rec, entries + gone, ", ".join(names))
            return {"disposition": "container", "reason_code": "opened",
                    "reason": f"{', '.join(names)}. {count(len(entries), 'entry', 'entries')}, listed by day in {count(n, 'record')}."
                              + (f" {count(len(gone), 'piece')} of deleted text recovered." if gone else "")}
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def office_media(self, rec, path: Path) -> None:
        """Pictures and files embedded in an Office document."""
        try:
            with zipfile.ZipFile(path) as zf:
                for info in zf.infolist():
                    if re.match(r"(word|xl|ppt)/(media|embeddings)/|Pictures/", info.filename) and 0 < info.file_size <= 512 << 20:
                        self.member(rec, info.filename, zf.read(info))
        except (zipfile.BadZipFile, RuntimeError, OSError, NotImplementedError, KeyError, EOFError) as e:
            db.update(self.con, rec["record_id"], error=f"Embedded pictures could not be read: {e}"[:300])

    def pdf_images(self, rec, path: Path) -> None:
        """Pictures placed in a PDF beside its text. A page that is nothing but a picture is read whole, as a scan."""
        p = subprocess.run(["pdfimages", "-list", str(path)], capture_output=True, timeout=600)
        rows = [line.split() for line in p.stdout.decode("utf-8", "replace").splitlines()[2:]]
        rows = [(int(r[0]), int(r[1])) for r in rows if len(r) > 5 and r[2] == "image" and int(r[3]) >= 200 and int(r[4]) >= 200]
        if not rows:
            return
        text = subprocess.run(["pdftotext", "-enc", "UTF-8", str(path), "-"], capture_output=True, timeout=600).stdout.decode("utf-8", "replace")
        written = [sum(c.isalnum() for c in page) >= 25 for page in text.split("\f")]
        rows = [(page, n) for page, n in rows if page <= len(written) and written[page - 1]]
        if len(rows) > 500:
            db.update(self.con, rec["record_id"], error=f"It holds {len(rows):,} pictures. The first 500 are listed on their own.")
        with tempfile.TemporaryDirectory(dir=self.tmp) as tmp:
            for page in sorted({page for page, _ in rows[:500]}):
                subprocess.run(["pdfimages", "-all", "-p", "-f", str(page), "-l", str(page), str(path), f"{tmp}/i"], capture_output=True, timeout=600)
            names = {tuple(int(x) for x in f.stem.split("-")[1:]): f for f in Path(tmp).iterdir()}
            for page in sorted({page for page, _ in rows[:500]}):
                for i, f in enumerate(sorted(f for key, f in names.items() if key[0] == page and key in rows), 1):
                    with open(f, "rb") as h:
                        self.member(rec, f"page {page}/picture {i}{f.suffix}", h, locator=f"page {page}, picture {i}")

    # -- the loop --

    def open_one(self, rec) -> None:
        cls, path = content_class(rec["true_type"]), self.blob(rec["sha256"])
        out = {}
        if rec["depth"] >= MAX_DEPTH and cls in ("archive", "pst", "mailbox"):
            out = {"disposition": "flagged", "reason_code": "too_deep", "reason": f"Not opened: it lies {MAX_DEPTH} containers deep."}
        elif cls == "archive":
            out = self.archive(rec, path)
        elif cls == "pst":
            out = self.pst(rec, path)
        elif cls == "mailbox":
            n = 0
            for n, (offset, raw) in enumerate(messages.split_mbox(path), 1):
                self.add_mail(rec, raw, f"mbox@{offset}")
            out = {"disposition": "container", "reason_code": "opened", "reason": f"A mailbox. {count(n, 'mail')}, each listed on its own."} \
                if n else {}
        elif cls == "mail" and rec["true_type"] == "message/rfc822":
            self.mail(rec, path.read_bytes())
        elif cls == "chat":
            text = decode_text(path.read_bytes())
            note = None
            if rec["true_type"] == "application/x-telegram-json":
                entries, source = messages.read_telegram(json.loads(text), self.zone), "Telegram export"
            else:
                (entries, note), source = messages.read_whatsapp(text, self.zone), "Chat export"
            n = self.conversations(rec, entries, source, note)
            out = {"disposition": "container", "reason_code": "opened",
                   "reason": f"{source}. {count(len(entries), 'message')}, listed by day in {count(n, 'record')}."} if n else {}
        elif cls == "db":
            out = self.database(rec, path)
        elif rec["true_type"] == "application/pdf" and not rec["encrypted"]:
            self.pdf_images(rec, path)
        elif rec["true_type"].startswith(("application/vnd.openxmlformats", "application/vnd.oasis")):
            self.office_media(rec, path)
        db.update(self.con, rec["record_id"], expanded=1, **out)

    def run_all(self) -> dict:
        self.recycle_bin()
        for r in self.con.execute("SELECT * FROM record WHERE true_type = 'application/vnd.sqlite3' AND disposition = 'read'").fetchall():
            try:
                if names := messages.read_contacts(self.blob(r["sha256"])):
                    self.contacts.append((r["image_id"], r["path"], names))
                    self.counts["contacts"] += len(names)
            except sqlite3.Error:
                continue                       # a database that cannot be opened is reported when it is opened below
        while True:
            dedupe(self.con)
            todo = [r for r in self.con.execute(f"SELECT * FROM record WHERE disposition = 'read' AND expanded = 0 ORDER BY depth, "
                                                f"{_RANK}, path").fetchall()]
            if not todo:
                break
            for rec in todo:
                guard.require(every=30)
                try:
                    self.open_one(rec)
                    self.con.commit()
                except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, sqlite3.Error, struct.error,
                        subprocess.TimeoutExpired, AssertionError, RecursionError) as e:
                    # A reader that fails leaves the file itself in the queue, with the reason, and none of its parts.
                    self.con.rollback()
                    db.update(self.con, rec["record_id"], expanded=1, error=f"Could not be opened as {rec['true_type']}: "
                                                                          f"{type(e).__name__}: {e}"[:400])
                    self.con.commit()
                    self.counts["failed"] += 1
        self.journals()
        self.attachments()
        self.con.commit()
        shutil.rmtree(self.tmp, ignore_errors=True)
        return dict(self.counts)

    def recycle_bin(self) -> None:
        """Give each deleted-by-Windows file its original path, from the $I file beside it."""
        for r in self.con.execute("SELECT * FROM record WHERE path LIKE '/$Recycle.Bin/%' AND name LIKE '$I%' AND sha256 IS NOT NULL "
                                  "AND disposition = 'read'").fetchall():
            data = self.blob(r["sha256"]).read_bytes()
            if len(data) < 28:
                continue
            version, size, ft = struct.unpack("<QQQ", data[:24])
            if version == 1:
                original = data[24:24 + 520]
            elif version == 2:
                original = data[28:28 + 2 * struct.unpack("<I", data[24:28])[0]]
            else:
                continue
            original = original.decode("utf-16-le", "replace").split("\0")[0]
            when = messages.epoch(ft, 1e7, -11644473600)
            twin = r["path"].rsplit("/", 1)[0] + "/$R" + r["name"][2:]
            for t in self.con.execute("SELECT record_id, path, times FROM record WHERE image_id = ? AND partition = ? AND "
                                      "(path = ? OR substr(path, 1, ?) = ?)",
                                      (r["image_id"], r["partition"], twin, len(twin) + 1, twin + "/")).fetchall():
                times = {**json.loads(t["times"] or "{}"), "recycle_bin:deleted": when}
                db.update(self.con, t["record_id"], alias=original + t["path"][len(twin):].replace("/", "\\"), times=times)
            db.update(self.con, r["record_id"], disposition="set_aside", reason_code="recycle_index", expanded=1,
                      true_type="application/x-recycle-index", ext_mismatch=0,
                      reason=f"Recycle Bin entry for {original}, deleted {when or 'at an unknown time'}.")
        self.con.commit()

    def journals(self) -> None:
        for r in self.con.execute("""SELECT r.record_id, d.path FROM record r JOIN record d ON d.image_id = r.image_id AND
                                     d.partition = r.partition AND r.path IN (d.path || '-wal', d.path || '-shm', d.path || '-journal')
                                     WHERE r.disposition = 'read' AND d.true_type = 'application/vnd.sqlite3'""").fetchall():
            db.update(self.con, r["record_id"], disposition="set_aside", reason_code="db_journal",
                      reason=f"The journal of {r['path']}. Its newest rows were read with the database.")

    def attachments(self) -> None:
        """Link a message to the file it names: beside the chat, or by the end of its path, or the only one of that name."""
        for e in self.con.execute("""SELECT e.entry_id, e.attachment_name n, c.path, c.image_id, c.partition FROM entry e
                                     JOIN record c ON c.record_id = e.container_id
                                     WHERE e.attachment_name IS NOT NULL AND e.attachment_id IS NULL""").fetchall():
            want = e["n"].replace("\\", "/").lstrip("~./")
            base = posixpath.basename(want)
            rows = self.con.execute("SELECT record_id, path, alias FROM record WHERE image_id = ? AND (name = ? OR alias LIKE ?)",
                                    (e["image_id"], base, "%/" + base)).fetchall()
            folder = posixpath.dirname(e["path"])
            beside = [r for r in rows if r["path"] == f"{folder}/{base}"]
            ends = [r for r in rows if r["path"].endswith("/" + want) or (r["alias"] or "").endswith("/" + want)]
            pick = beside or (ends if len(ends) == 1 else []) or (rows if len(rows) == 1 else [])
            if pick:
                self.con.execute("UPDATE entry SET attachment_id = ? WHERE entry_id = ?", (pick[0]["record_id"], e["entry_id"]))
