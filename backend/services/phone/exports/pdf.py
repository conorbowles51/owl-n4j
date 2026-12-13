"""The phone export PDF (03 section 12.3): HTML from the same rows the screen shows, drawn by WeasyPrint with the
bundled Noto fonts.

Nothing is cut: bodies wrap and break across pages (no max-height, no text-overflow, no list caps). Every time is
the screen's own string (``time_display`` through ``streams.build_rows``). Before drawing, every code point is
checked against the bundled fonts' character maps; one no font covers prints as a visible ``[U+1F9FF]`` token and
is listed with its count in the appendix "Characters that could not be drawn".
"""
from __future__ import annotations

import html
import os
import unicodedata
from collections import Counter
from functools import lru_cache

from services.phone.labels import label_text
from services.phone.replies import reply_words

FONT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(
    __file__))))), "assets", "fonts")
# (family, file, weight): one fallback chain, in this order (03 section 12.3)
FONTS = [
    ("Noto Sans", "NotoSans-Regular.ttf", 400),
    ("Noto Sans", "NotoSans-Bold.ttf", 700),
    ("Noto Sans Arabic", "NotoSansArabic-Regular.ttf", 400),
    ("Noto Sans Hebrew", "NotoSansHebrew-Regular.ttf", 400),
    ("Noto Sans Thai", "NotoSansThai-Regular.ttf", 400),
    ("Noto Sans Devanagari", "NotoSansDevanagari-Regular.ttf", 400),
    ("Noto Sans Math", "NotoSansMath-Regular.ttf", 400),
    ("Noto Sans Symbols", "NotoSansSymbols-Regular.ttf", 400),
    ("Noto Sans Symbols 2", "NotoSansSymbols2-Regular.ttf", 400),
    # Under its own name: fontconfig sorts any family it knows as emoji ahead of the whole chain, and digits then print
    # from the system's color emoji font, wide apart and gray, in every PDF.
    ("Loupe Mono Pictographs", "NotoEmoji-Regular.ttf", 400),
    ("Noto Sans Fullwidth", "NotoSansFullwidth-Regular.ttf", 400),  # Noto Sans JP, the fullwidth forms only
    ("Noto Sans SC", "NotoSansSC-Variable.ttf", 400),  # Han (unified and Extension A) and kana
    ("Noto Sans Hangul", "NotoSansHangul-Regular.ttf", 400),  # Noto Sans KR, the Hangul blocks only
]
FAMILY_CHAIN = ", ".join('"%s"' % f for f in dict.fromkeys(f for f, _, _ in FONTS))
# characters that are never drawn as glyphs of their own (joiners, variation selectors, direction marks, controls
# a body may carry); they stay in the text and are not "missing"
_SILENT_CATEGORIES = {"Cf", "Cc", "Zl", "Zp"}


@lru_cache(maxsize=1)
def covered() -> frozenset:
    """Every code point some bundled font has a glyph for."""
    from fontTools.ttLib import TTFont
    out = set()
    for _, name, _ in FONTS:
        font = TTFont(os.path.join(FONT_DIR, name), lazy=True)
        try:
            out.update(font.getBestCmap() or {})
        finally:
            font.close()
    return frozenset(out)


def drawable(text: str, missing: Counter) -> str:
    """The text as it can be drawn: an uncovered code point becomes ``[U+XXXX]`` and is counted in ``missing``."""
    if not text:
        return ""
    cov = covered()
    out = []
    for ch in text:
        cp = ord(ch)
        if cp in cov or ch in "\n\t " or unicodedata.category(ch) in _SILENT_CATEGORIES:
            out.append(ch)
        else:
            token = "[U+%04X]" % cp
            missing[token] += 1
            out.append(token)
    return "".join(out)


def _e(text, missing):
    return html.escape(drawable(text or "", missing))


