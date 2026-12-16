"""A small disk image for the tests: one NTFS and one exFAT partition holding one of everything the tool must handle.

    sudo python3 make_fixture.py <folder>        (loop mounts need root; also ntfs-3g, exfatprogs, exiftool, 7z, ffmpeg)

Writes disk.raw, known/system.txt, brief.yaml and expected.json. Every name in it is invented."""
from __future__ import annotations

import hashlib
import io
import json
import os
import random
import shutil
import sqlite3
import struct
import subprocess
import sys
import zipfile
from email.message import EmailMessage
from pathlib import Path

from PIL import Image, ImageDraw

R = random.Random(7)


def sh(*cmd, **kw):
    done = subprocess.run([str(c) for c in cmd], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, **kw)
    if done.returncode:
        raise SystemExit(f"{cmd[0]} failed ({done.returncode}): {done.stderr.decode(errors='replace') if isinstance(done.stderr, bytes) else done.stderr}")


def photo(seed: int, size=(640, 480)) -> Image.Image:
    r = random.Random(seed)
    im = Image.new("RGB", size, tuple(r.randrange(256) for _ in range(3)))
    d = ImageDraw.Draw(im)
    for _ in range(40):
        x, y = r.randrange(size[0]), r.randrange(size[1])
        d.ellipse([x, y, x + r.randrange(20, 220), y + r.randrange(20, 220)], fill=tuple(r.randrange(256) for _ in range(3)))
    return im


def jpeg(im, **kw) -> bytes:
    b = io.BytesIO()
    im.save(b, "JPEG", quality=kw.get("quality", 88))
    return b.getvalue()


def page(lines, size=(1000, 1400)) -> Image.Image:
    from PIL import ImageFont
    im = Image.new("RGB", size, "white")
    d = ImageDraw.Draw(im)
    font = ImageFont.load_default(28)
    for i, line in enumerate(lines):
        d.text((70, 80 + 48 * i), line, fill="black", font=font)
    return im


def docx(text: str, picture: bytes) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/><Default Extension="jpeg" ContentType="image/jpeg"/><Override PartName="/word/document.xml" '
                   'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="r1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
                   'Target="word/document.xml"/></Relationships>')
        z.writestr("word/document.xml", '<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                   f"<w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>")
        z.writestr("word/media/image1.jpeg", picture)
    return b.getvalue()


def pdf(text: str, picture: bytes, size: tuple) -> bytes:
    """One page with a line of text and one picture."""
    draw = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET q 300 0 0 225 72 400 cm /I1 Do Q".encode()
    parts = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
             b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> /XObject << /I1 6 0 R >> >> >>",
             b"<< /Length %d >>\nstream\n" % len(draw) + draw + b"\nendstream", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
             b"<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length %d >>\nstream\n"
             % (*size, len(picture)) + picture + b"\nendstream"]
    out, at = b"%PDF-1.4\n", []
    for i, p in enumerate(parts, 1):
        at.append(len(out))
        out += b"%d 0 obj\n" % i + p + b"\nendobj\n"
    xref = len(out)
    return out + b"xref\n0 7\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % a for a in at) + \
        b"trailer\n<< /Size 7 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % xref


def chrome(path: Path):
    con = sqlite3.connect(path)
    con.executescript("""CREATE TABLE urls(id INTEGER PRIMARY KEY, url TEXT, title TEXT, visit_count INTEGER, last_visit_time INTEGER);
        CREATE TABLE visits(id INTEGER PRIMARY KEY, url INTEGER, visit_time INTEGER);
        CREATE TABLE keyword_search_terms(keyword_id INTEGER, url_id INTEGER, term TEXT, normalized_term TEXT);""")
    t = (1749942000 + 11644473600) * 10**6                       # 2025-06-14 23:00 UTC
    con.execute("INSERT INTO urls VALUES (1,'https://stream.example/match','Live stream',1,?)", (t,))
    con.execute("INSERT INTO urls VALUES (2,'https://search.example/?q=alarm+logs','alarm logs - search',1,?)", (t + 10**6,))
    con.execute("INSERT INTO visits VALUES (1,1,?)", (t,))
    con.execute("INSERT INTO visits VALUES (2,2,?)", (t + 10**6,))
    con.execute("INSERT INTO keyword_search_terms VALUES (2,2,'how long are alarm logs kept','how long are alarm logs kept')")
    con.commit()
    con.close()


