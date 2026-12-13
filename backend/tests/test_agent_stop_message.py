"""A job stopped by its work clock says so in words; one stopped by its step limit says that (reason code unchanged)."""
from services.agent import durable_execution as D
from services.agent import graph as g


def test_time_limit_names_time_and_the_steps_used():
    c = D.stop_clarification(g, used=136, total_budget=224, work_seconds=3600)
    assert c["question"].startswith("The job reached its time limit of one hour after 136 of its 224 steps.")
    assert "budget" not in c["question"]
    assert c["context"]["reason"] == "tool_budget_exhausted" and c["context"]["limit"] == "time"


def test_step_limit_names_steps():
    c = D.stop_clarification(g, used=224, total_budget=224, work_seconds=3600)
    assert c["question"].startswith("The job used all its 224 steps.")
    assert c["context"]["limit"] == "steps"


def test_other_time_limits_in_words():
    assert "of 2 hours after" in D.stop_clarification(g, used=1, total_budget=9, work_seconds=7200)["question"]
    assert "of 90 minutes after" in D.stop_clarification(g, used=1, total_budget=9, work_seconds=5400)["question"]
