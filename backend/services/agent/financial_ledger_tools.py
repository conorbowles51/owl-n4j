"""Read-only, bounded investigator access to the relational Financial ledger.

The caller supplies an authorized case and a dedicated read session. This module
does not use the graph, import records, infer missing months, or convert money.
Pagination re-captures the complete bounded population and rejects changed
revisions, rather than presenting a page as a complete analysis.
"""
from collections import Counter
from copy import deepcopy
from datetime import date
from hashlib import sha256
import json
import logging
from uuid import UUID

from sqlalchemy import select

from postgres.models.evidence import EvidenceFile
from postgres.models.financial import FinancialAccount, FinancialSourceDocument, FinancialStatementPeriod
from services.financial.account_consolidation import expand_account_ids, bank_key
from services.financial.account_selection import holder_account_ids
from services.financial.candidate_store import _account_statement_periods, CandidateStoreError
from services.financial.ledger_summary import LedgerSummaryError, ledger_summary
from services.financial.ledger_table_view import LedgerTableView, capture_table_view, _period
from services.financial.working_totals import working_totals_from_readings
from services.financial.money import get_currency, MoneyError

log = logging.getLogger(__name__)

MAX_CONTEXT_ROWS = 10000
MAX_INCOMPLETE_RECORDS = 100000
MAX_PAGE_SIZE = 100
LIMITATION = (
    'Current imported ledger only. Working totals include admitted P3 readings; '
    'verified totals use the existing included proof classes. Currency and account '
    'type totals are separate exact minor units, with no FX conversion. Credits '
    'and debits are account postings: card postings are not bank cash flow. Net '
    'postings are not balances; transfers are not matched or netted. Registered '
    'periods and zero-payment accounts do not establish complete extraction or '
    'confirmed inactivity. Source links identify registered same-case Evidence; '
    'original accessibility and file digests are not checked by this metadata read. '
    'Unprocessed Evidence is outside this ledger read.'
)


COUNTERPARTY_GROUPING = (
    'Counterparty groups are by label, not identity, unless group_basis is reviewed_identity: a label group '
    '(exact_displayed_label) gathers the payments on the selected accounts that show that name, whoever it is; '
    'it is not money between two parties. Each group covers the selected accounts\' own statements only. For money '
    'between two parties use get_money_between, which reads both sides by reviewed identity.')


class FinancialLedgerToolError(LedgerSummaryError):
    """Invalid input or inconsistent saved scope, without a partial result."""


def _uuid(value):
    try:
        return value if isinstance(value, UUID) else UUID(value)
    except (TypeError, ValueError, AttributeError) as exc:
        raise FinancialLedgerToolError('Use a valid case or account identifier.') from exc


def _is_uuid(value):
    try:
        UUID(str(value))
    except ValueError:
        return False
    return True


def _day(value):
    if value is None or value == '':
        return None
    if type(value) is date:
        return value
    try:
        parsed = date.fromisoformat(value)
        if parsed.isoformat() != value:
            raise ValueError()
        return parsed
    except (ValueError, TypeError) as exc:
        raise FinancialLedgerToolError('Use calendar dates in YYYY-MM-DD format.') from exc


def _unavailable(case_id, reason, *, code='unavailable'):
    return dict(schema='loupe.agent.financial_ledger/1', case_id=str(case_id), available=False,
        reason=reason, reason_code=code, revision=None, ledger_revision=None, total_matching=None, returned=0,
        has_more=False, next_offset=None, items=[], totals=[], coverage=None,
        applied=False, limitation=LIMITATION)


def _account_type(value):
    return value or 'unknown'


def _currency_exponent(value):
    try:
        return get_currency(value).exponent
    except (MoneyError, AttributeError, TypeError):
        # Unreadable incomplete/excluded context remains explicitly unknown.
        return None


def _totals(readings, group_by=None, behind=None):
    """``behind``: given a group's readings, the open judgement calls its figure rests on (agent-ledger E)."""
    groups = {}
    for reading in readings:
        row = reading['row']
        group = None
        if group_by == 'account':
            group = row.get('canonical_account_id') or row['account_id']
        elif group_by == 'month':
            group = _period(row)
        elif group_by == 'category':
            group = row.get('category') or 'Uncategorized'
        elif group_by in ('counterparty', 'counterparty_month'):
            link = row.get('counterparty_link')
            label = row.get('to_name' if row['direction'] == 'debit' else 'from_name')
            if label is None:
                label = row.get('counterparty_raw')
            group = (f"identity:{link['kind']}:{link['id']}" if link else
                'label:' + json.dumps(label, ensure_ascii=False))
            if group_by == 'counterparty_month':
                # lx-agentfit M: totals per counterparty for each month in one read.
                group = f"{group}|month:{_period(row)}"
        key = (row['currency'], _account_type(row.get('account_type')), group)
        entry = groups.setdefault(key, dict(currency=key[0], account_type=key[1], group=group,
            currency_exponent=_currency_exponent(key[0]),
            transaction_count=0, credits_minor=0, debits_minor=0, account_ids=set(),
            source_document_ids=set(), statement_period_ids=set(), banks=set()))
        if group_by == 'account':
            entry['group_label'] = row.get('canonical_account_label') or row.get('account_label') or group
        if group_by in ('counterparty', 'counterparty_month'):
            entry['group_label'] = label
            entry['group_basis'] = 'reviewed_identity' if link else 'exact_displayed_label'
            if group_by == 'counterparty_month':
                entry['month'] = _period(row)
        entry.setdefault('_readings', []).append(reading)
        entry['transaction_count'] += 1
        entry[row['direction'] + 's_minor'] += int(row['amount_minor'])
        entry['account_ids'].add(row.get('canonical_account_id') or row['account_id'])
        if row.get('account_institution'):
            entry['banks'].add(bank_key(row['account_institution']))
        entry['source_document_ids'].add(row['source_document_id'])
        if row.get('statement_period_id'):
            entry['statement_period_ids'].add(row['statement_period_id'])
    result = []
    for key in sorted(groups, key=lambda item: (item[0], item[1], item[2] is not None, item[2] or '')):
        entry = groups[key]
        entry['net_minor'] = str(entry['credits_minor'] - entry['debits_minor'])
        entry['credits_minor'], entry['debits_minor'] = str(entry['credits_minor']), str(entry['debits_minor'])
        for field in ('account_ids', 'source_document_ids', 'statement_period_ids'):
            # Counts cover the entire group. Its members can be retrieved with
            # the ordinary account/date/category filters; no giant ID list.
            entry[field.replace('_ids', '_count')] = len(entry.pop(field))
        entry['bank_count'] = len(entry.pop('banks'))
        grouped = entry.pop('_readings')
        if behind is not None:
            entry['open_judgement_calls'] = behind(grouped)
        result.append(entry)
    return result