CSS = """
@page { size: %(page)s; margin: 18mm 16mm 18mm 16mm;
        @bottom-right { content: "Page " counter(page) " of " counter(pages); font-family: %(chain)s;
                        font-size: 8pt; color: #555; } }
html { font-family: %(chain)s; font-size: 9.5pt; line-height: 1.35; color: #111; }
h1 { font-size: 16pt; margin: 0 0 6pt 0; } h2 { font-size: 12pt; margin: 14pt 0 4pt 0; }
h3.day { font-size: 10.5pt; margin: 12pt 0 4pt 0; border-bottom: 0.5pt solid #999; break-after: avoid; }
.cover p, .contains li { margin: 2pt 0; }
.row { margin: 0 0 6pt 0; break-inside: auto; }
.row.own { margin-left: 18%%; padding-right: 4pt; border-right: 2pt solid #777; }
.row.other { margin-right: 18%%; padding-left: 4pt; border-left: 2pt solid #bbb; }
.meta { font-size: 8.5pt; color: #333; }
.body { white-space: pre-wrap; overflow-wrap: anywhere; word-break: normal; }
.badges { font-size: 8pt; color: #333; }
.rid { font-size: 7pt; color: #666; }
.origin { font-size: 8pt; font-weight: 700; }
.machine { font-size: 8pt; color: #333; white-space: pre-wrap; overflow-wrap: anywhere; }
table.pair { width: 100%%; border-collapse: collapse; table-layout: fixed; }
table.pair td { width: 50%%; box-sizing: border-box; vertical-align: top; padding: 0 6pt 0 0; }
table.pair td.en { border-left: 0.5pt solid #999; padding: 0 0 0 6pt; }
table.appendix { border-collapse: collapse; font-size: 8.5pt; } table.appendix td { padding: 1pt 6pt 1pt 0; }
table.appendix td { vertical-align: top; }
.row.both { margin-left: 0; margin-right: 0; padding: 0; border: 0; }
table.pair td .bubble.own { margin-left: 12%%; padding-right: 4pt; border-right: 2pt solid #777; }
table.pair td .bubble.other { margin-right: 12%%; padding-left: 4pt; border-left: 2pt solid #bbb; }
table.pair.head td { font-size: 8pt; font-weight: 700; text-transform: uppercase; color: #333; padding-bottom: 2pt; }
.pen { font-size: 8pt; font-weight: 700; }
.none { font-size: 8pt; color: #555; font-style: italic; }
h2.section { break-before: page; }
"""


def font_faces() -> str:
    return "\n".join(
        '@font-face { font-family: "%s"; src: url("file://%s"); font-weight: %d; }'
        % (fam, os.path.join(FONT_DIR, name), weight) for fam, name, weight in FONTS)


LANGUAGES = ("original", "english", "both", "sections")
PEN = "\u270e"  # a pencil: a person changed this English


class Corrections:
    """The English lines a person changed, numbered in print order, for the list at the end of the PDF."""

    def __init__(self):
        self.items = []
        self.seen = {}

    def number(self, r, t) -> int:
        key = t.get("id") or id(t)
        if key not in self.seen:
            self.items.append((r, t))
            self.seen[key] = len(self.items)
        return self.seen[key]


def _changed(t) -> bool:
    """A person's English is in use: a correction typed by them or made by their word rule."""
    return t.get("corrected_text") is not None and (t.get("origin") or {}).get("state") == "corrected"


def _english_html(t, missing, corr=None, r=None) -> list:
    """A translation as printed (05 17.5, lx-transview, cf-trans D): the English in use (a person's correction when
    there is one, else the machine's) and one short mark saying whose it is. A changed line carries a pencil and its
    number in the list at the end, which keeps who changed it, when, and the machine translation as it was made."""
    used = t.get("effective_text") if t.get("effective_text") is not None else t.get("text")
    mark = (t.get("origin") or {})
    out = ['<div class="body">%s</div>' % _e(used or "", missing)]
    kind = (t.get("mark") or {}).get("kind")
    if _changed(t) and corr is not None:
        n = corr.number(r or {}, t)
        who = (t.get("mark") or {}).get("by") or t.get("corrected_by") or "a person"
        what = "Changed by a word rule set by %s" % who if kind == "rule" else "Corrected by %s" % who
        out.append('<div class="pen">%s</div>' % _e("%s %s; correction %d at the end." % (PEN, what, n), missing))
    elif kind == "rule":
        out.append('<div class="origin">%s</div>' % _e("%s, set by %s" % (t["mark"].get("words"), t["mark"].get("by")
                                                                         or "a person"), missing))
        out.append('<div class="machine">%s</div>' % _e("Machine translation from %s, as made: %s" % (
            t.get("detected_language_name") or "another language", t.get("text") or ""), missing))
    elif mark.get("state") == "corrected":
        out.append('<div class="origin">%s</div>' % _e(mark.get("words") or "Corrected by a person", missing))
        out.append('<div class="machine">%s</div>' % _e("Machine translation from %s, as made: %s" % (
            t.get("detected_language_name") or "another language", t.get("text") or ""), missing))
    elif mark.get("state") == "confirmed":
        out.append('<div class="origin">%s</div>' % _e("Machine translation from %s. %s" % (
            t.get("detected_language_name") or "another language", mark.get("words") or ""), missing))
        out.append('<div class="origin">%s</div>' % _e(_made_by(t), missing))
    else:
        unsure = kind == "unsure"
        out.append('<div class="origin">%s</div>' % _e("%sMachine translation from %s, not checked by a person." % (
            (t["mark"]["words"] + ". ") if unsure and t["mark"].get("words") else "",
            t.get("detected_language_name") or "another language"), missing))
        out.append('<div class="origin">%s</div>' % _e(_made_by(t), missing))
    if t.get("stale"):
        out.append('<div class="origin">%s</div>' % _e(t.get("stale_words") or "", missing))
    return out


