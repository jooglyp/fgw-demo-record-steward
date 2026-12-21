"""The HTTP surface, and the trace that connects a request to the worker's steps."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from record_steward import telemetry
from record_steward.api.app import create_app
from tests.conftest import IDENTITIES, Env

OPERATOR = {"X-Demo-User": "operator-1"}
REVIEWER = {"X-Demo-User": "reviewer-1"}
VIEWER = {"X-Demo-User": "viewer-1"}
FEED = {"X-Demo-User": "ledger-feed"}


@pytest.fixture
def client(env: Env) -> Iterator[TestClient]:
    app = create_app(env.service, identities_path=IDENTITIES, embedded_worker=False)
    with TestClient(app) as test_client:
        yield test_client


def test_health_and_readiness(client: TestClient) -> None:
    assert client.get("/healthz").json() == {"status": "alive"}
    ready = client.get("/readyz")
    assert ready.status_code == 200
    assert ready.json() == {"ready": True, "checks": {"store": True, "worker": "external"}}


def test_the_status_page_is_served_whole_and_says_the_data_is_synthetic(client: TestClient) -> None:
    page = client.get("/")
    assert page.status_code == 200 and "text/html" in page.headers["content-type"]
    assert "synthetic" in page.text.lower()
    assert 'name="viewport"' in page.text
    # Nothing is fetched from another site: no script, style, font or image by URL.
    assert re.findall(r"""(?:src|href)\s*=\s*["']?(?:https?:)?//""", page.text) == []
    assert "@import" not in page.text


def test_an_unknown_demo_user_is_refused_everywhere(client: TestClient) -> None:
    for method, path in (
        ("get", "/api/status"),
        ("get", "/api/feed"),
        ("get", "/api/reviews"),
        ("post", "/api/imports"),
        ("post", "/api/events"),
        ("post", "/api/replay"),
    ):
        for headers in ({}, {"X-Demo-User": "nobody"}):
            response = getattr(client, method)(path, headers=headers)
            assert (response.status_code, response.json()) == (403, {"error": "UNKNOWN_DEMO_USER"})


def test_each_role_can_do_its_part_and_no_other(client: TestClient, env: Env) -> None:
    assert client.post("/api/imports", json={}, headers=VIEWER).status_code == 403
    assert client.post("/api/imports", json={}, headers=REVIEWER).status_code == 403
    assert client.post("/api/imports", json={}, headers=FEED).status_code == 403
    assert client.post("/api/imports", json={"mode": "fast"}, headers=OPERATOR).status_code == 422
    assert client.post("/api/imports", json={"page_size": 0}, headers=OPERATOR).status_code == 422
    assert client.post("/api/events", json={}, headers=VIEWER).status_code == 403
    assert client.post("/api/events", json={}, headers=REVIEWER).status_code == 403
    assert client.post("/api/replay", json={}, headers=REVIEWER).status_code == 403
    assert client.post("/api/replay", json={}, headers=FEED).status_code == 403
    assert client.get("/api/reviews", headers=FEED).status_code == 403
    assert client.get("/api/dead-letters", headers=FEED).status_code == 403
    assert client.get("/api/imports/run_missing", headers=VIEWER).status_code == 404
    assert client.get("/api/proposals/prp-missing", headers=VIEWER).status_code == 404
    assert env.service.status()["jobs"] == {} and env.service.status()["inbox"] == {}


