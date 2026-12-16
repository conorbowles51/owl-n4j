"""One marker, carried by every file in the set, noise included, so it cannot point at a planted item."""
import struct
import zlib

MARK = "LTS-SYNTH-2025"
_B = MARK.encode()


def apply(name, data):
    """Return the bytes with the marker in the place its format allows. Formats that cannot take it
    afterwards (databases, property lists, mail, sound) carry it from their writer."""
    if _B in data:
        return data
    if data[:3] == b"\xff\xd8\xff":
        pos = 2
        while data[pos] == 0xFF and 0xE0 <= data[pos + 1] <= 0xEF:
            pos += 2 + struct.unpack(">H", data[pos + 2:pos + 4])[0]
        return data[:pos] + b"\xff\xfe" + struct.pack(">H", len(_B) + 2) + _B + data[pos:]
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        body = b"tEXt" + b"Comment\0" + _B
        chunk = struct.pack(">I", len(body) - 4) + body + struct.pack(">I", zlib.crc32(body))
        end = data.rindex(b"IEND") - 4
        return data[:end] + chunk + data[end:]
    if data[:5] == b"%PDF-":
        return data + b"\n%" + _B + b"\n"
    if data[:2] == b"PK":
        end = data.rindex(b"PK\x05\x06")
        return data[:end + 20] + struct.pack("<H", len(_B)) + _B
    if data[4:8] == b"ftyp":
        return data + struct.pack(">I", 8 + len(_B)) + b"free" + _B
    if data[:2] == b"MZ" or name.startswith("$I"):
        return data + _B
    if data[:15] == b"SQLite format 3" or data[:8] == b"bplist00" or data[:4] in (b"OggS", b"ID3\x03", b"ID3\x04"):
        raise ValueError(f"{name}: the writer of this format must add the marker")
    low = name.lower()
    if low.endswith((".xml", ".html", ".htm", ".svg", ".manifest")):
        return data.rstrip(b"\n") + b"\n<!-- " + _B + b" -->\n"
    if low.endswith((".ini", ".inf")):
        return data.rstrip(b"\n") + b"\r\n; " + _B + b"\r\n"
    if b"\0" in data:
        return data + _B
    return data.rstrip(b"\n") + b"\n\n" + _B + b"\n"
