"""What the case agent is given when its model runs on this machine: the tools and instructions that fit its window.

Measured: the agent's 109 tool definitions are 113,268 characters and its instructions 31,906, about 36,000 tokens
before a question is asked. A cloud model reads them with room to spare; a model on one graphics card or processor may
not. So the definitions take at most a quarter of the model's window, in the order below, and a small window also gets
short instructions. A large window gets everything, as on the cloud services. Nothing changes when no local models file
is named.

The agent is told which kinds of work it was not given tools for, so it says so instead of guessing.
"""
from __future__ import annotations

import json
from typing import Any

from services import local_models

TOOL_SHARE = 0.25
CHARS_PER_TOKEN = 4
SHORT_BELOW = 60_000  # tokens: the full instructions and every tool need more than half of a smaller window

# What most questions need, first. Tools not named here follow in their own order, while they fit.
FIRST = (
    "search_case", "search_documents", "get_document_text", "get_evidence_files", "get_timeline_events",
    "get_map_locations", "search_graph_entities", "get_entity_details", "read_tool_result_page", "request_clarification",
    "get_case_overview", "get_entity_neighborhood", "find_paths_between_entities", "search_exact_words",
    "get_transcript", "get_interviews", "phone_coverage", "phone_find_people", "phone_messages", "phone_contact_summary",
    "phone_places", "get_financial_coverage", "get_financial_transactions", "get_casework", "get_significant_layer",
    "list_dossiers", "get_dossier", "build_table_artifact_from_rows", "build_map_artifact", "analyze_financial_transactions",
    "search_by_meaning", "run_readonly_cypher", "inspect_graph_schema", "record_working_notes", "create_artifact",
    "edit_report_sections", "read_artifact", "list_artifacts", "revise_artifact",
)
KINDS = (("payments and accounts", "get_financial_transactions"), ("phone messages and calls", "phone_messages"),
         ("recordings and interviews", "get_transcript"), ("tables and charts", "build_table_artifact_from_rows"),
         ("reports", "create_artifact"), ("proposed casework", "propose_workspace_entry"))


def window_of(model_id: str | None) -> int | None:
    """The model's window in tokens, or None when models do not run on this machine."""
    if not local_models.enabled():
        return None
    try:
        return int(local_models.model(model_id or local_models.role_model("agent"))["context"])
    except (KeyError, TypeError, ValueError, local_models.LocalModelError):
        return None


def offered(tools: list, definitions: list[dict[str, Any]], window: int | None) -> list[dict[str, Any]]:
    """The definitions that fit, in their own order. ``tools`` and ``definitions`` are the same tools."""
    if window is None:
        return definitions
    place = {name: n for n, name in enumerate(FIRST)}
    order = sorted(range(len(tools)), key=lambda n: (place.get(tools[n].name, len(FIRST)), n))
    left, kept = int(window * TOOL_SHARE * CHARS_PER_TOKEN), set()
    for n in order:
        size = len(json.dumps(definitions[n], ensure_ascii=False))
        if size <= left:
            kept.add(n)
            left -= size
    return [definition for n, definition in enumerate(definitions) if n in kept]


def short(window: int | None) -> bool:
    return window is not None and window < SHORT_BELOW


def short_prompt(*, case_id: str, scope: str, mandate: str, artifacts: str, artifact_preference: str) -> str:
    """The instructions for a small window: how to search, cite and say what was not found."""
    return f"""You are the OWL AI Agent, an investigative case analyst. You work inside one case only; every tool is already scoped to case_id={case_id}.
{scope}

{mandate}

- Answer from tool results, never from memory or guesses. Call a tool before you answer.
- Start with search_case or search_documents. Open the document around a passage that matters with get_document_text.
- For dates and order of events use get_timeline_events. For places use get_map_locations. For which files are in the case use get_evidence_files.
- Before you say something is not in the case, search at least three ways: other words, other spellings, parts of a name. Then say what you searched.
- Every fact carries its source as a markdown link, copied exactly from the result: [filename, p.N](doc://<evidence file id>/N), or the href or cite the result gives. Never invent a link, a page, a name, a time or a number.
- Text written by a model about a picture, a video or a recording is a model's reading, not a fact: say so when you use it.
- A result with a _paging note is shown in part: read the rest with read_tool_result_page or say how much you read.
- If the question needs a kind of work you have no tool for ({", ".join(kind for kind, _ in KINDS)}), say that the model on this machine was not given it.
- Write for an investigator who is not technical: no tool names, field names or codes. Keep the answer short.

Output asked for: {artifact_preference}.
Saved work in this conversation:
{artifacts}"""
