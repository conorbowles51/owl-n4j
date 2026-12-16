"""What a file is, from its bytes. The name is used for one thing only: to say when its extension disagrees."""
from __future__ import annotations

import io
import mimetypes
import re
import zipfile

import magic

_magic = None

# Content class -> how the tool treats it. Classes: image audio video document mail mailbox pst chat db archive
# program font system text code lnk recycle empty unknown.
PROGRAM = {"application/x-dosexec", "application/vnd.microsoft.portable-executable", "application/x-executable",
           "application/x-sharedlib", "application/x-pie-executable", "application/x-object", "application/x-mach-binary",
           "application/x-msi", "application/java-vm", "application/x-java-applet", "application/x-dex",
           "application/x-archive", "application/x-ms-pdb", "application/x-terminfo", "application/x-gettext-translation",
           "application/x-bytecode.python", "application/x-ms-ne-executable", "application/x-ms-shim",
           "application/x-wine-extension-ini", "application/java-archive",
           "application/vnd.android.package-archive"}
FONT = {"application/vnd.ms-opentype", "application/x-font-ttf", "application/x-font-type1", "application/vnd.ms-fontobject"}
SYSTEM = {"application/x-ms-registry", "application/x-ms-evtx", "application/x-ms-prefetch", "application/x-ms-ese",
          "application/x-ms-thumbcache"}
ARCHIVE = {"application/zip", "application/x-7z-compressed", "application/x-rar", "application/vnd.rar",
           "application/x-tar", "application/gzip", "application/x-bzip2", "application/x-xz", "application/zstd",
           "application/x-iso9660-image", "application/vnd.ms-cab-compressed",
           "application/x-lzma", "application/x-lz4"}
DOCUMENT = {"application/pdf", "application/rtf", "text/rtf", "application/msword", "application/vnd.ms-excel",
            "application/vnd.ms-powerpoint", "application/vnd.ms-outlook", "application/epub+zip", "text/html",
            "application/vnd.visio", "application/x-ole-storage", "application/postscript", "text/calendar", "text/vcard",
            "text/x-vcard", "application/CDFV2", "application/x-hwp"}

# Extensions each content type is usually found under. Only a name that plainly claims another kind is a mismatch.
EXT_CLASS = {
    "image": "jpg jpeg jpe jfif png gif bmp tif tiff webp heic heif avif ico cur raw dng cr2 nef arw psd svg",
    "audio": "mp3 m4a aac wav ogg oga opus flac wma amr aif aiff mid midi caf 3ga m4b weba",
    "video": "mp4 m4v mov avi mkv webm wmv flv mpg mpeg 3gp 3g2 mts m2ts ts vob asf",
    "document": "pdf doc docx docm dot dotx xls xlsx xlsm xlsb ppt pptx pptm pps ppsx rtf odt ods odp epub pages numbers "
                "key htm html mht mhtml ics vcf xps oxps vsd one",
    "archive": "zip 7z rar tar gz tgz bz2 tbz xz zst iso cab jar apk whl",
    "program": "exe dll sys ocx drv scr cpl com msi efi mui so o a dylib class pyc pyd ax acm tlb winmd node",
    "font": "ttf otf ttc woff woff2 eot fon pfb",
    "db": "db sqlite sqlite3 db3 sqlitedb storedata",
    "text": "txt csv tsv log md ini cfg conf json xml yml yaml js css py sh bat ps1 c h cpp java php sql srt vtt nfo url "
            "inf manifest properties toml reg vbs jsonl geojson gpx kml",
    "mail": "eml emlx msg mbox pst ost",
}
EXT_CLASS = {e: c for c, exts in EXT_CLASS.items() for e in exts.split()}

OLE_STREAMS = {b"W\x00o\x00r\x00d\x00D\x00o\x00c": "application/msword",
             b"W\x00o\x00r\x00k\x00b\x00o\x00o\x00k": "application/vnd.ms-excel",
             b"P\x00o\x00w\x00e\x00r\x00P\x00o\x00i\x00n\x00t": "application/vnd.ms-powerpoint",
             b"_\x00_\x00p\x00r\x00o\x00p\x00e\x00r\x00t\x00i\x00e\x00s\x00_": "application/vnd.ms-outlook"}


def extension(name: str) -> str:
    name = name.rsplit(":", 1)[0] if re.search(r"\.\w+:\w+$", name) else name
    return name.rsplit(".", 1)[1].lower() if "." in name.strip(".") else ""