def _made_by(t) -> str:
    """Which model made the machine translation, beside the original (the screen label says "above")."""
    return ("Made by %s %s on this server." % (t.get("model") or "a translation model",
                                                t.get("model_version") or "")).replace(" .", ".").replace("  ", " ")


def _translation_html(t, missing, corr=None, r=None) -> list:
    """A translation under a transcript or text read from an image, marked as in ``_english_html``."""
    if not t:
        return []
    return ['<div class="body">English:</div>'] + _english_html(t, missing, corr, r)


def _side_by_side(original_html: str, t, missing, corr=None, r=None) -> str:
    """The original and its English in two columns, the English column marked once per page by its header."""
    return ('<table class="pair"><tr><td class="orig">%s</td><td class="en">%s</td></tr></table>'
            % (original_html, "".join(_english_html(t, missing, corr, r))))


def _no_english(r) -> str:
    """Why a message with text has no English to print."""
    return ("Written in English; printed as written." if r.get("translation_outcome") == "already_english" else
            "No English translation; printed as written.")


def chat_side(r) -> str:
    """The side a message sits on, as the conversation screen shows it (lx-chatreader A): the report's direction
    when it records one, else whether the sender is the phone's owner; "" when neither is known. WhatsApp records
    no direction for messages the owner received, so the sender decides those."""
    d = r.get("direction")
    if d == "outgoing":
        return "own"
    if d == "incoming":
        return "other"
    frm = r.get("from")
    if frm:
        return "own" if frm.get("is_owner") else "other"
    return ""


