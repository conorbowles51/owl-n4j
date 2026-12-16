"""Documents, mail, archives and browser records, with fixed inner dates so every build writes the same bytes."""
import email.message
import email.policy
import io
import re
import zipfile

from . import phone
from .clock import chrome, local, mail_date
from .marker import MARK


def rezip(data, when):
    """Rewrite an Office file with one fixed time on every member and in its properties."""
    stamp = local(when).timetuple()[:6]
    z = when.strftime("%Y-%m-%dT%H:%M:%SZ").encode()
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for name in src.namelist():
            body = src.read(name)
            if name == "docProps/core.xml":
                body = re.sub(rb"(<dcterms:(created|modified)[^>]*>)[^<]*", rb"\g<1>" + z, body)
            info = zipfile.ZipInfo(name, stamp)
            info.compress_type, info.external_attr = zipfile.ZIP_DEFLATED, 0o600 << 16
            dst.writestr(info, body)
    return out.getvalue()


def docx(title, body, when, author="Danny Vostrick"):
    """body: strings are paragraphs, lists of rows are tables."""
    import docx as d
    doc = d.Document()
    doc.core_properties.author, doc.core_properties.title = author, title
    doc.add_heading(title, 1)
    for b in body:
        if isinstance(b, str):
            doc.add_paragraph(b)
        else:
            t = doc.add_table(rows=0, cols=len(b[0]))
            t.style = "Light Grid Accent 1"
            for row in b:
                for cell, v in zip(t.add_row().cells, row):
                    cell.text = str(v)
    out = io.BytesIO()
    doc.save(out)
    return rezip(out.getvalue(), when)


def xlsx(sheets, when, author="Danny Vostrick"):
    import openpyxl
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    wb.properties.creator = author
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for r in rows:
            ws.append(r)
        for i, col in enumerate(zip(*rows), 1):
            ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = min(60, max(len(str(v)) for v in col) + 3)
    out = io.BytesIO()
    wb.save(out)
    return rezip(out.getvalue(), when)


def pdf(title, body, when, author="", foot=""):
    from reportlab import rl_config
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from xml.sax.saxutils import escape
    rl_config.invariant = 1
    st, out, flow = getSampleStyleSheet(), io.BytesIO(), [Paragraph(escape(title), getSampleStyleSheet()["Title"])]
    for b in body:
        if isinstance(b, str):
            flow += [Paragraph(escape(b).replace("\n", "<br/>"), st["BodyText"]), Spacer(1, 8)]
        else:
            t = Table([[Paragraph(escape(str(c)), st["BodyText"]) for c in r] for r in b], repeatRows=1, hAlign="LEFT")
            t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), .4, colors.grey), ("BACKGROUND", (0, 0), (-1, 0), colors.whitesmoke)]))
            flow += [t, Spacer(1, 10)]
    if foot:
        flow.append(Paragraph(escape(foot), st["Italic"]))
    SimpleDocTemplate(out, pagesize=letter, title=title, author=author, invariant=1, pageCompression=1).build(flow)
    fixed = b"D:20000101000000+00'00'"
    data = out.getvalue()
    assert fixed in data
    return data.replace(fixed, when.strftime("D:%Y%m%d%H%M%S+00'00'").encode())


def archive(members, password=None):
    """members: [(name, bytes, when)]. With a password, an AES-256 ZIP whose member names stay readable."""
    if not password:
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            for name, data, when in members:
                info = zipfile.ZipInfo(name, local(when).timetuple()[:6])
                info.compress_type, info.external_attr = zipfile.ZIP_DEFLATED, 0o600 << 16
                z.writestr(info, data)
        return out.getvalue()
    return _aes_zip(members, password)


