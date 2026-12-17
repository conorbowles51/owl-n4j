"""Evidence by part (fraud plan U10): the case's evidence beyond the statements, searched for the matter and filed
under the four parts of the review.

Four parts, plain headings only (no definition anywhere): 1 Trusted with it, 2 Belonged to someone else, 3 Taken as
their own, 4 Without permission and on purpose.

What it does, in order:

* **Searches from the matter** (``build_searches``, pure). A fixed list, shown on screen so a person sees what was
  looked for: each role's name in its printed forms (full name, first and last name, initial and surname, surname
  alone; a business by its name before the legal form); each account the matter gives a kind, by its last four
  digits; every date the matter records (dates of authority, an event in the owner's life, a role's dates) in the
  forms documents print; the amounts the matter records and the largest open leads of the review; and the words of
  each part. A brief's confirmed points add searches (their names, dates and figures); a brief never removes one
  (``test_searches_with_a_brief_are_a_superset``).
* **Every kind** (``gather``): produced documents (their read text, page by page, including pages read from an image),
  phone records (the conversation text Loupe writes from each phone's messages, calls and other records, each line
  opening its record), text read from phone photos and voice notes, interviews, notes and findings, timeline entries,
  dossiers, and graph facts. Statements are read by the money checks (steps 3 to 5), not here: their files are
  counted and left out, so a name does not match every statement page. Words only, in the exact forms listed
  (decision: the list is the same from run to run and every hit says which form matched; meaning search is not used).
* **Filed by part** (``file_hit``, pure): fixed rules on the words around the match, each rule shown on the card. A
  hit can sit under two parts and stays one item with one id. A hit no rule fits is "not filed" and counted, never
  dropped.
* **Coverage** per kind: how many items the case holds, how many were searched and how many matched, and which kinds
  the case does not hold, so an empty part says why.
* **Document readings** (``read_page``, pure): a produced document that states a fact a check needs (an approval
  limit, agreed pay, a gift clause, the date a power of attorney or agreement was signed, a move into care, what a
  client is owed) is proposed with its page and quoted words as Loupe's reading, not confirmed. A check image is
  proposed as the pair of a statement line by number, amount and date. Nothing is applied until a person confirms
  it; then it is a matter decision citing the document page (``confirm_reading``).

Nothing here writes on a read. Confirming or rejecting a reading writes one ``financial_matter_suggestions`` row (rule
ids ``READING_RULES``, kept apart from the statement suggestions on Who's who) and, on confirm, the matter decision.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import logging
import re
import string
import time
import uuid
from collections import defaultdict

from sqlalchemy import select, text

PARTS = {
    1: 'Trusted with it',
    2: 'Belonged to someone else',
    3: 'Taken as their own',
    4: 'Without permission and on purpose',
}

# The words of each part, searched over every kind (plan U10 A). Phone records are searched for these only in
# conversations that also name one of the matter's people (they are large; scope first).
PART_WORDS = {
    1: ['power of attorney', 'attorney-in-fact', 'attorney in fact', 'appointed', 'appointment', 'guardian',
        'conservator', 'trustee', 'executor', 'signatory', 'authorized signer', 'signing authority', 'bookkeeper',
        'employment', 'retainer', 'engagement letter', 'poa', 'handled', 'care visits'],
    2: ['settlement statement', 'held in trust', 'in trust for', 'client ledger', 'owed to', 'due to the client',
        'net to client', 'account holder', 'joint account', 'on behalf of', 'remains yours'],
    3: ['cash', 'receipt', 'takings', 'count sheet', 'invoice', 'bill of sale', 'bought', 'purchase', 'transfer',
        'deposit', 'withdrawal', 'cheque', 'vehicle'],
    4: ['gift', 'allowed', 'permission', 'approval', 'agreed', "don't tell", 'do not tell', "don't mention",
        'between us', 'delete', 'new address', 'change of address', 'altered', 'consent', 'capacity', 'admitted',
        'moved into', 'not by post', 'bank error', 'had not cleared'],
}

# Filing rules (plan U10 C): (rule id, part, words shown on the card, pattern on the folded words around the match).
FILING_RULES = [
    ('appointment', 1, 'Names an appointment or a power over the money (power of attorney, guardian, trustee, '
                       'executor)',
     r"power of attorney|attorney[- ]in[- ]fact|\bappoint(?:ed|ment|s)?\b|\bguardian|\bconservator|\btrustee\b|"
     r"\bexecutor|letters testamentary|\bas (?:my|her|his|their) agent\b|\bpoa\b"),
    ('employment', 1, 'Sets out a job or an engagement (employment, duties, retainer)',
     r"\bemploy(?:ed|ment|er|ee)\b|\bhired\b|\bjob title\b|\bduties\b|\bbookkeeper\b|\bretainer\b|engagement letter|"
     r"\bengaged (?:to|as|by)\b|\bpayroll\b"),
    ('handled', 1, 'Says who handled the money or did the work for the owner (payments, accounts, care visits)',
     r"\bhandl(?:e|ed|es|ing) (?:the |her |his |their |all |any |client |settlement )*(?:money|payments?|accounts?|"
     r"finances|banking|bills|funds)\b|\bcare visits\b|\berrands\b|\bcaregiver\b|\bcarer\b"),
    ('signatory', 1, 'Gives signing authority on an account',
     r"\bsignator(?:y|ies)\b|authori[sz]ed sign|signing authority|\bco-?sign"),
    ('held_for', 2, 'Says money is held for someone (settlement statement, trust, client ledger)',
     r"settlement statement|held in trust|in trust for|client ledger|client trust|\biolta\b|\bescrow\b|"
     r"on behalf of"),
    ('owed', 2, 'Says what someone is owed or whose money it is (their own account, the takings, money that stays '
                'theirs)',
     r"\bowed\b|\bowing\b|due to (?:the )?client|net to client|balance due|\bbelongs? to\b|\bentitled to\b|"
     r"\b(?:her|his|their|its) own (?:checking |savings |bank )?(?:account|money|savings|funds)\b|"
     r"\bremains? (?:yours|hers|his|theirs|the client's)\b|\btakings\b"),
    ('holder', 2, 'Names who holds an account',
     r"account holder|joint account|held in (?:the )?names?|\bjoint (?:owner|tenant)"),
    ('cash', 3, 'Cash: takings, receipts or cash kept',
     r"\bcash\b|\btakings\b|receipt book|count sheet|\btill\b|\bcash register\b"),
    ('money_moved', 3, 'Money paid, moved or deposited (a payment, invoice, transfer, deposit, check)',
     r"\binvoice|\bpaid\b|\bpayment|\btransfer|\bdeposit|\bwithdr[ae]w|\bwire\b|\bcheque|\bcheck (?:no|number|#)|"
     r"\bvenmo\b|\bzelle\b"),
    ('property', 3, 'Property bought or kept (a vehicle, equipment, an item bought)',
     r"bill of sale|\bpurchas|\bbought\b|\bvehicle\b|\bcar\b|\btitle to\b|\bequipment\b|\bjewel|\blaptop\b"),
    ('allowance', 4, 'Says what was allowed (gifts, agreed pay, approval, permission)',
     r"\bgifts?\b|\ballowed\b|\bpermitted\b|\bpermission\b|\bauthori[sz]ation\b|\bapprov(?:al|e|ed|ing)\b|"
     r"\bagreed\b|\bcompensation\b|fee schedule|\bstipend\b"),
    ('hiding', 4, 'Asks to keep something hidden or out of the post, says the money was delayed or a mistake, or a '
                  'deleted record',
     r"don'?t (?:tell|mention|say)|do not (?:tell|mention|say)|keep (?:it|this) (?:quiet|between)|between us|"
     r"nobody (?:needs|has) to know|\bdelet(?:e|ed|ing)\b|\bshred|\bdestroy|not by post|e-?mail only|"
     r"\bhad(?:n't| not) (?:yet )?cleared\b|\bbank error\b|was (?:her|his|their) idea"),
    ('address', 4, 'A change of address or post sent somewhere new',
     r"new address|change of address|address change|\bmail(?:ed)? to\b|\bforward(?:ed|ing)? (?:to|mail)|"
     r"\bcare of\b|\bc/o\b|\bpost to (?:his|her|their) address"),
    ('altered', 4, 'A copy or entry that was altered',
     r"\baltered\b|\bbackdat|white-?out|changed the (?:date|amount|payee)|\bforged?\b"),
    ('owner_event', 4, "An event in the owner's life, their capacity or consent, or what they could use",
     r"moved into (?:care|a care)|\badmitted\b|\badmission\b|\bhospital|\bdied\b|\bdeath\b|\bcapacity\b|"
     r"\bdementia\b|\bconsent|(?:do|does|did) not (?:keep|have|hold|use) (?:a |any |her |his |their )?(?:bank )?"
     r"(?:cards?|checkbooks?)"),
]
_COMPILED = [(rid, part, label, re.compile(pattern)) for rid, part, label, pattern in FILING_RULES]
# Filed by what found it, not by its words: a page that prints the street address the trusted person's statements go
# to (an invoice from a vendor at the trusted person's home, 4edc2ba8 LMS Consulting at 14 Alder Court).
# Only the trusted person's own accounts: a business they control prints its own address on its own letters.
ADDRESS_RULE = ('trusted_address', 4, "Prints the address on the trusted person's own statements")
ADDRESS_KINDS = {'trusted_own': "the trusted person's own account"}

KINDS = {
    'document': 'Document',
    'page_image': 'Document page read from its image',
    'transcript': 'Recording transcript',
    'phone': 'Phone record',
    'phone_text': 'Text read from a phone photo or voice note',
    'interview': 'Interview',
    'note': 'Note or finding',
    'timeline': 'Timeline entry',
    'dossier': 'Dossier',
    'graph': 'Graph fact',
}
MISSING_WORDS = {
    'document': 'No documents in this case besides the statements.',
    'page_image': 'No document page in this case was read from its image.',
    'transcript': 'No recordings in this case.',
    'phone': 'No phones in this case.',
    'phone_text': 'No text read from phone photos or voice notes.',
    'interview': 'No interviews recorded in this case.',
    'note': 'No notes or findings in this case.',
    'timeline': 'No timeline entries in this case.',
    'dossier': 'No dossiers in this case.',
    'graph': 'No graph facts in this case.',
}

MAX_SEARCHES = 120
MAX_DOCS_PER_SEARCH = 60       # documents read for passages per search; the rest are counted, never hidden
MAX_PASSAGES_PER_DOC = 5       # passages per document per search; the rest are counted
MAX_PASSAGES_PER_PHONE = 100   # messages per phone conversation per search; the rest are counted
MAX_RECORDS_PER_SEARCH = 200   # timeline entries, notes, interviews ... per search; the rest are counted
WINDOW = 240                   # characters either side of a match read for filing and shown
PAGE = 50                      # hits per part per page on screen
TOP_LEADS = 5
MIN_AMOUNT_MINOR = 5000        # amounts under 50.00 match too widely to search alone

READING_RULES = {
    'doc_approval_limit': 'An approval limit in a document',
    'doc_agreed_pay': 'Agreed pay in a document',
    'doc_gifts': 'A gift clause in a document',
    'doc_signed': 'The date a document was signed',
    'doc_life_event': "A move into care in a document",
    'doc_owed': 'What a client is owed, in a document',
    'check_image_pair': 'A check image and its statement line',
}
READING_LIMITATION = ("Loupe's reading of the document's words, not confirmed. It counts nowhere until you confirm it, "
                      "and it does not say anyone did anything wrong.")

logger = logging.getLogger(__name__)


class EvidencePartsError(ValueError):
    def __init__(self, message, status_code=422):
        super().__init__(message)
        self.status_code = status_code


# ---------------------------------------------------------------------------
# Words
# ---------------------------------------------------------------------------

def fold(value):
    """Lower case, curly quotes straightened, runs of spaces made one (so a printed line break matches)."""
    value = str(value or '').replace('’', "'").replace('‘', "'").replace('“', '"').replace('”', '"')
    return ' '.join(value.lower().split())


def _bounded(form):
    """A regex for ``form`` as whole words (a name inside another word, or a number inside a longer one, is no match)."""
    return re.compile(r'(?<![a-z0-9])' + re.escape(fold(form)) + r'(?![a-z0-9])')


def _money_forms(minor):
    whole, cents = divmod(int(minor), 100)
    return [(f'{whole:,}.{cents:02d}', 'amount'), (f'{whole}.{cents:02d}', 'amount')] if whole >= 1000 else \
        [(f'{whole}.{cents:02d}', 'amount')]


def _date_forms(day):
    if isinstance(day, str):
        try:
            day = _dt.date.fromisoformat(day[:10])
        except ValueError:
            return []
    month, short = day.strftime('%B'), day.strftime('%b')
    forms = [f'{day.day} {month} {day.year}', f'{month} {day.day}, {day.year}', f'{month} {day.day} {day.year}',
             f'{day.day} {short} {day.year}', f'{short} {day.day}, {day.year}', f'{day.month:02d}/{day.day:02d}/{day.year}',
             f'{day.month}/{day.day}/{day.year}', day.isoformat()]
    return [(f, 'date') for f in dict.fromkeys(forms)]


_PRONOUNS = frozenset('HER HIS THEIR THE A AN MY OUR ITS'.split())


def name_forms(name):
    """(form, how) pairs for a person's or business's name, strongest first. A first name or initial alone is never a
    form (it matches widely); the surname alone is, and says so."""
    from services.financial.matter_suggestions import _LEGAL, _NOT_PERSON, _TITLES, is_person, plain
    words = [w for w in plain(name).split() if w not in _TITLES]
    while words and words[0] in _PRONOUNS:
        words = words[1:]
    if not words or all(w in _NOT_PERSON or w in _PRONOUNS for w in words):
        return []
    if is_person(words):
        first, last = words[0], words[-1]
        forms = [(' '.join(words), 'full name'), (f'{first} {last}', 'first and last name'),
                 (f'{first[0]} {last}', 'initial and surname')]
        if len(last) >= 4:
            forms.append((last, 'surname only'))
        return list({f.lower(): (f.lower(), h) for f, h in reversed(forms)}.values())[::-1]
    cut = next((i for i, w in enumerate(words) if w in _LEGAL), len(words))
    core = ' '.join(words[:cut] or words)
    return [(core.lower(), 'business name')] if len(core.replace(' ', '')) >= 5 else []


# ---------------------------------------------------------------------------
# A: the searches
# ---------------------------------------------------------------------------

def _search(origin, label, forms, why, part=None):
    forms = [(fold(f), how) for f, how in forms if fold(f)]
    forms = list({f: (f, how) for f, how in forms}.values())
    ident = origin + ':' + hashlib.sha256(json.dumps(sorted(f for f, _ in forms)).encode()).hexdigest()[:12]
    return dict(id=ident, origin=origin, label=label, forms=[dict(form=f, how=how) for f, how in forms], why=why,
                part=part)


def _address_forms(key):
    """Every printed spelling of a street address key ("14 ALDER CT" -> 14 alder ct, 14 alder court)."""
    from services.financial.matter_suggestions import _STREET_TYPES
    words = key.split()
    if len(words) < 3 or key.startswith('PO BOX'):
        return []
    head, kind = ' '.join(words[:-1]), words[-1]
    return [(f'{head} {spelling}', 'street address') for spelling, short in _STREET_TYPES.items() if short == kind]


def trusted_addresses(session, case_id, matter, accounts):
    """The street addresses printed on the statements of the trusted person's own accounts: key and the accounts
    that print it."""
    from services.financial import matter_suggestions as S
    kinds = {str(i.get('account_id')): i.get('kind') for i in matter.get('accounts') or [] if i.get('kind') in ADDRESS_KINDS}
    if not kinds:
        return []
    labels = {str(a['id']): a['label'] for a in accounts or []}
    out = {}
    statements = [x for x in S.statement_headers(session, case_id) if x.get('account_id') in kinds]
    for account_id, items in sorted(S._addresses(statements).items()):
        for item in items:
            address = item.get('address')
            if not address or address['key'].startswith('PO BOX'):
                continue
            entry = out.setdefault(address['key'], dict(key=address['key'], accounts=[]))
            label = f"{labels.get(account_id) or 'An account'}: {ADDRESS_KINDS[kinds[account_id]]}"
            if label not in entry['accounts']:
                entry['accounts'].append(label)
    return list(out.values())


def build_searches(matter, accounts, leads=(), *, brief=True, addresses=()):
    """The fixed list of searches for one matter (pure). ``matter`` is ``matters.matter_view``; ``accounts`` the case's
    accounts (id, label, number); ``leads`` the review's leads (amount, title). ``brief``: add the brief's confirmed
    points (names, dates, figures). The searches from the matter and the checks are the same with or without it."""
    out, seen = [], set()

    def add(item):
        if item['forms'] and item['id'] not in seen and len(out) < MAX_SEARCHES:
            seen.add(item['id'])
            out.append(item)

    role_words = {'owner': 'whose money it was', 'trusted': 'trusted with it', 'beneficiary': 'who else benefited'}
    for role in matter.get('roles') or []:
        name = (role.get('party') or {}).get('name') or ''
        add(_search('person', name, name_forms(name), f"{name}: {role_words.get(role.get('role'), 'a role')}"))
    by_id = {str(a['id']): a for a in accounts or []}
    kind_words = {'owner': "the owner's account", 'trusted_own': "the trusted person's own account",
                  'trusted_control': "under the trusted person's control", 'joint': 'held in several names',
                  'pooled': "holds several people's money"}
    for item in matter.get('accounts') or []:
        account = by_id.get(str(item.get('account_id')))
        digits = re.sub(r'\D', '', str((account or {}).get('number') or ''))
        if len(digits) < 4:
            continue
        forms = [(digits[-4:], 'last four digits of the account')]
        if len(digits) >= 6:
            forms.insert(0, (digits, 'account number'))
        add(_search('account', f'Account ending {digits[-4:]}', forms,
                    f"{(account or {}).get('label') or 'An account'}: {kind_words.get(item.get('kind'), 'an account')}"))
    for address in addresses or ():
        add(_search('address', address['key'].title(), _address_forms(address['key']),
                    'The address on the statements of ' + '; '.join(address['accounts'])))
    for item in matter.get('authority') or []:
        if item.get('not_in_production'):
            continue
        for key in ('date_from', 'date_to'):
            if item.get(key):
                add(_search('date', _day_words(item[key]), _date_forms(item[key]),
                            f"A date on Who's who: {_authority_words(item, key)}"))
        if item.get('amount_minor') and int(item['amount_minor']) >= MIN_AMOUNT_MINOR:
            add(_search('amount', _money_words(item['amount_minor']), _money_forms(item['amount_minor']),
                        f"An amount on Who's who: {_authority_words(item, None)}"))
    for role in matter.get('roles') or []:
        for key in ('effective_from', 'effective_to'):
            if role.get(key):
                add(_search('date', _day_words(role[key]), _date_forms(role[key]),
                            f"A date on Who's who: {(role.get('party') or {}).get('name')}'s role"))
    amounts = []
    for lead in leads or []:
        try:
            minor = int(lead.get('amount_minor') or 0)
        except (TypeError, ValueError):
            continue
        if lead.get('status', 'open') in ('open', 'unexplained') and minor >= MIN_AMOUNT_MINOR:
            amounts.append((minor, lead.get('title') or 'A lead'))
    for minor, title in sorted(amounts, key=lambda a: (-a[0], a[1]))[:TOP_LEADS]:
        add(_search('amount', _money_words(minor), _money_forms(minor), f'One of the largest leads: {title}'))
    for part, words in PART_WORDS.items():
        for word in words:
            add(_search('part', word, [(word, 'words of the part')], f'Words of "{PARTS[part]}"', part=part))
    if brief:
        for item in brief_searches(matter):
            add(item)
    return out


def brief_searches(matter):
    """Searches the brief's confirmed points add (a person's name, a date, a figure), each saying it is from the
    brief. Points dropped or not yet decided add nothing."""
    out = []
    for point in matter.get('brief_points') or []:
        if point.get('decision') not in ('confirmed', 'changed'):
            continue
        value = point.get('value') or {}
        kind = point.get('kind')
        quote = ((point.get('as_written') or {}).get('quote') or '').strip()
        why = f'From your brief: "{quote}"' if quote else 'From your brief'
        if kind in ('owner', 'trusted', 'beneficiary', 'person'):
            name = (value.get('party') or {}).get('name') or value.get('name') or (point.get('as_written') or {}).get('name')
            if name:
                out.append(_search('brief', name, name_forms(name), why))
        elif kind == 'date' and value.get('date'):
            out.append(_search('brief', _day_words(value['date']), _date_forms(value['date']), why))
        elif kind == 'figure' and value.get('amount_minor') and int(value['amount_minor']) >= MIN_AMOUNT_MINOR:
            out.append(_search('brief', _money_words(value['amount_minor']), _money_forms(value['amount_minor']), why))
    return out


def _day_words(iso):
    try:
        day = _dt.date.fromisoformat(str(iso)[:10])
    except ValueError:
        return str(iso)
    return f'{day.day} {day.strftime("%B")} {day.year}'


def _money_words(minor):
    whole, cents = divmod(int(minor), 100)
    return f'{whole:,}.{cents:02d}'


def _authority_words(item, key):
    from services.financial.matters import AUTHORITY_KINDS, LIFE_EVENTS
    kind = item.get('kind')
    if kind == 'life_event':
        return LIFE_EVENTS.get(item.get('event') or '', 'an event in the owner\'s life').lower()
    if kind == 'dates':
        what = item.get('what')
        return (what + ', ' if what else '') + ('access began' if key == 'date_from' else 'access ended')
    return AUTHORITY_KINDS.get(kind, 'an item').lower()


# ---------------------------------------------------------------------------
# C: filing
# ---------------------------------------------------------------------------

def file_hit(words, *, deleted=False):
    """[(rule id, part, label)] the fixed rules file this passage under (pure). ``deleted``: the record is marked deleted
    on the phone (filed under part 4 whatever its words)."""
    folded = fold(words)
    out = [(rid, part, label) for rid, part, label, pattern in _COMPILED if pattern.search(folded)]
    if deleted and not any(rid == 'hiding' for rid, _, _ in out):
        out.append(next(r[:3] for r in FILING_RULES if r[0] == 'hiding'))
    return out


# ---------------------------------------------------------------------------
# B: every kind
# ---------------------------------------------------------------------------

def _statement_file_ids(conn, case_id):
    """Files that are statements: read into the ledger, or the same bytes as one that was (a second upload)."""
    return {str(r[0]) for r in conn.execute(text(
        "SELECT f.id FROM evidence_files f WHERE f.case_id = :c AND (f.id IN (SELECT evidence_file_id FROM "
        "financial_source_documents WHERE case_id = :c AND evidence_file_id IS NOT NULL) OR f.sha256 IN (SELECT s.sha256 "
        "FROM evidence_files s JOIN financial_source_documents d ON d.evidence_file_id = s.id WHERE d.case_id = :c "
        "AND s.sha256 IS NOT NULL))"), dict(c=str(case_id)))}


def _sql_pattern(form):
    """A database regex for ``form``: any run of spaces or a line break between words (a name wrapped across a printed
    line still matches) and either apostrophe. It only chooses what to read; the whole-word check is ``_regexes``."""
    def word(p):
        out = ''.join("['\u2019]" if c == "'" else ('\\' + c if c in string.punctuation else c) for c in p)
        return out + ('\\.?' if len(p) == 1 and p.isalpha() else '')
    return '[[:space:]]+'.join(word(p) for p in form.split(' ') if p)


def _sql_match(column, search, *, prefix='f', lowered=False):
    """(SQL condition, params) true when ``column`` holds any form of ``search`` (``column`` already lower case when
    ``lowered``)."""
    col = column if lowered else f'lower({column})'
    conds = ' OR '.join(f'{col} ~ :{prefix}{i}' for i in range(len(search['forms']))) or 'false'
    return conds, {f'{prefix}{i}': _sql_pattern(f['form']) for i, f in enumerate(search['forms'])}


def _doc_kind(location, source_type, name):
    from services.evidence_page_text import reader_of
    if source_type == 'phone_text':
        return 'phone'
    loc = location or {}
    if loc.get('kind') in ('audio', 'video', 'audio_turn'):
        return 'transcript'
    if loc.get('kind') == 'image' or reader_of(loc).get('kind') == 'model':
        return 'page_image'
    return 'document'


def _window(body, start, end):
    a, b = max(0, start - WINDOW), min(len(body), end + WINDOW)
    return ('…' if a else '') + ' '.join(body[a:b].split()) + ('…' if b < len(body) else '')


def _match_spans(body_folded_regexes, body):
    """[(start, end, form, how)] in ``body`` (raw text), whole words, case-insensitive."""
    found = []
    for rank, (regex, form, how) in enumerate(body_folded_regexes):
        for m in regex.finditer(body):
            found.append((m.start(), -m.end(), rank, form, how))
    out, last_end = [], -1
    for start, neg_end, _, form, how in sorted(found):  # one span per place: the longest, then the strongest form
        if start >= last_end:
            out.append((start, -neg_end, form, how))
            last_end = -neg_end
    return out


def _regexes(search):
    """Each form as whole words; a printed line break or several spaces between words still match, and a one-letter
    initial may carry a full stop ("T. Hale")."""
    def word(p):
        return re.escape(p).replace("'", "['’]") + (r'\.?' if len(p) == 1 and p.isalpha() else '')
    return [(re.compile(r'(?<![A-Za-z0-9])' + r'\s+'.join(word(p) for p in f['form'].split(' ')) + r'(?![A-Za-z0-9])', re.I),
             f['form'], f['how']) for f in search['forms']]


def _documents(conn, case_id, searches, skip_files, stats):
    """Hits in the case's read documents (and phone conversation text), per search. Counted in the database first;
    passages read from at most MAX_DOCS_PER_SEARCH documents per search, the rest counted."""
    from services.evidence_text_search_service import _location_for_match
    rows = conn.execute(text(
        "SELECT f.id, f.original_filename, f.source_type, f.status, (t.evidence_file_id IS NOT NULL) AS has_text "
        "FROM evidence_files f LEFT JOIN evidence_document_texts t ON t.evidence_file_id = f.id "
        "WHERE f.case_id = :c AND f.deleted_at IS NULL"), dict(c=str(case_id))).fetchall()
    files = {str(r.id): r for r in rows if str(r.id) not in skip_files}
    stats['statement_files'] = sum(1 for r in rows if str(r.id) in skip_files)
    archives = [r for r in files.values() if r.source_type == 'phone_extraction'
                or (r.original_filename or '').lower().endswith(('.zip', '.ufdr', '.tar', '.7z'))]
    stats['archives'] = len(archives)
    for r in archives:
        files.pop(str(r.id), None)
    docs = [r for r in files.values() if r.source_type != 'phone_text']
    phones = [r for r in files.values() if r.source_type == 'phone_text']
    stats['document'] = dict(items=len(docs), read=sum(1 for r in docs if r.has_text),
                             not_read=sorted(r.original_filename or 'File' for r in docs if not r.has_text))
    stats['phone'] = dict(items=len(phones), read=sum(1 for r in phones if r.has_text), not_read=[])
    readable = [fid for fid, r in files.items() if r.has_text]
    if not readable or not searches:
        return {}
    found = {search['id']: [] for search in searches}
    # One pass over this case's text only, every search a column. The text index spans every case, so a search for a
    # common word through it reads other cases' documents first (measured: over 280 s on a 445-file case).
    columns, params = [], dict(c=str(case_id))
    for n, search in enumerate(searches):
        conds, ps = _sql_match('m.l', search, prefix=f's{n}_', lowered=True)
        columns.append(f'({conds}) AS s{n}')
        params.update(ps)
    rows = conn.execute(text(
        "WITH m AS MATERIALIZED (SELECT t.evidence_file_id AS id, lower(f.original_filename) AS name, "
        "lower(t.content) AS l FROM evidence_document_texts t JOIN evidence_files f ON f.id = t.evidence_file_id "
        "WHERE f.case_id = :c AND f.deleted_at IS NULL) "
        f"SELECT m.id, {', '.join(columns)} FROM m ORDER BY m.name, m.id"), params).fetchall()
    for r in rows:
        if str(r[0]) not in files:
            continue
        for n, search in enumerate(searches):
            if r[n + 1]:
                found[search['id']].append(str(r[0]))
    # Phone conversations are large: the words of a part are read only in conversations that name one of the
    # matter's people (as any search of a person found them), never across every phone (plan U10 known traps).
    named = {i for s in searches if s['origin'] in ('person', 'brief') for i in found.get(s['id']) or []}
    for search in searches:
        if search['origin'] == 'part':
            found[search['id']] = [i for i in found[search['id']] if files[i].source_type != 'phone_text' or i in named]
    wanted = sorted({i for ids in found.values() for i in ids[:MAX_DOCS_PER_SEARCH]})
    texts = {}
    if wanted:
        from postgres.models.evidence import EvidenceDocumentText as T
        query = select(T.evidence_file_id, T.content, T.source_locations).where(
            T.evidence_file_id.in_([uuid.UUID(i) for i in wanted]))
        for r in conn.execute(query):
            texts[str(r.evidence_file_id)] = (r.content or '', r.source_locations or [])
    out = defaultdict(list)
    for search in searches:
        ids = found.get(search['id']) or []
        regexes = _regexes(search)
        clipped = dict(documents=max(0, len(ids) - MAX_DOCS_PER_SEARCH), passages=0)
        for fid in ids[:MAX_DOCS_PER_SEARCH]:
            row = files[fid]
            phone = row.source_type == 'phone_text'
            # A name on a phone conversation prints on every message its owner sent: it decides which conversations
            # are read for the words of each part (above), and is not listed message by message.
            if phone and search['origin'] in ('person', 'brief') and all(f['how'] != 'amount' and f['how'] != 'date'
                                                                       for f in search['forms']):
                continue
            body, locations = texts.get(fid, ('', []))
            spans = _match_spans(regexes, body)
            pages = None if phone else _page_spans(body, locations)
            seen_pages = set()
            kept, last_end = 0, -1
            for start, end, form, how in spans:
                if start < last_end:  # inside the passage or message just kept
                    continue
                if kept >= (MAX_PASSAGES_PER_PHONE if phone else MAX_PASSAGES_PER_DOC):
                    clipped['passages'] += 1
                    continue
                loc = _location_for_match(locations, start) or {}
                kind = _doc_kind(loc, row.source_type, row.original_filename)
                page = loc.get('page_number')
                if phone and loc.get('record_uid'):
                    a, b = int(loc.get('start_char', start)), int(loc.get('end_char', end))
                    words, key, last_end = ' '.join(body[a:b].split()), f"record:{loc['record_uid']}", b
                    cite, opens = f"rec://{loc['record_uid']}", 'the phone record'
                    file_words = words
                else:
                    # one item per document page: every search that finds the page adds to it; the page's own words
                    # decide where it is filed
                    page_key = page or 1
                    if page_key in seen_pages:
                        continue
                    seen_pages.add(page_key)
                    words, key, last_end = _window(body, start, end), f'page:{fid}:{page_key}', end
                    a, b = (pages or {}).get(page_key, (0, len(body)))
                    file_words = body[a:b]
                    cite = f"doc://{fid}/{page}" if page else f"doc://{fid}"
                    opens = 'the document' + (f', page {page}' if page else '')
                label = loc.get('label') if phone else None
                out[search['id']].append(dict(
                    kind=kind, source_key=key, title=row.original_filename or 'File', page=None if phone else page,
                    cite=cite, opens=opens, words=words, file_words=file_words, form=form, how=how,
                    record_label=label,
                    deleted=bool((label and 'deleted' in label.lower()) or (phone and '[deleted]' in words.lower())),
                    read_by=_reader_words(loc), file_id=fid))
                kept += 1
        if clipped['documents'] or clipped['passages']:
            out[search['id'] + '#clipped'] = [clipped]
    return out


def _page_spans(body, locations):
    """{page: (start, end)} of each page's text in a document's text (a text with no pages is one page)."""
    spans = {}
    for loc in locations or []:
        page = loc.get('page_number')
        if page is None:
            continue
        a, b = int(loc.get('start_char', 0)), int(loc.get('end_char', 0))
        lo, hi = spans.get(int(page), (a, b))
        spans[int(page)] = (min(lo, a), max(hi, b))
    return spans or {1: (0, len(body))}


def _reader_words(loc):
    from services.evidence_page_text import reader_of
    reader = reader_of(loc) if loc else {}
    return reader.get('words') if reader.get('machine_read') else None


def _records(conn, case_id, searches, stats):
    """Hits in the case's records that are not documents: timeline entries, notes and findings, interviews, dossiers,
    text read from phone photos and voice notes, graph facts."""
    sources = {
        'timeline': ("SELECT id::text AS id, coalesce(event_snapshot->>'name', '') AS title, "
                     "concat_ws(' ', event_snapshot->>'name', event_snapshot->>'summary', event_snapshot->>'notes', "
                     "event_snapshot->>'amount', event_snapshot->>'date') AS body, "
                     "coalesce(event_snapshot->>'key', id::text) AS link FROM timeline_entries WHERE case_id = :c"),
        'note': ("SELECT id::text AS id, coalesce(title, '') AS title, concat_ws(' ', title, body) AS body, id::text AS link "
                 "FROM workspace_entries WHERE case_id = :c AND deleted_at IS NULL"),
        'interview': ("SELECT i.id::text AS id, coalesce(p.display_name, '') AS title, "
                      "concat_ws(' ', i.date_value, i.working_notes, i.participants::text) AS body, i.dossier_id::text AS link "
                      "FROM dossier_interviews i LEFT JOIN case_profiles p ON p.id = i.dossier_id WHERE i.case_id = :c"),
        'dossier': ("SELECT id::text AS id, display_name AS title, concat_ws(' ', display_name, summary, importance) AS body, "
                    "id::text AS link FROM case_profiles WHERE case_id = :c"),
        'phone_text': ("SELECT id::text AS id, CASE WHEN kind = 'transcript' THEN 'Voice note' ELSE 'Text read from an image' END "
                       "AS title, coalesce(corrected_text, text) AS body, concat(extraction_id::text, '|', file_uid::text) AS link "
                       "FROM phone_derived_texts WHERE case_id = :c AND state = 'done'"),
        'graph': ("SELECT item_key AS id, coalesce(title, '') AS title, body, cite AS link FROM embed_items "
                  "WHERE case_id = :c AND area = 'relationships'"),
    }
    out = defaultdict(list)
    for kind, sql in sources.items():
        try:
            with conn.begin_nested():
                count = conn.execute(text(f'SELECT count(*) FROM ({sql}) s'), dict(c=str(case_id))).scalar() or 0
        except Exception as exc:  # noqa: BLE001 - a kind that cannot be read is reported, never silently empty
            stats[kind] = dict(items=0, read=0, failed=str(exc).splitlines()[0][:160])
            continue
        stats[kind] = dict(items=int(count), read=int(count))
        if not count:
            continue
        for search in searches:
            conds, params = _sql_match('s.body', search)
            rows = conn.execute(text(f'SELECT * FROM ({sql}) s WHERE {conds} ORDER BY s.id LIMIT {MAX_RECORDS_PER_SEARCH + 1}'),
                                dict(params, c=str(case_id))).fetchall()
            if len(rows) > MAX_RECORDS_PER_SEARCH:
                out[search['id'] + '#clipped'].append(dict(records=kind))
            regexes = _regexes(search)
            for r in rows[:MAX_RECORDS_PER_SEARCH]:
                body = r.body or ''
                spans = _match_spans(regexes, body)
                if not spans:
                    continue
                start, end, form, how = spans[0]
                out[search['id']].append(dict(
                    kind=kind, source_key=f'{kind}:{r.id}', title=r.title or KINDS[kind], page=None,
                    cite=_record_cite(case_id, kind, r.link), opens='the ' + KINDS[kind].lower(),
                    words=_window(body, start, end), file_words=body, form=form, how=how, record_label=None, deleted=False,
                    read_by='Read by a model, not confirmed by a person' if kind in ('phone_text', 'graph') else None,
                    file_id=None, graph_key=str(r.id) if kind == 'graph' else None))
    return out


def _record_cite(case_id, kind, link):
    c = str(case_id)
    if kind == 'timeline':
        return f'/cases/{c}/timeline?event={link}'
    if kind == 'note':
        return f'/cases/{c}/workspace?view=casework&entry={link}'
    if kind in ('interview', 'dossier'):
        return f'/cases/{c}/dossiers?dossier={link}'
    if kind == 'phone_text':
        extraction, file_uid = (str(link or '') + '|').split('|')[:2]
        return f'/cases/{c}/phones/{extraction}/records/media?file={file_uid}'
    return link or None


def _graph_sources(conn, case_id, hits):
    """Point each graph fact shown at the document page it was read from (the fact's stored source location), in
    place. Returns a note when the graph could not be read, so the facts open the graph page instead."""
    keys = sorted({h['graph_key'] for h in hits if h.get('graph_key')})
    if not keys:
        return None
    try:
        from services.neo4j.driver import driver
        with driver.session(default_access_mode='READ') as session:
            rows = list(session.run("UNWIND $ids AS i MATCH ()-[r]->() WHERE elementId(r) = i "
                                    "RETURN elementId(r) AS id, r.source_locations AS loc", ids=keys))
    except Exception as exc:  # the graph store is down or slow: the facts still open the graph page
        logger.warning('evidence_parts: graph sources not read: %s', exc)
        return 'Graph facts open the graph page: the pages they were read from could not be looked up just now.'
    from services.graph_evidence import parse_locations
    found = {}
    for row in rows:
        loc = next((x for x in parse_locations(row['loc']) if x.get('source_document_id')), None)
        if loc:
            found[row['id']] = loc
    files = sorted({str(loc['source_document_id']) for loc in found.values()})
    spans = {}
    if files:
        for r in conn.execute(text("SELECT t.evidence_file_id, t.source_locations FROM evidence_document_texts t "
                                   "JOIN evidence_files f ON f.id = t.evidence_file_id WHERE f.case_id = :c "
                                   "AND CAST(t.evidence_file_id AS text) = ANY(:ids)"), dict(c=str(case_id), ids=files)):
            spans[str(r[0])] = r[1] or []
    for h in hits:
        loc = found.get(h.get('graph_key'))
        fid = str(loc['source_document_id']) if loc else None
        if not fid or fid not in spans:
            continue
        page = loc.get('page_start') if isinstance(loc.get('page_start'), int) else None
        at = loc.get('quote_start_char')
        if isinstance(at, int):
            for span in spans[fid]:
                if isinstance(span, dict) and span.get('start_char', 0) <= at < span.get('end_char', -1) \
                        and isinstance(span.get('page_number'), int):
                    page = span['page_number']
                    break
        name = loc.get('source_file') or 'the document'
        h['cite'] = f'doc://{fid}/{page}' if page else f'doc://{fid}'
        h['page'] = page
        h['opens'] = f'the page it was read from ({name}, page {page})' if page else f'the document it was read from ({name})'
    return None


def gather(conn, case_id, searches):
    """(hits per search id, coverage stats per kind, notes) for every kind."""
    stats = {}
    skip = _statement_file_ids(conn, case_id)
    found = defaultdict(list)
    for part in (_documents(conn, case_id, searches, skip, stats), _records(conn, case_id, searches, stats)):
        for key, items in part.items():
            found[key] += items
    return found, stats


# ---------------------------------------------------------------------------
# The view
# ---------------------------------------------------------------------------

def _hit_id(source_key):
    return hashlib.sha256(source_key.encode()).hexdigest()[:20]


def assemble(searches, found, stats, *, part=None, offset=0, limit=PAGE, grouper=None):
    """Hits merged (one per passage, with every search that found it), filed by part, counted, paged (pure). ``limit``
    None lists every hit. ``grouper(words, parts)`` gives (group, why) against the brief, read only to mark a hit."""
    limit = 10 ** 9 if limit is None else limit
    hits = {}
    clipped = []
    for search in searches:
        for c in found.get(search['id'] + '#clipped') or []:
            clipped.append(dict(search=search['label'], **c))
        for item in found.get(search['id']) or []:
            hid = _hit_id(item['source_key'])
            hit = hits.get(hid)
            if hit is None:
                rules = file_hit(item.get('file_words') or item['words'], deleted=item.get('deleted'))
                hit = dict(id=hid, kind=item['kind'], kind_label=KINDS[item['kind']], title=item['title'], page=item['page'],
                           cite=item['cite'], opens=item['opens'], words=item['words'], record_label=item['record_label'],
                           read_by=item['read_by'], graph_key=item.get('graph_key'), parts=sorted({p for _, p, _ in rules}),
                           rules=[dict(rule=rid, part=p, label=label) for rid, p, label in rules], matched=[])
                if grouper is not None:
                    hit['group'], hit['group_why'] = grouper(item.get('file_words') or item['words'], hit['parts'])
                hits[hid] = hit
            if not any(m['search_id'] == search['id'] for m in hit['matched']):
                hit['matched'].append(dict(search_id=search['id'], search=search['label'], origin=search['origin'],
                                           form=item['form'], how=item['how']))
    for hit in hits.values():
        if any(m['origin'] == 'address' for m in hit['matched']) and \
                not any(r['rule'] == ADDRESS_RULE[0] for r in hit['rules']):
            hit['rules'].append(dict(rule=ADDRESS_RULE[0], part=ADDRESS_RULE[1], label=ADDRESS_RULE[2]))
            hit['parts'] = sorted(set(hit['parts']) | {ADDRESS_RULE[1]})
    grouped = _group_graph_facts(hits)
    ordered = sorted(hits.values(), key=lambda h: (h['kind'], h['title'], h['page'] or 0, h['words']))
    for search in searches:
        search['hits'] = sum(1 for h in ordered if any(m['search_id'] == search['id'] for m in h['matched']))
    by_part = {p: [h for h in ordered if p in h['parts']] for p in PARTS}
    not_filed = [h for h in ordered if not h['parts']]
    kinds = []
    for kind, label in KINDS.items():
        s = stats.get(kind) or dict(items=0, read=0)
        if kind == 'page_image' or kind == 'transcript':
            s = dict(items=None, read=None)
        matched = sum(1 for h in ordered if h['kind'] == kind) + (grouped if kind == 'graph' else 0)
        entry = dict(kind=kind, label=label, items=s.get('items'), searched=s.get('read'), matched=matched,
                     not_read=s.get('not_read') or [], failed=s.get('failed'))
        if kind == 'graph' and grouped:
            entry['grouped'] = grouped
        if kind in ('page_image', 'transcript'):
            entry['note'] = 'Counted with documents; each page or passage says how it was read.'
        elif not s.get('items'):
            entry['missing'] = MISSING_WORDS[kind]
        kinds.append(entry)

    def page(items):
        return dict(count=len(items), shown=len(items[offset:offset + limit]), offset=offset,
                    hits=items[offset:offset + limit], by_kind=_by_kind(items))
    parts = []
    for p, heading in PARTS.items():
        items = by_part[p]
        entry = dict(part=p, heading=heading, **(page(items) if part in (None, p) else dict(count=len(items), shown=0,
                                                                                               offset=0, hits=[],
                                                                                               by_kind=_by_kind(items))))
        if not items:
            entry['empty'] = _empty_words(p, kinds)
        parts.append(entry)
    nf = page(not_filed) if part in (None, 0) else dict(count=len(not_filed), shown=0, offset=0, hits=[],
                                                        by_kind=_by_kind(not_filed))
    return dict(parts=parts, not_filed=nf, total=len(ordered), kinds=kinds, clipped=clipped,
                rules=[dict(rule=rid, part=p, label=label) for rid, p, label, _ in FILING_RULES]
                + [dict(rule=ADDRESS_RULE[0], part=ADDRESS_RULE[1], label=ADDRESS_RULE[2])])


def _group_graph_facts(hits):
    """A graph fact read from a document page that is already listed is shown under that page, not as a hit of its
    own: the page's words are the evidence, the fact is a model's reading of them. The page is filed under every part
    its facts are filed under too, so no part loses a hit. A fact whose page is not listed stays a hit of its own and
    opens that page. Returns how many facts were placed under a page (in place)."""
    pages = {h['cite']: h for h in hits.values() if h['kind'] != 'graph' and (h['cite'] or '').startswith('doc://')}
    for h in hits.values():
        h['graph_facts'] = []
    grouped = 0
    for hid, h in list(hits.items()):
        doc = pages.get(h['cite']) if h['kind'] == 'graph' else None
        if doc is None:
            continue
        doc['graph_facts'].append(dict(id=h['id'], title=h['title'], words=h['words'], read_by=h['read_by'],
                                       parts=h['parts'], rules=h['rules'], matched=h['matched']))
        doc['parts'] = sorted(set(doc['parts']) | set(h['parts']))
        for r in h['rules']:
            if not any(x['rule'] == r['rule'] for x in doc['rules']):
                doc['rules'].append(dict(r, label=f"{r['label']} (in a graph fact read from this page)"))
        for m in h['matched']:
            if not any(x['search_id'] == m['search_id'] for x in doc['matched']):
                doc['matched'].append(m)
        del hits[hid]
        grouped += 1
    return grouped


def _by_kind(items):
    counts = defaultdict(int)
    for h in items:
        counts[h['kind']] += 1
    return [dict(kind=k, label=KINDS[k], count=counts[k]) for k in KINDS if counts.get(k)]


def _empty_words(part, kinds):
    missing = [k['missing'] for k in kinds if k.get('missing') and k['kind'] in ('document', 'phone', 'interview', 'note')]
    unread = sum(len(k['not_read']) for k in kinds)
    words = 'Nothing found for this part.'
    if unread:
        words += f' {unread} document{"s are" if unread != 1 else " is"} not read yet, so not searched.'
    if missing:
        words += ' ' + ' '.join(missing)
    return words


def _leads(session, case_id, matter_id):
    """The review's leads (amount, title, status), or [] with the reason when they cannot be read."""
    from services.financial import leads as L
    try:
        result = L.review(session, case_id=case_id, matter_id=matter_id, max_lines=1)
    except Exception as exc:  # noqa: BLE001 - the searches from the matter still run; the screen says why
        return [], f'The leads could not be read ({str(exc)[:120]}), so their amounts were not searched.'
    return [dict(amount_minor=l.get('amount_minor'), title=l.get('title'), status=l.get('status')) for l in
            result.get('leads') or []], None


def case_account_numbers(session, case_id):
    from postgres.models.financial import FinancialAccount
    rows = session.execute(select(FinancialAccount.id, FinancialAccount.holder_name, FinancialAccount.institution_name,
                                  FinancialAccount.identifier_as_printed).where(FinancialAccount.case_id == case_id)).all()
    return [dict(id=str(r.id), number=r.identifier_as_printed or '',
                 label=' · '.join(v for v in (r.holder_name, r.institution_name, r.identifier_as_printed) if v) or 'Account')
            for r in rows]


def evidence_view(session, *, case_id, matter_id, part=None, offset=0, limit=PAGE, leads=None, grouper=None):
    """The evidence by part for one matter: the searches, every hit filed by part (paged), what was not filed,
    coverage per kind, and Loupe's readings of documents with their decisions. Read-only."""
    from services.financial import matters as M
    started = time.monotonic()
    matter_row = M._matter(session, case_id, matter_id)
    matter = M.matter_view(session, case_id, matter_row)
    accounts = case_account_numbers(session, case_id)
    notes = []
    if leads is None:
        leads, why = _leads(session, case_id, matter_row.id)
        if why:
            notes.append(why)
    try:
        with session.begin_nested():
            addresses = trusted_addresses(session, case_id, matter, accounts)
    except Exception as exc:  # noqa: BLE001 - the other searches still run; the screen says why
        logger.warning('evidence_parts: trusted addresses not read: %s', exc)
        addresses = []
        notes.append("The addresses on the trusted person's statements could not be read just now, so they were "
                      'not searched.')
    searches = build_searches(matter, accounts, leads, addresses=addresses)
    conn = session.connection()
    found, stats = gather(conn, case_id, searches)
    # every graph fact found is pointed at its page before filing, so one read from a listed page is shown under it
    why = _graph_sources(conn, case_id, [i for items in found.values() for i in items if i.get('graph_key')])
    if why:
        notes.append(why)
    view = assemble(searches, found, stats, part=part, offset=max(0, int(offset or 0)),
                    limit=None if limit is None else max(1, min(int(limit or PAGE), 200)), grouper=grouper)
    shown = [h for p in view['parts'] for h in p['hits']] + view['not_filed']['hits']
    for h in shown:
        h.pop('graph_key', None)
    readings = readings_view(session, case_id, conn=conn)
    if stats.get('archives'):
        notes.append(f"{stats['archives']} archive files (phone extractions and the like) are searched through what "
                     "was read from them, not as documents.")
    if stats.get('statement_files'):
        notes.append(f"{stats['statement_files']} statement files are read by the money checks (Follow the money, "
                     "What changed, Review), not searched here.")
    for c in [dict(t) for t in {tuple(sorted(c.items())) for c in view['clipped']}]:
        if c.get('documents'):
            notes.append(f'"{c["search"]}" is in {c["documents"]} more documents than were read for passages; '
                         'search the case for the rest.')
        if c.get('passages'):
            notes.append(f'"{c["search"]}": {c["passages"]} more passages in the same documents are not listed.')
        if c.get('records'):
            notes.append(f'"{c["search"]}" matched more than {MAX_RECORDS_PER_SEARCH} {KINDS[c["records"]].lower()} '
                         'records; the first are listed.')
    with_brief = sum(1 for s in searches if s['origin'] == 'brief')
    return dict(case_id=str(case_id), matter_id=str(matter_row.id), searches=searches,
                searches_from_brief=with_brief, **view, readings=readings, notes=notes,
                note='Every search runs on the whole case, whatever the brief says; the brief only adds searches. '
                     'A hit is a reason to look, not a finding. Each hit opens on its source.',
                seconds=round(time.monotonic() - started, 2))


# ---------------------------------------------------------------------------
# D and E: Loupe's readings of documents
# ---------------------------------------------------------------------------

_AMOUNT = r'\$?\s?(\d{1,3}(?:,\d{3})+(?:\.\d{2})?|\d+\.\d{2}|\d{3,})'
_MONTHS = ('january february march april may june july august september october november december').split()
_DATE_WORDS = (r'(?:(\d{1,2})(?:st|nd|rd|th)? (?:day of )?(' + '|'.join(_MONTHS) + r'),? (\d{4})|(' + '|'.join(_MONTHS)
               + r') (\d{1,2})(?:st|nd|rd|th)?,? (\d{4})|(\d{1,2})/(\d{1,2})/(\d{4})|(\d{4})-(\d{2})-(\d{2}))')
_CADENCE = {'month': 'monthly', 'week': 'weekly', 'year': 'yearly', 'fortnight': 'fortnightly', 'quarter': 'quarterly',
            'annum': 'yearly'}


def _minor(text_amount):
    value = text_amount.replace(',', '').replace('$', '').strip()
    if '.' in value:
        whole, cents = value.split('.', 1)
        return int(whole) * 100 + int((cents + '00')[:2])
    return int(value) * 100

# Agreed pay: a pay word, then the amount, then how often, with no other amount between them. A fee counts only as a
# named helper's fee: a care home's or a school's fee is a bill. What is paid for rent, a loan or a place is a bill too.
_PAID = (r'\b(?:pay|pays|paid|paying|salary|wages?|stipend|compensat\w+|(?:agent|attorney(?:-in-fact)?|guardian|trustee|'
         r'carer|caregiver|bookkeeper|employee|contractor)(?:\W+s)?\W+(?:\w+\W+)?fees?)\b')
_EACH = r'\s+(?:per|an?|each|every)\s+(month|week|year|fortnight|quarter|annum)\b'
_A_BILL = (r"\b(?:rent|lease|mortgage|loan|card|insurance|premium|tuition|residence|(?:care|nursing) home|facility|"
           r"out of (?:my|his|her|their|our)(?: own)? pocket)\b")
_PAY_BEFORE = re.compile(_PAID + r'([^$]{0,80}?)' + _AMOUNT + _EACH + r'(.{0,40})')
_PAY_AFTER = re.compile(_AMOUNT + _EACH + r'([^$]{0,30}?)\b(?:salary|wages?|stipend)\b')

# A move into care: the date stands beside the event, and the page is about a place that gives care.
_CARE_PAGE = re.compile(r'\b(?:(?:care|nursing|residential|retirement) home|nursing (?:and|&) rehab\w*|nursing facility|'
                        r'assisted living|long-term (?:care|room)|care residence|residential care|memory care)\b|'
                        r'\bresident:')
_HOSPITAL = re.compile(r'\b(?:inpatient|emergency (?:room|department|documentation)|attending physician|surger\w+)\b')
_ENTERED = r'\b(?:admitted|moved in(?:to)?|became a resident|residence began)\b'
_DAY_GAP = r'(?:(?!\b(?:birth|born|dob|discharged?|not)\b|\d{4}).)'
_MOVED = [re.compile(_ENTERED + _DAY_GAP + r'{0,90}?\b(?P<day>' + _DATE_WORDS + ')'),
          re.compile(r'(?<!pre-)(?<!pre )\badmission(?: date)?\s?(?::|\bon|\bis|\bwas)\s{0,2}(?P<day>' + _DATE_WORDS + ')'),
          re.compile(r'\b(?P<day>' + _DATE_WORDS + r'),?' + _DAY_GAP + r'{0,40}?' + _ENTERED)]


def agreed_pay(sentence):
    """(amount in cents, cadence) a sentence says a person is paid, or None. The sentence is already folded."""
    if re.search(r'\b(?:child|spousal) support\b|\balimony\b', sentence):
        return None
    for m in _PAY_BEFORE.finditer(sentence):
        if not re.search(_A_BILL, m.group(1) + ' ; ' + m.group(4)):
            return _minor(m.group(2)), _CADENCE[m.group(3)]
    m = _PAY_AFTER.search(sentence)
    return (_minor(m.group(1)), _CADENCE[m.group(2)]) if m else None


def moved_into_care(sentence, page):
    """The day a sentence says someone moved into care, or None: the date beside the event, never the letter's own date,
    a birth date or a hospital stay."""
    if not _CARE_PAGE.search(page) or _HOSPITAL.search(sentence):
        return None
    for pattern in _MOVED:
        m = pattern.search(sentence)
        day = _first_date(m.group('day')) if m else None
        if day:
            return day
    return None


def _date(m):
    g = m.groups()
    try:
        if g[0]:
            return _dt.date(int(g[2]), _MONTHS.index(g[1]) + 1, int(g[0]))
        if g[3]:
            return _dt.date(int(g[5]), _MONTHS.index(g[3]) + 1, int(g[4]))
        if g[6]:
            return _dt.date(int(g[8]), int(g[6]), int(g[7]))
        return _dt.date(int(g[9]), int(g[10]), int(g[11]))
    except (ValueError, TypeError):
        return None


def _sentences(page_text):
    """The page split into sentences (a line break inside a sentence joined), each folded."""
    flat = fold(page_text)
    return [s.strip() for s in re.split(r'(?<=[a-z0-9)"][.;!?])\s+(?=[a-z0-9"(])', flat) if s.strip()]


def read_page(page_text):
    """Loupe's readings of one document page (pure): [{rule, value, quote}]. Each is a reading of the words, not a
    fact, and names exactly the words it read."""
    out = []
    sentences = _sentences(page_text)
    whole = fold(page_text)
    for s in sentences:
        amounts = [m for m in re.finditer(_AMOUNT, s)]
        if re.search(r'\bapprov|\bco-?sign|second signature|\bauthori[sz]ation\b', s) and amounts and \
                re.search(r'\b(?:over|above|exceed|more than|greater than|at or above|limit)', s):
            minor = _minor(amounts[0].group(1))
            if minor >= 100:
                out.append(dict(rule='doc_approval_limit', quote=s, value=dict(kind='approval_limit', amount_minor=minor,
                                                                              currency='USD')))
        pay = None if re.search(r'\bgift', s) else agreed_pay(s)
        if pay:
            out.append(dict(rule='doc_agreed_pay', quote=s, value=dict(kind='allowed_pay', amount_minor=pay[0],
                                                                      currency='USD', cadence=pay[1])))
        if re.search(r'\bgifts?\b', s):
            cap = re.search(r'(?:not (?:to )?exceed|up to|no more than|limited to|cap of|maximum of)\s*' + _AMOUNT, s)
            habit = bool(re.search(r'made before|customary|habit|pattern of|history of|as (?:she|he|they|the principal) '
                                   r'(?:had|has|did)|consistent with|of the kind', s))
            value = dict(kind='allowed_gifts', habit_before_date=habit)
            if cap:
                value.update(amount_minor=_minor(cap.group(1)), currency='USD')
            out.append(dict(rule='doc_gifts', quote=s, value=value, complete=bool(cap or habit)))
        signed = re.search(r'\b(?:signed|executed|dated|effective|made)(?: and \w+)?(?: on| as of| this)?\s+' + _DATE_WORDS, s)
        if signed and _doc_type(whole):
            day = _first_date(s[signed.start():])
            if day:
                what = _doc_type(whole)
                out.append(dict(rule='doc_signed', quote=s, value=dict(kind='dates', date_from=day.isoformat(),
                                                                      what=f'{what} signed' if what else 'signed')))
        day = moved_into_care(s, whole)
        if day:
            out.append(dict(rule='doc_life_event', quote=s, value=dict(kind='life_event', event='moved_into_care',
                                                                      date_from=day.isoformat())))
        if amounts and re.search(r'net to client|amount due to (?:the )?client|due to client|balance due to|owed to', s):
            out.append(dict(rule='doc_owed', quote=s, value=dict(kind='owed', amount_minor=_minor(amounts[-1].group(1)),
                                                                currency='USD')))
    if any(r['rule'] == 'doc_gifts' and r.get('complete') for r in out):
        out = [r for r in out if r['rule'] != 'doc_gifts' or r.get('complete')]
    check = read_check(whole)
    if check:
        out.append(dict(rule='check_image_pair', quote=check['quote'], value=check))
    for r in out:
        r['quote'] = as_written(page_text, r['quote'])
    return out


def as_written(page_text, folded):
    """The words of ``folded`` (read in lower case with spaces made one) as the page prints them: its own capitals and
    quote marks, a line break shown as a space. ``folded`` itself when the page does not hold it."""
    if not folded:
        return folded
    marks = {' ': r'\s+', "'": "['\u2018\u2019]", '"': '["\u201c\u201d]'}
    pattern = ''.join(marks.get(c) or re.escape(c) for c in folded.strip())
    m = re.search(pattern, page_text or '', re.I)
    return ' '.join(m.group(0).split()) if m else folded


def _first_date(s):
    m = re.search(_DATE_WORDS, s)
    return _date(m) if m else None


def _doc_type(whole):
    for words, name in (('power of attorney', 'Power of attorney'), ('retainer', 'Retainer'),
                        ('engagement letter', 'Engagement letter'), ('employment', 'Employment terms'),
                        ('care agreement', 'Care agreement'), ('letters of appointment', 'Appointment'),
                        ('order appointing', 'Court order'), ('agreement', 'Agreement')):
        if words in whole:
            return name
    return None


def read_check(whole):
    """A check image's printed words (folded): number, amount, date and payee, or None (pure)."""
    if 'pay to the order of' not in whole:
        return None
    number = re.search(r'\b(?:check|cheque|no\.?|number|#)\s*#?\s*(\d{3,6})\b', whole)
    amount = re.search(r'\$\s?' + _AMOUNT[3:], whole) or re.search(_AMOUNT, whole)
    payee = re.search(r'pay to the order of\s+([a-z][a-z .,\'&-]{1,60}?)(?=\s+\$|\s+\d|\s{2,}|$)', whole)
    day = _first_date(whole)
    if not (number and amount):
        return None
    return dict(kind='check', number=number.group(1), amount_minor=_minor(amount.group(1)),
                date=day.isoformat() if day else None, payee=payee.group(1).strip() if payee else None,
                quote=whole[max(0, whole.find('pay to the order of') - 80):whole.find('pay to the order of') + 160])


def pair_check(check, rows):
    """Statement lines a check image may be the image of: the same number printed on the line, the same amount, and a
    date within 60 days of the check's date (when it has one). Pure; best first."""
    out = []
    for r in rows:
        if int(r.get('amount_minor') or 0) != check['amount_minor'] or r.get('direction') != 'debit':
            continue
        if not re.search(r'(?<!\d)0*' + re.escape(check['number'].lstrip('0')) + r'(?!\d)', r.get('description') or ''):
            continue
        if check.get('date') and r.get('chronology_date'):
            gap = abs((_dt.date.fromisoformat(r['chronology_date'][:10]) - _dt.date.fromisoformat(check['date'])).days)
            if gap > 60:
                continue
        out.append(r)
    return sorted(out, key=lambda r: (r.get('chronology_date') or '', r['key']))


def _reading_summary(rule, value, file_name, page, others=0):
    from services.financial.judgements import money
    where = f'{file_name}, page {page}' + (f' and {others} other page{"s" if others != 1 else ""}' if others else '')
    if rule == 'doc_approval_limit':
        return f'Approval limit {money(value["amount_minor"], "USD")} ({where})'
    if rule == 'doc_agreed_pay':
        from services.financial.matters import CADENCES
        return f'Agreed pay {money(value["amount_minor"], "USD")} {CADENCES.get(value["cadence"], "")} ({where})'
    if rule == 'doc_gifts':
        bits = []
        if value.get('amount_minor') is not None:
            bits.append('up to ' + money(value['amount_minor'], 'USD'))
        if value.get('habit_before_date'):
            bits.append('of the kind the owner made before')
        return 'Gifts allowed ' + (', '.join(bits) if bits else '(no cap or habit stated)') + f' ({where})'
    if rule == 'doc_signed':
        return f'{value.get("what") or "Signed"} on {_day_words(value["date_from"])} ({where})'
    if rule == 'doc_life_event':
        return f'Moved into care on {_day_words(value["date_from"])} ({where})'
    if rule == 'doc_owed':
        return f'Owed to a client: {money(value["amount_minor"], "USD")} ({where})'
    return f'Check {value.get("number")} for {money(value["amount_minor"], "USD")} ({where})'


def _page_texts(content, locations):
    """{page: text} from a document's text and its page locations (a text with no pages is page 1)."""
    pages = defaultdict(list)
    for loc in locations or []:
        page = loc.get('page_number')
        if page is None:
            continue
        start, end = int(loc.get('start_char', 0)), int(loc.get('end_char', 0))
        pages[int(page)].append((start, content[start:end]))
    if not pages:
        return {1: content}
    return {p: '\n'.join(t for _, t in sorted(parts)) for p, parts in sorted(pages.items())}


def document_readings(conn, case_id, rows=()):
    """Every reading of every read document that is not a statement or a phone conversation (each with a stable key),
    and check images paired with statement lines."""
    from services.evidence_page_text import reader_of
    skip = _statement_file_ids(conn, case_id)
    docs = conn.execute(text(
        "SELECT f.id, f.original_filename, t.content, t.source_locations FROM evidence_files f JOIN "
        "evidence_document_texts t ON t.evidence_file_id = f.id WHERE f.case_id = :c AND f.deleted_at IS NULL AND "
        "coalesce(f.source_type, '') <> 'phone_text' ORDER BY lower(f.original_filename), f.id"), dict(c=str(case_id))).fetchall()
    out = []
    for d in docs:
        if str(d.id) in skip:
            continue
        locations = d.source_locations or []
        moves = {}  # a care home prints the day of admission at the head of every page: one reading, its pages counted
        for page, page_text in _page_texts(d.content or '', locations).items():
            loc = next((l for l in locations if l.get('page_number') == page), None)
            reader = reader_of(loc) if loc else {}
            for reading in read_page(page_text):
                value = reading['value']
                if reading['rule'] == 'doc_life_event':
                    first = moves.get(value['date_from'])
                    if first is not None:
                        if page not in (first['page'], *first['other_pages']):
                            first['other_pages'].append(page)
                            first['summary'] = _reading_summary(reading['rule'], value, first['file'], first['page'],
                                                                len(first['other_pages']))
                        continue
                key = hashlib.sha256(json.dumps([str(d.id), page, reading['rule'], value], sort_keys=True,
                                                default=str).encode()).hexdigest()[:64]
                item = dict(key=key, rule=reading['rule'], rule_label=READING_RULES[reading['rule']], value=value,
                            quote=reading['quote'][:600], file_id=str(d.id), file=d.original_filename or 'File',
                            page=page, cite=f'doc://{d.id}/{page}',
                            complete=reading.get('complete', True),
                            read_from=(reader.get('words') if reader.get('machine_read') else None),
                            summary=_reading_summary(reading['rule'], value, d.original_filename or 'File', page))
                if reading['rule'] == 'doc_life_event':
                    item['other_pages'] = []
                    moves[value['date_from']] = item
                if reading['rule'] == 'check_image_pair':
                    item['lines'] = [dict(id=r['key'], date=r.get('chronology_date'), description=r.get('description'),
                                          amount_minor=r.get('amount_minor'), currency=r.get('currency'),
                                          account_label=r.get('account_label')) for r in pair_check(value, rows)[:5]]
                    item['complete'] = bool(item['lines'])
                out.append(item)
    return out


def readings_view(session, case_id, conn=None):
    """Loupe's readings with the decision a person made on each (open when none)."""
    from postgres.models.financial_matters import FinancialMatterSuggestion as S
    conn = conn or session.connection()
    readings = document_readings(conn, case_id, rows=_LazyRows(session, case_id))
    stored = {r.key: r for r in session.scalars(select(S).where(S.case_id == case_id, S.rule_id.in_(list(READING_RULES))))}
    for item in readings:
        row = stored.pop(item['key'], None)
        item.update(status=row.status if row else 'open', resolved_by=row.resolved_by if row else None,
                    resolved_at=row.resolved_at.isoformat() if row and row.resolved_at else None,
                    resolution_reason=row.resolution_reason if row else None,
                    matter_id=str(row.matter_id) if row and row.matter_id else None)
    gone = [dict(key=r.key, rule=r.rule_id, rule_label=READING_RULES.get(r.rule_id, r.rule_id), summary=r.summary,
                 status=r.status, gone=True, **{k: (r.evidence or {}).get(k) for k in ('quote', 'file', 'page', 'cite', 'value')})
            for r in stored.values() if r.status == 'confirmed']
    return dict(items=readings, gone=gone, limitation=READING_LIMITATION, rules=READING_RULES,
                counts=dict(open=sum(1 for r in readings if r['status'] == 'open'),
                            confirmed=sum(1 for r in readings if r['status'] == 'confirmed'),
                            rejected=sum(1 for r in readings if r['status'] == 'rejected')))


class _LazyRows(list):
    """The case's current payments, read only when a check image needs pairing."""

    def __init__(self, session, case_id):
        super().__init__()
        self._args, self._read = (session, case_id), False

    def _load(self):
        if not self._read:
            from services.financial.matter_suggestions import current_payments
            self.extend(current_payments(*self._args))
            self._read = True

    def __iter__(self):
        self._load()
        return super().__iter__()


def _find_reading(session, case_id, key):
    for item in readings_view(session, case_id)['items']:
        if item['key'] == key:
            return item
    raise EvidencePartsError('That reading is no longer in the documents. Reload.', 404)


def _row_for(session, case_id, item):
    from postgres.models.financial_matters import FinancialMatterSuggestion as S
    row = session.scalar(select(S).where(S.case_id == case_id, S.rule_id == item['rule'], S.key == item['key'])
                         .with_for_update())
    if row is None:
        row = S(id=uuid.uuid4(), case_id=case_id, rule_id=item['rule'], key=item['key'], status='open',
                summary=item['summary'], built_at=_dt.datetime.now(_dt.timezone.utc),
                evidence=dict(quote=item['quote'], file=item['file'], file_id=item['file_id'], page=item['page'],
                              cite=item['cite'], value=item['value'], read_from=item.get('read_from'),
                              lines=item.get('lines') or [], limitation=READING_LIMITATION,
                              rule=READING_RULES[item['rule']], proposal=_proposal(item)))
        session.add(row)
        session.flush()
    return row


def _proposal(item):
    value = dict(item['value'])
    if item['rule'] in ('doc_owed', 'check_image_pair'):
        return dict(kind='reading_connection')
    value.pop('quote', None)
    return dict(kind='authority', authority=value, source=dict(evidence_file_id=item['file_id'], page=item['page']))


def confirm_reading(session, *, case_id, matter_id, key, actor, reason='', line_id=None):
    """A person confirms Loupe's reading: an authority item citing the document page (approval limit, agreed pay,
    gifts, a signing date, a move into care), or a connection recording the reading (what a client is owed; a check
    image and the statement line the person chose)."""
    from services.financial import matters as M
    from services.financial.matter_suggestions import _resolve
    M._person(actor, "confirm Loupe's reading")
    try:
        item = _find_reading(session, case_id, key)
        if item['rule'] == 'doc_gifts' and not item.get('complete'):
            raise EvidencePartsError('This gift clause states no cap and no habit. Enter the gifts allowed by hand on '
                                     "Who's who, citing this page.")
        if item['rule'] == 'check_image_pair':
            ids = {l['id'] for l in item.get('lines') or []}
            if not ids:
                raise EvidencePartsError('No statement line matches this check image by number, amount and date.')
            if line_id is None and len(ids) == 1:
                line_id = next(iter(ids))
            if str(line_id) not in ids:
                raise EvidencePartsError('Choose the statement line this check image belongs to.')
        row = _row_for(session, case_id, item)
        if row.status != 'open':
            raise EvidencePartsError('This reading is no longer open.', 409)
        matter = M._matter(session, case_id, matter_id, lock=True)
        why = (reason or '').strip() or M.STANDARD_REASON + item['summary']
        event = _apply_reading(session, case_id, matter, row, item, actor, why, line_id)
        _resolve(row, 'confirmed', actor, (reason or '').strip())
        row.matter_id, row.adjudication_id = matter.id, event.id
        session.flush()
        result = dict(key=key, status='confirmed', matter=M.matter_view(session, case_id, matter))
        session.commit()
        return result
    except Exception:
        session.rollback()
        raise


def _apply_reading(session, case_id, matter, row, item, actor, why, line_id):
    from services.financial import matters as M
    state, _, _ = M._replay(matter, M._events(session, case_id, [matter.id]))
    stamp = dict(M._stamp(actor), suggestion_id=str(row.id))
    proposal = (row.evidence or {}).get('proposal') or _proposal(item)
    if proposal['kind'] == 'authority':
        data = dict(proposal['authority'])
        source = M.PageSource(evidence_file_id=uuid.UUID(proposal['source']['evidence_file_id']),
                              page=int(proposal['source']['page']),
                              note=f'Loupe read: "{item["quote"][:400]}"')
        checked = M.AuthorityInput(source=source, **{k: (_dt.date.fromisoformat(v) if k in ('date_from', 'date_to') else v)
                                                     for k, v in data.items()})
        stored = M._check_source(session, case_id, checked.source)
        values = checked.model_dump(mode='json', exclude={'source'})
        values = {k: v for k, v in values.items() if v not in (None, False) or k == 'not_in_production'}
        after = state['authority'] + [dict(id=str(uuid.uuid4()), source=stored, basis='reading', **values, **stamp)]
        return M._write(session, case_id=case_id, matter=matter, part='authority', before=state['authority'],
                        after=after, actor=actor, reason=why,
                        reason_kind='standard' if why.startswith(M.STANDARD_REASON) else 'typed')
    if any(c.get('suggestion_id') == str(row.id) for c in state['connections']):
        raise EvidencePartsError('That reading is already recorded.', 409)
    entry = dict(id=str(uuid.uuid4()), rule_id=row.rule_id, summary=item['summary'],
                 source=dict(evidence_file_id=item['file_id'], page=item['page'], file=item['file']),
                 quote=item['quote'][:600], **({'transaction_id': str(line_id)} if line_id else {}), **stamp)
    return M._write(session, case_id=case_id, matter=matter, part='connections', before=state['connections'],
                    after=state['connections'] + [entry], actor=actor, reason=why,
                    reason_kind='standard' if why.startswith(M.STANDARD_REASON) else 'typed')


def reject_reading(session, *, case_id, key, actor, reason=''):
    from services.financial import matters as M
    from services.financial.matter_suggestions import _resolve
    M._person(actor, "reject Loupe's reading")
    try:
        item = _find_reading(session, case_id, key)
        row = _row_for(session, case_id, item)
        if row.status != 'open':
            raise EvidencePartsError('This reading is no longer open.', 409)
        _resolve(row, 'rejected', actor, (reason or '').strip())
        session.commit()
        return dict(key=key, status='rejected')
    except Exception:
        session.rollback()
        raise


def reopen_reading(session, *, case_id, key, actor, reason=''):
    from services.financial import matters as M
    from services.financial.matter_suggestions import _resolve
    from postgres.models.financial_matters import FinancialMatterSuggestion as S
    M._person(actor, "reopen Loupe's reading")
    try:
        row = session.scalar(select(S).where(S.case_id == case_id, S.key == key, S.rule_id.in_(list(READING_RULES)))
                             .with_for_update())
        if row is None or row.status != 'rejected':
            raise EvidencePartsError('Only a rejected reading can be reopened. Change a confirmed one on Who\'s who.', 409)
        _resolve(row, 'open', actor, (reason or '').strip())
        row.resolved_by = row.resolved_by_email = row.resolved_at = row.resolution_reason = None
        session.commit()
        return dict(key=key, status='open')
    except Exception:
        session.rollback()
        raise
