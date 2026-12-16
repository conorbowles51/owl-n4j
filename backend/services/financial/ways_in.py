"""The ways in to the Embezzlement review besides a brief (fraud plan U1B, F to I): from a person or business, from an
account, from a stated figure, or from the whole production.

Read side (nothing is stored, nothing is decided):

* ``production_view``: every account of the case with its printed holder, and the money that moved between holders.
* ``person_view``: the accounts a person or business holds, the money that reached them from each other holder by
  the same routes Follow the money uses (services.financial.money_reaching.routes), and their other counterparties.
* ``account_view``: one account, its holders, the facts Loupe suggests about it, and its counterparties in and out.

Write side: ``start`` opens a matter (or adds to one) with the roles, account kinds and stated figures the person
chose, as that person's decisions, in one transaction (services.financial.matters).

How money between two accounts is found. A payment out of one account and a payment into another of the same amount
and currency, at most TRANSFER_WINDOW_DAYS apart (a check: CHECK_WINDOW_DAYS), used once. A pair is counted only when
the printed lines support it: a line prints the other account's last four digits, or names its holder, or both lines
are worded as money moved between accounts (a transfer, a wire, or a check and a deposit). A pair that shares only an
amount and a date is listed apart as not counted: on a large case equal amounts meet by chance.

Counted once. Each line is in one pair at most. Where a holder passes the same amount on within the window, the second
step is marked "passed on". The flows are never added together: money passed on in other amounts would be counted
twice, so no grand total is given. Moves between one holder's
own accounts, and between an account and one the same person holds with someone else, are listed apart and are never a
flow between people.

Holders are grouped by the name as printed, whole. Two printed names are never one person by themselves
(services.financial.printed_holders), and the same printed name may belong to two people: the screen says so.
"""
from __future__ import annotations

import bisect
import datetime as _dt
import re
import uuid
from collections import defaultdict

from pydantic import BaseModel, ConfigDict, Field, model_validator

from services.financial.money_reaching import (
    CHECK_WINDOW_DAYS, TRANSFER_WINDOW_DAYS, _CHECK, _is_p3, _line, totals)

MAX_PAGE = 200
FIRST_LINES = 50          # lines carried with a figure; the rest are read a page at a time
LIMITATION = ('These are payments and the rules that paired them. They do not say that any payment was not allowed: '
              'statements show where money went, never whether a use was permitted.')
_MOVED = re.compile(r'\b(?:TRANSFER|TRANSFERENCIA|TRASPASO|XFER|TRF|WIRE|ZELLE|SPEI)\b')
_DEPOSIT = re.compile(r'\b(?:DEPOSIT|DEPOSITO|DEP)\b')
_TAIL = re.compile(r'(?:X{2,}|\*{2,}|ENDING(?: IN)?|ACCT|ACCOUNT)\s*#?\s*(\d{4})\b')


class WaysInError(ValueError):
    def __init__(self, message, status_code=422):
        super().__init__(message)
        self.status_code = status_code


def _plain(text):
    from services.financial.matter_suggestions import plain
    return plain(text)


# ---------------------------------------------------------------------------
# Accounts and holders
# ---------------------------------------------------------------------------

def _name_key(name):
    from services.financial.matter_suggestions import _TITLES
    return ' '.join(w for w in _plain(name).split() if w not in _TITLES)


def prepare(accounts):
    """{account id: dict} with the holder group each account belongs to.

    The group is the holder as recorded for the account, the whole name: "Abelard Law PLLC" and "Abelard Law PLLC IOLTA
    Client Trust Account" are two, because money held for clients is not the firm's. Where a person linked an account
    to a holder (services.financial.account_parties), that person's decision groups it, and an unlinked account
    recorded under the same name joins when only one such person exists. Other spellings printed on its statements are
    kept to match lines, never to group. An account with no holder recorded is its own group."""
    from services.financial.matter_suggestions import name_forms
    linked = defaultdict(set)
    for a in accounts:
        for p in a.get('parties') or []:
            linked[_name_key(p['name'])].add(p['id'])
            for name in a.get('recorded') or []:
                if len(a['parties']) == 1 and len(a['recorded']) == 1:
                    linked[_name_key(name)].add(p['id'])
    out = {}
    for a in accounts:
        recorded = a.get('recorded') if a.get('recorded') is not None else a.get('holders') or []
        if a.get('parties'):
            by_key = {'party:' + p['id']: p['name'] for p in a['parties']}
        else:
            by_key = {}
            for name in recorded:
                key = _name_key(name)
                if not key:
                    continue
                people = linked.get(key) or ()
                key = 'party:' + next(iter(people)) if len(people) == 1 else key
                by_key.setdefault(key, name)
        names, keys = list(by_key.values()), frozenset(by_key)
        spellings = list(dict.fromkeys([*names, *(a.get('holders') or [])]))
        out[a['id']] = dict(id=a['id'], label=a['label'], account_type=a.get('account_type'), holders=names, keys=keys, by_key=by_key,
                            group=' + '.join(sorted(keys)) if keys else 'account:' + a['id'],
                            also_printed=[n for n in spellings if _name_key(n) not in {_name_key(x) for x in names}],
                            forms=[f for n in spellings for f, _ in name_forms(n)[1]],
                            tail=(re.findall(r'(\d{4})$', a['label']) or [None])[0])
    return out