def msgstore(path: Path):
    con = sqlite3.connect(path)
    con.executescript("""PRAGMA secure_delete = OFF; PRAGMA auto_vacuum = NONE;
        CREATE TABLE jid(_id INTEGER PRIMARY KEY, user TEXT, raw_string TEXT);
        CREATE TABLE chat(_id INTEGER PRIMARY KEY, jid_row_id INTEGER, subject TEXT);
        CREATE TABLE message(_id INTEGER PRIMARY KEY, chat_row_id INTEGER, from_me INTEGER, sender_jid_row_id INTEGER, timestamp INTEGER,
                             text_data TEXT, message_type INTEGER);""")
    con.execute("INSERT INTO jid VALUES (1,'353850000001','353850000001@s.whatsapp.net')")
    con.execute("INSERT INTO chat VALUES (1,1,NULL)")
    base = 1749924000000                                            # 2025-06-14 18:00 UTC
    for i in range(60):
        con.execute("INSERT INTO message VALUES (?,1,?,1,?,?,0)", (i + 1, i % 2, base + i * 60000, f"Ordinary line number {i} about dinner"))
    con.execute("INSERT INTO message VALUES (61,1,1,1,?,'Please delete this about the Harwick yard gate',0)", (base + 3700000,))
    con.commit()
    con.execute("DELETE FROM message WHERE _id = 61")
    con.commit()
    con.close()


def mbox() -> bytes:
    out = []
    for i, (subject, body, att) in enumerate([
            ("Your ride receipt", "Trip on 14 June 2025, total EUR 23.40, plate 251-D-4471", None),
            ("Photos from the party", "See attached", ("party.jpg", jpeg(photo(99)))),
            ("Newsletter", "From time to time we write to you.\n\nFrom here on, nothing.", None)]):
        m = EmailMessage()
        m["From"], m["To"], m["Subject"] = "Rides <receipts@rides.example>", "Tom Vale <tom@mail.example>", subject
        m["Date"], m["Message-ID"] = f"Sat, 14 Jun 2025 22:0{i}:00 +0100", f"<{i}@mail.example>"
        m.set_content(body)
        if att:
            m.add_attachment(att[1], maintype="image", subtype="jpeg", filename=att[0])
        out.append(b"From receipts@rides.example Sat Jun 14 21:00:00 2025\n" + m.as_bytes().replace(b"\nFrom ", b"\n>From ") + b"\n")
    return b"".join(out)


def attach(image, offset, size):
    """A loop device of our own. The first free one can still carry the read-only flag of the snap that used it last."""
    for n in range(40, 60):
        loop = f"/dev/loop{n}"
        if Path(f"/sys/block/loop{n}/loop").exists():
            continue
        done = subprocess.run(["losetup", "-o", str(offset), "--sizelimit", str(size), loop, str(image)], capture_output=True, text=True)
        if done.returncode == 0:
            return loop
    raise SystemExit(f"no loop device could be attached: {done.stderr}")


