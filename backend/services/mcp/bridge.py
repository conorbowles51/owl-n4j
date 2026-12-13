"""Shared read-only bridge between MCP tools and Loupe's domain/agent tools.

Responsibilities:
1. Enforce per-call case access (`require_case_view`) before touching any store.
2. Open a fresh `REPEATABLE READ` + `SET TRANSACTION READ ONLY` Postgres session.
3. Instantiate a clean per-call `AgentToolContext` with `case_id` and `user_id` locked.
4. Post-process every returned payload through `model_payloads.with_readable_amounts()`
   so financial `*_minor` values always carry formatted currency strings.
5. Strip LangGraph-only fields (`result_id`, `artifact`, `read_tool_result_page` hints)
   and translate errors into clear, actionable messages for external LLMs.
"""
from __future__ import annotations

import json
import logging
from contextlib import contextmanager
from typing import Any, Callable, ContextManager

from datetime import date, datetime
from decimal import Decimal
import uuid
from sqlalchemy.orm import Session

from services.mcp.auth import McpAuthError, McpPrincipal, get_current_principal, require_case_view

logger = logging.getLogger(__name__)


def _to_jsonable(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (uuid.UUID, Decimal)):
        return str(value)
    if isinstance(value, dict):
        return {str(k): _to_jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_to_jsonable(item) for item in value]
    return str(value)


_ZERO_DECIMAL_CURRENCIES = frozenset({
    "BIF", "CLP", "DJF", "GNF", "ISK", "JPY", "KMF", "KRW", "PYG", "RWF", "UGX", "UYI", "VND", "VUV", "XAF", "XOF", "XPF",
})
_THREE_DECIMAL_CURRENCIES = frozenset({"BHD", "IQD", "JOD", "KWD", "LYD", "OMR", "TND"})


def _format_minor_fallback(minor: int, currency: str) -> str:
    code = currency.strip().upper()
    if code in _ZERO_DECIMAL_CURRENCIES:
        return f"{code} {minor:,}"
    exp = 3 if code in _THREE_DECIMAL_CURRENCIES else 2
    sign = "-" if minor < 0 else ""
    mag = abs(minor)
    scale = 10 ** exp
    whole, frac = divmod(mag, scale)
    return f"{code} {sign}{whole:,}.{frac:0{exp}d}"


def _format_minor_amount(value: Any, currency: str) -> str | None:
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        return None
    text = str(value).strip()
    if not (text.isdigit() or (text.startswith("-") and text[1:].isdigit())):
        return None
    amount_int = int(text)
    try:
        from services.phone.link_edges import format_minor

        return format_minor(amount_int, currency)
    except ImportError:
        # Windows dev: services.financial.__init__ pulls Unix-only fcntl via periodic_audit_anchor.
        return _format_minor_fallback(amount_int, currency)
    except Exception:
        return None


def with_readable_amounts(value: Any, currency: str | None = None) -> Any:
    """Attach human-readable currency strings (e.g. ``amount: 'MXN 1,463,536.83'``) beside every ``*_minor`` field."""
    if isinstance(value, list):
        return [with_readable_amounts(item, currency) for item in value]
    if not isinstance(value, dict):
        return value
    own = value.get("currency")
    if isinstance(own, str) and len(own.strip()) == 3:
        currency = own.strip().upper()
    out: dict[str, Any] = {}
    for key, item in value.items():
        out[key] = with_readable_amounts(item, currency) if isinstance(item, (dict, list)) else item
        if currency and isinstance(key, str) and key.endswith("_minor") and len(key) > 6:
            base = key[:-6]
            if base not in value:
                formatted = _format_minor_amount(item, currency)
                if formatted is not None:
                    out[base] = formatted
    return out

# Hard character ceiling on serialized MCP tool payloads to protect external client context windows.
MAX_MCP_RESPONSE_CHARS = 160_000

# Optional override hook for tests (returns a read-only SQLAlchemy Session context manager).
_TEST_SESSION_FACTORY: Callable[[], ContextManager[Session]] | None = None