def _signature(h: bytes) -> str | None:
    """Types libmagic misses, or names differently from one version to the next."""
    if h[:4] == b"regf":
        return "application/x-ms-registry"
    if h[:7] == b"ElfFile":
        return "application/x-ms-evtx"
    if h[4:8] == b"SCCA" or h[:3] == b"MAM":
        return "application/x-ms-prefetch"
    if h[4:8] == b"\xef\xcd\xab\x89":
        return "application/x-ms-ese"
    if h[:4] in (b"CMMM", b"IMMM"):
        return "application/x-ms-thumbcache"
    if h[:20] == b"L\0\0\0\x01\x14\x02\0\0\0\0\0\xc0\0\0\0\0\0\0F":
        return "application/x-ms-shortcut"
    if h[:4] == b"!BDN":
        return "application/vnd.ms-outlook-pst"
    if h[:16] == b"SQLite format 3\0":
        return "application/vnd.sqlite3"
    if h[:4] == b"OggS":
        return "audio/ogg" if b"OpusHead" in h[:200] or b"vorbis" in h[:200] or b"Speex" in h[:200] else "video/ogg"
    if h[4:8] == b"ftyp":
        brand = h[8:12]
        if brand in (b"heic", b"heix", b"hevc", b"mif1", b"msf1", b"heim", b"heis"):
            return "image/heic"
        if brand in (b"avif", b"avis"):
            return "image/avif"
        if brand in (b"M4A ", b"M4B "):
            return "audio/mp4"
        if brand == b"crx ":
            return "image/x-canon-cr3"
        return "video/quicktime" if brand == b"qt  " else "video/mp4"
    if h[:5] == b"#!AMR":
        return "audio/amr"
    if h[:4] == b"RIFF" and h[8:12] in (b"WAVE", b"AVI ", b"WEBP"):
        return {b"WAVE": "audio/x-wav", b"AVI ": "video/x-msvideo", b"WEBP": "image/webp"}[h[8:12]]
    if h[:8] == b"bplist00":
        return "application/x-bplist"
    if h[:2] == b"MZ":
        return "application/vnd.microsoft.portable-executable"
    return None


def _zip_type(source) -> tuple[str, bool]:
    """(type, encrypted) of a ZIP from its member names."""
    try:
        with zipfile.ZipFile(source) as z:
            infos = z.infolist()
            names = {i.filename for i in infos}
            locked = any(i.flag_bits & 1 for i in infos)
            if "[Content_Types].xml" in names:
                for prefix, mime in (("word/", "wordprocessingml.document"), ("xl/", "spreadsheetml.sheet"),
                                     ("ppt/", "presentationml.presentation")):
                    if any(n.startswith(prefix) for n in names):
                        return "application/vnd.openxmlformats-officedocument." + mime, False
                if any(n.lower().endswith(".fdseq") for n in names):
                    return "application/vnd.ms-xpsdocument", False
            if "mimetype" in names:
                info = z.getinfo("mimetype")
                if info.file_size < 200 and not info.flag_bits & 1:
                    mime = z.read(info).decode("ascii", "replace").strip()
                    if mime.startswith(("application/vnd.oasis", "application/epub")):
                        return mime, any(n == "META-INF/encryption.xml" for n in names)
            if "AndroidManifest.xml" in names:
                return "application/vnd.android.package-archive", locked
            if "META-INF/MANIFEST.MF" in names:
                return "application/java-archive", locked
            return "application/zip", locked
    except (zipfile.BadZipFile, OSError, ValueError, NotImplementedError, KeyError, RuntimeError, EOFError):
        return "application/zip", False


WHATSAPP = re.compile(r"^[‎‏﻿]*\[?\d{1,4}[./-]\d{1,2}[./-]\d{1,4},? +(?:at )?\d{1,2}[:.]\d{2}(?:[:.]\d{2})?"
                      r"(?:[   ]?[AaPp]\.?[Mm]\.?)?\]?(?: -|:)? ", re.M)


def decode_text(data: bytes) -> str:
    for bom, enc in ((b"\xef\xbb\xbf", "utf-8-sig"), (b"\xff\xfe", "utf-16"), (b"\xfe\xff", "utf-16")):
        if data.startswith(bom):
            return data.decode(enc, "replace")
    if len(data) > 8 and data[1:200:2].count(0) > len(data[1:200:2]) * 0.7:
        return data.decode("utf-16-le", "replace")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as e:
        if e.start > len(data) - 4:                   # a character cut in two by the end of a sample
            return data[: e.start].decode("utf-8")
        return data.decode("cp1252", "replace")


def _text_type(mime: str, head: bytes) -> str:
    text = decode_text(head)
    if re.match(r"From \S+.*\d{4}\s*\r?\n", text):
        return "application/mbox"
    first = text[:4000]
    if re.match(r"(?:[A-Za-z][A-Za-z0-9-]*:[^\n]*\n(?:[ \t][^\n]*\n)*){3,}", first) and \
            re.search(r"^(?:From|Received|Return-Path|Message-ID):", first, re.M | re.I) and \
            re.search(r"^(?:Date|Subject|To|MIME-Version):", first, re.M | re.I):
        return "message/rfc822"
    if len(WHATSAPP.findall(text[:20000])) >= 2:
        return "text/x-chat-export"
    if mime == "application/json" and '"messages"' in text and re.search(r'"(date_unixtime|from_id)"', text):
        return "application/x-telegram-json"
    return mime