def group_name(account):
    return ' and '.join(account['holders']) or f"{account['label']} (no holder printed)"


def relation(a, b):
    """'same' holder, 'shared' (one account is held with someone else and the two have a holder in common), 'unknown'
    (an account with no holder recorded: nothing says whether the money changed hands), or 'between'."""
    if not a['keys'] or not b['keys']:
        return 'unknown'
    if a['group'] == b['group']:
        return 'same'
    return 'shared' if a['keys'] & b['keys'] else 'between'


# ---------------------------------------------------------------------------
# Pairing every account with every other
# ---------------------------------------------------------------------------

def pair_all(accounts, rows):
    """(pairs, unsupported). Each pair: (debit row, credit row, days, basis). Better-supported pairs are made first,
    then the nearest dates, so a coincidence never takes a line its own words tie elsewhere."""
    words, days = {}, {}
    for r in rows:
        if r.get('chronology_date'):
            days[r['key']] = _dt.date.fromisoformat(r['chronology_date'][:10])
    text = lambda r: words.setdefault(r['key'], f" {_plain(r['description'])} ")
    credits = defaultdict(list)
    for i, r in enumerate(rows):
        if r.get('direction') == 'credit' and r['key'] in days and r['account_id'] in accounts and r['amount_minor']:
            credits[(r['currency'], abs(int(r['amount_minor'])))].append((days[r['key']], i, r))
    for bucket in credits.values():
        bucket.sort(key=lambda x: x[:2])

    def basis(d, c):
        a, b = accounts[d['account_id']], accounts[c['account_id']]
        td, tc = text(d), text(c)
        if (b['tail'] and b['tail'] in _TAIL.findall(td)) or (a['tail'] and a['tail'] in _TAIL.findall(tc)):
            return 0, "a line prints the other account's last four digits"
        if any(f' {f} ' in td for f in b['forms']) or any(f' {f} ' in tc for f in a['forms']):
            return 1, 'a line names the other account holder'
        from services.financial.matter_suggestions import receiver_name
        named = receiver_name(c['description'])
        if named and f' {_plain(named)} ' in td:
            return 2, f'both lines name {named}'
        if _CHECK.search(td) and _DEPOSIT.search(tc):
            return 2, 'a check and a deposit of the same amount'
        if _MOVED.search(td) and _MOVED.search(tc):
            return 2, 'both lines are worded as money moved between accounts'
        return 3, 'the same amount and dates only'

    candidates = []
    for i, d in enumerate(rows):
        if d.get('direction') != 'debit' or d['key'] not in days or d['account_id'] not in accounts:
            continue
        bucket = credits.get((d['currency'], abs(int(d['amount_minor']))))
        if not bucket:
            continue
        window = CHECK_WINDOW_DAYS if _CHECK.search(text(d)) else TRANSFER_WINDOW_DAYS
        day = days[d['key']]
        start = bisect.bisect_left(bucket, (day - _dt.timedelta(days=window), -1))
        for when, j, c in bucket[start:]:
            gap = (when - day).days
            if gap > window:
                break
            if c['account_id'] == d['account_id']:
                continue
            rank, why = basis(d, c)
            candidates.append((rank, abs(gap), gap < 0, i, j, d, c, gap, why))
    candidates.sort(key=lambda x: x[:5])
    used, pairs, unsupported = set(), [], []
    for rank, _, _, _, _, d, c, gap, why in candidates:
        if d['key'] in used or c['key'] in used:
            continue
        used.update((d['key'], c['key']))
        (pairs if rank < 3 else unsupported).append((d, c, gap, why))
    return pairs, unsupported