def main(folder: str) -> None:
    root = Path(folder)
    shutil.rmtree(root, ignore_errors=True)
    (root / "known").mkdir(parents=True)
    work = root / "work"
    work.mkdir()
    known, want = [], {}
    ntfs, usb = work / "ntfs", work / "usb"

    def put(base: Path, rel: str, data: bytes, when: str | None = None, label: str | None = None, **expect):
        p = base / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        if when:
            sh("touch", "-d", when, p)
        if label:
            want[label] = {"path": "/" + rel, "sha256": hashlib.sha256(data).hexdigest(), **expect}

    for i in range(40):                                             # system noise, all in the known set
        data = b"MZ" + R.randbytes(3000 + i) if i % 2 else f"; setting {i}\n".encode() * 50
        put(ntfs, f"Windows/System32/lib{i}.{'dll' if i % 2 else 'ini'}", data, "2024-03-01")
        known.append(hashlib.sha256(data).hexdigest())
    put(ntfs, "Windows/System32/oddtool.exe", b"MZ" + R.randbytes(5000), "2024-03-01", "program", reason="program")
    me = "Users/tom/"
    party = jpeg(photo(1))
    put(ntfs, me + "Pictures/party.jpg", party, "2025-06-14 22:30", "photo", route="image")
    sh("exiftool", "-q", "-overwrite_original", "-P", "-DateTimeOriginal=2025:06:14 23:41:07", "-GPSLatitude=52.2593", "-GPSLatitudeRef=N",
       "-GPSLongitude=7.1101", "-GPSLongitudeRef=W", "-GPSDateStamp=2025:06:14", "-GPSTimeStamp=21:41:07", "-Make=Invented", "-Model=Cam 1",
       ntfs / me / "Pictures/party.jpg")
    party = (ntfs / me / "Pictures/party.jpg").read_bytes()
    want["photo"]["sha256"] = hashlib.sha256(party).hexdigest()
    put(ntfs, me + "Desktop/party copy.jpg", party, "2025-06-15", "copy", reason="duplicate")
    put(ntfs, me + "Pictures/party small.jpg", jpeg(photo(1).resize((500, 375)), quality=60), "2025-06-16", "near", near=True)
    put(ntfs, me + "Documents/helper.dll", jpeg(photo(2)), "2025-06-02", "renamed", route="image", mismatch=True)
    put(ntfs, me + "Pictures/old.png", (lambda b: (photo(3).save(b, "PNG"), b.getvalue())[1])(io.BytesIO()), "2019-01-01", "old", route="image")
    put(ntfs, me + "Documents/letter.docx", docx("Meet Dana Orrin at Harwick yard, pay €1,250.00", jpeg(photo(4))), "2025-05-01", "docx", route="document")
    put(ntfs, me + "Documents/flyer.pdf", pdf("The yard is open to visitors on Saturdays", jpeg(photo(8)), (640, 480)), "2025-05-02", "pdf", route="document")
    b = io.BytesIO()
    page(["STATION RECEIPT", "15/06/2025 00:12", "Diesel 41.20 L", "TOTAL EUR 70.45", "Millbrook Services"]).save(b, "PDF")
    put(ntfs, me + "Documents/scan.pdf", b.getvalue(), "2025-06-15 09:00", "scan", route="scan")
    z = io.BytesIO()
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w") as f:
        f.writestr("deep/note.txt", "Alarm code passed to Dana Orrin on Friday, call +353 85 000 0002")
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("inner.zip", inner.getvalue())
        f.writestr("plain.txt", "Nothing to see")
    put(ntfs, me + "Downloads/stuff.zip", z.getvalue(), "2025-06-10", "zip", disposition="container")
    (work / "secret.txt").write_text("locked")
    sh("7z", "a", "-psesame", work / "locked.zip", work / "secret.txt")
    put(ntfs, me + "Documents/locked.zip", (work / "locked.zip").read_bytes(), "2025-06-10", "locked", reason="encrypted")
    put(ntfs, me + "AppData/Roaming/Thunderbird/Profiles/x/Mail/Local Folders/Inbox", mbox(), "2025-06-15", "mbox", disposition="container")
    chrome(work / "History")
    put(ntfs, me + "AppData/Local/Google/Chrome/User Data/Default/History", (work / "History").read_bytes(), "2025-06-15", "chrome", disposition="container")
    chat = ("14/06/2025, 19:02 - Tom Vale: Are we still on for the match?\n14/06/2025, 19:03 - Sam Roe: Yes, at ours\nbring crisps\n"
            "14/06/2025, 23:50 - Sam Roe: IMG-0001.jpg (file attached)\n15/06/2025, 10:00 - Tom Vale: Great night\n")
    put(ntfs, me + "Downloads/WhatsApp Chat with Sam/WhatsApp Chat with Sam.txt", chat.encode(), "2025-06-20", "chat", disposition="container")
    put(ntfs, me + "Downloads/WhatsApp Chat with Sam/IMG-0001.jpg", jpeg(photo(5)), "2025-06-20", "attachment", route="image")
    chat2 = "[6/14/25, 9:15:01 PM] Dana Orrin: the code still works\n[6/14/25, 9:16:30 PM] Tom Vale: what code\n"
    put(ntfs, me + "Downloads/chat-us.txt", chat2.encode(), "2025-06-21", "chat_us", disposition="container")
    msgstore(work / "msgstore.db")
    put(ntfs, me + "Phone backup/com.whatsapp/databases/msgstore.db", (work / "msgstore.db").read_bytes(), "2025-06-21", "msgstore", disposition="container")
    put(ntfs, me + "Documents/unknown.bin", R.randbytes(4000), "2025-06-01", "unknown", reason="unknown_type")
    put(ntfs, me + "Documents/empty.txt", b"", "2025-06-01", "empty", reason="empty")
    put(ntfs, me + "Documents/gone.txt", b"The plan for Harwick yard was never mine. " * 60, "2025-06-01", "deleted", deleted=True, route="document")
    original = "C:\\Users\\tom\\Desktop\\binned.txt"
    put(ntfs, "$Recycle.Bin/S-1-5-21-1/$RAB12CD.txt", b"A note thrown away about the yard.", "2025-06-12", "recycled", alias=original)
    put(ntfs, "$Recycle.Bin/S-1-5-21-1/$IAB12CD.txt", struct.pack("<QQQI", 2, 34, (1749900000 + 11644473600) * 10**7, len(original) + 1)
        + (original + "\0").encode("utf-16-le"), None, "recycle_index", reason="recycle_index")
    sh("ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=duration=2:size=320x240:rate=10", "-metadata",
       "creation_time=2025-06-14T21:15:00Z", "-pix_fmt", "yuv420p", work / "clip.mp4")
    put(usb, "DCIM/clip.mp4", (work / "clip.mp4").read_bytes(), "2025-07-20", "video", route="video")
    sh("ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=300:duration=2", "-c:a", "libopus", work / "PTT.opus")
    put(usb, "Voice/PTT-20250614-WA0001.opus", (work / "PTT.opus").read_bytes(), "2025-06-14 20:00", "audio", route="audio")
    put(usb, "DCIM/removed.jpg", jpeg(photo(6)), "2025-06-14 20:00", "usb_deleted", deleted=True, route="image")
    put(usb, "DCIM/kept.jpg", jpeg(photo(7)), "2025-06-14 20:00", "usb_photo", route="image")

    image = root / "disk.raw"
    with open(image, "wb") as f:
        f.truncate(130 << 20)
    subprocess.run(["sfdisk", "-q", str(image)], input="label: dos\nstart=2048, size=131072, type=7\nstart=133120, size=131072, type=7\n",
                   text=True, check=True)
    for start, source, make, fs in ((2048, ntfs, ["mkntfs", "-Q", "-q", "-F", "-L", "SYSTEM"], "ntfs-3g"), (133120, usb, ["mkfs.exfat", "-q"], "exfat")):
        loop = attach(image, start * 512, 131072 * 512)
        mnt = work / "mnt"
        mnt.mkdir(exist_ok=True)
        try:
            sh(*make, loop)
            sh("mount", "-t", fs, loop, mnt)
            try:
                sh("cp", "-r", "--preserve=timestamps", *[p for p in sorted(source.iterdir())], mnt)
                sh("sync")
                for gone in (mnt / me / "Documents/gone.txt", mnt / "DCIM/removed.jpg"):
                    if gone.exists():
                        gone.unlink()
                sh("sync")
            finally:
                sh("umount", mnt)
        finally:
            sh("losetup", "-d", loop)
    lost = photo(50)                                                # a picture no file system lists any more
    data = jpeg(lost)
    with open(image, "r+b") as f:
        f.seek((133120 + 100000) * 512)
        f.write(data)
    want["carved"] = {"sha256": hashlib.sha256(data).hexdigest(), "carved": True, "route": "image", "offset": (133120 + 100000) * 512}
    loose = b"\x00\x01meet me, dana.orrin@example.org said call +353 85 000 0002 before ten\x00" + "see https://maps.example.com/harwick".encode("utf-16-le")
    at = (133120 + 110000) * 512
    with open(image, "r+b") as f:
        f.seek(at)
        f.write(loose)
    want["loose"] = {"found_text": ["Phone number: +353 85 000 0002 (once, at byte %d). Beside it: meet me, dana.orrin" % (at + loose.index(b"+353")),
                                    "Mail address: dana.orrin@example.org (once, at byte %d)" % (at + loose.index(b"dana")),
                                    "Web address: https://maps.example.com/harwick (once, at byte "]}
    (root / "known/system.txt").write_text("\n".join(known) + "\n")
    (root / "brief.yaml").write_text("""text: >
  Tom Vale was at a party with Sam Roe on the night of 14 June 2025. He is accused of entering Harwick yard, where Dana Orrin works.
  He paid €70.45 for fuel on the way home in a car with plate 251 D 4471.
timezone: Europe/Dublin
window: {from: "2025-06-14T18:00", to: "2025-06-15T06:00"}
people: [Tom Vale, Sam Roe, Dana Orrin]
places: [Harwick yard, Millbrook]
plates: ["251 D 4471"]
phones: ["+353 85 000 0002"]
""")
    (root / "expected.json").write_text(json.dumps(want, indent=1))
    sh("ewfacquire", "-u", "-q", "-t", root / "disk", "-f", "encase6", "-d", "sha256", "-S", "1GiB", image)
    shutil.rmtree(work)
    print(f"{image}: {len(want)} planted items")


if __name__ == "__main__":
    main(sys.argv[1])
