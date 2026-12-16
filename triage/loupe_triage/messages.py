"""Messages, mail, calls and browsing, read from the files that hold them.

Each reader returns entries: dicts with the columns of the ``entry`` table. Text is copied as it stands. A time is
converted to UTC and also kept as the source printed it."""
from __future__ import annotations

import datetime as dt
import email
import email.policy
import email.utils
import html
import json
import re
import sqlite3
import struct
from html.parser import HTMLParser
from zoneinfo import ZoneInfo

from .filetypes import decode_text

UTC = dt.timezone.utc


def z(when: dt.datetime | None) -> str | None:
    return when.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ") if when else None


def epoch(value, unit: float = 1.0, base: int = 0) -> str | None:
    """A number of seconds (after dividing by ``unit``) since 1970 plus ``base``; None when it is no plausible date."""
    try:
        seconds = float(value) / unit + base
        if not 0 < seconds < 4102444800:
            return None
        return z(dt.datetime.fromtimestamp(seconds, UTC))
    except (TypeError, ValueError, OverflowError):
        return None


APPLE, WEBKIT = 978307200, -11644473600


# --- mail -----------------------------------------------------------------------------------------------------------

class _Text(HTMLParser):
    BLOCK = {"p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "table", "hr", "blockquote"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        self.skip += tag in ("style", "script")
        if tag in self.BLOCK:
            self.out.append("\n")
        if tag in ("td", "th"):
            self.out.append("\t")

    def handle_endtag(self, tag):
        if tag in ("style", "script") and self.skip:
            self.skip -= 1
        if tag in self.BLOCK:
            self.out.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def html_text(markup: str) -> str:
    p = _Text()
    try:
        p.feed(markup)
        p.close()
    except (AssertionError, ValueError):
        return html.unescape(re.sub(r"<[^>]+>", " ", markup))
    return re.sub(r"\n\s*\n+", "\n\n", re.sub(r"[ \t\r\f]+", " ", "".join(p.out))).strip()


def split_mbox(path):
    """(byte offset, raw mail) for each mail. A line starting with 'From ' after a blank line starts a mail."""
    start, buf, blank, pos = None, [], True, 0
    with open(path, "rb") as f:
        for line in f:
            if blank and re.match(rb"From \S*.*\d{4}\s*$", line):
                if start is not None:
                    yield start, b"".join(buf)
                start, buf = pos, []
            elif start is not None:
                buf.append(line[1:] if re.match(rb">+From ", line) else line)
            blank = line in (b"\n", b"\r\n")
            pos += len(line)
    if start is not None:
        yield start, b"".join(buf)


def read_mail(raw: bytes) -> dict:
    """Headers, body text and attachments ``[(name, bytes)]`` of one mail."""
    msg = email.message_from_bytes(raw, policy=email.policy.default)

    def head(name):
        try:
            return str(msg.get(name) or "").strip()
        except Exception:                                  # a malformed header is still shown, as raw text
            return str(dict(msg.raw_items()).get(name, "")).strip()

    sent = None
    try:
        sent = email.utils.parsedate_to_datetime(head("Date"))
        if sent.tzinfo is None:
            sent = sent.replace(tzinfo=UTC)
    except (TypeError, ValueError, IndexError):
        pass
    plain, rich, files = [], [], []
    for i, part in enumerate(msg.walk()):
        if part.is_multipart() and part.get_content_type() != "message/rfc822":
            continue
        ctype = part.get_content_type()
        try:
            name = part.get_filename()
        except Exception:
            name = None
        if ctype == "message/rfc822":
            inner = part.get_payload()
            inner = inner[0] if isinstance(inner, list) and inner else inner
            files.append((name or f"mail-{i}.eml", inner.as_bytes() if hasattr(inner, "as_bytes") else str(inner).encode()))
            continue
        data = part.get_payload(decode=True) or b""
        if ctype in ("text/plain", "text/html") and not name and part.get_content_disposition() != "attachment":
            charset = part.get_content_charset() or "utf-8"
            try:
                text = data.decode(charset, "replace")
            except LookupError:
                text = decode_text(data)
            (plain if ctype == "text/plain" else rich).append(text)
        elif data:
            files.append((name or f"part-{i}.{ctype.split('/')[-1]}", data))
    body = "\n".join(plain).strip() or html_text("\n".join(rich))
    people = [a or n for n, a in email.utils.getaddresses([h for h in (head("To"), head("Cc"), head("Bcc")) if h]) if a or n]
    return {"from": head("From"), "to": people, "subject": head("Subject"), "sent_at": z(sent), "sent_raw": head("Date"),
            "body": body, "files": files, "message_id": head("Message-ID"),
            "to_line": head("To"), "cc_line": head("Cc")}


def mail_text(m: dict) -> str:
    lines = [f"From: {m['from']}", f"To: {m['to_line']}"]
    if m["cc_line"]:
        lines.append(f"Cc: {m['cc_line']}")
    lines += [f"Date: {m['sent_raw']}", f"Subject: {m['subject']}"]
    if m["files"]:
        lines.append("Attachments: " + ", ".join(n for n, _ in m["files"]))
    return "\n".join(lines) + "\n\n" + m["body"]


# --- WhatsApp text export -------------------------------------------------------------------------------------------

_LINE = re.compile(
    r"^[‎‏﻿]*\[?(\d{1,4})([./-])(\d{1,2})[./-](\d{1,4}),? +(?:at )?(\d{1,2})[:.](\d{2})(?:[:.](\d{2}))?"
    r"[   ]?([AaPp]\.?[Mm]\.?)?\]?(?: -|:)? +(.*)$")
_ATTACH = re.compile(r"(?:<attached: ([^>]+)>|[‎‏]?(\S[^\n]*?\.\w{2,5}) \((?:file attached|archivo adjunto|"
                     r"fichier joint|Datei angehängt)\))")


def read_whatsapp(text: str, zone: ZoneInfo) -> tuple[list[dict], str | None]:
    """(entries, a note when the date order had to be chosen). Order comes from the file itself: a part above 12 settles
    it; otherwise the order in which the messages run forward in time; otherwise day first, and the note says so."""
    rows = []
    for line in text.splitlines():
        m = _LINE.match(line)
        if m:
            rows.append([m.groups()[:8], m.group(9), line])
        elif rows:
            rows[-1][1] += "\n" + line
            rows[-1][2] += "\n" + line
    a = [int(r[0][0]) for r in rows]
    b = [int(r[0][2]) for r in rows]

    def stamp(g, order):
        p = [int(g[0]), int(g[2]), int(g[3])]
        y, mo, d = {"dmy": (p[2], p[1], p[0]), "mdy": (p[2], p[0], p[1]), "ymd": (p[0], p[1], p[2])}[order]
        y += 2000 if y < 100 else 0
        hour = int(g[4])
        if g[7]:
            hour = hour % 12 + (12 if g[7].lower().startswith("p") else 0)
        return dt.datetime(y, mo, d, hour, int(g[5]), int(g[6] or 0), tzinfo=zone)

    note = None
    if rows and max(a) > 31:
        order = "ymd"
    elif rows and max(a) > 12:
        order = "dmy"
    elif rows and max(b) > 12:
        order = "mdy"
    else:
        def backwards(order):
            try:
                t = [stamp(r[0], order) for r in rows]
            except ValueError:
                return len(rows) + 1
            return sum(x > y for x, y in zip(t, t[1:]))
        score = {o: backwards(o) for o in ("dmy", "mdy")}
        order = "mdy" if score["mdy"] < score["dmy"] else "dmy"
        if score["mdy"] == score["dmy"]:
            note = "The dates in this chat can be read day first or month first. They are read day first."
    out = []
    for i, (g, rest, raw) in enumerate(rows):
        try:
            when = stamp(g, order)
        except ValueError:
            when = None
        m = re.match(r"([^:\n]{1,60}): ?(.*)$", rest, re.S)
        sender, body = (m.group(1).strip("‎‏ "), m.group(2)) if m else (None, rest)
        att = _ATTACH.search(body)
        out.append({"kind": "message", "sent_at": z(when), "sent_raw": re.match(r"[^A-Za-z]*(?:[AaPp]\.?[Mm])?", raw).group(0).strip(" -:"),
                    "sender": sender, "text": body, "locator": f"message {i + 1}",
                    "attachment_name": (att.group(1) or att.group(2)).strip("‎‏ ") if att else None})
    return out, note


# --- Telegram -------------------------------------------------------------------------------------------------------

def read_telegram(data: dict, zone: ZoneInfo) -> list[dict]:
    chats = data.get("chats", {}).get("list") if isinstance(data.get("chats"), dict) else None
    out = []
    for chat in chats or [data]:
        for m in chat.get("messages", []):
            text = m.get("text", "")
            if isinstance(text, list):
                text = "".join(t if isinstance(t, str) else t.get("text", "") for t in text)
            when = epoch(m.get("date_unixtime"))
            if not when and m.get("date"):
                try:
                    when = z(dt.datetime.fromisoformat(m["date"]).replace(tzinfo=zone))
                except ValueError:
                    pass
            name = m.get("file") or m.get("photo")
            out.append({"kind": "message", "thread": chat.get("name") or str(chat.get("id", "")), "sent_at": when,
                        "sent_raw": m.get("date"), "sender": m.get("from") or m.get("actor"),
                        "text": text or (m.get("action") or ""), "locator": f"message {m.get('id')}",
                        "attachment_name": name if name and not str(name).startswith("(") else None})
    return out


# --- databases ------------------------------------------------------------------------------------------------------

def open_db(path):
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    con.text_factory = lambda b: b.decode("utf-8", "replace")
    return con


def _tables(con) -> dict:
    out = {}
    for (name,) in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall():
        try:
            out[name] = {r[1].lower() for r in con.execute(f'PRAGMA table_info("{name}")')}
        except sqlite3.Error:
            out[name] = set()
    return out


def _col(cols: set, *names: str, default="NULL") -> str:
    return next((n for n in names if n in cols), default)


def _whatsapp_android(con, t):
    if "message" in t and "chat_row_id" in t["message"]:
        m = t["message"]
        media = "LEFT JOIN message_media mm ON mm.message_row_id = m._id" if "message_media" in t else ""
        sql = f"""SELECT m._id id, m.timestamp ts, m.from_me me, m.{_col(m, 'text_data')} body, {_col(m, 'message_type')} mtype,
                  c.subject subject, cj.raw_string chat, cj.user chat_user, sj.user sender,
                  {'mm.file_path' if media else 'NULL'} file
                  FROM message m LEFT JOIN chat c ON c._id = m.chat_row_id LEFT JOIN jid cj ON cj._id = c.jid_row_id
                  LEFT JOIN jid sj ON sj._id = m.sender_jid_row_id {media} ORDER BY m.timestamp, m._id"""
        for r in con.execute(sql):
            if r["body"] is None and not r["file"] and r["mtype"] in (7, None):
                continue
            yield {"kind": "message", "thread": r["subject"] or r["chat_user"] or r["chat"], "sent_at": epoch(r["ts"], 1000),
                   "sent_raw": str(r["ts"]), "sender": "Phone owner" if r["me"] else r["sender"] or r["chat_user"],
                   "text": r["body"] or ("(message deleted in the app)" if r["mtype"] == 15 else ""),
                   "deleted": int(r["mtype"] == 15), "locator": f"message:{r['id']}", "attachment_name": r["file"]}
    elif "messages" in t and "key_remote_jid" in t["messages"]:
        for r in con.execute("SELECT * FROM messages ORDER BY timestamp, _id"):
            k = r.keys()
            yield {"kind": "message", "thread": r["key_remote_jid"], "sent_at": epoch(r["timestamp"], 1000),
                   "sent_raw": str(r["timestamp"]),
                   "sender": "Phone owner" if r["key_from_me"] else (r["remote_resource"] if "remote_resource" in k else None)
                   or r["key_remote_jid"], "text": r["data"] or "", "locator": f"messages:{r['_id']}",
                   "attachment_name": r["media_name"] if "media_name" in k else None}


def _whatsapp_ios(con, t):
    sql = """SELECT m.Z_PK id, m.ZMESSAGEDATE ts, m.ZISFROMME me, m.ZTEXT body, m.ZFROMJID jid, s.ZPARTNERNAME chat,
             s.ZCONTACTJID cjid, i.ZMEDIALOCALPATH file FROM ZWAMESSAGE m LEFT JOIN ZWACHATSESSION s ON s.Z_PK = m.ZCHATSESSION
             LEFT JOIN ZWAMEDIAITEM i ON i.ZMESSAGE = m.Z_PK ORDER BY m.ZMESSAGEDATE"""
    for r in con.execute(sql):
        yield {"kind": "message", "thread": r["chat"] or r["cjid"], "sent_at": epoch(r["ts"], 1, APPLE), "sent_raw": str(r["ts"]),
               "sender": "Phone owner" if r["me"] else r["jid"] or r["chat"], "text": r["body"] or "",
               "locator": f"ZWAMESSAGE:{r['id']}", "attachment_name": r["file"]}


def _typedstream(blob: bytes) -> str:
    """The text inside an iMessage ``attributedBody`` (an NSArchiver stream), used when the text column is empty."""
    i = blob.find(b"NSString")
    i = blob.find(b"+", i) if i >= 0 else -1
    if i < 0:
        return ""
    n, i = blob[i + 1], i + 2
    if n == 0x81:
        n, i = struct.unpack_from("<H", blob, i)[0], i + 2
    elif n == 0x82:
        n, i = struct.unpack_from("<I", blob, i)[0], i + 4
    return blob[i:i + n].decode("utf-8", "replace")


def _imessage(con, t):
    m = t["message"]
    sql = f"""SELECT m.ROWID id, m.date ts, m.is_from_me me, m.text body, {_col(m, 'attributedbody')} rich, h.id sender,
              c.chat_identifier chat, {'c.display_name' if 'display_name' in t.get('chat', ()) else 'NULL'} title,
              {'(SELECT a.filename FROM message_attachment_join j JOIN attachment a ON a.ROWID = j.attachment_id WHERE j.message_id = m.ROWID LIMIT 1)' if 'attachment' in t else 'NULL'} file
              FROM message m LEFT JOIN handle h ON h.ROWID = m.handle_id
              LEFT JOIN chat_message_join cj ON cj.message_id = m.ROWID LEFT JOIN chat c ON c.ROWID = cj.chat_id
              ORDER BY m.date, m.ROWID"""
    for r in con.execute(sql):
        ts = r["ts"] or 0
        yield {"kind": "message", "thread": r["title"] or r["chat"] or r["sender"], "sent_raw": str(r["ts"]),
               "sent_at": epoch(ts, 1e9 if ts > 1e11 else 1, APPLE), "sender": "Phone owner" if r["me"] else r["sender"],
               "text": r["body"] or (_typedstream(r["rich"]) if r["rich"] else ""), "locator": f"message:{r['id']}",
               "attachment_name": r["file"]}


def _android_sms(con, t):
    for r in con.execute("SELECT * FROM sms ORDER BY date, _id"):
        yield {"kind": "message", "thread": r["address"], "sent_at": epoch(r["date"], 1000), "sent_raw": str(r["date"]),
               "sender": r["address"] if r["type"] == 1 else "Phone owner", "text": r["body"] or "", "locator": f"sms:{r['_id']}"}


def _android_calls(con, t):
    kinds = {1: "Incoming", 2: "Outgoing", 3: "Missed", 4: "Voicemail", 5: "Rejected", 6: "Blocked"}
    for r in con.execute("SELECT * FROM calls ORDER BY date, _id"):
        name = r["name"] if "name" in r.keys() else None
        yield {"kind": "call", "thread": "Calls", "sent_at": epoch(r["date"], 1000), "sent_raw": str(r["date"]),
               "sender": r["number"], "locator": f"calls:{r['_id']}",
               "text": f"{kinds.get(r['type'], 'Other')} call, {name + ', ' if name else ''}{r['number']}, {r['duration'] or 0} seconds"}


def _ios_calls(con, t):
    for r in con.execute("SELECT Z_PK id, ZDATE ts, ZDURATION secs, ZADDRESS who, ZORIGINATED out, ZANSWERED ans FROM ZCALLRECORD ORDER BY ZDATE"):
        who = r["who"].decode("utf-8", "replace") if isinstance(r["who"], bytes) else r["who"]
        yield {"kind": "call", "thread": "Calls", "sent_at": epoch(r["ts"], 1, APPLE), "sent_raw": str(r["ts"]), "sender": who,
               "locator": f"ZCALLRECORD:{r['id']}",
               "text": f"{'Outgoing' if r['out'] else 'Incoming' if r['ans'] else 'Missed'} call, {who}, {int(r['secs'] or 0)} seconds"}


def _chrome(con, t):
    for r in con.execute("SELECT v.id, v.visit_time ts, u.url, u.title FROM visits v JOIN urls u ON u.id = v.url ORDER BY v.visit_time, v.id"):
        yield {"kind": "visit", "thread": "Browsing", "sent_at": epoch(r["ts"], 1e6, WEBKIT), "sent_raw": str(r["ts"]),
               "text": r["title"] or "", "url": r["url"], "locator": f"visits:{r['id']}"}
    if "keyword_search_terms" in t:
        for r in con.execute("""SELECT k.rowid id, k.term, u.url, u.last_visit_time ts FROM keyword_search_terms k
                                JOIN urls u ON u.id = k.url_id"""):
            yield {"kind": "search", "thread": "Browsing", "sent_at": epoch(r["ts"], 1e6, WEBKIT), "sent_raw": str(r["ts"]),
                   "text": r["term"], "url": r["url"], "locator": f"keyword_search_terms:{r['id']}"}
    if "downloads" in t and "target_path" in t["downloads"]:
        for r in con.execute("SELECT id, start_time ts, target_path, total_bytes FROM downloads ORDER BY start_time"):
            yield {"kind": "visit", "thread": "Browsing", "sent_at": epoch(r["ts"], 1e6, WEBKIT), "sent_raw": str(r["ts"]),
                   "text": f"Downloaded {r['target_path']} ({r['total_bytes']} bytes)", "locator": f"downloads:{r['id']}"}


def _firefox(con, t):
    for r in con.execute("""SELECT v.id, v.visit_date ts, p.url, p.title FROM moz_historyvisits v
                            JOIN moz_places p ON p.id = v.place_id ORDER BY v.visit_date, v.id"""):
        yield {"kind": "visit", "thread": "Browsing", "sent_at": epoch(r["ts"], 1e6), "sent_raw": str(r["ts"]),
               "text": r["title"] or "", "url": r["url"], "locator": f"moz_historyvisits:{r['id']}"}


def _safari(con, t):
    for r in con.execute("""SELECT v.id, v.visit_time ts, i.url, v.title FROM history_visits v
                            JOIN history_items i ON i.id = v.history_item ORDER BY v.visit_time, v.id"""):
        yield {"kind": "visit", "thread": "Browsing", "sent_at": epoch(r["ts"], 1, APPLE), "sent_raw": str(r["ts"]),
               "text": r["title"] or "", "url": r["url"], "locator": f"history_visits:{r['id']}"}


def number_key(text) -> str | None:
    """The last nine digits of a phone number, which stay the same with and without a country code."""
    digits = re.sub(r"\D", "", str(text or "").split("@")[0])
    return digits[-9:] if len(digits) >= 7 else None


def read_contacts(path) -> dict[str, str]:
    """Number (its last nine digits) to name, from an iPhone or Android contact database; {} for any other database."""
    con = open_db(path)
    try:
        t, out = _tables(con), {}
        if "ABPerson" in t and "ABMultiValue" in t:
            rows = con.execute("SELECT p.First a, p.Last b, p.Organization c, v.value n FROM ABPerson p JOIN ABMultiValue v ON v.record_id = p.ROWID")
        elif "raw_contacts" in t and "data" in t and "display_name" in t["raw_contacts"]:
            rows = con.execute("SELECT c.display_name a, NULL b, NULL c, d.data1 n FROM raw_contacts c JOIN data d ON d.raw_contact_id = c._id")
        else:
            return {}
        clash = set()
        for r in rows:
            name = " ".join(x for x in (r["a"], r["b"]) if x) or r["c"]
            key = number_key(r["n"]) if "@" not in str(r["n"] or "") else None
            if key and name:
                if out.get(key, name) != name:
                    clash.add(key)
                out[key] = name
        return {k: v for k, v in out.items() if k not in clash}       # a number under two names names nobody
    finally:
        con.close()


READERS = [
    ("WhatsApp (Android)", lambda t: "chat_row_id" in t.get("message", ()) or "key_remote_jid" in t.get("messages", ()), _whatsapp_android),
    ("WhatsApp (iPhone)", lambda t: "ZWAMESSAGE" in t, _whatsapp_ios),
    ("Messages (iPhone)", lambda t: "is_from_me" in t.get("message", ()) and "chat_message_join" in t, _imessage),
    ("Text messages (Android)", lambda t: {"address", "body", "date"} <= t.get("sms", set()), _android_sms),
    ("Calls (Android)", lambda t: {"number", "date", "duration"} <= t.get("calls", set()), _android_calls),
    ("Calls (iPhone)", lambda t: "ZCALLRECORD" in t, _ios_calls),
    ("Chrome history", lambda t: "visits" in t and "urls" in t, _chrome),
    ("Firefox history", lambda t: "moz_historyvisits" in t, _firefox),
    ("Safari history", lambda t: "history_visits" in t, _safari),
]


def read_db(path) -> tuple[list[str], list[dict]]:
    """(names of the kinds found, entries). An unknown database returns ([], [])."""
    con = open_db(path)
    try:
        t = _tables(con)
        names, out = [], []
        for name, fits, reader in READERS:
            if fits(t):
                names.append(name)
                out.extend(reader(con, t))
        return names, out
    finally:
        con.close()


def dump_db(path, limit: int = 2_000_000) -> tuple[str, bool]:
    """(the text columns of every table, True when the limit cut it)."""
    con, out, size = open_db(path), [], 0
    try:
        for name in _tables(con):
            try:
                cur = con.execute(f'SELECT * FROM "{name}"')
                out.append(f"Table {name}: " + ", ".join(d[0] for d in cur.description))
                for row in cur:
                    line = " | ".join(str(v) for v in row if v is not None and not isinstance(v, bytes) and str(v) != "")
                    out.append(line)
                    size += len(line)
                    if size > limit:
                        return "\n".join(out), True
            except sqlite3.Error as e:
                out.append(f"Table {name} could not be read: {e}")
        return "\n".join(out), False
    finally:
        con.close()


_RUN = re.compile(rb"(?:[\x20-\x7e\t\n]|[\xc2-\xdf][\x80-\xbf]|[\xe0-\xef][\x80-\xbf]{2}|[\xf0-\xf4][\x80-\xbf]{3}){8,}")


_GUID = re.compile(r"[0-9A-Fa-f]{8}-(?:[0-9A-Fa-f]{4}-){3}[0-9A-Fa-f]{12}")


def unexplained(text: str, live: dict[str, list[str]], ends: dict[str, list[str]], haystack: str) -> list[str]:
    """What is left of ``text`` after every value that a live row still holds is taken out of it.

    When SQLite moves a row it leaves the old copy behind, its columns run together. Such a copy is not a deleted row.
    ``live`` and ``ends`` hold the live values by their first and last 8 characters: newer data may have covered the
    beginning of the first value in the text, or the end of the last."""
    parts, start = [], 0
    for j in range(len(text), 7, -1):
        if any(v.endswith(text[:j]) for v in ends.get(text[j - 8:j], ())):
            start = j
            break
    i = start
    while i < len(text):
        best = max((v for v in live.get(text[i:i + 8], ()) if text.startswith(v, i) or v.startswith(text[i:])), key=len, default=None)
        if best:
            parts.append(text[start:i])
            i = start = min(i + len(best), len(text))
        else:
            i += 1
    parts.append(text[start:])
    left = []
    for part in parts:
        part = " ".join(_GUID.sub(" ", part).split())
        # the ends can hold a piece of a live value whose other half was overwritten, and a stray byte of the row's header
        if len(re.findall(r"[^\W\d_]", part)) >= 6 and not any(part[a:len(part) - b] in haystack for a in range(3) for b in range(3)):
            left.append(part)
    return left


def recover_deleted(path) -> list[dict]:
    """Text left in the unused parts of a SQLite file: free pages, and the free space inside table pages.

    Deleted rows stay there until SQLite needs the space. Text also present in a live row is dropped, because SQLite
    moves rows and leaves the old copy behind."""
    data = open(path, "rb").read() if not hasattr(path, "read") else path.read()
    if len(data) < 100:
        return []
    page = struct.unpack(">H", data[16:18])[0]
    page = 65536 if page == 1 else page
    if page < 512:
        return []
    free, trunk = set(), struct.unpack(">I", data[32:36])[0]
    while trunk and trunk not in free and trunk * page <= len(data):
        free.add(trunk)
        base = (trunk - 1) * page
        nxt, n = struct.unpack(">II", data[base:base + 8])
        leaves = struct.unpack(f">{min(n, page // 4 - 2)}I", data[base + 8:base + 8 + 4 * min(n, page // 4 - 2)])
        free.update(x for x in leaves if x and x * page <= len(data))
        trunk = nxt
    gaps = []
    for number in range(1, len(data) // page + 1):
        base = (number - 1) * page
        if number in free:
            gaps.append((base, base + page))
            continue
        h = base + (100 if number == 1 else 0)
        kind = data[h]
        if kind not in (0x0D, 0x05):
            continue
        first, cells, content = struct.unpack(">HHH", data[h + 1:h + 7])
        content = content or 65536
        head = 8 if kind == 0x0D else 12
        gaps.append((h + head + 2 * cells, min(base + content, base + page)))
        hops = 0
        while first and first + 4 <= page and hops < page:
            nxt, size = struct.unpack(">HH", data[base + first:base + first + 4])
            gaps.append((base + first + 4, min(base + first + size, base + page)))
            first, hops = nxt, hops + 1
    live = set()
    con = open_db(path) if not hasattr(path, "read") else None
    if con is not None:
        try:
            for name in _tables(con):
                try:
                    for row in con.execute(f'SELECT * FROM "{name}"'):
                        live.update(v.strip() for v in row if isinstance(v, str) and len(v) > 7)
                except sqlite3.Error:
                    pass
        except sqlite3.Error:
            pass
        finally:
            con.close()
    out, seen = [], set()
    haystack, index, ends = "\x00".join(live), {}, {}
    for v in live:
        index.setdefault(v[:8], []).append(v)
        ends.setdefault(v[-8:], []).append(v)
    for a, b in gaps:
        for m in _RUN.finditer(data, a, b):
            text = m.group(0).decode("utf-8", "replace").strip()
            if len(re.findall(r"[^\W\d_]", text)) < 6 or text in seen:
                continue
            seen.add(text)
            text = " ".join(unexplained(text, index, ends, haystack))
            if not text:
                continue
            out.append({"kind": "message", "thread": "Recovered from deleted space", "text": text, "deleted": 1,
                        "locator": f"byte {m.start()}", "sent_at": None, "sender": None})
    return out