def mark_passed_on(pairs, days=TRANSFER_WINDOW_DAYS):
    """{debit key: the line that brought the money in}: a payment out of an account that, within the window before it,
    received the same amount from another account of the case. Each payment in is passed on once."""
    arrived = defaultdict(list)
    for d, c, _, _ in pairs:
        arrived[(c['account_id'], c['currency'], abs(int(c['amount_minor'])))].append(c)
    out, used = {}, set()
    for d, c, _, _ in sorted(pairs, key=lambda p: (p[0]['chronology_date'], p[0]['key'])):
        when = _dt.date.fromisoformat(d['chronology_date'][:10])
        for came in sorted(arrived.get((d['account_id'], d['currency'], abs(int(d['amount_minor']))), ()),
                           key=lambda r: (r['chronology_date'], r['key']), reverse=True):
            gap = (when - _dt.date.fromisoformat(came['chronology_date'][:10])).days
            if came['key'] not in used and 0 <= gap <= days:
                used.add(came['key'])
                out[d['key']] = came
                break
    return out


def _pair(d, c, gap, why, passed=None):
    return dict(out=_line(d), into=_line(c), days=gap, why=why, paid_in=_line(passed) if passed else None)


def flows(accounts, rows):
    """Everything the whole-production view shows about money between accounts."""
    pairs, unsupported = pair_all(accounts, rows)
    between = [p for p in pairs if relation(accounts[p[0]['account_id']], accounts[p[1]['account_id']]) == 'between']
    passed = mark_passed_on(between)
    grouped, apart = defaultdict(list), dict(same=[], shared=[], unknown=[])
    for d, c, gap, why in pairs:
        a, b = accounts[d['account_id']], accounts[c['account_id']]
        kind = relation(a, b)
        if kind == 'between':
            grouped[(a['group'], b['group'])].append(_pair(d, c, gap, why, passed.get(d['key'])))
        else:
            apart[kind].append(_pair(d, c, gap, why))
    return dict(between=dict(grouped), own=apart['same'], shared=apart['shared'], unknown=apart['unknown'],
                unsupported=[_pair(*p) for p in unsupported
                             if relation(accounts[p[0]['account_id']], accounts[p[1]['account_id']]) != 'same'])


def _figures(pairs, first=0):
    figure = totals([p['out'] for p in pairs])
    if first:
        pairs = sorted(pairs, key=lambda p: (p['out']['date'] or '', p['out']['id']))
        figure.update(pairs=pairs[:first], pairs_shown=min(len(pairs), first))
    return figure


def _largest(figure):
    """The order of the list: the largest figure in any one currency first. Currencies are never added."""
    return max([0, *figure['counted'].values(), *figure['p3']['totals'].values()])


def production(accounts, rows, total_accounts=None):
    """Every account with its holder, and the flows between holders, largest first. Each figure carries its first
    FIRST_LINES pairs; ``flow_lines`` pages through the rest."""
    people = prepare(accounts)
    found = flows(people, rows)
    first_of = {}
    for a in people.values():
        first_of.setdefault(a['group'], a)
    held = defaultdict(list)
    for a in people.values():
        held[a['group']].append(a)
    counts, spans = defaultdict(int), {}
    for r in rows:
        counts[r['account_id']] += 1
        day = (r.get('chronology_date') or '')[:10]
        if day:
            lo, hi = spans.get(r['account_id'], (day, day))
            spans[r['account_id']] = (min(lo, day), max(hi, day))
    listed = []
    for (source, target), pairs in found['between'].items():
        figure = _figures(pairs, FIRST_LINES)
        passed = [p for p in pairs if p['paid_in']]
        listed.append(dict(from_key=source, to_key=target, from_name=group_name(first_of[source]),
                           to_name=group_name(first_of[target]), **figure, passed_on=_figures(passed)))
    listed.sort(key=lambda f: (-_largest(f), f['from_name'], f['to_name']))
    holders = [dict(key=key, name=group_name(items[0]), holders=items[0]['holders'], printed=bool(items[0]['holders']),
                    accounts=[dict(id=a['id'], label=a['label'], account_type=a['account_type'], also_printed=a['also_printed'], payments=counts[a['id']],
                                   first=spans.get(a['id'], (None, None))[0], last=spans.get(a['id'], (None, None))[1])
                              for a in sorted(items, key=lambda a: (a['label'], a['id']))])
               for key, items in held.items()]
    holders.sort(key=lambda h: (not h['printed'], h['name'].casefold(), h['key']))
    return dict(holders=holders, accounts=len(people), accounts_as_recorded=total_accounts or len(people),
                payments=len(rows), flows=listed, flow_count=len(listed),
                own_moves=_figures(found['own'], FIRST_LINES), shared_moves=_figures(found['shared'], FIRST_LINES),
                unknown_moves=_figures(found['unknown'], FIRST_LINES),
                not_counted=_figures(found['unsupported'], FIRST_LINES),
                rules=dict(transfer_window_days=TRANSFER_WINDOW_DAYS, check_window_days=CHECK_WINDOW_DAYS),
                limitation=LIMITATION)


