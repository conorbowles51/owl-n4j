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
    # Other units add their line here (U3 money reaching, U5 before and after).
]


def registered_lead_checks():
    """The registered checks, in order (a copy)."""
    return [dict(entry) for entry in CHECKS]
