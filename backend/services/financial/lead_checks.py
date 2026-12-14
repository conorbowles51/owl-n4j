"""The checks whose leads the Review step lists (fraud plan U2). One line per check.

Each entry: ``key`` (the check's key in the matter's ``tests`` block, services.financial.matters.CORE_TESTS or
FACT_TESTS; a check that is off there does not run), ``label`` (plain words for the screen) and ``run``
("module:function", imported only when the check runs, so a unit not yet merged never breaks the list).

``run(session, case_id, matter)`` reads the whole production, whatever the brief says, and returns
``dict(leads=[...], words=None or "why part of the check could not run")``. ``matter`` is
services.financial.matters.matter_view output. Each lead::

    id               sha256 of the check's kind and its sorted current payment ids
    kind             the check's own name for this kind of lead
    title            plain words for the card
    transaction_ids  current payment ids only (a corrected payment's replacement, never the original)
    amount_minor     str, each payment once
    currency
    explanation      why Loupe lists it
    limitation       what the check cannot show
    to_account_ids   accounts in the case the money arrived in ([] if none)
    to_names         payee names as printed
    account_ids, first_date, last_date (optional)

A check never stores a decision, a proposal or a brief group: services.financial.leads adds those.
"""

CHECKS = [
    # U2's own checks, switched on by a fact entered from a document.
    dict(key='agreed_pay', label='Payments to the trusted person against the agreed pay',
         run='services.financial.leads:check_agreed_pay'),
    dict(key='gifts', label="Gifts against the owner's habit before the date",
         run='services.financial.leads:check_gifts'),
    # U4: the owner's money paying for the trusted person (a bill that moved, a card or loan, places, a one-off
    # purchase, a payee both pay).
    dict(key='paid_for', label='Payments from the owner that paid for the trusted person',
         run='services.financial.paid_for:registry_leads'),
    # U3: money reaching the trusted person and others who benefited, one lead per person and route, split at the
    # date access began.
    dict(key='reaching', label='Money reaching the trusted person and others who benefited',
         run='services.financial.money_reaching:reaching_leads'),
    # U5 What changed (services.financial.before_after).
    dict(key='before_after', label='Before and after the date the access began',
         run='services.financial.before_after:check_before_after'),
    dict(key='cash', label="Cash taken out of the owner's accounts", run='services.financial.before_after:check_cash'),
    dict(key='after_event', label="Spending and cash after the event in the owner's life",
         run='services.financial.before_after:check_after_event'),
    dict(key='after_end', label='Activity after the access ended', run='services.financial.before_after:check_after_end'),
    dict(key='no_source', label="Deposits into the trusted person's accounts with no source in the records",
         run='services.financial.before_after:check_no_source'),
    dict(key='balances', label="The owner's balance beside the trusted person's: returned bills, fees, income that stops",
         run='services.financial.before_after:check_balances'),
    # U6 employer and organisation checks (services.financial.screening_checks). Officers' pay against minuted pay is
    # agreed_pay above (an officer is a trusted person; minuted pay is allowed pay entered from the minutes). A new payee
    # after the start is What changed's "New after" lead (before_after above).
    dict(key='under_limit', label='Payments just under the approval limit, and split payments',
         run='services.financial.screening_checks:check_under_limit'),
    dict(key='collections', label='Collections against deposits', run='services.financial.screening_checks:check_collections'),
    dict(key='other_names', label="Credits under another person's name; a business at the trusted person's address",
         run='services.financial.screening_checks:check_other_names'),
    dict(key='round_amounts', label='Round amounts to people', run='services.financial.screening_checks:check_round_amounts'),
    dict(key='same_amount', label='The same payee paid the same amount within days',
         run='services.financial.screening_checks:check_same_amount'),
    dict(key='check_numbers', label='Check numbers: repeated, outside the run, or missing',
         run='services.financial.screening_checks:check_check_numbers'),
    dict(key='weekend', label='Weekend card spending on a business or organisation account',
         run='services.financial.screening_checks:check_weekend'),
    dict(key='personal_type', label='Personal-type spending on a business or organisation account',
         run='services.financial.screening_checks:check_personal_type'),
    dict(key='cash_share', label='Cash share of deposits before, during and after the access',
         run='services.financial.screening_checks:check_cash_share'),
    # U7: accounts holding several owners' money (services.financial.several_owners).
    dict(key='owed', label="What is owed to each person whose money an account holds, and any shortfall",
         run='services.financial.several_owners:check_owed'),
    dict(key='contribution', label="Each holder's net contribution to an account held in several names",
         run='services.financial.several_owners:check_contribution'),
]


def registered_lead_checks():
    """The registered checks, in order (a copy)."""
    return [dict(entry) for entry in CHECKS]