def _case_accounts(session, case_id):
    return list(session.scalars(select(FinancialAccount).where(
        FinancialAccount.case_id == case_id).order_by(FinancialAccount.id).limit(MAX_CONTEXT_ROWS + 1)))


def _context(session, case_id, account_ids, account_holders, start, end, filters, accounts=None):
    if accounts is None:
        accounts = _case_accounts(session, case_id)
    if len(accounts) > MAX_CONTEXT_ROWS:
        raise FinancialLedgerToolError('Account coverage exceeds the bounded capture; no partial result was calculated.')
    by_id = {str(account.id): account for account in accounts}
    selected = set(by_id)
    for identifiers in (account_ids, [_uuid(filters.account_id)] if filters.account_id else None):
        if identifiers:
            selected &= {str(value) for value in expand_account_ids(session, case_id, identifiers)}
    for holders in (account_holders, [filters.account_holder] if filters.account_holder else None):
        if holders:
            selected &= {str(value) for value in holder_account_ids(session, case_id, holders)}
    for account in accounts:
        canonical = (account.metadata_ or {}).get('canonical_account_id')
        if canonical and canonical not in by_id:
            raise FinancialLedgerToolError('A saved canonical account is outside this case; coverage is unavailable.')
    periods = _account_statement_periods(session, case_id=case_id,
        account_ids=[_uuid(value) for value in sorted(selected)])
    # A filtered, removed or superseded period is not an account with no
    # period metadata. Check existence separately from the admitted directory
    # projection, including aliases in each selected canonical family.
    period_accounts = set(session.scalars(select(FinancialStatementPeriod.account_id)
        .where(FinancialStatementPeriod.case_id == case_id,
            FinancialStatementPeriod.account_id.in_([_uuid(value) for value in selected]))
        .distinct())) if selected else set()
    families_with_periods = {(by_id[str(identifier)].metadata_ or {}).get('canonical_account_id')
        or str(identifier) for identifier in period_accounts}
    sources = list(session.execute(select(FinancialSourceDocument.id,
        FinancialSourceDocument.evidence_file_id, FinancialSourceDocument.status,
        FinancialSourceDocument.proof_class,
        FinancialSourceDocument.superseded_by_id,
        FinancialSourceDocument.metadata_['financial_import_removal'].label('removal'),
        FinancialSourceDocument.metadata_['statement_account_id'].as_string().label('account_id'),
        FinancialSourceDocument.metadata_['statement_incomplete_records'].label('incomplete'),
        FinancialSourceDocument.metadata_['statement_import_request']['currency'].as_string().label('currency'),
        FinancialSourceDocument.metadata_['statement_details_review']['currency'].as_string().label('review_currency'),
        EvidenceFile.case_id.label('file_case_id'), EvidenceFile.original_filename.label('filename'),
        EvidenceFile.sha256.label('file_sha256'),
        EvidenceFile.metadata_['statement_root_evidence_id'].as_string().label('file_root_id'))
        .outerjoin(EvidenceFile, EvidenceFile.id == FinancialSourceDocument.evidence_file_id)
        .where(FinancialSourceDocument.case_id == case_id)
        .order_by(FinancialSourceDocument.id).limit(MAX_CONTEXT_ROWS + 1)))
    if len(sources) > MAX_CONTEXT_ROWS:
        raise FinancialLedgerToolError('Source coverage exceeds the bounded capture; no partial result was calculated.')
    source_index = {}
    from services.financial.source_lineage import listed_originals
    # A statement read from its reading version is cited by the original the Evidence page lists (same bytes). No
    # query unless a source is a version.
    root_of = {}
    for source in sources:
        if source.evidence_file_id is not None and source.file_case_id == case_id and source.file_root_id:
            root = _uuid(source.file_root_id)
            if root is not None and str(root) != str(source.evidence_file_id):
                root_of[str(source.evidence_file_id)] = (str(root), source.file_sha256)
    page_ids = listed_originals(session, case_id, root_of)
    for source in sources:
        # Never expose names/links through a dangling or foreign Evidence ID.
        valid_file = source.evidence_file_id is not None and source.file_case_id == case_id
        listed = page_ids.get(str(source.evidence_file_id), str(source.evidence_file_id)) if valid_file else None
        source_index[str(source.id)] = dict(source_document_id=str(source.id),
            evidence_file_id=listed,
            **({'read_from_evidence_file_id': str(source.evidence_file_id)}
               if valid_file and listed != str(source.evidence_file_id) else {}),
            filename=source.filename if valid_file else None,
            status=source.status, proof_class=source.proof_class,
            source_available=valid_file, source_registered=valid_file, source_access_checked=False,
            financial_review_href=f'/cases/{case_id}/financial?view=statements&files=1&reviewFile={source.evidence_file_id}' if valid_file else None,
            evidence_href=f'/cases/{case_id}/evidence?file={listed}' if valid_file else None)
    context = []
    for identifier in sorted(selected):
        account = by_id[identifier]
        canonical = (account.metadata_ or {}).get('canonical_account_id') or identifier
        saved = [period for period in periods[account.id]
            if (not filters.source_document_id or period['source_document_id'] == filters.source_document_id)
            and (not filters.currency or period['currency'] == filters.currency)
            and (not start or not period['end'] or period['end'] >= start.isoformat())
            and (not end or not period['start'] or period['start'] <= end.isoformat())]
        without_period = canonical not in families_with_periods
        if not saved and (not without_period or start or end or filters.source_document_id
                or (filters.currency and account.currency != filters.currency)):
            continue
        context.append(dict(account_id=identifier,
            canonical_account_id=canonical,
            account_number=account.identifier_as_printed, holder=account.holder_name,
            bank=account.institution_name, account_type=_account_type(account.account_type),
            recorded_account_currency=account.currency,
            periods=[{**period, 'currency_exponent': _currency_exponent(period['currency']),
                'source': source_index[period['source_document_id']]} for period in saved]))
    incomplete = []
    examined = 0
    from services.financial.import_issues import calendar_date
    for source in sources:
        if (source.status != 'admitted' or source.superseded_by_id or source.removal
                or source.account_id not in selected or source.file_case_id != case_id
                or (filters.source_document_id and str(source.id) != filters.source_document_id)):
            continue
        for record in source.incomplete or []:
            examined += 1
            if examined > MAX_INCOMPLETE_RECORDS:
                raise FinancialLedgerToolError('Incomplete-record coverage exceeds the bounded capture; no partial result was calculated.')
            if record.get('resolved_transaction_id'):
                continue
            fields = record.get('correction') or record['fields']
            day = calendar_date(fields.get('date'))
            currency = record.get('correction_currency') or source.review_currency or source.currency or ''
            if filters.currency and currency != filters.currency:
                continue
            if day and ((start and day < start) or (end and day > end)):
                continue
            original = record.get('original') or {}
            record_status = ('excluded_from_statement' if fields.get('excluded') else
                'saved_fields_pending_admission' if not record['missing_fields'] else 'incomplete')
            incomplete.append(dict(id=record['id'], account_id=source.account_id,
                currency=currency, fields=fields, missing_fields=record['missing_fields'],
                currency_exponent=_currency_exponent(currency),
                version=record.get('version', 0), page_number=original.get('page_number'),
                source=source_index[str(source.id)], included_in_totals=False,
                record_status=record_status, exclusion_reason=record_status))
    return context, incomplete, source_index, selected