def _row_html(r, missing, language="both", corr=None) -> str:
    """One row. ``language``: "original" prints the original only; "english" the English in place of the original
    (a message with no English prints as written and says so); "both" the original and its English side by side,
    each in its sender's side, in the conversation's order. A changed English line carries the pencil and its number
    in ``corr``."""
    t = (r.get("time") or {}).get("full") or "No time recorded"
    who = r.get("line") or ""
    head = " · ".join(x for x in (t, r["phone"]["label"], r.get("app") or "", who) if x)
    side = chat_side(r) if r.get("kind") in ("message", "email", "voicemail", "chat_activity", "call") else ""
    # only a message with English is drawn in two columns; one without keeps the full width, as a long body breaks
    # across pages whole only outside a table
    paired = language == "both" and bool(r.get("body")) and bool(r.get("translation"))
    cls = "row" + ((" " + side) if side and not paired else "") + (" both" if paired else "")
    parts = ['<div class="%s">' % cls, '<div class="meta">%s</div>' % _e(head, missing)]
    for word in reply_words(r):
        parts.append('<div class="origin">%s</div>' % _e(word, missing))
    if r.get("subject"):
        parts.append('<div class="body"><b>%s</b></div>' % _e(r["subject"], missing))
    if r.get("kind") == "call" and r.get("call"):
        parts.append('<div class="body">%s</div>' % _e(r["call"].get("words") or "Call", missing))
    if r.get("body"):
        tr = r.get("translation")
        body = '<div class="body">%s</div>' % _e(r["body"], missing)
        if language == "original":
            parts.append(body)
        elif language == "english":
            if tr:
                parts.append('<div lang="en">%s</div>' % "".join(_english_html(tr, missing, corr, r)))
            else:
                parts.append(body + '<div class="none">%s</div>' % _e(_no_english(r), missing))
        elif not tr:
            parts.append(body + '<div class="none">%s</div>' % _e(
                "Written in English." if r.get("translation_outcome") == "already_english" else
                "No English translation.", missing))
        else:
            bub = '<div class="bubble %s">%%s</div>' % side if side else "<div>%s</div>"
            en = "".join(_english_html(tr, missing, corr, r))
            parts.append('<table class="pair"><tr><td class="orig">%s</td><td class="en">%s</td></tr></table>'
                         % (bub % body, bub % en))
    for word in r.get("link_notes") or []:
        parts.append('<div class="body"><i>%s</i></div>' % _e(word, missing))
    for v in r.get("sensitive") or []:  # only when Include sensitive fields was ticked (03 section 3.10)
        parts.append('<div class="body">Sensitive field %s: %s</div>' % (_e(v["field"], missing), _e(v["value"] or "", missing)))
    for a in r.get("attachments") or []:
        parts.append('<div class="badges">Attachment: %s%s</div>' % (
            _e(a.get("filename") or "file not named in the report", missing),
            _e(" (%s)" % a["verification"], missing) if a.get("verification") else ""))
        for t in a.get("machine_texts") or []:
            what = "Transcript" if t["kind"] == "transcript" else "Text read from the image"
            parts.append('<div class="body">%s: %s</div>' % (_e(what, missing), _e(t["text"] or "No text was found.",
                                                                                 missing)))
            parts.append('<div class="origin">%s</div>' % _e(t["origin"]["words"] or "", missing))
            if language != "original":
                parts += _translation_html(t.get("translation"), missing, corr, r)
    flags = [f for f in (r.get("flags") or []) if f != "Mapped by the system, not yet confirmed"]
    if r.get("interpretation_level") == "applied_unconfirmed":
        parts.append('<div class="origin">Mapped by the system, not yet confirmed</div>')
    copies = r.get("copies") or {}
    if (copies.get("count") or 1) > 1:
        flags.append("Found %d times (%s)" % (copies["count"], ", ".join(copies.get("apps") or [])))
    if flags:
        parts.append('<div class="badges">%s</div>' % _e(" · ".join(flags), missing))
    if r.get("report_place"):
        parts.append('<div class="rid">%s</div>' % _e(r["report_place"], missing))
    parts.append('<div class="rid">Record %s-%s</div>' % (_e(r["phone"]["label"], missing),
                                                          _e(r["record_uid"], missing)))
    parts.append("</div>")
    return "".join(parts)


def _pair_head(missing) -> str:
    return ('<table class="pair head"><tr><td class="orig">%s</td><td class="en">%s</td></tr></table>'
            % (_e("Original", missing), _e("English translation", missing)))


def corrections_html(corr, missing) -> list:
    """The list at the end: each English line a person changed, with who, when, why, the machine translation as it
    was made and the English printed."""
    if not corr or not corr.items:
        return []
    out = ['<h2>Corrections to the English</h2>',
           '<p class="meta">%s</p>' % _e("Each line marked %s in this export, numbered as printed. The English printed "
                                         "is the corrected one; the machine translation is kept as it was made." % PEN,
                                         missing),
           '<table class="appendix">']
    for i, (r, t) in enumerate(corr.items, 1):
        when = (r.get("time") or {}).get("full") or "No time recorded"
        m = t.get("mark") or {}
        who = m.get("by") or t.get("corrected_by") or "a person"
        how = ("Changed by %s with a word rule (%s)" % (who, m.get("words")) if m.get("kind") == "rule"
               else "Corrected by %s" % who)
        at = (t.get("corrected_at") or "")[:16].replace("T", " ")
        lines = ["%s%s." % (how, (" on %s UTC" % at) if at else ""),
                 "Message of %s%s." % (when, (", " + r["line"]) if r.get("line") else "")]
        if t.get("correction_reason"):
            lines.append("Reason: %s" % t["correction_reason"])
        lines.append("Machine translation from %s, as made: %s" % (t.get("detected_language_name") or
                                                                   "another language", t.get("text") or ""))
        lines.append("English printed: %s" % (t.get("effective_text") or ""))
        out.append("<tr><td>%s %d</td><td>%s</td></tr>" % (PEN, i, "<br>".join(_e(x, missing) for x in lines)))
    out.append("</table>")
    return out