def flow_lines(accounts, rows, *, kind, from_key=None, to_key=None, from_account=None, to_account=None, offset=0, limit=50):
    """One page of the pairs behind a figure of ``production``, with the total."""
    found = flows(prepare(accounts), rows)
    if kind == 'between':
        pairs = found['between'].get((from_key, to_key), [])
    else:
        pairs = found[{'own': 'own', 'shared': 'shared', 'unknown': 'unknown', 'amount_only': 'unsupported'}[kind]]
    pairs = [p for p in pairs if from_account in (None, p['out']['account_id']) and to_account in (None, p['into']['account_id'])]
    return _page(sorted(pairs, key=lambda p: (p['out']['date'] or '', p['out']['id'])), offset, limit, 'pairs')


# ---------------------------------------------------------------------------
# The other side of an account's lines
# ---------------------------------------------------------------------------

def _other_names(people):
    """{last word of a printed form: [(form, how it matched, account)]} over every holder, to find a holder named on a
    line without trying each one."""
    from services.financial.matter_suggestions import name_forms
    index = defaultdict(list)
    for a in people.values():
        for name in [*a['holders'], *a['also_printed']]:
            for form, how in name_forms(name)[1]:
                index[form.split()[-1]].append((form, how, a))
    return index


def counterparties(ids, people, rows, found, named):
    """{'in': [...], 'out': [...]}: who the accounts ``ids`` were paid by and paid, largest first. A line paired with
    an account of the case sits under that account's holder. Another line sits under the name it prints, as the
    Transactions table reads it (``named``: payment id -> name), and says when that name is a holder in the case whose
    account shows no matching line. A line that prints no name is listed as such, never guessed."""
    partner = {}
    for p in [x for group in found['between'].values() for x in group] + found['own'] + found['shared'] + found['unknown']:
        partner[p['out']['id']], partner[p['into']['id']] = p['into'], p['out']
    index = _other_names(people)
    groups = {'in': {}, 'out': {}}
    for r in rows:
        if r['account_id'] not in ids or r.get('direction') not in ('debit', 'credit'):
            continue
        side = groups['out' if r['direction'] == 'debit' else 'in']
        other = partner.get(r['key'])
        if other:
            a = people[other['account_id']]
            mine = people[r['account_id']]
            key = ('holder', a['group'])
            entry = side.setdefault(key, dict(name=group_name(a), kind='holder', holder_key=a['group'], accounts={},
                                              relation=relation(mine, a), how=None, lines=[]))
            entry['accounts'][a['id']] = a['label']
        else:
            text = f" {_plain(r['description'])} "
            hit = next((x for w in text.split() for x in index.get(w, ())
                        if f' {x[0]} ' in text and x[2]['group'] != people[r['account_id']]['group']), None)
            name = named.get(r['key'])
            if hit:
                a = hit[2]
                key = ('named', a['group'])
                entry = side.setdefault(key, dict(name=group_name(a), kind='named_holder', holder_key=a['group'], accounts={},
                                                  relation=None, how=hit[1], lines=[]))
                entry['accounts'][a['id']] = a['label']
            else:
                key = ('name', _name_key(name)) if name else ('none', 'check' if _CHECK.search(text) else '')
                entry = side.setdefault(key, dict(
                    name=name or ('Checks (the payee is not printed on the line)' if _CHECK.search(text) else 'No name printed'),
                    kind='name' if name else 'no_name', holder_key=None, accounts={}, relation=None, how=None, lines=[]))
        entry['lines'].append(_line(r))
    out = {}
    for way, entries in groups.items():
        listed = []
        for key, e in entries.items():
            lines = sorted(e.pop('lines'), key=lambda l: (l['date'] or '', l['id']))
            listed.append(dict(e, key='|'.join(key), accounts=[dict(id=i, label=l) for i, l in sorted(e['accounts'].items())],
                               lines=lines, **totals(lines)))
        listed.sort(key=lambda e: (-_largest(e), e['name'].casefold(), e['key']))
        out[way] = listed
    return out


def _first_lines(sides):
    return {way: [dict(e, lines=e['lines'][:FIRST_LINES], lines_shown=min(len(e['lines']), FIRST_LINES)) for e in entries]
            for way, entries in sides.items()}


# ---------------------------------------------------------------------------
# From an account
# ---------------------------------------------------------------------------

