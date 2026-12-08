"""Assemble the Loupe read-only FastMCP server instance.

Uses ``stateless_http=True`` and ``json_response=True`` so it runs safely across
multi-worker Uvicorn (``--workers 2`` on GCloud Linux) and behind nginx.
DNS-rebinding Host-header checks are disabled in favor of Bearer JWT / PAT auth
because production nginx rewrites ``Host`` to the upstream address (``deploy/nginx-loupe-frontend.conf``).
"""
from __future__ import annotations

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

from services.mcp import (
    tools_cases,
    tools_casework,
    tools_docs,
    tools_financial,
    tools_graph,
    tools_phones,
)
from services.mcp.instructions import FORENSIC_RULES_RESOURCE, MCP_SERVER_INSTRUCTIONS


def build_mcp_server() -> FastMCP:
    mcp = FastMCP(
        name="Loupe",
        instructions=MCP_SERVER_INSTRUCTIONS,
        streamable_http_path="/",
        json_response=True,
        stateless_http=True,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )

    tools_cases.register(mcp)
    tools_graph.register(mcp)
    tools_docs.register(mcp)
    tools_financial.register(mcp)
    tools_phones.register(mcp)
    tools_casework.register(mcp)

    @mcp.resource(
        "loupe://forensic-rules",
        name="Loupe Forensic Grounding Rules",
        description="Coverage, citation, proof-class, financial-total, and movement-caveat rules for Loupe investigations.",
        mime_type="text/markdown",
    )
    def forensic_rules() -> str:
        return FORENSIC_RULES_RESOURCE

    return mcp


mcp_server: FastMCP = build_mcp_server()
