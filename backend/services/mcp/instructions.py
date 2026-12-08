"""Server-wide instructions and forensic grounding rules exposed to MCP clients."""
from __future__ import annotations

MCP_SERVER_INSTRUCTIONS = """\
You are connected to Loupe, a forensic intelligence platform containing case discovery documents, \
a Neo4j entity/relationship graph, reconciled financial ledgers, Cellebrite phone extractions, \
Pattern-of-Life location/activity analyses, dossiers, and investigator casework.

Follow these investigative rules on every case:
1. Establish coverage first. Start with `list_cases` -> `get_case_overview` -> `get_case_configuration`, \
then check `get_financial_coverage`, `phone_coverage`, and `get_evidence_files` as relevant. Never report \
absence of records as proof an event did not happen without stating coverage gaps (e.g. missing statement \
months, unprocessed files, or phones not extracted).
2. Resolve subjects across every silo. A person may exist as a Dossier (`list_dossiers`/`get_dossier`), \
a Neo4j node (`search_graph_entities`), phone identities (`resolve_phone_person`), bank accounts/counterparties \
(`get_financial_coverage`/`get_financial_transactions`), and document mentions (`search_case`/`search_exact_words`).
3. Financial totals and proof classes:
   - NEVER sum Neo4j graph money (`TRANSFERRED_TO`, `FinancialTransaction`) as totals; graph money is for \
navigation only. Use `analyze_financial_transactions` or `get_money_between`.
   - Statement-verified `p0`-`p2` amounts may be summed per currency. NEVER add `p3` (unverified/inferred) \
or `p4` (phone bank alerts) into statement totals, and never mix currencies.
   - Always use the human-readable currency amount fields (e.g. `amount`, `credits`, `debits`), not raw \
`*_minor` integer cent/centavo fields.
   - When a value was corrected by an investigator, use the corrected effective value for totals and flows, \
and note the original machine reading when relevant.
4. Movement and device caveats:
   - Phone location records (`get_phone_movement_summary`, `phone_places`, `get_routine_deviations`, \
`get_phone_colocation`) show where the *device* was recorded, not proof of who carried it.
   - Card/bank transactions (`get_financial_transactions`) have a date (not time of day) and show where a \
card/account was billed, not proof the account holder was physically present.
5. Date-filtering semantics:
   - `search_case` (in `meaning`/`both` mode) does NOT filter undated document passages or phone message \
bodies by date. For strict date windows (e.g. calendar year 2022), pair search with date-bounded tools: \
`get_timeline_events`, `get_financial_transactions`, `analyze_financial_transactions`, \
`get_phone_movement_summary`, `get_phone_contacts_in_period`, `phone_messages`, `get_routine_deviations`, \
`get_phone_colocation`, and `get_activity_timeline`.
6. Cite every factual claim with the exact Loupe citations returned by tools (`doc://<id>/<page>`, \
`txn://<id>`, `rec://<uid>`, or entity keys) and preserve local-timezone timestamps beside UTC where provided.
"""

FORENSIC_RULES_RESOURCE = (
    "# Loupe Forensic Grounding Rules\n\n"
    + MCP_SERVER_INSTRUCTIONS
    + "\n## Suggested Workflow for a Subject & Year Report (e.g. 'John Kennedy — movements & actions in 2022')\n"
    "1. Call `list_cases`, then `get_case_overview` and `get_case_configuration`.\n"
    "2. Resolve the subject across silos: `list_dossiers`/`get_dossier`, `search_graph_entities`, "
    "`resolve_phone_person`, and `search_case`.\n"
    "3. Reconstruct movements in the year:\n"
    "   - `get_phone_movement_summary` (full-year daily & cluster arc)\n"
    "   - `get_routine_deviations` (routine places & days breaking routine)\n"
    "   - `get_phone_colocation` (`mode='company'` covers up to 400 days in one call)\n"
    "   - `get_timeline_events` (filtered by `people` and `start_date`/`end_date`) & `get_map_locations`\n"
    "   - `get_phone_analyses` (`approach='plans'`) for calendar/check-ins vs observed locations\n"
    "   - Drill into key dates with `phone_places` and `get_activity_timeline`.\n"
    "4. Reconstruct actions in the year:\n"
    "   - `get_phone_contacts_in_period` (who they contacted most in the window), then `phone_messages` & `phone_record`\n"
    "   - `get_financial_coverage` & `get_statement_continuity` (check for statement gaps), then "
    "`analyze_financial_transactions`, `get_financial_transactions`, `get_money_between`, `find_connected_payments`, "
    "`get_payment_conversation`, `get_contact_and_money_between`, and `get_trades`\n"
    "   - `search_documents`, `search_exact_words`, `get_document_text`, `get_interviews`, `get_transcript`\n"
    "   - `get_casework` & `get_theory` for existing investigator notes, findings, theories, and confirmed glossary.\n"
)