def _default_financial_session():
    from postgres.session import _get_session_local
    from sqlalchemy import text as _sql_text

    @contextmanager
    def _session():
        with _get_session_local()() as session:
            if session.get_bind().dialect.name == "postgresql":
                session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
                session.execute(_sql_text("SET TRANSACTION READ ONLY"))
            yield session

    return _session


def _build_agent_tools(case_id: str, user_id: str, session_factory: Callable[[], ContextManager[Session]]):
    from services.agent.tools import AgentToolContext, make_agent_tools

    context = AgentToolContext(
        case_id=case_id,
        ledger_session_factory=session_factory,
        user_id=user_id,
    )
    return make_agent_tools(context)


def set_session_factory_override(factory: Callable[[], ContextManager[Session]] | None) -> None:
    global _TEST_SESSION_FACTORY
    _TEST_SESSION_FACTORY = factory


def get_read_session_factory() -> Callable[[], ContextManager[Session]]:
    return _TEST_SESSION_FACTORY or _default_financial_session()


@contextmanager
def open_readonly_session():
    with get_read_session_factory()() as db:
        yield db


def _clean_payload(raw: Any, tool_name: str) -> dict[str, Any]:
    """Normalize an agent tool's raw return dict into a clean, readable MCP payload."""
    if not isinstance(raw, dict):
        return {"tool": tool_name, "status": "success", "data": with_readable_amounts(_to_jsonable(raw))}

    status = raw.get("status") or ("error" if raw.get("error") else "success")
    summary = raw.get("summary")
    error = raw.get("error")
    data = raw.get("data") if "data" in raw else {
        k: v for k, v in raw.items() if k not in {"result_id", "status", "summary", "error", "artifact"}
    }

    safe_data = with_readable_amounts(_to_jsonable(data))
    out: dict[str, Any] = {"tool": tool_name, "status": status}
    if summary:
        out["summary"] = str(summary)
    if error:
        out["error"] = str(error)
    if raw.get("phone_generation"):
        out["phone_generation"] = raw["phone_generation"]
    out["data"] = safe_data
    return out