def _suggested_kinds(accounts, suggestions):
    """{account id: [{kind, reason, suggestion_id, status}]} from Loupe's suggestions about an account."""
    out = defaultdict(list)
    for s in suggestions:
        proposal = (s.get('evidence') or {}).get('proposal') or {}
        if proposal.get('kind') == 'account_kind' and s.get('status') in ('open', 'confirmed'):
            out[str(proposal.get('account_id'))].append(dict(kind=proposal.get('account_kind'), reason=s['summary'],
                                                             suggestion_id=s['id'], status=s['status']))
    return out


def _account_facts(a, rows, kinds, root):
    mine = [r for r in rows if r['account_id'] == a['id']]
    days = sorted((r['chronology_date'] or '')[:10] for r in mine if r.get('chronology_date'))
    facts, seen = [], set()
    for raw, found in kinds.items():
        if root.get(raw, raw) == a['id']:
            for f in found:
                if f['kind'] not in seen:
                    seen.add(f['kind'])
                    facts.append(f)
    return dict(id=a['id'], label=a['label'], account_type=a['account_type'], holders=a['holders'],
                also_printed=a['also_printed'], holder_key=a['group'], payments=len(mine), first=days[0] if days else None,
                last=days[-1] if days else None, suggested=facts)


def account_side(accounts, rows, account_id, *, named=None, suggestions=(), root=None):
    people = prepare(accounts)
    root = root or {}
    account_id = root.get(str(account_id), str(account_id))
    if account_id not in people:
        raise WaysInError('That account is not in this case.', 404)
    found = flows(people, rows)
    sides = counterparties({account_id}, people, rows, found, named or {})
    return dict(account=_account_facts(people[account_id], rows, _suggested_kinds(accounts, suggestions), root),
                **sides, limitation=LIMITATION)


# ---------------------------------------------------------------------------
# From a person or business
# ---------------------------------------------------------------------------

def _person_key(people, name, party_id):
    """The holder key of a person chosen by id or typed by name: an id's own accounts first, else the accounts held
    under exactly this name."""
    key = 'party:' + str(party_id) if party_id else None
    if key and any(key in a['keys'] for a in people.values()):
        return key
    want = _name_key(name)
    return next((k for a in people.values() for k, held in a['by_key'].items() if _name_key(held) == want), key or want)


