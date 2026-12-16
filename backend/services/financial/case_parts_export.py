"""The case, part by part, as a PDF or a workbook (fraud plan U11 F): every item of the four columns with its source
reference, every statement line once with its file, page and printed words, what to look for, and the fixed sentence.

Both are written from the same rows (``export_rows``), so they cannot differ. Nothing is clipped: the PDF is refused
with words, never shortened, when there are more lines than a PDF can hold, and the workbook holds them all."""
from __future__ import annotations

import datetime as _dt
import io
import re
from html import escape

from services.financial.case_parts import FIXED_SENTENCE, GROUPS, _build, day_words, money, plain_name
from services.financial.evidence_parts import EvidencePartsError

MAX_PDF_LINES = 6000
COLOUR_WORDS = {'ask': 'Ask about it', 'explained': 'Explained', 'entered': 'Entered by a person', 'suggested':
                'Loupe suggests, not confirmed', 'not_counted': 'Not counted'}

NO_SOURCE = {'stated': 'Stated on the matter; no payment found for it', 'brief': 'Your brief, in the words quoted'}


def source_files(session, case_id, document_ids):
    """{saved statement id: file name} for the statement lines listed."""
    from sqlalchemy import select
    from postgres.models.evidence import EvidenceFile as F
    from postgres.models.financial import FinancialSourceDocument as D
    if not document_ids:
        return {}
    rows = session.execute(select(D.id, F.original_filename).join(F, F.id == D.evidence_file_id)
                           .where(D.case_id == case_id, F.case_id == case_id)).all()
    return {str(r[0]): r[1] for r in rows if str(r[0]) in document_ids}


def export_rows(built, files):
    """(parts, lines): each part's status, items and cards as plain rows, and every statement line once, numbered (pure)."""
    by_id = {i['id']: i for i in built['items']}
    grouped = bool(built['review']['brief']['active'])
    numbers, lines, parts = {}, [], []

    def number(line):
        if line['id'] not in numbers:
            numbers[line['id']] = len(lines) + 1
            lines.append(dict(number=len(lines) + 1, date=day_words(line['date']) if line.get('date') else '',
                              account=line.get('account_label') or '', printed=line['description'],
                              out=money(line['amount_minor'], line['currency']) if line.get('direction') == 'debit' else '',
                              into=money(line['amount_minor'], line['currency']) if line.get('direction') != 'debit' else '',
                              currency=line.get('currency') or '',
                              counted='No: the statement figures do not prove it' if line.get('proof_class') == 'p3' else 'Yes',
                              file=files.get(line.get('source_document_id')) or 'Statement file not named',
                              page=line.get('page') or ''))
        return numbers[line['id']]

    for p in built['parts']:
        rows = []
        for ident in p['item_ids']:
            i = by_id[ident]
            refs = [s['label'] for s in i.get('sources') or []]
            if i.get('lines'):
                refs.append('statement lines ' + _ranges(sorted(number(l) for l in i['lines'])))
            more = i['line_count'] - len(i['lines']) if i.get('lines') and not i.get('found_by') else 0
            if more > 0:
                refs.append(f"{more:,} more lines with the suggestion on Who's who")
            also = [f['label'] for f in (i.get('found_by') or [])]
            rows.append(dict(
                kind=i['kind_label'], state=COLOUR_WORDS[i['colour']], title=i['title'],
                words=' '.join(x for x in (i.get('words'), i.get('detail'), f'"{i["quote"]}"' if i.get('quote') else '',
                                           'Found by: ' + '; '.join(dict.fromkeys(also)) + '.' if also else '',
                                           'Reason given: ' + '; '.join(i['decided']) + '.' if i.get('decided') else '',
                                           i.get('limitation')) if x),
                group=GROUPS.get(i.get('group'), '') if grouped else '', by=i.get('by') or '',
                source='; '.join(refs) or NO_SOURCE.get(i['kind'], "Entered on Who's who with no document cited"), parts=i['parts']))
        for h in p['evidence']:
            rows.append(dict(kind=h['kind_label'], state=h['read_by'] or 'As recorded',
                             title=h['title'] + (f", page {h['page']}" if h.get('page') else ''), words=h['words'],
                             group=GROUPS.get(h.get('group'), '') if grouped else '', by='',
                             source=h.get('record_label') or h['title'] + (f", page {h['page']}" if h.get('page') else ''),
                             parts=h['parts']))
        parts.append(dict(part=p['part'], heading=p['heading'], status=status_words(p['status']), rows=rows,
                          look_for=[dict(text=c['text'], record=c['record'], brief=c['from_brief']) for c in p['look_for']]))
    return parts, lines


