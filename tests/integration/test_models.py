"""Provider swap: the assisted step works on a second provider behind the same interface."""

from __future__ import annotations

import dataclasses
import json
from typing import Any

import httpx
import pytest

from record_steward.assist import tool_specs
from record_steward.config import Settings
from record_steward.domain import ImportRequest
from record_steward.errors import TransientFailure
from record_steward.harness import load_prompt
from record_steward.models import make_model
from record_steward.models.llamacpp import grammar_schema, tool_choice_schema
from record_steward.models.openai_compat import OpenAICompatModel
from record_steward.models.scripted import ScriptedModel
from tests.conftest import FEED, OPERATOR, Env


def _fake_server(fail_first: int = 0) -> tuple[httpx.Client, list[dict[str, Any]]]:
    """An OpenAI-style endpoint that answers by delegating to the scripted double."""
    brain = ScriptedModel()
    seen: list[dict[str, Any]] = []
    state = {"failures": fail_first}
    second_prompt = load_prompt("second_v1")

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append({"body": body, "headers": dict(request.headers)})
        if state["failures"] > 0:
            state["failures"] -= 1
            return httpx.Response(503, json={"error": "busy"})
        system, user = body["messages"][0]["content"], body["messages"][1]["content"]
        turn = brain.chat(
            role="second" if system == second_prompt else "match",
            system=system,
            messages=[{"role": "user", "content": user}],
        )
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": c.call_id,
                                    "type": "function",
                                    "function": {
                                        "name": c.name,
                                        "arguments": json.dumps(c.arguments),
                                    },
                                }
                                for c in turn.tool_calls
                            ],
                        }
                    }
                ],
                "usage": {
                    "prompt_tokens": turn.input_tokens,
                    "completion_tokens": turn.output_tokens,
                },
            },
        )

    return httpx.Client(transport=httpx.MockTransport(handler)), seen


def _ambiguous(env: Env) -> dict[str, Any]:
    item = env.item()
    return env.record(item, serial=(item.serial or "")[:-1] + "X")


def _decide(env: Env, service: Any, record: dict[str, Any]) -> dict[str, Any]:
    service.ingest(env.event(record), FEED)
    service.drain()
    row = service.store.get_decision(record["source_id"], 1)
    assert row is not None
    return row["detail"]


def test_an_ambiguous_record_is_decided_on_the_openai_compatible_provider(env: Env) -> None:
    client, seen = _fake_server()
    remote = OpenAICompatModel("http://model.invalid/v1", "fake-model", client=client)
    record = _ambiguous(env)
    detail = _decide(env, env.new_service(model=remote), record)
    memory = dataclasses.replace(env.settings, database_url="sqlite://")
    reference = _decide(env, env.new_service(settings=memory), record)
    assert (detail["outcome"], detail["method"]) == ("linked", "assisted")
    for key in ("outcome", "method", "item_id", "reasons", "opinions"):
        assert detail[key] == reference[key], key
    assert len(seen) == 2
    for call in seen:
        body = call["body"]
        assert body["model"] == "fake-model" and body["temperature"] == 0
        assert [t["function"]["name"] for t in body["tools"]] == ["propose_link", "send_to_review"]
        assert all(t["type"] == "function" and t["function"]["parameters"] for t in body["tools"])
        assert "authorization" not in call["headers"]


def test_the_harness_record_names_the_provider_in_use(env: Env) -> None:
    client, _seen = _fake_server()
    remote = OpenAICompatModel("http://model.invalid/v1", "fake-model", client=client)
    service = env.new_service(model=remote)
    run_id = service.start_import(ImportRequest(page_size=200), OPERATOR)
    service.work_once()
    harness = service.store.get_run(run_id)["state"]["harness"]
    assert harness["model_adapter"] == "openai-compatible/fake-model"


def test_a_busy_provider_is_retried_and_then_sends_the_record_to_review(env: Env) -> None:
    client, seen = _fake_server(fail_first=1)
    remote = OpenAICompatModel("http://model.invalid/v1", "fake-model", client=client)
    detail = _decide(env, env.new_service(model=remote), _ambiguous(env))
    assert detail["outcome"] == "linked" and len(seen) == 3

    client, seen = _fake_server(fail_first=99)
    remote = OpenAICompatModel("http://model.invalid/v1", "fake-model", client=client)
    service = env.new_service(model=remote)
    detail = _decide(env, service, _ambiguous(env))
    assert (detail["outcome"], detail["reasons"]) == (
        "needs_review",
        ["MODEL_FAILED", "MODEL_HTTP_503"],
    )
    assert len(seen) == 3 and service.store.proposal_counts().get("proposed", 0) == 1