def person_side(accounts, rows, name, *, party_id=None, named=None, suggestions=(), root=None):
    """The accounts ``name`` holds, alone or with someone else; the money that reached them from each other holder, by
    the routes Follow the money reads (the same function, so the figures agree); who else they paid and were paid by;
    and the accounts one step behind, which paid the accounts that paid them."""
    from services.financial.matter_suggestions import name_forms
    from services.financial.money_reaching import routes
    people, root = prepare(accounts), root or {}
    key = _person_key(people, name, party_id)
    sole = {i for i, a in people.items() if a['keys'] == frozenset({key})}
    shared = {i for i, a in people.items() if key in a['keys'] and len(a['keys']) > 1}
    forms = [f for f, _ in name_forms(name)[1]]
    found = flows(people, rows)

    # Every other holder with money between them: one run of Follow the money's routes each, the other holder's
    # accounts as the owner's, theirs as their own, and an account both hold as held in several names.
    groups = defaultdict(set)
    for i, a in people.items():
        if i not in sole and i not in shared and a['keys']:
            groups[a['group']].add(i)
    touched = {g for (s, t) in found['between'] for g in (s, t) if t in {people[i]['group'] for i in sole}}
    named_by = set()
    if forms:
        for r in rows:
            if r.get('direction') == 'debit' and r['account_id'] not in sole | shared and people.get(r['account_id'], {}).get('keys'):
                if any(f' {f} ' in f" {_plain(r['description'])} " for f in forms):
                    named_by.add(people[r['account_id']]['group'])
    co_held = {g for g, ids in groups.items() if any(people[i]['keys'] & people[j]['keys'] for i in ids for j in shared)}
    # Where each paired line's other side sits, so a run between two holders never takes a line that belongs with a
    # third: a payment to a company and the company's own payment on to them are not a direct payment.
    across = {}
    for p in [x for pairs in found['between'].values() for x in pairs] + found['own'] + found['shared'] + found['unknown']:
        across[p['out']['id']], across[p['into']['id']] = p['into']['account_id'], p['out']['account_id']
    reached = []
    for group in sorted((touched | named_by | co_held) & set(groups)):
        theirs = groups[group]
        both = {j for j in shared if any(people[i]['keys'] & people[j]['keys'] for i in theirs)}
        kinds = {**{i: 'owner' for i in theirs}, **{i: 'joint' for i in both}, **{i: 'trusted_own' for i in sole}}
        first = people[next(iter(sorted(theirs)))]
        state = dict(roles=[dict(id='owner', role='owner', party=dict(id=None, name=group_name(first))),
                            dict(id='person', role='trusted', party=dict(id=None, name=name))],
                     accounts=[dict(account_id=i, kind=k) for i, k in kinds.items()])
        listed = [dict(id=a['id'], label=a['label'], account_type=a['account_type'], holders=a['holders'] + a['also_printed'])
                  for i, a in people.items() if i in kinds]
        view = routes(state, listed, [r for r in rows if r['account_id'] in kinds
                                       and across.get(r['key'], r['account_id']) in kinds], [])
        person = view['people'][0] if view['people'] else None
        if person and (person['total']['count'] or person['returned']['count']):
            reached.append(dict(from_name=group_name(first), from_key=group, accounts=[dict(id=i, label=people[i]['label']) for i in sorted(theirs)],
                                joint_accounts=[dict(id=i, label=people[i]['label']) for i in sorted(both)], person=person))
    reached.sort(key=lambda r: (-_largest(r['person']['total']), r['from_name']))

    paying = {p['out']['account_id'] for (s, t), pairs in found['between'].items() for p in pairs if p['into']['account_id'] in sole}
    behind = defaultdict(list)
    for (s, t), pairs in found['between'].items():
        for p in pairs:
            if p['into']['account_id'] in paying and p['out']['account_id'] not in sole | shared:
                behind[(p['out']['account_id'], p['into']['account_id'])].append(p)
    behind = [dict(account=dict(id=o, label=people[o]['label'], holders=people[o]['holders']),
                   into=dict(id=t, label=people[t]['label'], holders=people[t]['holders']), from_key=people[o]['group'],
                   to_key=people[t]['group'], **_figures(pairs, FIRST_LINES))
              for (o, t), pairs in behind.items()]
    behind.sort(key=lambda b: (-_largest(b), b['account']['label']))
    kinds = _suggested_kinds(accounts, suggestions)
    sides = counterparties(sole, people, rows, found, named or {}) if sole else {'in': [], 'out': []}
    words = {*forms, _plain(name)}
    about = [s for s in suggestions if s.get('status') in ('open', 'confirmed') and (
        any(f' {w} ' in f" {_plain(s['summary'])} " for w in words if w)
        or any(root.get(str(a.get('id')), str(a.get('id'))) in sole | shared for a in (s.get('evidence') or {}).get('accounts') or [])
        or root.get(str(((s.get('evidence') or {}).get('proposal') or {}).get('account_id'))) in sole | shared)]
    return dict(name=name, party_id=str(party_id) if party_id else None, holder_key=key,
                accounts=[_account_facts(people[i], rows, kinds, root) for i in sorted(sole, key=lambda i: people[i]['label'])],
                shared_accounts=[_account_facts(people[i], rows, kinds, root) for i in sorted(shared, key=lambda i: people[i]['label'])],
                reached=reached, behind=behind, **sides, suggestions=about,
                rules=dict(transfer_window_days=TRANSFER_WINDOW_DAYS, check_window_days=CHECK_WINDOW_DAYS),
                limitation=LIMITATION)


# ---------------------------------------------------------------------------
# Reading the case
# ---------------------------------------------------------------------------

def read_case(session, case_id):
    """(accounts, rows, accounts as recorded): accounts a person consolidated read as one, and the current payments,
    so only corrected values count."""
    from services.financial.account_consolidation import canonical_map
    from services.financial.account_parties import _account_party_state
    from services.financial.matter_suggestions import current_payments, split_holders
    from services.financial.money_reaching import _accounts, consolidate
    accounts = _accounts(session, case_id)
    state = {a['id']: a for a in _account_party_state(session, case_id=case_id)['accounts']}
    for a in accounts:
        saved = state.get(a['id']) or {}
        a['recorded'] = split_holders(saved.get('holder_as_recorded')) if saved.get('holder_as_recorded') else []
        a['parties'] = saved.get('holder_parties') or []
    _, merged, rows, _ = consolidate({}, accounts, current_payments(session, case_id), [], canonical_map(session, case_id))
    return merged, rows, len(accounts)


def production_view(session, *, case_id):
    accounts, rows, recorded = read_case(session, case_id)
    return dict(case_id=str(case_id), **production(accounts, rows, recorded))