def kind_words(label):
    return label if label == "Who's who" else label[:1].lower() + label[1:]


def status_words(status):
    words = status['words']
    if status['by_kind']:
        words += ': ' + ', '.join(f"{k['count']:,} {kind_words(k['label'])}"
                                  for k in status['by_kind']) + '.'
    if status['against']:
        words += ' Against: ' + ', '.join(status['against']) + '.'
    if status['suggested']:
        words += f" {status['suggested']:,} of Loupe's suggestions not confirmed."
    return words


def _ranges(numbers):
    out, start = [], None
    for n in numbers + [None]:
        if start is None:
            start = last = n
        elif n is not None and n == last + 1:
            last = n
        else:
            out.append(str(start) if start == last else f'{start} to {last}')
            start = last = n
    return ', '.join(out)


_STYLE = """@page{size:A4 landscape;margin:14mm 12mm;@bottom-right{content:"Page " counter(page) " of " counter(pages);font:8pt sans-serif}}
body{font:8.5pt/1.35 sans-serif;color:#111}h1{font-size:15pt;margin:0 0 4pt}h2{font-size:12pt;margin:14pt 0 3pt;break-after:avoid}
h3{font-size:9.5pt;margin:8pt 0 2pt;break-after:avoid}table{border-collapse:collapse;width:100%;table-layout:fixed}
th,td{border:.4pt solid #999;padding:2.5pt 3.5pt;text-align:left;vertical-align:top;overflow-wrap:anywhere}th{background:#eee}
tr{break-inside:avoid}.look{border:1pt dashed #777;padding:3pt 5pt;margin:3pt 0}.num{text-align:right}thead{display:table-header-group}"""


def _table(heads, rows, widths):
    cols = ''.join(f'<col style="width:{w}%">' for w in widths)
    head = ''.join(f'<th>{escape(h)}</th>' for h in heads)
    body = ''.join('<tr>' + ''.join(f'<td>{escape(str(c))}</td>' for c in r) + '</tr>' for r in rows)
    return f'<table><colgroup>{cols}</colgroup><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'


def case_html(title, parts, lines, notes, *, grouped, made):
    out = [f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{escape(title)}</title><style>{_STYLE}</style></head><body>',
           f'<h1>{escape(title)}</h1><p>Made {escape(made)}. {escape(FIXED_SENTENCE)}</p>']
    for p in parts:
        out.append(f'<h2>{escape(p["heading"])}</h2><p>{escape(p["status"])}</p>')
        for c in p['look_for']:
            out.append(f'<div class="look">Look for: {escape(c["text"])} Record: {escape(c["record"])}.'
                       + (' From your brief.' if c['brief'] else '') + '</div>')
        if p['rows']:
            heads = ['Kind', 'State', 'What', 'Detail', 'Source'] + (['Brief'] if grouped else [])
            out.append(_table(heads, [[r['kind'], r['state'], r['title'], r['words'] + (f" {r['by']}." if r['by'] else ''), r['source']]
                                      + ([r['group']] if grouped else []) for r in p['rows']],
                              [8, 9, 19, 38, 17, 9] if grouped else [9, 10, 20, 42, 19]))
    out.append('<h2>Statement lines</h2><p>Each line once, however many items it supports. The line where a payment arrived is '
               'listed beside the payment and is the same money.</p>')
    out.append(_table(['No.', 'Date', 'Account', 'As printed', 'Out', 'In', 'Counted', 'File', 'Page'],
                      [[l['number'], l['date'], l['account'], l['printed'], l['out'], l['into'], l['counted'], l['file'], l['page']]
                       for l in lines], [5, 8, 15, 27, 8, 8, 9, 15, 5]))
    if notes:
        out.append('<h2>Notes</h2><ul>' + ''.join(f'<li>{escape(n)}</li>' for n in notes) + '</ul>')
    out.append('</body></html>')
    return ''.join(out)


