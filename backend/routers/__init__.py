"""
Routers package - API endpoints.
"""

from routers.graph import router as graph_router
from routers.chat import router as chat_router
from routers.agent import router as agent_router
from routers.query import router as query_router
from routers.timeline import router as timeline_router
from routers.photos import router as photos_router
from routers.snapshots import router as snapshots_router
from routers.cases import router as cases_router
from routers.case_members import router as case_members_router
from routers.case_exports import router as case_exports_router
from routers.dossiers import router as dossiers_router
from routers.auth import router as auth_router
from routers.evidence import router as evidence_router
from routers.evidence_readings import router as evidence_readings_router
from routers.background_tasks import router as background_tasks_router
from routers.profiles import router as profiles_router
from routers.filesystem import router as filesystem_router
from routers.chat_history import router as chat_history_router
from routers.system_logs import router as system_logs_router
from routers.removed_records import router as removed_records_router
from routers.deleted_items import router as deleted_items_router
from routers.backfill import router as backfill_router
from routers.database import router as database_router
from routers.llm_config import router as llm_config_router
from routers.ai_settings import router as ai_settings_router
from routers.workspace import router as workspace_router
from routers.work import router as work_router
from routers.workspace_overview import router as workspace_overview_router
from routers.workspace_entries import router as workspace_entries_router
from routers.client_reports import router as client_reports_router
from routers.theory_additions import router as theory_additions_router
from routers.relation_queries import router as relation_queries_router
from routers.corroborate import router as corroborate_router
from routers.phone_ask import router as phone_ask_router
from routers.phone_mentions import router as phone_mentions_router
from routers.leads import router as leads_router
from routers.corroborate_overlaps import router as corroborate_overlaps_router
from routers.workspace_ai import router as workspace_ai_router
from routers.agent_proposals import router as agent_proposals_router
from routers.phone_monitoring import router as phone_monitoring_router
from routers.users import router as users_router
from routers.setup import router as setup_router
from routers.cost_ledger import router as cost_ledger_router
from routers.admin_ai_costs import router as admin_ai_costs_router
from routers.admin_reader_gaps import router as admin_reader_gaps_router
from routers.admin_party_coverage import router as admin_party_coverage_router
from routers.admin_update import router as admin_update_router
from routers.financial import router as financial_router
from routers.financial_ledger import router as financial_ledger_router
from routers.financial_statement_import import router as financial_statement_import_router
from routers.financial_ingest import router as financial_ingest_router
from routers.financial_adjudication import router as financial_adjudication_router
from routers.financial_matters import router as financial_matters_router
from routers.financial_leads import router as financial_leads_router
from routers.financial_reaching import router as financial_reaching_router
from routers.financial_ways_in import router as financial_ways_in_router
from routers.financial_reconciliation import router as financial_reconciliation_router
from routers.financial_judgements import router as financial_judgements_router
from routers.financial_before_after import router as financial_before_after_router
from routers.financial_evidence_parts import router as financial_evidence_parts_router
from routers.maintenance import router as maintenance_router
from routers.case_deadlines import router as case_deadlines_router
from routers.notebook import router as notebook_router
from routers.evidence_folders import router as evidence_folders_router
from routers.triage import router as triage_router
from routers.significant import router as significant_router

__all__ = [
    "graph_router",
    "chat_router",
    "agent_router",
    "query_router",
    "timeline_router",
    "photos_router",
    "snapshots_router",
    "cases_router",
    "case_members_router",
    "case_exports_router",
    "dossiers_router",
    "auth_router",
    "evidence_router",
    "evidence_readings_router",
    "background_tasks_router",
    "profiles_router",
    "filesystem_router",
    "chat_history_router",
    "system_logs_router",
    "removed_records_router",
    "deleted_items_router",
    "backfill_router",
    "database_router",
    "llm_config_router",
    "ai_settings_router",
    "workspace_router",
    "work_router",
    "workspace_overview_router",
    "workspace_entries_router",
    "client_reports_router",
    "theory_additions_router",
    "relation_queries_router",
    "corroborate_router",
    "phone_ask_router",
    "phone_mentions_router",
    "leads_router",
    "corroborate_overlaps_router",
    "workspace_ai_router",
    "agent_proposals_router",
    "phone_monitoring_router",
    "users_router",
    "setup_router",
    "cost_ledger_router",
    "admin_ai_costs_router",
    "admin_reader_gaps_router",
    "admin_party_coverage_router",
    "admin_update_router",
    "financial_router",
    "financial_ledger_router",
    "financial_statement_import_router",
    "financial_ingest_router",
    "financial_adjudication_router",
    "financial_matters_router",
    "financial_leads_router",
    "financial_reaching_router",
    "financial_ways_in_router",
    "financial_reconciliation_router",
    "financial_judgements_router",
    "financial_before_after_router",
    "financial_evidence_parts_router",
    "maintenance_router",
    "case_deadlines_router",
    "notebook_router",
    "evidence_folders_router",
    "triage_router",
    "significant_router",
]