def build_html(*, title, case_name, generated, export_id, contains, days, participants, page="letter", review=None,
               review_threads=None, layout_rows=None, language="both") -> tuple:
    """``layout_rows``: lay out only this many rows and no appendix (the first-page preview); every row still goes
    through the formatter, so the cover's counts are the export's. ``days``: [(header words, rows)] in screen order; ``contains``: sentences for "What this export contains";
    ``participants``: [(label, [identifier, ...])]; ``review``: the cover's "Review coverage" sentences and
    ``review_threads`` the coverage summary whose threads the appendix lists (07 J-13 step 6). Returns
    (html, missing Counter). ``language`` (cf-trans D): "original", "english", "both" (side by side) or "sections"
    (every row in the original, then every row again in English, in the same order); lines a person changed are
    listed at the end."""
    if language not in LANGUAGES:
        raise ValueError("language must be one of %s" % ", ".join(LANGUAGES))
    missing = Counter()
    corr = Corrections()
    cover = ['<section class="cover"><h1>%s</h1>' % _e(title, missing),
             "<p>%s</p>" % _e(case_name, missing),
             "<p>%s</p>" % _e(generated, missing),
             "<p>Export %s</p></section>" % _e(export_id, missing),
             '<h2>What this export contains</h2><ul class="contains">']
    cover += ["<li>%s</li>" % _e(s, missing) for s in contains]
    # drawn before the missing-character count is written, so a character they hold is counted too
    review_html = (['<h2>Review coverage</h2><ul class="contains">'] + ["<li>%s</li>" % _e(x, missing) for x in review]
                   + ["</ul>"]) if review else []
    body = []
    left, clipped = layout_rows, False
    passes = ([("original", "Original"), ("english", "English translation")] if language == "sections"
              else [(language, None)])
    for lang, section in passes:
        if section and (left is None or left > 0):
            body.append('<h2 class="section">%s</h2>' % _e(section, missing))
        for header, rows in days:
            block = ['<h3 class="day">%s</h3>' % _e(header, missing)]
            if lang == "both" and any(r.get("body") and r.get("translation") for r in rows):
                block[0] += _pair_head(missing)
            block += [_row_html(r, missing, lang, corr) for r in rows]
            if left is None:
                body += block
                continue
            clipped = clipped or left < len(rows)
            body += block[:left + 1] if left > 0 else []
            left = max(0, left - len(rows))
    body += corrections_html(corr, missing)
    kept = len(body)
    body.append('<h2>Participants</h2><table class="appendix">')
    for label, idents in participants:
        body.append("<tr><td>%s</td><td>%s</td></tr>" % (_e(label, missing), _e(", ".join(idents), missing)))
    body.append("</table>")
    if review_threads:
        body.append('<h2>Review coverage of these threads</h2><table class="appendix">')
        for state, key in (("Not yet reviewed", "not_reviewed"), ("Partly reviewed", "partly_reviewed"),
                           ("Reviewed", "reviewed")):
            for t in review_threads.get(key) or []:
                body.append("<tr><td>%s</td><td>%s</td><td>%s</td></tr>" % (
                    _e(state, missing), _e("%s (%s)" % (t["title"], t["phone"]), missing),
                    _e(t["review"] or "{:,} messages".format(t["messages"]), missing)))
        body.append("</table>")
    if clipped:  # the rows run past the first page, so the appendix cannot reach it; its characters are counted above
        del body[kept:]
    # the missing characters are known only now: the cover counts them and the appendix lists every one
    if missing:
        n = sum(missing.values())
        cover.append("<li>%s %s that no bundled font can draw %s as [U+...] and %s listed at the end.</li>" % (
            "{:,}".format(n), "character" if n == 1 else "characters", "prints" if n == 1 else "print",
            "is" if n == 1 else "are"))
        body.append('<h2>Characters that could not be drawn</h2><table class="appendix">')
        for token, k in sorted(missing.items()):
            body.append("<tr><td>%s</td><td>%s</td></tr>" % (token, "{:,}".format(k)))
        body.append("</table>")
    cover.append("</ul>")
    body = cover + review_html + body
    page_css = "A4" if page == "a4" else "letter"
    css = CSS % {"page": page_css, "chain": FAMILY_CHAIN}
    if clipped:  # how many pages the PDF runs to is known only when all of it is laid out
        css = css.replace(' " of " counter(pages)', "")
    doc = ("<!doctype html><html><head><meta charset='utf-8'><style>%s\n%s</style></head><body>%s</body></html>"
           % (font_faces(), css, "".join(body)))
    return doc, missing


def local_only(url, headers=None):
    """WeasyPrint's URL fetch, limited to the bundled fonts: nothing in an export is fetched from a network."""
    path = url[len("file://"):] if url.startswith("file://") else None
    if path is None or not os.path.realpath(path).startswith(os.path.realpath(FONT_DIR) + os.sep):
        raise ValueError("phone exports load only the bundled fonts, not %s" % url.split(":", 1)[0])
    return _fetcher().fetch(url, headers, checked=True)