_BAD = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f]')


def case_workbook(title, parts, lines, notes, *, grouped, made):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font
    book = Workbook()
    first = book.active
    first.title = 'The case'

    def put(sheet, rows, widths):
        for row in rows:
            sheet.append([''] * len(row))
            for col, value in enumerate(row, 1):
                cell = sheet.cell(sheet.max_row, col)
                if isinstance(value, int):
                    cell.value = value
                else:
                    cell.value = _BAD.sub('', str(value))[:32767]
                    cell.data_type = 's'        # printed words that start with "=" stay words
                cell.alignment = Alignment(wrap_text=True, vertical='top')
        for col, width in enumerate(widths):
            sheet.column_dimensions[chr(65 + col)].width = width
    put(first, [[title], [f'Made {made}'], [FIXED_SENTENCE]] + [[f"{p['heading']}: {p['status']}"] for p in parts] + [[n] for n in notes], [130])
    first['A1'].font = Font(bold=True, size=14)
    for p in parts:
        sheet = book.create_sheet(p['heading'][:31])
        heads = ['Kind', 'State', 'What', 'Detail', 'Entered', 'Source'] + (['Brief'] if grouped else [])
        put(sheet, [heads] + [['Look for', 'From your brief' if c['brief'] else '', c['text'], f"Record: {c['record']}", '', '']
                              + ([''] if grouped else []) for c in p['look_for']]
            + [[r['kind'], r['state'], r['title'], r['words'], r['by'], r['source']] + ([r['group']] if grouped else []) for r in p['rows']],
            [16, 22, 45, 80, 24, 45, 24])
        for cell in sheet[1]:
            cell.font = Font(bold=True)
        sheet.freeze_panes = 'A2'
    sheet = book.create_sheet('Statement lines')
    put(sheet, [['No.', 'Date', 'Account', 'As printed', 'Out', 'In', 'Currency', 'Counted', 'File', 'Page']]
        + [[l['number'], l['date'], l['account'], l['printed'], l['out'], l['into'], l['currency'], l['counted'], l['file'], l['page']] for l in lines],
        [7, 13, 32, 60, 14, 14, 9, 22, 40, 7])
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    sheet.freeze_panes = 'A2'
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def export_case(session, *, case_id, matter_id, kind='pdf'):
    """(content, media type, file name)."""
    built = _build(session, case_id=case_id, matter_id=matter_id)
    wanted = {l.get('source_document_id') for i in built['items'] for l in i.get('lines') or []}
    parts, lines = export_rows(built, source_files(session, case_id, wanted))
    title = f"The case, part by part: {built['matter'].get('title') or 'Matter'}"
    owners = [plain_name((r.get('party') or {}).get('name')) for r in built['matter'].get('roles') or [] if r['role'] == 'owner']
    if owners:
        title += f" ({', '.join(owners)})"
    notes = list(built['notes'])
    if built['unplaced']:
        notes.append('Not under a part: ' + '; '.join(l['title'] for l in built['unplaced']) + '.')
    not_filed = built['evidence']['not_filed']['count']
    if not_filed:
        notes.append(f"{not_filed:,} {'item' if not_filed == 1 else 'items'} found by a search fit no part and are listed on the page only.")
    now = _dt.datetime.now(_dt.timezone.utc)
    made, stamp = f"{now.day} {now.strftime('%b %Y, %H:%M')} UTC", now.strftime('%Y-%m-%d')
    grouped = bool(built['review']['brief']['active'])
    if kind == 'xlsx':
        return (case_workbook(title, parts, lines, notes, grouped=grouped, made=made),
                'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', f'the-case-{stamp}.xlsx')
    if len(lines) > MAX_PDF_LINES:
        raise EvidencePartsError(f'This case lists {len(lines):,} statement lines, too many for a PDF. Export the workbook: it '
                                 'holds every line.', 409)
    from weasyprint import HTML
    from services.pdf_fetch import deny_all
    html = case_html(title, parts, lines, notes, grouped=grouped, made=made)
    return HTML(string=html, url_fetcher=deny_all('The export loads nothing')).write_pdf(), 'application/pdf', f'the-case-{stamp}.pdf'
