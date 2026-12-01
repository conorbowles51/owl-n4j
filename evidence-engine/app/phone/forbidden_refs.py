"""Character references that XML 1.0 forbids, kept exactly as the report writes them.

Cellebrite reports write binary values (password data, property lists) as text, and write the control characters
in them as character references: ``&#x18;``, ``&#x0;``. XML 1.0 (section 2.2, production ``Char``) allows only
#x9, #xA, #xD, #x20-#xD7FF, #xE000-#xFFFD and #x10000-#x10FFFF, so both expat and libxml2 stop at the first such
reference with "reference to invalid character number". Everything after it went unread (two real reports stopped
inside ``modelType[Password]``, 1 Dec 2026, with every SMS record after it).

``ForbiddenRefs`` sits between the stored bytes and the parser. Each forbidden reference outside CDATA, comments
and processing instructions (where ``&#`` is plain text, not a reference) has its ``&`` written as ``&amp;``, so
the parser yields the reference's own characters, for example the six characters ``&#x18;``. That is the value
exactly as the report writes it. Decoding to the character itself is not possible for every one: the database's
JSON type cannot hold U+0000, and the reports use ``&#x0;`` most of all. Every reader (capture and both counters)
uses the same filter, so the reconciliation compares like with like. The digests are taken over the bytes before
the filter. ``kept`` and ``by_code_point`` say how many were kept as written.
"""
from __future__ import annotations

import re

# a token that changes state, or a numeric reference
_TOKEN = re.compile(rb"<!\[CDATA\[|<!--|<\?|&#(x[0-9A-Fa-f]+|[0-9]+);")
_CLOSE = {"cdata": b"]]>", "comment": b"-->", "pi": b"?>"}
_OPEN = {b"<![CDATA[": "cdata", b"<!--": "comment", b"<?": "pi"}
# longest token the scanner must see whole before deciding; a reference longer than this is left to the parser
MARGIN = 40


def allowed(cp: int) -> bool:
    return (cp in (0x9, 0xA, 0xD) or 0x20 <= cp <= 0xD7FF or 0xE000 <= cp <= 0xFFFD
            or 0x10000 <= cp <= 0x10FFFF)


class ForbiddenRefs:
    """Streaming rewrite: ``feed(bytes) -> bytes`` for each chunk, then ``close() -> bytes``."""

    def __init__(self):
        self.state = "text"
        self.carry = b""
        self.kept = 0
        self.by_code_point = {}

    def feed(self, data: bytes, final: bool = False) -> bytes:
        buf = self.carry + data
        self.carry = b""
        out = []
        i, n = 0, len(buf)
        safe = n if final else max(0, n - MARGIN)
        while i < n:
            if self.state != "text":
                close = _CLOSE[self.state]
                j = buf.find(close, i)
                if j < 0:
                    keep = n if final else max(i, n - (len(close) - 1))
                    out.append(buf[i:keep])
                    i = keep
                    break
                out.append(buf[i:j + len(close)])
                i = j + len(close)
                self.state = "text"
                continue
            m = _TOKEN.search(buf, i)
            if m is None or m.start() >= safe:
                stop = safe if m is None else m.start()
                stop = max(stop, i)
                out.append(buf[i:stop])
                i = stop
                break
            out.append(buf[i:m.start()])
            tok = m.group(0)
            if m.group(1) is None:
                self.state = _OPEN[tok]
                out.append(tok)
            else:
                s = m.group(1)
                try:
                    cp = int(s[1:], 16) if s[:1] == b"x" else int(s)
                except ValueError:
                    cp = -1
                if allowed(cp):
                    out.append(tok)
                else:
                    out.append(b"&amp;" + tok[1:])
                    self.kept += 1
                    key = "U+%04X" % cp if 0 <= cp <= 0x10FFFF else s.decode("ascii")
                    self.by_code_point[key] = self.by_code_point.get(key, 0) + 1
            i = m.end()
        self.carry = buf[i:]
        if final:
            out.append(self.carry)
            self.carry = b""
        return b"".join(out)

    def close(self) -> bytes:
        return self.feed(b"", final=True)

    def summary(self):
        """None when the report had none; else what a person or a check needs to know."""
        if not self.kept:
            return None
        return {"kept_as_written": self.kept, "by_code_point": dict(sorted(self.by_code_point.items()))}