# The fields a correction can change (services.financial.corrections), shown original beside corrected.
CORRECTED_FIELDS = ('amount_minor', 'direction', 'currency', 'transaction_date', 'posted_date', 'value_date',
                    'ordering_date', 'description', 'counterparty_raw', 'transaction_type', 'bank_reference')
MAX_CORRECTION_CHAIN = 50


def _judgement_index(session, case_id):
    """The case's current judgement calls and the payments each touches (services.financial.judgements.row_map,
    the same read that marks the Financial ledger's rows), or None when they cannot be read."""
    from contextlib import nullcontext
    from services.financial.judgements import row_map
    try:
        # Only reads: a savepoint keeps a failed read from ending the read transaction (SQLite has no such abort).
        connection = session.connection()
        with connection.begin_nested() if connection.dialect.name != 'sqlite' else nullcontext():
            return row_map(session, case_id)
    except Exception:  # noqa: BLE001 - the rows still read; each then says its judgement calls are unknown
        log.warning('Judgement calls could not be read for the agent in case %s', case_id, exc_info=True)
        return None


def _row_judgements(index, row):
    """Every current judgement call that touches this payment: on the payment, or on its whole statement."""
    if index is None:
        return dict(available=False, open=None, resolved=None, calls=[],
            note='Judgement calls could not be read for this answer; do not treat this row as having none.')
    ids = [*index['transactions'].get(row['key'], []), *index['documents'].get(row['source_document_id'], [])]
    by_id = index['by_id']
    calls = [dict(id=item['id'], rule_id=item['rule_id'], rule_label=item['rule_label'], strength=item['strength'],
        status=item['status'], made_by=item['origin'], priority=item['priority_label'])
        for item in (by_id[i] for i in dict.fromkeys(ids) if i in by_id)]
    return dict(available=True, open=sum(c['status'] == 'open' for c in calls),
        resolved=sum(c['status'] != 'open' for c in calls), calls=calls)


def _correctors(session, case_id, readings):
    """Who made each correction on these rows: {replacement row id: adjudication actor}, from the correction's own
    adjudication record (services.financial.corrections records it with the actor and any model origin)."""
    from postgres.models.financial import AdjudicationEvent
    previous = {str((r.get('provenance') or {})['correction']['previous_transaction_id']): r['row']['key']
        for r in readings if ((r.get('provenance') or {}).get('correction') or {}).get('previous_transaction_id')}
    found, ids = {}, sorted(previous)
    for start in range(0, len(ids), 5000):
        for event in session.scalars(select(AdjudicationEvent).where(AdjudicationEvent.case_id == case_id,
                AdjudicationEvent.decision == 'correct_transaction',
                AdjudicationEvent.subject_id.in_([_uuid(i) for i in ids[start:start + 5000]]))):
            replacement = str((event.after or {}).get('replacement_id') or '')
            if replacement and replacement == previous.get(str(event.subject_id)):
                found[replacement] = dict(name=event.actor_name, origin=event.actor_origin or None,
                    reason=event.reason, at=event.created_at.isoformat() if event.created_at else None)
    return found


def _originals(session, case_id, readings, by_id):
    """The rows these corrections replaced that are not in the ledger read (outside the date scope, or superseded):
    {transaction id: (row view, provenance)}, read one IN query per step back along the chains, so the number of
    queries follows the longest chain, not the number of corrected rows."""
    from postgres.models.financial import FinancialTransaction
    from services.financial.transaction_query import to_view
    loaded, records = {}, [(r.get('provenance') or {}).get('correction') for r in readings]
    for _ in range(MAX_CORRECTION_CHAIN):
        wanted = sorted({str(record['previous_transaction_id']) for record in records
            if record and record.get('previous_transaction_id')} - set(by_id) - set(loaded))
        # An id that is not a row id cannot be read; its correction states the original as unavailable.
        wanted = [i for i in wanted if _is_uuid(i)]
        if not wanted:
            break
        records = []
        for start in range(0, len(wanted), 5000):
            for stored in session.scalars(select(FinancialTransaction).where(FinancialTransaction.case_id == case_id,
                    FinancialTransaction.id.in_([_uuid(i) for i in wanted[start:start + 5000]]))):
                loaded[str(stored.id)] = (to_view(stored).to_json(), stored.provenance or {})
                records.append((stored.provenance or {}).get('correction'))
    return loaded