@lru_cache(maxsize=None)
def _fetcher_class():
    # WeasyPrint 70 takes a URLFetcher (a plain function lost default_url_fetcher, so every bundled font failed to
    # load with only a log warning and the PDF printed in the system's fonts).
    from weasyprint.urls import URLFetcher

    class LocalOnlyFetcher(URLFetcher):
        def fetch(self, url, headers=None, checked=False):
            if not checked:
                return local_only(url, headers)
            return super().fetch(url, headers)
    return LocalOnlyFetcher


def _fetcher():
    return _fetcher_class()(allowed_protocols={"file"})


def render(doc: str) -> bytes:
    import weasyprint
    return weasyprint.HTML(string=doc, base_url=FONT_DIR, url_fetcher=_fetcher()).write_pdf()


RENDER_MEMORY_MB = int(os.environ.get("LOUPE_PHONE_EXPORT_MEMORY_MB", "4096"))
RENDER_TIMEOUT_SECONDS = 3 * 3600


class RenderStopped(RuntimeError):
    pass


def _render_child(doc_path, out_path, memory_mb):
    import resource
    limit = memory_mb * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
    with open(doc_path, encoding="utf-8") as fh:
        data = render(fh.read())
    with open(out_path, "wb") as fh:
        fh.write(data)


def render_isolated(doc: str) -> bytes:
    """``render`` in a child process whose address space is capped at ``RENDER_MEMORY_MB``: a document too large to
    lay out fails here with ``RenderStopped`` and the server that asked for it keeps running."""
    import multiprocessing
    import tempfile
    with tempfile.TemporaryDirectory(prefix="phone-export-") as tmp:
        doc_path, out_path = os.path.join(tmp, "doc.html"), os.path.join(tmp, "out.pdf")
        with open(doc_path, "w", encoding="utf-8") as fh:
            fh.write(doc)
        p = multiprocessing.get_context("spawn").Process(target=_render_child,
                                                         args=(doc_path, out_path, RENDER_MEMORY_MB), daemon=True)
        p.start()
        p.join(RENDER_TIMEOUT_SECONDS)
        if p.is_alive():
            p.kill()
            p.join()
            raise RenderStopped("the PDF took longer than %d hours to draw" % (RENDER_TIMEOUT_SECONDS // 3600))
        if p.exitcode != 0 or not os.path.exists(out_path):
            raise RenderStopped("the PDF could not be drawn within %d MB (exit %s)" % (RENDER_MEMORY_MB, p.exitcode))
        with open(out_path, "rb") as fh:
            return fh.read()


def build_sections_html(*, title, case_name, generated, export_id, sections, page="letter") -> tuple:
    """A document of headed sections of lines (the Phone summary, 03 section 7.3) with the same cover, fonts, page
    and missing-character appendix as the message exports. Returns (html, missing Counter)."""
    missing = Counter()
    body = ['<section class="cover"><h1>%s</h1>' % _e(title, missing), "<p>%s</p>" % _e(case_name, missing),
            "<p>%s</p>" % _e(generated, missing), "<p>Export %s</p></section>" % _e(export_id, missing)]
    for heading, lines in sections:
        body.append("<h2>%s</h2><ul class=\"contains\">" % _e(heading, missing))
        body += ["<li>%s</li>" % _e(x, missing) for x in lines]
        body.append("</ul>")
    if missing:
        n = sum(missing.values())
        body.append("<p>%s %s that no bundled font can draw %s as [U+...] and %s listed below.</p>" % (
            "{:,}".format(n), "character" if n == 1 else "characters", "prints" if n == 1 else "print",
            "is" if n == 1 else "are"))
        body.append('<h2>Characters that could not be drawn</h2><table class="appendix">')
        for token, k in sorted(missing.items()):
            body.append("<tr><td>%s</td><td>%s</td></tr>" % (token, "{:,}".format(k)))
        body.append("</table>")
    page_css = "A4" if page == "a4" else "letter"
    css = CSS % {"page": page_css, "chain": FAMILY_CHAIN}
    doc = ("<!doctype html><html><head><meta charset='utf-8'><style>%s\n%s</style></head><body>%s</body></html>"
           % (font_faces(), css, "".join(body)))
    return doc, missing