def production_lines(session, *, case_id, kind, from_key=None, to_key=None, from_account=None, to_account=None, offset=0, limit=50):
    accounts, rows, _ = read_case(session, case_id)
    return flow_lines(accounts, rows, kind=kind, from_key=from_key, to_key=to_key, from_account=from_account, to_account=to_account,
                      offset=offset, limit=limit)


def _line_names(session, case_id, rows, ids):
    """{payment id: name of the other side} for the lines of ``ids``: a person's saved name, else the printed
    counterparty, else Loupe's reading, as the Transactions table shows them (services.financial.paid_for)."""
    from sqlalchemy import select
    from postgres.models.financial import FinancialAccount as A, FinancialTransaction as T
    from services.financial.account_consolidation import expand_account_ids
    from services.financial.paid_for import _payee
    if not ids:
        return {}
    labels = T.metadata_['investigation_labels']
    query = (select(T.id, T.counterparty_raw, labels['to_name'].as_string(), labels['from_name'].as_string(), A.account_type,
                    A.institution_name)
             .join(A, A.id == T.account_id).where(T.case_id == case_id, T.superseded_by_id.is_(None),
                                                  T.account_id.in_(expand_account_ids(session, case_id, ids))))
    extra = {str(r[0]): r for r in session.execute(query)}
    out = {}
    for r in rows:
        x = extra.get(r['key'])
        if r['account_id'] not in ids or x is None:
            continue
        saved = x[2] if r['direction'] == 'debit' else x[3]
        out[r['key']] = _payee(dict(r, saved_name=saved if saved and saved.strip() else None,
                                    counterparty_raw=x[1] if x[1] and x[1].strip() else None,
                                    account_type=getattr(x[4], 'value', x[4]), institution=x[5]))[1]
    return out


def _context(session, case_id):
    from services.financial.account_consolidation import canonical_map
    from services.financial.matter_suggestions import suggestions_view
    accounts, rows, _ = read_case(session, case_id)
    # As last built: a read never rebuilds suggestions (Who's who does, when the case changed).
    suggestions = suggestions_view(session, case_id=case_id, rebuild=False)['suggestions']
    return accounts, rows, suggestions, {str(k): str(v) for k, v in canonical_map(session, case_id).items()}


def account_view(session, *, case_id, account_id):
    accounts, rows, suggestions, root = _context(session, case_id)
    mine = root.get(str(account_id), str(account_id))
    result = account_side(accounts, rows, mine, named=_line_names(session, case_id, rows, {mine}), suggestions=suggestions, root=root)
    return {**result, **_first_lines({k: result[k] for k in ('in', 'out')}), 'case_id': str(case_id)}


def _find_person(session, case_id, name, party_id):
    from services.financial.matters import _parties
    if party_id:
        party = _parties(session, case_id)[1].get(str(party_id))
        if party is None:
            raise WaysInError('That person or business is not in this case.', 404)
        return party['name']
    if not (name or '').strip():
        raise WaysInError('Choose a person or business, or type a name.')
    return ' '.join(name.split())


def _person(session, case_id, name, party_id):
    name = _find_person(session, case_id, name, party_id)
    accounts, rows, suggestions, root = _context(session, case_id)
    people = prepare(accounts)
    key = _person_key(people, name, party_id)
    ids = {i for i, a in people.items() if key in a['keys']}
    return person_side(accounts, rows, name, party_id=party_id, suggestions=suggestions, root=root,
                       named=_line_names(session, case_id, rows, ids))


def person_view(session, *, case_id, name=None, party_id=None):
    result = _person(session, case_id, name, party_id)
    return {**result, **_first_lines({k: result[k] for k in ('in', 'out')}), 'case_id': str(case_id)}


def counterparty_lines(session, *, case_id, way, key, account_id=None, name=None, party_id=None, offset=0, limit=50):
    """One page of the lines behind one counterparty of ``account_view`` or ``person_view``."""
    if account_id:
        accounts, rows, suggestions, root = _context(session, case_id)
        mine = root.get(str(account_id), str(account_id))
        result = account_side(accounts, rows, mine, named=_line_names(session, case_id, rows, {mine}), root=root)
    else:
        result = _person(session, case_id, name, party_id)
    entry = next((e for e in result[way] if e['key'] == key), None)
    return _page(entry['lines'] if entry else [], offset, limit, 'lines')