def test_a_provider_that_rejects_the_request_is_asked_once_and_the_record_goes_to_review(
    env: Env,
) -> None:
    seen: list[int] = []

    def reject(request: httpx.Request) -> httpx.Response:
        seen.append(1)
        return httpx.Response(401, json={"error": "the key is not valid"})

    remote = OpenAICompatModel(
        "http://model.invalid/v1",
        "fake-model",
        client=httpx.Client(transport=httpx.MockTransport(reject)),
    )
    service = env.new_service(model=remote)
    detail = _decide(env, service, _ambiguous(env))
    assert (detail["outcome"], detail["reasons"]) == (
        "needs_review",
        ["MODEL_FAILED", "MODEL_HTTP_401"],
    )
    assert len(seen) == 1, "a rejected key is not retried"
    assert service.store.inbox_counts() == {"done": 1}, "the event itself did not fail"


def test_an_unreachable_provider_is_a_transient_failure() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    remote = OpenAICompatModel(
        "http://model.invalid/v1",
        "fake-model",
        client=httpx.Client(transport=httpx.MockTransport(refuse)),
    )
    with pytest.raises(TransientFailure) as failed:
        remote.chat(role="match", system="s", messages=[{"role": "user", "content": "{}"}])
    assert failed.value.code == "MODEL_UNREACHABLE"


def test_the_api_key_is_sent_as_a_header_only(monkeypatch: pytest.MonkeyPatch, env: Env) -> None:
    monkeypatch.setenv("RECORD_STEWARD_MODEL_API_KEY", "test-key-not-a-secret")
    client, seen = _fake_server()
    remote = OpenAICompatModel("http://model.invalid/v1", "fake-model", client=client)
    _decide(env, env.new_service(model=remote), _ambiguous(env))
    assert seen[0]["headers"]["authorization"] == "Bearer test-key-not-a-secret"
    assert "test-key-not-a-secret" not in json.dumps([c["body"] for c in seen])
    assert "test-key-not-a-secret" not in json.dumps(env.service.store.list_audit())


def test_the_model_factory_knows_three_providers() -> None:
    assert make_model(Settings(model_provider="scripted")).model_id == "scripted-test-double"
    remote = make_model(
        Settings(
            model_provider="openai-compatible",
            model_base_url="http://127.0.0.1:9/v1",
            model_name="some-model",
        )
    )
    assert remote.model_id == "openai-compatible/some-model"
    with pytest.raises(ValueError):
        make_model(Settings(model_provider="telepathy"))


def test_the_local_model_grammar_allows_exactly_the_offered_tools() -> None:
    """The local adapter constrains output to one call of an offered tool with valid arguments."""
    schema = tool_choice_schema(tool_specs(("propose_link", "send_to_review")))
    text = json.dumps(schema)
    assert "propose_link" in text and "send_to_review" in text
    assert "propose_new_item" not in text
    assert "maxLength" not in json.dumps(grammar_schema(schema))


def test_the_grammar_schema_has_no_reference_the_converter_cannot_follow() -> None:
    """A schema with an unresolved reference is replaced by "any JSON" without an error.

    Found with the local model: it returned a review reason that is not in the list and
    more evidence pairs than the contract allows, which the grammar should have ruled out.
    """
    for offered in (("propose_link", "send_to_review"), ("propose_new_item", "send_to_review")):
        schema = grammar_schema(tool_choice_schema(tool_specs(offered)))
        text = json.dumps(schema)
        assert "$ref" not in text and "$defs" not in text
        call = schema["anyOf"][0]["properties"]["arguments"]
        pair = call["properties"]["evidence"]["items"]
        assert pair["properties"]["relation"]["enum"] == [
            "equal",
            "near",
            "differs",
            "missing",
            "mentions",
        ]
        assert call["properties"]["evidence"]["maxItems"] == 7
        review = schema["anyOf"][1]["properties"]["arguments"]["properties"]["reason"]
        assert "note_unclear" in review["enum"]


def test_llama_cpp_can_turn_the_tool_schema_into_a_grammar() -> None:
    grammar = pytest.importorskip("llama_cpp.llama_grammar")
    schema = grammar_schema(tool_choice_schema(tool_specs(("propose_link", "send_to_review"))))
    rules = grammar.json_schema_to_gbnf(json.dumps(schema))
    assert "note_unclear" in rules and "mentions" in rules
