"""MCP adapter: the read-only tools over streamable HTTP.

It exposes exactly the tools the registry marks read-only for the viewer role and calls
them through the registry, so the argument checks are the ones every other adapter gets.
The caller is a fixed demo identity. The endpoint offers no tool that writes, decides or
applies anything.
"""

from __future__ import annotations

from typing import Any

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.transport_security import TransportSecuritySettings

from .domain import Principal
from .steward import Steward
from .tools import REGISTRY, ToolContext, ToolRegistry

MCP_ROLE = "viewer"
MCP_PRINCIPAL = Principal(principal_id="mcp-client", roles=["viewer"])
EXPOSED = ("catalog_item", "dead_letters", "get_proposal", "review_queue", "run_status", "status")


def build_mcp(
    steward: Steward, registry: ToolRegistry = REGISTRY, allowed_hosts: list[str] | None = None
) -> tuple[MCPServer, Any]:
    """Return the MCP server and its ASGI app (streamable HTTP at ``/mcp``)."""
    allowed = sorted(t.name for t in registry.for_role(MCP_ROLE, read_only=True))
    if allowed != sorted(EXPOSED):
        raise RuntimeError(f"MCP tools {sorted(EXPOSED)} do not match the registry {allowed}")
    server = MCPServer(
        "record-steward", instructions="Read-only reconciliation status tools. Synthetic data."
    )

    def call(name: str, ctx: Context, parsed: dict[str, Any]) -> dict[str, Any]:
        # Validate the arguments exactly as the caller sent them. The MCP layer drops unknown
        # arguments before the tool function runs; the registry must see them to reject them.
        raw = (ctx.request_context.params or {}).get("arguments")
        args = dict(raw) if isinstance(raw, dict) else parsed
        return registry.call(
            name, ToolContext(steward=steward, principal=MCP_PRINCIPAL, role=MCP_ROLE), args
        )

    @server.tool(name="status", description=registry.get("status").description)
    def status(ctx: Context) -> dict[str, Any]:
        return call("status", ctx, {})

    @server.tool(name="review_queue", description=registry.get("review_queue").description)
    def review_queue(ctx: Context) -> dict[str, Any]:
        return call("review_queue", ctx, {})

    @server.tool(name="dead_letters", description=registry.get("dead_letters").description)
    def dead_letters(ctx: Context) -> dict[str, Any]:
        return call("dead_letters", ctx, {})

    @server.tool(name="catalog_item", description=registry.get("catalog_item").description)
    def catalog_item(item_id: str, ctx: Context) -> dict[str, Any]:
        return call("catalog_item", ctx, {"item_id": item_id})

    @server.tool(name="run_status", description=registry.get("run_status").description)
    def run_status(run_id: str, ctx: Context) -> dict[str, Any]:
        return call("run_status", ctx, {"run_id": run_id})

    @server.tool(name="get_proposal", description=registry.get("get_proposal").description)
    def get_proposal(proposal_id: str, ctx: Context) -> dict[str, Any]:
        return call("get_proposal", ctx, {"proposal_id": proposal_id})

    security = TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=allowed_hosts or ["127.0.0.1:*", "localhost:*"],
        allowed_origins=["http://127.0.0.1:*", "http://localhost:*"],
    )
    app = server.streamable_http_app(
        stateless_http=True, json_response=True, transport_security=security
    )
    return server, app