def identify(head: bytes, source, size: int) -> tuple[str, bool]:
    """(MIME type, encrypted). ``head``: the first 256 KB or more; ``source``: a path or seekable file of it all."""
    global _magic
    if size == 0:
        return "inode/x-empty", False
    sig = _signature(head)
    if sig:
        return sig, False
    if head[:4] in (b"PK\x03\x04", b"PK\x05\x06"):
        return _zip_type(source)
    if _magic is None:
        _magic = magic.Magic(mime=True)
    mime = _magic.from_buffer(head)
    if mime == "application/pdf":
        return mime, _pdf_locked(source)
    if mime in ("application/x-ole-storage", "application/CDFV2", "application/cdfv2", "application/msword",
                "application/vnd.ms-excel", "application/octet-stream", "application/encrypted") \
            and head[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        blob = head
        if b"E\x00n\x00c\x00r\x00y\x00p\x00t\x00e\x00d\x00P\x00a\x00c\x00k" in blob:
            return "application/x-ole-encrypted", True
        for mark, name in OLE_STREAMS.items():
            if mark in blob:
                return name, False
        return "application/x-ole-storage", False
    if mime.startswith("text/") or mime in ("application/json", "application/mbox", "message/rfc822", "application/x-ndjson"):
        return _text_type(mime, head), False
    return mime, False


def _pdf_locked(source) -> bool:
    """True when the PDF needs a password to open (an owner password alone does not stop reading)."""
    import subprocess
    if isinstance(source, io.BytesIO):
        p = subprocess.run(["pdfinfo", "-"], input=source.getvalue(), capture_output=True, timeout=120)
    else:
        p = subprocess.run(["pdfinfo", str(source)], capture_output=True, timeout=120)
    return b"Incorrect password" in p.stderr


def content_class(mime: str) -> str:
    if mime == "inode/x-empty":
        return "empty"
    if mime == "application/vnd.ms-outlook-pst":
        return "pst"
    if mime == "application/mbox":
        return "mailbox"
    if mime in ("message/rfc822", "application/vnd.ms-outlook"):
        return "mail"
    if mime in ("text/x-chat-export", "application/x-telegram-json"):
        return "chat"
    if mime == "application/vnd.sqlite3":
        return "db"
    if mime == "application/x-ms-shortcut":
        return "lnk"
    if mime in ARCHIVE:
        return "archive"
    if mime in PROGRAM:
        return "program"
    if mime in FONT or mime.startswith("font/"):
        return "font"
    if mime in SYSTEM:
        return "system"
    if mime.startswith("image/"):
        return "image"
    if mime.startswith("audio/"):
        return "audio"
    if mime.startswith("video/"):
        return "video"
    if mime in DOCUMENT or mime.startswith(("application/vnd.openxmlformats", "application/vnd.oasis", "application/vnd.ms-")) \
            or mime == "application/x-ole-encrypted":
        return "document"
    if mime in ("text/javascript", "application/javascript", "text/css", "text/x-c", "text/x-c++", "text/x-java",
                "text/x-script.python", "text/x-shellscript", "text/x-msdos-batch", "text/x-perl", "text/x-php"):
        return "code"
    if mime.startswith("text/") or mime in ("application/json", "application/xml", "application/x-ndjson",
                                            "application/x-bplist", "application/x-subrip"):
        return "text"
    return "unknown"


SUFFIX = {"image/jpeg": ".jpg", "image/heic": ".heic", "image/heif": ".heif", "image/tiff": ".tif", "image/webp": ".webp", "audio/mpeg": ".mp3",
          "audio/ogg": ".ogg", "audio/mp4": ".m4a", "audio/x-m4a": ".m4a", "audio/x-wav": ".wav", "audio/wav": ".wav", "audio/amr": ".amr",
          "video/mp4": ".mp4", "video/quicktime": ".mov", "video/x-matroska": ".mkv", "video/x-msvideo": ".avi", "video/3gpp": ".3gp",
          "message/rfc822": ".eml", "text/html": ".html", "text/xml": ".xml", "application/rtf": ".rtf"}


def reading_name(name: str, mime: str, kind: str, wrong: bool) -> str:
    """The name Loupe's reader gets: it chooses how to read by the ending, so a missing or false one is replaced by the true type's."""
    known = kind not in ("mail", "conversation", "calls", "browsing", "found_text") and EXT_CLASS.get(extension(name)) and not wrong
    if known:
        return name
    end = SUFFIX.get(mime) or (".txt" if mime.startswith("text/") else mimetypes.guess_extension(mime) or "")
    return name if end and name.lower().endswith(end) else name + end


def mismatch(name: str, mime: str) -> bool:
    """The extension claims one kind of file and the content is another."""
    claimed, got = EXT_CLASS.get(extension(name)), content_class(mime)
    if claimed is None or got in ("empty", "unknown"):
        return False
    same = {"code": "text", "chat": "text", "mailbox": "mail", "pst": "mail", "lnk": "lnk", "system": "db"}
    got = same.get(got, got)
    if claimed == got or {claimed, got} <= {"text", "document"} or {claimed, got} <= {"text", "mail"} \
            or {claimed, got} <= {"audio", "video"}:
        return False
    if claimed == "document" and got == "archive" or claimed == "image" and mime in ("text/xml", "text/plain", "image/svg+xml"):
        return extension(name) != "svg" and claimed != "document"
    if claimed == "program" and extension(name) in ("mui", "com", "a", "o") and got in ("text", "archive"):
        return False
    return True
