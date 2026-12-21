"""One tool registry behind three adapters: MCP over HTTP, the matching step and the CLI."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client

from record_steward.api.app import create_app
from record_steward.assist import open_session
from record_steward.contract import parse_record
from record_steward.errors import AccessDenied, ExecutionRefused, InvalidRequest
from record_steward.localserver import serve_in_thread
from record_steward.matching import decide_by_rules
from record_steward.mcp_server import EXPOSED
from record_steward.tools import REGISTRY, CliToolAdapter, MatcherToolAdapter, ToolContext
from tests.conftest import BOTH, FEED, IDENTITIES, OPERATOR, REVIEWER, VIEWER, Env


def _mcp(env: Env, calls: list[tuple[str, dict[str, Any]]]) -> tuple[list[str], list[Any]]:
    """Call tools over real MCP streamable HTTP. Returns the names and (is_error, payload) pairs."""
    app = create_app(env.service, identities_path=IDENTITIES, embedded_worker=False)

    async def go(base_url: str) -> tuple[list[str], list[Any]]:
        async with (
            streamable_http_client(f"{base_url}/tools/mcp") as streams,
            ClientSession(streams[0], streams[1]) as session,
        ):
            await session.initialize()
            names = [t.name for t in (await session.list_tools()).tools]
            out = []
            for name, args in calls:
                result = await session.call_tool(name, args)
                text = result.content[0].text if result.content else ""  # type: ignore[union-attr]
                try:
                    payload = json.loads(text)
                except json.JSONDecodeError:
                    payload = text
                out.append((bool(result.is_error), payload))
            return names, out

    with serve_in_thread(app) as base_url:
        return asyncio.run(go(base_url))


def _cli(env: Env, who: Any, role: str) -> CliToolAdapter:
    return CliToolAdapter(ToolContext(steward=env.service.steward, principal=who, role=role))


def _matcher(env: Env) -> MatcherToolAdapter:
    item = env.item()
    raw = env.record(item, serial=(item.serial or "")[:-1] + "X")
    record = parse_record(raw, env.service.steward.depots)
    index = env.service.steward.index()
    rule = decide_by_rules(record, index)
    items = {c.item_id: index.items[c.item_id].model_dump() for c in rule.candidates}
    session, _selection, _blocked = open_session(
        record, rule, items, env.service.steward.harness.limits
    )
    assert session is not None
    return MatcherToolAdapter(env.service.steward, session)


def test_mcp_lists_only_the_read_only_tools_and_agrees_with_the_cli(env: Env) -> None:
    run_id = env.import_to_review()
    item = env.item()
    names, results = _mcp(
        env,
        [
            ("status", {}),
            ("catalog_item", {"item_id": item.item_id}),
            ("run_status", {"run_id": run_id}),
            ("review_queue", {}),
            ("dead_letters", {}),
        ],
    )
    assert sorted(names) == sorted(EXPOSED)
    assert sorted(names) == sorted(t.name for t in REGISTRY.for_role("viewer", read_only=True))
    assert not any(is_error for is_error, _ in results)
    cli = _cli(env, VIEWER, "viewer")
    assert sorted(cli.names()) == sorted(EXPOSED)
    assert results[0][1] == cli.call("status", {})
    assert results[1][1] == cli.call("catalog_item", {"item_id": item.item_id})
    assert results[2][1] == cli.call("run_status", {"run_id": run_id})
    assert results[3][1] == cli.call("review_queue", {})
    assert results[4][1] == cli.call("dead_letters", {})
    assert results[0][1]["synthetic"] is True


def test_bad_arguments_are_rejected_the_same_way_everywhere(env: Env) -> None:
    bad: list[tuple[str, dict[str, Any]]] = [
        ("catalog_item", {"item_id": "itm-0001", "fields": "*"}),  # an argument it does not take
        ("catalog_item", {"item_id": "x" * 80}),
        ("catalog_item", {}),
        ("run_status", {"run_id": 7}),
        ("status", {"verbose": True}),
    ]
    _names, results = _mcp(env, bad)
    assert all(is_error for is_error, _payload in results)
    cli = _cli(env, VIEWER, "viewer")
    for name, args in bad:
        with pytest.raises(InvalidRequest) as refused:
            cli.call(name, args)
        assert refused.value.code == "INVALID_TOOL_ARGUMENTS"
    matcher = _matcher(env)
    for args in (
        {"item_id": "itm-0001"},  # no evidence
        {"item_id": "itm-0001", "evidence": [{"field": "serial", "relation": "same"}]},
        {"item_id": "itm-0001", "evidence": [{"field": "status", "relation": "equal"}]},
        {"item_id": "itm-0001", "evidence": [], "confidence": 0.99},
    ):
        with pytest.raises(InvalidRequest) as refused:
            matcher.call("propose_link", args)
        assert refused.value.code == "INVALID_TOOL_ARGUMENTS"


def test_no_tool_that_writes_or_decides_is_reachable_over_mcp(env: Env) -> None:
    run_id = env.import_to_review()
    digest = env.service.run_view(run_id, REVIEWER)["change_set"]["digest"]
    _names, results = _mcp(
        env,
        [
            ("start_import", {}),
            ("decide_change_set", {"run_id": run_id, "action": "approve", "digest": digest}),
            ("apply_approval", {"approval_id": "apr_0000000000000000"}),
            ("ingest_event", {"event": {}}),
            ("propose_link", {"item_id": "itm-0001", "evidence": []}),
        ],
    )
    assert all(is_error for is_error, _payload in results)
    assert env.service.store.get_run(run_id)["status"] == "awaiting_approval"
    assert env.effects() == 0


def test_the_matching_step_can_call_three_opinion_tools_and_nothing_else(env: Env) -> None:
    matcher = _matcher(env)
    assert sorted(matcher.names()) == ["propose_link", "propose_new_item", "send_to_review"]
    others = [
        *sorted(t.name for t in REGISTRY.for_role("viewer")),
        "start_import",
        "ingest_event",
        "decide_change_set",
        "decide_proposal",
        "decide_review",
        "apply_approval",
        "no_such_tool",
    ]
    for name in others:
        with pytest.raises(AccessDenied) as refused:
            matcher.call(name, {})
        assert refused.value.code == "TOOL_NOT_ALLOWED_FOR_ROLE"
    # The opinion tools answer and store nothing.
    before = env.service.status()
    out = matcher.call("send_to_review", {"reason": "note_unclear"})
    assert out == {"tool": "send_to_review", "item_id": None, "reason": "note_unclear"}
    assert env.service.status() == before


def test_the_cli_adapter_offers_each_role_its_own_tools_and_never_the_executor(env: Env) -> None:
    with pytest.raises(AccessDenied) as refused:
        _cli(env, VIEWER, "operator")  # the viewer does not hold the operator role
    assert refused.value.code == "ROLE_NOT_HELD"
    for role in ("executor", "matcher"):
        with pytest.raises(AccessDenied) as refused:
            _cli(env, BOTH, role)
        assert refused.value.code == "ROLE_NOT_AVAILABLE_ON_THIS_ADAPTER"
    operator, reviewer = _cli(env, OPERATOR, "operator"), _cli(env, REVIEWER, "reviewer")
    feed = _cli(env, FEED, "feed")
    assert "start_import" in operator.names() and "decide_change_set" not in operator.names()
    assert "decide_change_set" in reviewer.names() and "start_import" not in reviewer.names()
    assert feed.names() == ["ingest_event"]
    offered = set(operator.names()) | set(reviewer.names()) | set(feed.names()) | set(EXPOSED)
    assert "apply_approval" not in offered
    assert [t.name for t in REGISTRY.for_role("executor")] == ["apply_approval"]
    with pytest.raises(AccessDenied):
        reviewer.call("apply_approval", {"approval_id": "apr_0000000000000000"})
    with pytest.raises(AccessDenied):
        operator.call(
            "decide_change_set", {"run_id": "run_x", "action": "approve", "digest": "d" * 16}
        )


def test_self_approval_and_a_stale_digest_are_refused_through_the_cli_and_the_api(env: Env) -> None:
    client = TestClient(create_app(env.service, identities_path=IDENTITIES, embedded_worker=False))
    run_id = env.import_to_review(who=BOTH)
    digest = env.service.run_view(run_id, BOTH)["change_set"]["digest"]
    args = {"run_id": run_id, "action": "approve", "digest": digest}

    with pytest.raises(AccessDenied) as refused:
        _cli(env, BOTH, "reviewer").call("decide_change_set", args)
    assert refused.value.code == "SELF_APPROVAL_NOT_ALLOWED"
    response = client.post(
        f"/api/imports/{run_id}/decision",
        json={"action": "approve", "digest": digest},
        headers={"X-Demo-User": BOTH.principal_id},
    )
    assert (response.status_code, response.json()) == (403, {"error": "SELF_APPROVAL_NOT_ALLOWED"})

    stale = {**args, "digest": "0" * 16}
    with pytest.raises(ExecutionRefused) as changed:
        _cli(env, REVIEWER, "reviewer").call("decide_change_set", stale)
    assert changed.value.code == "CHANGE_SET_CHANGED"
    response = client.post(
        f"/api/imports/{run_id}/decision",
        json={"action": "approve", "digest": "0" * 16},
        headers={"X-Demo-User": REVIEWER.principal_id},
    )
    assert (response.status_code, response.json()) == (409, {"error": "CHANGE_SET_CHANGED"})
    assert env.effects() == 0

    done = _cli(env, REVIEWER, "reviewer").call("decide_change_set", args)
    env.service.drain()
    assert env.effects() == done["proposals"] > 100


def test_the_mcp_endpoint_refuses_a_request_under_another_host_name(env: Env) -> None:
    """DNS rebinding: a page on another site makes the browser call this endpoint under its name."""
    app = create_app(env.service, identities_path=IDENTITIES, embedded_worker=False)
    hello = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "test", "version": "0"},
        },
    }
    headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
    with serve_in_thread(app) as base_url:
        allowed = httpx.post(f"{base_url}/tools/mcp", json=hello, headers=headers, timeout=10)
        refused = httpx.post(
            f"{base_url}/tools/mcp",
            json=hello,
            headers={**headers, "Host": "rebound.example"},
            timeout=10,
        )
    assert allowed.status_code == 200, allowed.text
    assert refused.status_code in (403, 421), refused.status_code