def _enforce_size_cap(payload: dict[str, Any]) -> dict[str, Any]:
    """Ensure a single tool response stays within MAX_MCP_RESPONSE_CHARS cleanly."""
    serialized = json.dumps(payload, ensure_ascii=False, default=str)
    if len(serialized) <= MAX_MCP_RESPONSE_CHARS:
        return payload

    data = payload.get("data")
    if isinstance(data, dict):
        # Trim the largest list field cleanly while preserving totals and pagination hints.
        list_keys = [
            (k, len(json.dumps(v, ensure_ascii=False, default=str)))
            for k, v in data.items()
            if isinstance(v, list) and len(v) > 1
        ]
        list_keys.sort(key=lambda pair: pair[1], reverse=True)
        trimmed = dict(data)
        for key, _ in list_keys:
            items = list(trimmed[key])
            while len(items) > 1:
                items = items[: max(1, len(items) // 2)]
                trimmed[key] = items
                candidate = {
                    **payload,
                    "data": {
                        **trimmed,
                        "mcp_truncated": True,
                        "mcp_truncation_note": (
                            f"Truncated '{key}' to {len(items)} item(s) to stay within the MCP response size limit. "
                            "Re-run with a smaller limit, narrower date range, or pagination offset/cursor."
                        ),
                    },
                }
                if len(json.dumps(candidate, ensure_ascii=False, default=str)) <= MAX_MCP_RESPONSE_CHARS:
                    return candidate

    return {
        "tool": payload.get("tool"),
        "status": payload.get("status", "success"),
        "summary": payload.get("summary"),
        "mcp_truncated": True,
        "mcp_truncation_note": (
            "Response exceeded the MCP size limit. Narrow your filters (date range, entity, account, or smaller limit)."
        ),
        "preview": serialized[: MAX_MCP_RESPONSE_CHARS - 1024],
    }


def _error_payload(tool_name: str, message: str, *, hint: str | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"tool": tool_name, "status": "error", "error": message}
    if hint:
        out["next_step"] = hint
    return out


def invoke_agent_read_tool(
    case_id: str,
    tool_name: str,
    arguments: dict[str, Any] | None = None,
    *,
    principal: McpPrincipal | None = None,
) -> dict[str, Any]:
    """Authorize ``case_id`` for the current MCP principal and run an existing read tool from ``make_agent_tools``."""
    try:
        who = principal or get_current_principal()
        with open_readonly_session() as db:
            case_uuid, user = require_case_view(db, case_id, who)
    except McpAuthError as exc:
        return _error_payload(tool_name, exc.message)
    except (ValueError, LookupError) as exc:
        return _error_payload(tool_name, str(exc), hint="Call list_cases to verify available case IDs.")

    tools_by_name = {
        tool.name: tool
        for tool in _build_agent_tools(str(case_uuid), str(user.id), get_read_session_factory())
    }
    target = tools_by_name.get(tool_name)
    if target is None:
        return _error_payload(tool_name, f"Internal tool {tool_name!r} is not available.")

    clean_args = {k: v for k, v in (arguments or {}).items() if v is not None}
    try:
        try:
            raw = target.invoke(clean_args)
        except BufferError as exc:
            # The graph driver's read buffer refused once on a pooled connection ('Existing exports of data:
            # object cannot be re-sized', Demo 2 13 Dec 07:55; the next calls read normally). These tools only
            # read, so the read is asked once more before the caller is told it failed.
            logger.warning("MCP tool %s hit a graph driver buffer error for case %s; reading once more: %s",
                           tool_name, case_uuid, exc)
            raw = target.invoke(clean_args)
    except Exception as exc:
        logger.warning("MCP tool %s failed for case %s: %s", tool_name, case_uuid, exc)
        return _error_payload(
            tool_name,
            f"{tool_name} failed: {exc}",
            hint="Check the parameters (dates as YYYY-MM-DD, valid IDs/keys) and retry.",
        )

    return _enforce_size_cap(_clean_payload(raw, tool_name))


def invoke_direct_read(
    case_id: str,
    tool_name: str,
    runner: Callable[[Session, str, Any], dict[str, Any]],
    *,
    principal: McpPrincipal | None = None,
) -> dict[str, Any]:
    """Authorize ``case_id`` and execute a custom read-only function ``runner(db, case_id_str, user)``."""
    try:
        who = principal or get_current_principal()
        with open_readonly_session() as db:
            case_uuid, user = require_case_view(db, case_id, who)
            raw = runner(db, str(case_uuid), user)
    except McpAuthError as exc:
        return _error_payload(tool_name, exc.message)
    except (ValueError, LookupError) as exc:
        return _error_payload(tool_name, str(exc), hint="Call list_cases to verify available case IDs.")
    except Exception as exc:
        logger.warning("MCP direct tool %s failed for case %s: %s", tool_name, case_id, exc)
        return _error_payload(
            tool_name,
            f"{tool_name} failed: {exc}",
            hint="Check the parameters and retry.",
        )

    return _enforce_size_cap(_clean_payload(raw, tool_name))


def invoke_case_agnostic_read(
    tool_name: str,
    runner: Callable[[Session, McpPrincipal], dict[str, Any]],
    *,
    principal: McpPrincipal | None = None,
) -> dict[str, Any]:
    """Execute a read-only call that is not scoped to a single case (e.g. ``list_cases``)."""
    try:
        who = principal or get_current_principal()
        with open_readonly_session() as db:
            raw = runner(db, who)
    except McpAuthError as exc:
        return _error_payload(tool_name, exc.message)
    except Exception as exc:
        logger.warning("MCP tool %s failed: %s", tool_name, exc)
        return _error_payload(tool_name, f"{tool_name} failed: {exc}")

    return _enforce_size_cap(_clean_payload(raw, tool_name))