def test_an_import_runs_from_start_to_applied_over_http(client: TestClient, env: Env) -> None:
    started = client.post("/api/imports", json={}, headers=OPERATOR)
    assert started.status_code == 202
    run_id = started.json()["run_id"]
    env.service.drain()
    run = client.get(f"/api/imports/{run_id}", headers=REVIEWER).json()
    assert run["status"] == "awaiting_approval" and run["synthetic"] is True
    waiting = client.get(f"/api/imports/{run_id}/proposals", headers=REVIEWER).json()
    assert len(waiting) == run["change_set"]["proposals"]
    assert client.post(
        f"/api/imports/{run_id}/decision",
        json={"action": "approve", "digest": run["change_set"]["digest"]},
        headers=OPERATOR,
    ).json() == {"error": "REVIEWER_ROLE_REQUIRED"}
    assert env.effects() == 0
    decided = client.post(
        f"/api/imports/{run_id}/decision",
        json={"action": "approve", "digest": run["change_set"]["digest"]},
        headers=REVIEWER,
    )
    assert decided.status_code == 202
    env.service.drain()
    run = client.get(f"/api/imports/{run_id}", headers=VIEWER).json()
    assert run["status"] == "completed"
    assert run["outcome"]["applied"]["applied"] == decided.json()["proposals"]
    status = client.get("/api/status", headers=VIEWER).json()
    assert status["effects_applied"] == decided.json()["proposals"]
    kinds = [n["kind"] for n in client.get("/api/feed", headers=VIEWER).json()]
    assert kinds[0] == "import.awaiting_approval" and kinds[-1] == "import.completed"
    events = {a["event"] for a in client.get(f"/api/imports/{run_id}/audit", headers=VIEWER).json()}
    assert {"import.started", "record.decided", "change_set.decided", "proposal.applied"} <= events

    # One review item, resolved over HTTP.
    queue = client.get("/api/reviews", headers=REVIEWER).json()
    review_id = queue[0]["review_id"]
    shown = client.get(f"/api/reviews/{review_id}", headers=REVIEWER).json()
    option = shown["options"][-1]
    answer = {
        "resolution": option["resolution"],
        "item_id": option["item_id"],
        "digest": option["digest"],
    }
    assert (
        client.post(f"/api/reviews/{review_id}/decision", json=answer, headers=VIEWER).status_code
        == 403
    )
    resolved = client.post(f"/api/reviews/{review_id}/decision", json=answer, headers=REVIEWER)
    assert resolved.status_code == 202
    env.service.drain()
    assert env.effects() == decided.json()["proposals"] + 1
    assert len(client.get("/api/reviews", headers=REVIEWER).json()) == len(queue) - 1


def test_simulated_events_reach_the_feed_the_status_page_polls(
    client: TestClient, env: Env
) -> None:
    before = client.get("/api/feed", headers=VIEWER).json()
    assert before == []
    out = client.post("/api/events/simulate", json={}, headers=FEED)
    assert out.status_code == 202 and out.json() == {"published": 9, "duplicates": 1}
    env.service.drain()
    feed = client.get("/api/feed", headers=VIEWER).json()
    kinds = [n["kind"] for n in feed]
    assert "event.dead_lettered" in kinds and "proposal.waiting" in kinds
    last = feed[-1]["seq"]
    assert client.get(f"/api/feed?after={last}", headers=VIEWER).json() == []
    dead = client.get("/api/dead-letters", headers=REVIEWER).json()
    assert sorted(d["result"] for d in dead) == ["EVENT_INVALID", "SCHEMA_UNSUPPORTED"]
    assert client.post(
        f"/api/dead-letters/{dead[0]['offset']}/requeue", headers=REVIEWER
    ).json() == {"error": "OPERATOR_ROLE_REQUIRED"}
    assert (
        client.post(f"/api/dead-letters/{dead[0]['offset']}/requeue", headers=OPERATOR).status_code
        == 202
    )
    replayed = client.post("/api/replay", json={}, headers=OPERATOR)
    assert replayed.status_code == 202
    proposals = env.service.store.proposal_counts()
    env.service.drain()
    assert env.service.store.proposal_counts() == proposals
    waiting = client.get("/api/proposals", headers=REVIEWER).json()
    one = waiting[0]
    shown = client.get(f"/api/proposals/{one['proposal_id']}", headers=REVIEWER).json()
    assert shown["digest"] == one["digest"] and shown["state"] == "proposed"
    approved = client.post(
        f"/api/proposals/{one['proposal_id']}/decision",
        json={"action": "approve", "digest": one["digest"]},
        headers=REVIEWER,
    )
    assert approved.status_code == 202
    env.service.drain()
    assert env.effects() == 1