def _correction(reading, by_id, load_row):
    """A corrected payment: the reading it replaced (first and immediately previous), beside the corrected values
    that the ledger uses. None for a payment never corrected."""
    chain, record = [], (reading.get('provenance') or {}).get('correction')
    while record and record.get('previous_transaction_id') and len(chain) < MAX_CORRECTION_CHAIN:
        previous_id = str(record['previous_transaction_id'])
        found = by_id.get(previous_id)
        previous = (found['row'], found.get('provenance') or {}) if found else load_row(previous_id)
        if previous is None:
            chain.append(dict(transaction_id=previous_id, available=False))
            break
        chain.append(dict(transaction_id=previous_id, available=True,
            **{key: previous[0].get(key) for key in ('ref_id', *CORRECTED_FIELDS)}))
        record = previous[1].get('correction')
    if not chain:
        return None
    row = reading['row']
    readable = [entry for entry in chain if entry.get('available')]
    original = readable[-1] if readable else chain[-1]
    changed = [key for key in CORRECTED_FIELDS if original.get('available') and original.get(key) != row.get(key)]
    return dict(corrected=True, uses='corrected', versions_replaced=len(chain), changed_fields=changed,
        original=original, previous=chain[0] if len(chain) > 1 else None,
        corrected_values={key: row.get(key) for key in changed},
        text=('Corrected after the original reading; the ledger uses the corrected value. Original: '
            + ('; '.join(f'{key} {original.get(key)!r}' for key in changed) if changed else 'not available')
            + '.'))


def _names(row):
    """Names on the row that a model read and no person confirmed, and names a person set over the printed text."""
    model_read, person_set = [], []
    for field, source in (row.get('label_sources') or {}).items():
        source = source or {}
        if source.get('source') == 'model_reading':
            model_read.append(dict(field=field, value=row.get(field), label=source.get('label'),
                explanation=source.get('explanation')))
        elif source.get('source') == 'investigator' and field in ('from_name', 'to_name', 'category'):
            person_set.append(dict(field=field, value=row.get(field), printed_counterparty=row.get('counterparty_raw'),
                explanation=source.get('explanation')))
    return model_read, person_set


def _row_provenance(reading, judgements, by_id, load_row, correctors=None):
    """Who the row's reading comes from, its confirmation state, proof class, judgement calls and corrections. Reads
    the ledger's own fields (ledger_summary: model_work, provenance.confirmed_by, provenance.correction) and the
    judgement calls' row map; nothing is inferred a second way."""
    from services.financial.model_work import automatic_actor, origin_of
    row, stored = reading['row'], reading.get('provenance') or {}
    work = reading.get('model_work')
    saver = stored.get('confirmed_by') or {}
    if work:
        origin, status = work['origin'], work['statement_status']
        model, person = origin.get('model') or 'a model', (origin.get('for') or {}).get('name') or 'a person'
        out = dict(origin='model', confirmation=f'model_{status}', model=model, saved_for=person,
            model_id=origin.get('model_id'), saved_at=origin.get('at'), citation=origin.get('citation'),
            origin_text=f'Saved by {model} for {person}: a model reading, not a person\'s entry. '
                + ('No person has confirmed this statement.' if status == 'not_confirmed'
                   else f'A person has {status} this statement.'))
    elif automatic_actor(saver):
        out = dict(origin='automatic', confirmation='automatic_import',
            origin_text='Imported automatically by Loupe from the statement; no person entered or reviewed it.')
    elif saver and not origin_of(saver):
        out = dict(origin='person', confirmation='person_saved', saved_by=saver.get('name'),
            origin_text=f"Entered or reviewed and saved by a person ({saver.get('name') or 'name not recorded'}).")
    else:
        out = dict(origin='processor', confirmation='processor_reading',
            origin_text='Printed on the statement and read by the processor.')
    model_read, person_set = _names(row)
    calls = _row_judgements(judgements, row)
    correction = _correction(reading, by_id, load_row)
    if correction is not None:
        # The values the ledger uses are the corrector's: the row's origin follows whoever made the correction,
        # and the reading it replaced keeps its own origin beside it.
        corrector = (correctors or {}).get(row['key'])
        correction['original_reading_origin'] = dict(out)
        correction['corrected_by'] = corrector
        if corrector is None:
            out = dict(origin='unknown', confirmation='corrector_not_recorded',
                origin_text='Corrected after the original reading; who made the correction could not be read.')
        elif isinstance(corrector.get('origin'), dict) and corrector['origin'].get('kind') == 'model':
            origin = corrector['origin']
            model, person = origin.get('model') or 'a model', (origin.get('for') or {}).get('name') or 'a person'
            resolved = [c['status'] for c in calls['calls'] if c['rule_id'] == 'agent.correction' and c['status'] != 'open']
            status = resolved[0] if resolved else 'not_confirmed'
            out = dict(origin='model', confirmation=f'model_{status}', model=model, saved_for=person,
                model_id=origin.get('model_id'), saved_at=corrector.get('at'), citation=origin.get('citation'),
                origin_text=f'Corrected by {model} for {person}: a model correction, not a person\'s. '
                    + ('No person has confirmed it.' if status == 'not_confirmed' else f'A person has {status} it.'))
        elif automatic_actor(corrector):
            out = dict(origin='automatic', confirmation='automatic_correction',
                origin_text='Corrected automatically by Loupe; no person made or reviewed the correction.')
        else:
            out = dict(origin='person', confirmation='person_saved', saved_by=corrector.get('name'),
                origin_text=f"Corrected by a person ({corrector.get('name') or 'name not recorded'}).")
    out.update(proof_class=row.get('proof_class'), source_proof_class=(reading.get('source') or {}).get('proof_class'),
        judgement_calls=calls, correction=correction, model_read_names=model_read, person_set_names=person_set)
    return out


