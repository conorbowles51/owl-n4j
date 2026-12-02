"""Where AI spending went, for the AI costs page: each cost record in exactly one group (lx-credits).

Measured 15 to 30 Nov 2026: of $207.18 DeepSeek charged, the people using Loupe spent $45.90; the build jobs' tests and
checks ran under their own account, and some calls had no case or no user at all, so a page filtered to one case showed
only part of the money. The groups, in the order a record is placed:

* "Tests by the build jobs": a record of the automated checks account (its name holds "(automated checks)"), or one a
  script on the server wrote (``extra_metadata.origin = 'build_jobs'``, services.ai_costs_service).
* "Not tied to a case": no case.
* "Background work": a case, but no person started it (sweeps, recoveries, processing nobody is named on).
* "People's work": a person's own work in a case.
"""
from __future__ import annotations

BUILD_JOBS = ('build_jobs', 'Tests by the build jobs')
NO_CASE = ('no_case', 'Not tied to a case')
BACKGROUND = ('background', 'Background work')
PEOPLE = ('people', "People's work")
AUTOMATED_ACCOUNT_MARK = '(automated checks)'


def origin_of(user_name, no_user, no_case, origin) -> tuple[str, str]:
    if origin == 'build_jobs' or AUTOMATED_ACCOUNT_MARK in (user_name or ''):
        return BUILD_JOBS
    if no_case:
        return NO_CASE
    if no_user:
        return BACKGROUND
    return PEOPLE


def spend_by_origin(rows) -> list[dict]:
    """rows: (user name, no user, no case, origin, cost, calls). Every group is listed, largest first."""
    totals = {group: [0.0, 0] for group in (PEOPLE, BUILD_JOBS, BACKGROUND, NO_CASE)}
    for user_name, no_user, no_case, origin, cost, calls in rows:
        bucket = totals[origin_of(user_name, no_user, no_case, origin)]
        bucket[0] += float(cost or 0)
        bucket[1] += int(calls or 0)
    items = [dict(key=key, label=label, cost_usd=round(cost, 6), request_count=calls)
             for (key, label), (cost, calls) in totals.items()]
    return sorted(items, key=lambda item: -item['cost_usd'])