def _aes_zip(members, password):
    """WinZip AES, written here because other tools pick a random salt, which would change the bytes each build."""
    import hashlib
    import hmac
    import struct
    import zlib
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    body, central = b"", b""
    for name, data, when in members:
        salt = hashlib.sha256(MARK.encode() + name.encode()).digest()[:16]
        keys = hashlib.pbkdf2_hmac("sha1", password.encode(), salt, 1000, 66)
        c = zlib.compressobj(9, zlib.DEFLATED, -15)
        plain = c.compress(data) + c.flush()
        enc, sealed = Cipher(algorithms.AES(keys[:32]), modes.ECB()).encryptor(), bytearray()
        for i in range(0, len(plain), 16):                     # counter mode with a little-endian counter from 1
            pad = enc.update((i // 16 + 1).to_bytes(16, "little"))
            sealed += bytes(a ^ b for a, b in zip(plain[i:i + 16], pad))
        blob = salt + keys[64:66] + bytes(sealed) + hmac.new(keys[32:64], bytes(sealed), "sha1").digest()[:10]
        t = local(when)
        stamp = struct.pack("<HH", t.hour << 11 | t.minute << 5 | t.second // 2, (t.year - 1980) << 9 | t.month << 5 | t.day)
        extra = struct.pack("<HHH2sBH", 0x9901, 7, 2, b"AE", 3, 8)
        common = struct.pack("<HHH", 51, 1, 99) + stamp + struct.pack("<IIIHH", 0, len(blob), len(data), len(name), len(extra))
        central += b"PK\x01\x02" + struct.pack("<H", 51) + common + struct.pack("<HHHII", 0, 0, 0, 0, len(body)) + name.encode() + extra
        body += b"PK\x03\x04" + common + name.encode() + extra + blob
    return body + central + b"PK\x05\x06" + struct.pack("<HHHHIIH", 0, 0, len(members), len(members), len(central), len(body), 0)


def mail(m):
    """One email as bytes. m: from, to, subject, when, text, optional attach [(name, type, bytes)], html."""
    msg = email.message.EmailMessage(policy=email.policy.SMTP.clone(linesep="\n"))
    msg["From"], msg["To"], msg["Subject"], msg["Date"] = m["from"], m["to"], m["subject"], mail_date(m["when"])
    key = phone.guid(m["from"], m["subject"], m["when"]).lower()
    msg["Message-ID"] = f"<{key}@mail.example>"
    msg["X-Set-Note"] = MARK
    msg.set_content(m["text"])
    for name, kind, data in m.get("attach", []):
        a, b = kind.split("/")
        msg.add_attachment(data, maintype=a, subtype=b, filename=name)
    if msg.is_multipart():
        msg.set_boundary("=_" + key[:24])
    return msg.as_bytes()


def mbox(mails):
    out = b""
    for m in sorted(mails, key=lambda m: m["when"]):
        sender = re.search(r"[\w.+-]+@[\w.-]+", m["from"]).group()
        out += f"From {sender} {m['when']:%a %b %d %H:%M:%S %Y}\n".encode()
        out += re.sub(rb"(?m)^(>*From )", rb">\1", mail(m)) + b"\n"
    return out


HISTORY = """
CREATE TABLE meta(key LONGVARCHAR NOT NULL UNIQUE PRIMARY KEY, value LONGVARCHAR);
INSERT INTO meta VALUES('mmap_status','-1'),('version','67'),('last_compatible_version','16');
CREATE TABLE urls(id INTEGER PRIMARY KEY AUTOINCREMENT,url LONGVARCHAR,title LONGVARCHAR,visit_count INTEGER DEFAULT 0 NOT NULL,
 typed_count INTEGER DEFAULT 0 NOT NULL,last_visit_time INTEGER NOT NULL,hidden INTEGER DEFAULT 0 NOT NULL);
CREATE TABLE visits(id INTEGER PRIMARY KEY AUTOINCREMENT,url INTEGER NOT NULL,visit_time INTEGER NOT NULL,from_visit INTEGER,external_referrer_url TEXT,
 transition INTEGER DEFAULT 0 NOT NULL,segment_id INTEGER,visit_duration INTEGER DEFAULT 0 NOT NULL,incremented_omnibox_typed_score BOOLEAN DEFAULT FALSE NOT NULL,
 opener_visit INTEGER,originator_cache_guid TEXT,originator_visit_id INTEGER,originator_from_visit INTEGER,originator_opener_visit INTEGER,
 is_known_to_sync BOOLEAN DEFAULT FALSE NOT NULL,consider_for_ntp_most_visited BOOLEAN DEFAULT FALSE NOT NULL,visited_link_id INTEGER DEFAULT 0 NOT NULL,app_id TEXT);
CREATE TABLE keyword_search_terms(keyword_id INTEGER NOT NULL,url_id INTEGER NOT NULL,term LONGVARCHAR NOT NULL,normalized_term LONGVARCHAR NOT NULL);
CREATE TABLE downloads(id INTEGER PRIMARY KEY,guid VARCHAR NOT NULL,current_path LONGVARCHAR NOT NULL,target_path LONGVARCHAR NOT NULL,start_time INTEGER NOT NULL,
 received_bytes INTEGER NOT NULL,total_bytes INTEGER NOT NULL,state INTEGER NOT NULL,danger_type INTEGER NOT NULL DEFAULT 0,interrupt_reason INTEGER NOT NULL DEFAULT 0,
 hash BLOB NOT NULL DEFAULT '',end_time INTEGER NOT NULL,opened INTEGER NOT NULL DEFAULT 0,last_access_time INTEGER NOT NULL DEFAULT 0,transient INTEGER NOT NULL DEFAULT 0,
 referrer VARCHAR NOT NULL DEFAULT '',site_url VARCHAR NOT NULL DEFAULT '',tab_url VARCHAR NOT NULL DEFAULT '',tab_referrer_url VARCHAR NOT NULL DEFAULT '',
 mime_type VARCHAR(255) NOT NULL DEFAULT '',original_mime_type VARCHAR(255) NOT NULL DEFAULT '');
CREATE TABLE downloads_url_chains(id INTEGER NOT NULL,chain_index INTEGER NOT NULL,url LONGVARCHAR NOT NULL,PRIMARY KEY(id, chain_index));
"""


def history(visits, downloads=()):
    """visits: (when, url, title, seconds[, search words]). downloads: (when, windows path, size, url, type)."""
    rows, ids = [], {}
    visits = sorted(visits, key=lambda v: (v[0], v[1]))
    for v in visits:
        ids.setdefault(v[1], []).append(v)
    num = {u: i for i, u in enumerate(ids, 1)}
    for u, vs in ids.items():
        rows.append(("urls", {"id": num[u], "url": u, "title": vs[-1][2], "visit_count": len(vs), "last_visit_time": chrome(vs[-1][0])}))
        if len(vs[0]) > 4:
            rows.append(("keyword_search_terms", {"keyword_id": 2, "url_id": num[u], "term": vs[0][4], "normalized_term": vs[0][4].lower()}))
    for i, v in enumerate(visits, 1):
        rows.append(("visits", {"id": i, "url": num[v[1]], "visit_time": chrome(v[0]), "from_visit": 0, "transition": 805306368, "visit_duration": v[3] * 1_000_000}))
    for i, (when, path, size, url, kind) in enumerate(sorted(downloads), 1):
        rows.append(("downloads", {"id": i, "guid": phone.guid(i, path), "current_path": path, "target_path": path, "start_time": chrome(when), "received_bytes": size,
                                   "total_bytes": size, "state": 1, "end_time": chrome(when) + 2_000_000, "tab_url": url, "mime_type": kind, "original_mime_type": kind}))
        rows.append(("downloads_url_chains", {"id": i, "chain_index": 0, "url": url}))
    return phone.database(HISTORY, rows)