def _page_judgements(index, items):
    """The sentence and page of each judgement call the page's rows carry, once per call (rows list them by id)."""
    if index is None:
        return None
    ids = dict.fromkeys(call['id'] for item in items for call in item['provenance']['judgement_calls']['calls'])
    return {i: dict(rule_label=index['by_id'][i]['rule_label'], summary=index['by_id'][i]['summary'],
        page=index['by_id'][i]['page'], filename=index['by_id'][i]['filename'], made_by=index['by_id'][i]['origin'],
        strength=index['by_id'][i]['strength'], status=index['by_id'][i]['status']) for i in ids}


def _validate_period_ownership(session, case_id, readings):
    """A malformed historical FK must not expose another case's period ID."""
    wanted = {r['row']['statement_period_id'] for r in readings if r['row'].get('statement_period_id')}
    if not wanted:
        return
    period = FinancialStatementPeriod
    saved = list(session.execute(select(period.id, period.account_id, period.source_document_id)
        .where(period.case_id == case_id).limit(MAX_CONTEXT_ROWS + 1)))
    if len(saved) > MAX_CONTEXT_ROWS:
        raise FinancialLedgerToolError('Statement-period coverage exceeds the bounded capture; no partial result was calculated.')
    index = {str(row.id): row for row in saved}
    for reading in readings:
        row = reading['row']
        identifier = row.get('statement_period_id')
        if not identifier:
            continue
        linked = index.get(identifier)
        if (linked is None or str(linked.account_id) != row['account_id']
                or str(linked.source_document_id) != row['source_document_id']):
            raise FinancialLedgerToolError('A ledger statement-period reference is inconsistent in this case.')


def _row_citations(row, source):
    """The row's own citation (txn://, opens the Financial page on this row at its statement page) and the statement
    page it was read from (doc://<evidence file id>/<page>; no page when the row's locator gives none, never page 1)."""
    from services.case_citations import doc_href, txn_href
    locator = row.get('locator') if isinstance(row.get('locator'), dict) else {}
    page = locator.get('page')
    page = page if isinstance(page, int) and not isinstance(page, bool) and page >= 1 else None
    file_id = source.get('evidence_file_id')
    return dict(cite=txn_href(row['key']), statement_page=page,
                statement_cite=doc_href(file_id, page) if file_id else None)


def _why_not_verified(session, readings) -> str:
    """Plain words on why payments in scope are outside verified totals, with how many sit in statement periods that
    balance against their printed balances. Without it an answer read the empty verified population as "nothing was
    checked" (live 8 Nov 2026, BNB2: 27,930 of 27,930 payments in documents whose every period balances).
    Totals count by proof class alone and a reviewed statement import is p3 whatever its balance check says, so a
    person's confirmation does not admit a row: all 27,673 usable BNB2 rows were confirmed by review and stayed out."""
    period_ids = {r['row']['statement_period_id'] for r in readings if r['row'].get('statement_period_id')}
    status = {}
    for chunk in [list(period_ids)[i:i + 5000] for i in range(0, len(period_ids), 5000)]:
        status.update(session.execute(select(FinancialStatementPeriod.id, FinancialStatementPeriod.reconciliation_status)
                                      .where(FinancialStatementPeriod.id.in_([UUID(str(x)) for x in chunk]))).all())
    status = {str(k): str(getattr(v, 'value', v)) for k, v in status.items()}
    balanced = sum(status.get(str(r['row'].get('statement_period_id'))) == 'balanced' for r in readings)
    other = len(readings) - balanced
    text = (f"{len(readings):,} payments in this scope are not counted as verified. {balanced:,} of them sit in "
            "statement periods whose rows add up but lack printed opening and closing balances, or hold a correction "
            "still to be checked; working totals count them.")
    if other:
        text += (f" {other:,} sit in periods that did not balance, could not be checked against printed balances, "
                 "or have no statement period.")
    return text


def read_financial_ledger(session, *, case_id, account_ids=None, account_holders=None,
        start_date=None, end_date=None, filters=None, population='working', view='transactions',
        group_by='account', offset=0, limit=50, expected_revision=None, expected_ledger_revision=None,
        ledger_cache=None):
    """Complete filtered totals and a revision-bound page, using Financial rules.

    Coverage/incomplete/excluded views accept only account, date, source and
    currency scope. Payment-specific filters are rejected, never silently lost.
    Exclusion counts describe the captured account/date scope, separately from
    the matching included payments. Missing dates remain explicit.

    ``ledger_cache`` (services.agent.ledger_run_cache, one per agent run): the payment capture of a scope is read
    once and used again only while every row it read is unchanged; so is the prepared read of one query (totals,
    coverage, judgement indexes, the matching rows), so a continuation page builds only its own rows. Measured on
    live 24 Dec: every 100-row page of one search re-prepared the whole ledger, 20.7 s a page on BNB2 (27,765
    payments) and 6.6-8.0 s on the Demo case (11,453), with the capture already kept.
    """
    case_id = _uuid(case_id)
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= MAX_PAGE_SIZE:
        raise FinancialLedgerToolError(f'Use a nonnegative offset and a page limit from 1 to {MAX_PAGE_SIZE}.')
    if offset and not expected_revision:
        raise FinancialLedgerToolError('Continuation pages require the revision from the first page.')
    params = dict(account_ids=account_ids, account_holders=account_holders, start_date=start_date,
        end_date=end_date, filters=filters, population=population, view=view, group_by=group_by,
        expected_ledger_revision=expected_ledger_revision)

    def prepare():
        return _prepare_ledger_read(session, case_id=case_id, ledger_cache=ledger_cache, **params)
    if ledger_cache is None:
        prepared = prepare()
    else:
        key = ('prepared-read', str(case_id), json.dumps(params, sort_keys=True, separators=(',', ':'), default=str))
        prepared = ledger_cache.read(session, key, case_id, prepare, group='prepared')
    return _ledger_page(prepared, offset, limit, expected_revision)