def test_event_bodies_that_cannot_be_kept_are_refused_and_the_rest_is_kept(
    client: TestClient, env: Env
) -> None:
    not_json = client.post("/api/events", content=b"{not json", headers=FEED)
    assert (not_json.status_code, not_json.json()) == (400, {"error": "EVENT_NOT_JSON"})
    too_large = client.post("/api/events", content=b'{"a": "' + b"x" * 20000 + b'"}', headers=FEED)
    assert (too_large.status_code, too_large.json()) == (400, {"error": "EVENT_TOO_LARGE"})
    assert env.service.store.inbox_counts() == {}
    odd = client.post("/api/events", json={"hello": "world"}, headers=FEED)
    assert odd.status_code == 202
    env.service.drain()
    assert env.service.store.inbox_counts() == {"dead": 1}


def _spans_of(trace_id: str) -> list[Any]:
    return [
        s
        for s in telemetry.memory_spans()
        if f"{s.get_span_context().trace_id:032x}" == trace_id  # type: ignore[union-attr]
    ]


def test_one_trace_runs_from_the_producer_through_the_api_to_the_consumer(
    client: TestClient, env: Env
) -> None:
    trace_id = "4bf92f3577b34da6a3ce929d0e0e4736"
    item = env.item()
    event = env.event(env.record(item, serial=(item.serial or "")[:-1] + "X"))
    sent = client.post(
        "/api/events",
        json=event,
        headers={**FEED, "traceparent": f"00-{trace_id}-00f067aa0ba902b7-01"},
    )
    assert sent.status_code == 202
    env.service.drain()
    names = [s.name for s in _spans_of(trace_id)]
    for expected in (
        "api.event.ingest",
        "event.ingest",
        "event.process",
        "reconcile.record",
        "assist.decide",
        "model.call",
        "tool.propose_link",
    ):
        assert expected in names, (expected, names)
    audit = [a for a in env.service.store.list_audit() if a["event"] == "record.decided"]
    assert audit[-1]["trace_id"] == trace_id
    text = "\n".join(s.to_json() for s in _spans_of(trace_id))
    assert (item.serial or "") not in text and item.name not in text

    # A header that is not a W3C trace context is ignored, not trusted.
    other = client.post(
        "/api/events",
        json=env.event(env.record(env.item(skip=1))),
        headers={**FEED, "traceparent": "junk"},
    )
    assert other.status_code == 202


def test_an_import_keeps_one_trace_across_the_request_and_the_worker(
    client: TestClient, env: Env
) -> None:
    run_id = client.post("/api/imports", json={"mode": "rules"}, headers=OPERATOR).json()["run_id"]
    env.service.drain()
    trace_id = env.service.store.get_run(run_id)["trace_id"]
    names = [s.name for s in _spans_of(trace_id)]
    assert names.count("import.page") == 7
    assert {"api.import.start", "worker.job", "reconcile.record"} <= set(names)
    audit = client.get(f"/api/imports/{run_id}/audit", headers=VIEWER).json()
    assert {a["trace_id"] for a in audit if a["event"] == "record.decided"} == {trace_id}


def test_long_attribute_values_are_replaced_by_their_length() -> None:
    safe = telemetry.safe_attrs({"note": "x" * 500, "n": 3, "obj": {"a": 1}, "none": None})
    assert safe == {"note": "<500 chars withheld>", "n": 3, "obj": "<dict withheld>"}


def test_the_trace_summary_counts_model_and_tool_calls(env: Env, tmp_path: Any) -> None:
    telemetry.init_tracing("trace-test", tmp_path)
    try:
        item = env.item()
        env.send(env.record(item, serial=(item.serial or "")[:-1] + "X"))
    finally:
        telemetry.init_tracing("tests", None)
    spans = telemetry.load_spans(tmp_path)
    summary = telemetry.summarise(spans)
    assert json.dumps(summary)
    assert len(spans) > 5
    assert (summary["model_calls"], summary["tool_calls"], summary["tool_errors"]) == (2, 2, 0)
    assert summary["input_tokens"] > 0
    assert summary["spans"]["reconcile.record"]["count"] == 1
