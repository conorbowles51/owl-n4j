"""Every billed model call is recorded and placed in one group on the AI costs page (lx-credits).

Measured 15 to 30 Nov 2026 from DeepSeek's own balance: $207.18 charged, $137.94 recorded. Calls made with no cost
context wrote no record, and the build jobs' read-only sessions refused theirs."""
import json
import uuid
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from services import ai_costs_service as costs
from services import cost_spool
from services.spend_origin import spend_by_origin

USAGE = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}


def test_a_call_with_no_context_is_recorded_and_says_who_made_it():
    written = []
    with patch.object(costs, "record_cost", side_effect=lambda **k: written.append(k)), \
            patch("postgres.session.get_background_session") as session, \
            patch("postgres.session.process_role", return_value="lx-agentfit_replay"):
        session.return_value.__enter__.return_value = object()
        costs.record_metered_call("deepseek", "deepseek-v4-pro", USAGE)
    [record] = written
    assert record["extra_metadata"] == {"origin": "build_jobs"}
    assert record["description"] == "Tests by the build jobs" and record["case_id"] is None


def test_the_server_itself_is_not_called_the_build_jobs():
    for role in ("web", "case-export", "phone-sweep", "prepare"):
        assert costs.call_origin(role) == "unattributed"
    assert costs.call_origin("financial_agent_gate") == "build_jobs"
    assert costs.unattributed_context().meter_calls


def test_each_record_lands_in_exactly_one_group():
    rows = [
        ("Alexandra", False, False, None, 26.26, 10),
        ("Loupe jobs (automated checks)", False, False, None, 82.54, 5),
        (None, True, False, None, 4.39, 3),
        (None, True, True, "unattributed", 1.0, 1),
        (None, True, True, "build_jobs", 2.0, 2),
    ]
    groups = {item["label"]: item for item in spend_by_origin(rows)}
    assert groups["People's work"]["cost_usd"] == pytest.approx(26.26)
    assert groups["Tests by the build jobs"]["cost_usd"] == pytest.approx(84.54)
    assert groups["Background work"]["cost_usd"] == pytest.approx(4.39)
    assert groups["Not tied to a case"]["cost_usd"] == pytest.approx(1.0)
    assert sum(item["request_count"] for item in groups.values()) == 21


class ReadOnlyDb:
    def __init__(self):
        self.added = []

    def add(self, record):
        self.added.append(record)

    def flush(self):
        raise RuntimeError("(psycopg.errors.ReadOnlySqlTransaction) cannot execute INSERT in a read-only transaction")


def test_a_record_a_read_only_session_refuses_is_kept_and_written_once_later(tmp_path, monkeypatch):
    monkeypatch.setenv("LOUPE_COST_SPOOL_DIR", str(tmp_path))
    with patch.object(costs, "resolve_pricing_rate", return_value=None):
        with pytest.raises(RuntimeError, match="read-only"):
            costs.record_cost(db=ReadOnlyDb(), job_type=costs.CostJobType.AI_ASSISTANT, provider="deepseek",
                              model_id="deepseek-v4-pro", operation_kind="chat_completion",
                              prompt_tokens=1000, completion_tokens=100, prompt_cache_hit_tokens=0,
                              prompt_cache_miss_tokens=1000, description="agent replay")
    [path] = list(tmp_path.glob("*.jsonl"))
    [line] = [json.loads(raw) for raw in path.read_text().splitlines()]
    assert line["provider"] == "deepseek" and line["cost_usd"] > 0
    assert line["extra_metadata"]["origin"] == "build_jobs"
    uuid.UUID(line["id"])

    inserted = {}

    class Db:
        def execute(self, statement, params):
            new = params["id"] not in inserted
            inserted.setdefault(params["id"], params)
            return SimpleNamespace(rowcount=1 if new else 0)

        def commit(self):
            pass

    db = Db()
    assert cost_spool.load_spooled(db, tmp_path) == 1
    assert cost_spool.load_spooled(db, tmp_path) == 0  # written once, by id
    assert json.loads(inserted[line["id"]]["extra_metadata"])["origin"] == "build_jobs"


def test_any_other_refusal_is_not_kept(tmp_path, monkeypatch):
    monkeypatch.setenv("LOUPE_COST_SPOOL_DIR", str(tmp_path))
    assert not cost_spool.is_read_only_refusal(RuntimeError("duplicate key"))