def _prepare_ledger_read(session, *, case_id, account_ids, account_holders, start_date, end_date, filters,
        population, view, group_by, expected_ledger_revision, ledger_cache):
    """Everything of a read except its page (see read_financial_ledger). An unavailable read is returned as is."""
    if population not in ('working', 'verified') or view not in ('transactions', 'groups', 'coverage', 'excluded', 'incomplete'):
        raise FinancialLedgerToolError('Choose a supported ledger population and view.')
    if group_by not in ('account', 'month', 'counterparty', 'category', 'counterparty_month'):
        raise FinancialLedgerToolError('Choose account, month, counterparty, category or counterparty_month grouping.')
    try:
        table = LedgerTableView.model_validate(filters or {})
    except ValueError as exc:
        # The reason, so the caller can correct the filter (lx-agentfit: the demo's Q6 sent an amount range without a
        # currency twice and was told only that the filters were invalid).
        errors = exc.errors() if hasattr(exc, 'errors') else []
        reasons = '; '.join(str(e.get('msg') or '').removeprefix('Value error, ') for e in errors[:3]) or str(exc)
        raise FinancialLedgerToolError('Invalid transaction filters: %s' % reasons) from exc
    if view in ('coverage', 'incomplete', 'excluded'):
        changed = table.model_dump(exclude_defaults=True)
        if set(changed) - {'currency', 'account_id', 'account_holder', 'source_document_id'}:
            raise FinancialLedgerToolError('This view supports account/date/currency/source scope, not payment-specific filters.')
    start, end = _day(start_date), _day(end_date)
    account_ids = [_uuid(value) for value in account_ids] if account_ids else None
    if account_holders and (not isinstance(account_holders, list) or
            any(not isinstance(value, str) or len(value) > 512 for value in account_holders)):
        raise FinancialLedgerToolError('Use a list of account-holder selections.')
    with session.no_autoflush:
        # The case's accounts, read once for the ledger's party state, its matched names and the coverage below.
        accounts = _case_accounts(session, case_id)
        def capture():
            return ledger_summary(session, case_id=case_id, account_ids=account_ids, account_holders=account_holders,
                start_date=start, end_date=end, capture_readings=True, case_accounts=accounts)
        if ledger_cache is None:
            ledger = capture()
        else:
            scope = (str(case_id), tuple(sorted(str(value) for value in account_ids or [])),
                tuple(account_holders or []), start, end)
            ledger = ledger_cache.read(session, scope, case_id, capture)
        if not ledger['available']:
            return _unavailable(case_id, ledger['reason'])
        working = working_totals_from_readings(ledger)
        try:
            base_context, base_incomplete, source_index, selected_account_ids = _context(session, case_id, account_ids,
                account_holders, start, end, LedgerTableView(), accounts=accounts)
            _validate_period_ownership(session, case_id, ledger['readings'])
        except CandidateStoreError as exc:
            return _unavailable(case_id, str(exc))
        except FinancialLedgerToolError as exc:
            if 'bounded capture' in str(exc):
                return _unavailable(case_id, str(exc))
            raise
        batch_scope = None
        if table.import_batch_id:
            from services.financial.batch_transaction_scope import imported_batch_scope
            batch_scope = imported_batch_scope(session, case_id=case_id, batch_id=_uuid(table.import_batch_id))
        captured_view = capture_table_view(ledger, table.model_dump(), batch_scope=batch_scope)
        # Cross-analysis pin: account/date capture before payment filters,
        # population choice, grouping or page/view. No timestamps or originals.
        capture = dict(case_id=str(case_id),
            account_ids=sorted(str(value) for value in account_ids or []), account_holders=account_holders or [],
            start_date=start.isoformat() if start else None, end_date=end.isoformat() if end else None,
            readings=[dict(row=r['row'], source=r['source'], included=r['included'],
                exclusion_reason=r['exclusion_reason']) for r in ledger['readings']],
            context=base_context, incomplete=base_incomplete, sources=source_index)
        ledger_revision = sha256(json.dumps(capture, sort_keys=True,
            separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()
        if expected_ledger_revision is not None and expected_ledger_revision != ledger_revision:
            return _unavailable(case_id, 'The underlying ledger or base account/date scope changed. Restart the related analyses before comparing them.',
                code='stale_ledger_revision')
        if table.account_id:
            selected_account_ids &= {str(value) for value in expand_account_ids(session, case_id, [_uuid(table.account_id)])}
        if table.account_holder:
            selected_account_ids &= {str(value) for value in holder_account_ids(session, case_id, [table.account_holder])}
    context = []
    for account in base_context:
        if account['account_id'] not in selected_account_ids:
            continue
        periods = [p for p in account['periods']
            if (not table.currency or p['currency'] == table.currency)
            and (not table.source_document_id or p['source_document_id'] == table.source_document_id)]
        if periods or (not account['periods'] and not table.source_document_id
                and (not table.currency or account['recorded_account_currency'] == table.currency)):
            context.append({**account, 'periods': periods})
    incomplete = [record for record in base_incomplete if record['account_id'] in selected_account_ids
        and (not table.currency or record['currency'] == table.currency)
        and (not table.source_document_id or record['source']['source_document_id'] == table.source_document_id)]
    by_id = {reading['row']['key']: reading for reading in ledger['readings']}
    eligible = lambda reading: (reading['exclusion_reason'] in (None, 'proof_class_not_included')
        if population == 'working' else reading['included'])
    matching = [by_id[key] for key in captured_view['row_ids'] if eligible(by_id[key])]
    # How many open judgement calls each figure rests on (agent-ledger E), from the read that marks the ledger rows.
    from services.agent.ledger_reading_tools import open_calls_behind
    calls_index = _judgement_index(session, case_id) if view in ('transactions', 'groups') else None

    def behind(readings):
        return open_calls_behind(calls_index, [dict(id=r['row']['key'], source_document_id=r['row']['source_document_id'])
                                               for r in readings])
    totals = _totals(matching, behind=behind if view in ('transactions', 'groups') else None)
    scoped = working if population == 'working' else ledger
    matched_accounts = {r['row'].get('canonical_account_id') or r['row']['account_id'] for r in matching}
    matched_banks = {bank_key(r['row']['account_institution']) for r in matching if r['row'].get('account_institution')}
    scope_coverage = dict(considered_ledger_rows=ledger['considered_rows'],
        included_scope_rows=scoped['included_rows'], excluded_scope_rows=scoped['excluded_rows'],
        exclusions=scoped['exclusions'], matching_transactions=len(matching),
        matching_accounts=len(matched_accounts), matching_banks=len(matched_banks),
        matching_sources=len({r['row']['source_document_id'] for r in matching}),
        matching_statement_periods=len({r['row']['statement_period_id'] for r in matching if r['row'].get('statement_period_id')}),
        registered_accounts=len({a['canonical_account_id'] for a in context}),
        registered_banks=len({bank_key(a['bank']) for a in context if a['bank']}),
        registered_account_entries=len(context), registered_statement_periods=sum(len(a['periods']) for a in context),
        registered_accounts_with_statement_periods=len({a['canonical_account_id'] for a in context if a['periods']}),
        registered_accounts_without_statement_periods=len({a['canonical_account_id'] for a in context if not a['periods']}),
        registered_sources=len({p['source_document_id'] for a in context for p in a['periods']}),
        incomplete_records=len(incomplete),
        pending_records_without_missing_fields=sum(not r['missing_fields'] for r in incomplete),
        limitation='Exclusions cover the captured account/date scope before payment filters. Registered periods and incomplete records use account/date/currency/source scope only; their unknown dates remain explicit. Directory accounts without any saved period appear only without date/source filters and are not evidence of imported statements, payments or inactivity. These are not missing-transaction counts.')
    unverified = [by_id[key] for key in captured_view['row_ids']
                  if by_id[key]['exclusion_reason'] == 'proof_class_not_included']
    if unverified:
        scope_coverage['why_not_verified'] = _why_not_verified(session, unverified)
    counts = Counter(r['row'].get('canonical_account_id') or r['row']['account_id'] for r in matching)
    for account in context:
        account['matching_payments_for_canonical_account'] = counts[account['canonical_account_id']]
    scope_coverage['registered_accounts_without_matching_payments'] = len({
        a['canonical_account_id'] for a in context if not counts[a['canonical_account_id']]})
    judgements, correctors, originals = None, {}, {}
    if view in ('transactions', 'excluded'):
        correctors = _correctors(session, case_id, ledger['readings'])
        originals = _originals(session, case_id, ledger['readings'], by_id)
        judgements = calls_index if view == 'transactions' else _judgement_index(session, case_id)
        if judgements is not None:
            judgements['by_id'] = {item['id']: item for item in judgements['judgements']}

    load_row = originals.get

    def row_item(reading):
        row = reading['row']
        source = source_index.get(row['source_document_id'])
        if source is None:
            raise FinancialLedgerToolError('A ledger source is unavailable in this case.')
        return dict(**row, transaction_id=row['key'], source=source,
            currency_exponent=_currency_exponent(row['currency']),
            included_in_totals=eligible(reading), exclusion_reason=None if eligible(reading) else reading['exclusion_reason'],
            provenance=_row_provenance(reading, judgements, by_id, load_row, correctors),
            **_row_citations(row, source))
    rows = None
    if view == 'groups':
        items = _totals(matching, group_by, behind=behind)
    elif view == 'coverage':
        # One period per page item also bounds a single account with thousands
        # of periods; no hidden nested directory bypasses the page limit.
        items = [{**{key: value for key, value in account.items() if key != 'periods'},
            'period': period, 'coverage_unit': 'registered_statement_period' if period else 'registered_account_without_period',
            **({'periods': []} if period is None else {})}
            for account in context for period in account['periods'] or [None]]
    elif view == 'incomplete':
        items = incomplete
    elif view == 'excluded':
        # This diagnostic page never contributes money. Apply only the
        # supported scope; disposition stays intact in the returned rows.
        excluded = [r for r in ledger['readings'] if not eligible(r)
            and r['row']['account_id'] in selected_account_ids
            and (not table.currency or r['row']['currency'] == table.currency)
            and (not table.source_document_id or r['row']['source_document_id'] == table.source_document_id)]
        items, rows = None, excluded
    else:
        items, rows = None, matching
    if rows is not None and any(r['row']['source_document_id'] not in source_index for r in rows):
        # Checked for every row, as when every row was built: no page of a read with a lost source is returned.
        raise FinancialLedgerToolError('A ledger source is unavailable in this case.')
    revision = sha256(json.dumps(dict(ledger_revision=ledger_revision, population=population, view=view,
        grouping=group_by if view == 'groups' else None, filters=captured_view['filters'],
        imported_source_document_ids=captured_view.get('imported_source_document_ids')), sort_keys=True,
        separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()
    return dict(available=True, revision=revision, rows=rows, items=items, row_item=row_item, judgements=judgements,
        head=dict(schema='loupe.agent.financial_ledger/1', case_id=str(case_id), available=True,
            reason=None, revision=revision, ledger_revision=ledger_revision, population=population, view=view,
            group_by=group_by if view == 'groups' else None, filters=captured_view['filters'],
            start_date=start.isoformat() if start else None, end_date=end.isoformat() if end else None),
        totals=totals, coverage=scope_coverage,
        open_judgement_calls=behind(matching) if view in ('transactions', 'groups') else None,
        extra={'grouping_basis': COUNTERPARTY_GROUPING} if view == 'groups' and group_by in ('counterparty', 'counterparty_month') else {})


def _ledger_page(prepared, offset, limit, expected_revision):
    """One page of a prepared read: only the page's rows are built (row_item). The kept parts are copied, so a caller
    that changes its page never changes the next one."""
    if not prepared.get('available'):
        return prepared
    case_id = prepared['head']['case_id']
    if expected_revision is not None and expected_revision != prepared['revision']:
        return _unavailable(case_id, 'The ledger or scope changed. Restart at offset 0 before continuing; no mixed-revision page was returned.', code='stale_revision')
    if prepared['rows'] is not None:
        total = len(prepared['rows'])
        page = deepcopy([prepared['row_item'](r) for r in prepared['rows'][offset:offset+limit]])
    else:
        total = len(prepared['items'])
        page = deepcopy(prepared['items'][offset:offset+limit])
    return dict(**deepcopy(prepared['head']),
        total_matching=total, returned=len(page), offset=offset,
        has_more=offset+limit < total, next_offset=offset+limit if offset+limit < total else None,
        items=page, totals=deepcopy(prepared['totals']), coverage=deepcopy(prepared['coverage']),
        judgement_calls=_page_judgements(prepared['judgements'], page),
        open_judgement_calls=deepcopy(prepared['open_judgement_calls']),
        **deepcopy(prepared['extra']),
        applied=False, limitation=LIMITATION)


def kept_read_financial_ledger(session, *, case_id, ledger_cache=None, **params):
    """read_financial_ledger through the Financial view cache (view_cache.cached_view): the same read of an unchanged
    case is computed once, for the agent and across its runs, as the Financial screens' views are. Measured on BNB2
    d5b330d1 (8 Nov): one run made 4 whole-case reads of 47-59 s each, two of them the same read.

    The stored copy is used only while the database proves every table the read used is unchanged; it runs in a
    fresh context, so the agent never gets an "updating" copy, a browser's 304 or a compressed body, and its reads
    are not counted as a person's visit (no background refresh is asked for them). ``session`` is a read session of
    its own (the agent tools' ``_financial_session``): the cache ends its transaction and reads in its own snapshot."""
    import contextvars
    from services.financial import view_cache
    key = json.dumps(params, sort_keys=True, separators=(',', ':'), default=str)

    def read():
        view_cache.not_a_visit.set(True)
        # Not part of the key: a stored copy serves any run; on a miss the run's own capture is reused
        # (lx-agentlive B: a different read of the same unchanged case in one run, 15 s instead of 47-59 s).
        _RUN_LEDGER_CACHE.set(ledger_cache)
        return _kept_ledger_read(case_id=_uuid(case_id), db=session, params=key)
    result = contextvars.Context().run(read)
    body = getattr(result, 'body', None)
    return json.loads(body) if isinstance(body, (bytes, bytearray)) else result


def _kept_ledger_read(*, case_id, db, params):
    return read_financial_ledger(db, case_id=case_id, ledger_cache=_RUN_LEDGER_CACHE.get(), **json.loads(params))


import contextvars as _contextvars  # noqa: E402
_RUN_LEDGER_CACHE = _contextvars.ContextVar('agent_run_ledger_cache', default=None)
from services.financial.view_cache import cached_view as _cached_view  # noqa: E402
_kept_ledger_read = _cached_view('agent-ledger-read')(_kept_ledger_read)


# Review-queue lists whose statements have no imported period yet: their payments are not in the ledger.
_OUTSIDE_LEDGER_LISTS = (('items', 'waiting for a person'), ('ready', 'ready to import'),
                         ('filled', 'filled in, not imported'), ('reader_fix', 'waiting for a reader fix'),
                         ('rechecking', 'being read again'), ('unreadable', "couldn't be read"))
OUTSIDE_LEDGER_SHOWN = 20


def statements_outside_ledger(session, *, case_id) -> dict:
    """The case's statements that the review queue still holds (not imported, not copies, not set aside by a person):
    the ledger's totals leave out their payments. 12 Nov stand-in test: kell-2024-05.pdf was processed and waiting
    for its closing balance while the ledger said its totals covered the complete payment population.

    Reads the queue the Financial page shows; an earlier saved copy is used at once while a current one is built
    (``refreshing``). Case-wide: a waiting statement's account and period are not yet confirmed."""
    from services.financial.review_queue import case_review_queue
    queue = case_review_queue(session, case_id=_uuid(case_id), limit=OUTSIDE_LEDGER_SHOWN, stale_ok=True,
                              updating=True)
    totals, files = queue.get('totals') or {}, []
    count = 0
    for name, words in _OUTSIDE_LEDGER_LISTS:
        bucket = 'waiting' if name == 'items' else name
        count += int(totals.get(bucket) or 0)
        for entry in queue.get(name) or []:
            files.append(dict(evidence_file_id=entry.get('file_id'), filename=entry.get('filename'),
                state=words, account=entry.get('account') or None, period_start=entry.get('period_start') or None,
                period_end=entry.get('period_end') or None, issue=entry.get('issue') or None))
    shown = files[:OUTSIDE_LEDGER_SHOWN]
    from services.financial.source_lineage import evidence_page_ids
    listed = evidence_page_ids(session, _uuid(case_id), [f['evidence_file_id'] for f in shown])
    for f in shown:
        f['evidence_file_id'] = listed.get(str(f['evidence_file_id']), f['evidence_file_id'])
    out = dict(statements_not_in_ledger=count, files=shown, files_not_shown=max(count - len(shown), 0),
               left_out_by_a_person=int((queue.get('counts') or {}).get('left_unimported') or 0),
               refreshing=bool(queue.get('refreshing')))
    if count:
        names = ', '.join(f"{f['filename']} ({f['state']})" for f in shown[:5])
        more = count - min(len(shown), 5)
        out['sentence'] = (f"{count} statement{'' if count == 1 else 's'} of this case "
                           f"{'is' if count == 1 else 'are'} not in the ledger yet, so the totals leave out "
                           f"{'its' if count == 1 else 'their'} payments: {names}"
                           + (f" and {more} more" if more > 0 else '') + '.')
    return out