def choices(session, *, case_id):
    """The people and businesses to start from: every account holder and everyone a person linked, by name, with how
    many accounts each holds. Reads no payments, so it opens at once on a large case."""
    from services.financial.account_parties import _account_party_state
    from services.financial.matter_suggestions import split_holders
    from services.financial.matters import _parties
    accounts = _account_party_state(session, case_id=case_id)['accounts']
    prepared = prepare([dict(id=a['id'], label=a['institution'] or 'Account', holders=[], parties=a['holder_parties'],
                             recorded=split_holders(a['holder_as_recorded']) if a['holder_as_recorded'] else [])
                        for a in accounts if a['canonical_id'] == a['id']])
    people = {}
    for a in prepared.values():
        for key, name in a['by_key'].items():
            entry = people.setdefault(key, dict(party_id=key[6:] if key.startswith('party:') else None, name=name, accounts=0))
            entry['accounts'] += 1
    for p in _parties(session, case_id)[0]['parties']:
        if 'party:' + p['id'] not in people and _name_key(p['name']) not in people:
            people['party:' + p['id']] = dict(party_id=p['id'], name=p['name'], accounts=0)
    listed = sorted(people.values(), key=lambda p: (-p['accounts'], p['name'].casefold()))
    return dict(case_id=str(case_id), people=listed, total=len(listed))


def _page(items, offset, limit, name):
    limit = max(1, min(int(limit), MAX_PAGE))
    offset = max(0, int(offset))
    shown = items[offset:offset + limit]
    return {name: shown, 'total': len(items), 'offset': offset, 'shown': len(shown)}


# ---------------------------------------------------------------------------
# Starting a matter from what the person chose
# ---------------------------------------------------------------------------

class StartInput(BaseModel):
    """What a person chose on one of the ways in. With ``matter_id``, it is added to that matter at the revision they
    saw; without, a new matter is started. Everything here is the person's own choice: a suggestion is never filled
    in for them."""
    model_config = ConfigDict(extra='forbid')
    way: str = Field(pattern='^(brief|person|account|stated|production)$')
    title: str | None = Field(default=None, min_length=1, max_length=200)
    matter_id: uuid.UUID | None = None
    expected_revision: int | None = Field(default=None, ge=0, strict=True)
    # Typed as plain dicts here and validated by the matter's own request models, so there is one set of rules.
    brief: str | None = Field(default=None, min_length=1, max_length=20000)
    roles: list[dict] = Field(default_factory=list, max_length=20)
    accounts: list[dict] = Field(default_factory=list, max_length=50)
    stated: list[dict] = Field(default_factory=list, max_length=200)

    @model_validator(mode='after')
    def something(self):
        if not (self.roles or self.accounts or self.stated or self.brief):
            raise ValueError('Write a brief, choose a role, say whose an account is, or enter a figure first.')
        if (self.matter_id is None) != (self.expected_revision is None):
            raise ValueError('Reload the matter before adding to it.')
        return self


WAY_REASONS = {'brief': 'Wrote the brief', 'person': 'Started from a person or business', 'account': 'Started from an account',
               'stated': 'Started from a stated figure', 'production': 'Started from the whole production'}


def start(session, *, case_id, request: StartInput, actor):
    """Open a matter, or add to one, with what the person chose, in one transaction: either every choice is recorded
    or none is. Each is an ordinary matter decision with its own history row."""
    from pydantic import ValidationError
    from services.financial import matters as M
    M._person(actor, 'start a matter')
    reason = WAY_REASONS[request.way]
    try:
        changes = [M.MatterChange(expected_revision=0, reason=reason, brief=request.brief)] if request.brief else []
        changes += [M.MatterChange(expected_revision=0, reason=reason, add_role=r) for r in request.roles]
        changes += [M.MatterChange(expected_revision=0, reason=reason, account_kind=a) for a in request.accounts]
        if request.stated:
            changes.append(M.MatterChange(expected_revision=0, reason=reason, add_stated=request.stated))
    except ValidationError as exc:
        first = exc.errors()[0]
        raise WaysInError(str(first.get('msg') or 'Check the entries.').removeprefix('Value error, ')) from exc
    try:
        if request.matter_id is None:
            matter = M.new_matter(session, case_id=case_id, title=request.title, actor=actor)
        else:
            matter = M._matter(session, case_id, request.matter_id, lock=True)
            if M._replay(matter, M._events(session, case_id, [matter.id]))[2] != request.expected_revision:
                raise M.MatterError('This matter changed. Reload before saving.', 409)
        for change in changes:
            state = M._replay(matter, M._events(session, case_id, [matter.id]))[0]
            part, after = M._apply(session, case_id, state, change, actor)
            M._write(session, case_id=case_id, matter=matter, part=part, before=state[part], after=after, actor=actor,
                     reason=reason, reason_kind='standard')
            session.flush()
        view = M.matter_view(session, case_id, matter)
        session.commit()
        return view
    except Exception:
        session.rollback()
        raise
