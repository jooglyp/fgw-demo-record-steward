from __future__ import annotations

import dataclasses
import json
from typing import Any

import pytest

from record_steward import harness
from record_steward.assist import SHOWN_RECORD_FIELDS, MatchSession, open_session
from record_steward.domain import CatalogItem, SourceRecord
from record_steward.errors import BudgetExceeded
from record_steward.harness import HarnessConfig, Limits, RunBudget
from record_steward.matching import CatalogIndex, decide_by_rules
from tests.unit.test_matching import item, record


def test_the_manifest_names_every_versioned_part_of_the_context() -> None:
    manifest = HarnessConfig().manifest("some-model", "second")
    assert set(manifest) == {
        "harness",
        "record_contract",
        "matching_rules",
        "diff_policy",
        "match_mode",
        "task_schema",
        "selection_rules",
        "tool_registry",
        "note_policy",
        "prompts",
        "model_adapter",
        "output_contract",
        "limits",
    }
    assert set(manifest["prompts"]) == {"match", "second"}
    assert manifest["prompts"]["match"].startswith("match_v1:")
    assert manifest["limits"] == dataclasses.asdict(Limits())


def test_the_manifest_lists_only_what_a_mode_uses() -> None:
    rules = HarnessConfig().manifest("some-model", "rules")
    assert rules["prompts"] == {} and rules["model_adapter"] is None
    single = HarnessConfig().manifest("some-model", "single")
    assert set(single["prompts"]) == {"match"} and single["model_adapter"] == "some-model"


def test_a_changed_prompt_changes_its_id(monkeypatch: pytest.MonkeyPatch) -> None:
    before = harness.prompt_id("match_v1")
    monkeypatch.setattr(harness, "load_prompt", lambda name: "another text")
    assert harness.prompt_id("match_v1") != before


@pytest.mark.parametrize(
    ("limits", "code"),
    [
        (Limits(max_steps=1), "BUDGET_STEPS"),
        (Limits(max_model_calls=1), "BUDGET_MODEL_CALLS"),
        (Limits(max_tokens=100), "BUDGET_TOKENS"),
        (Limits(max_seconds=-1.0), "BUDGET_TIME"),
    ],
)
def test_the_first_cap_reached_stops_the_record(limits: Limits, code: str) -> None:
    budget = RunBudget(limits)
    with pytest.raises(BudgetExceeded) as stopped:
        for _ in range(3):
            budget.step()
            budget.before_model_call()
            budget.after_model_call(80, 30)
            budget.step()
    assert stopped.value.code == code


def _session(
    rec: SourceRecord, items: list[CatalogItem], limits: Limits | None = None
) -> tuple[MatchSession | None, list[dict[str, Any]], list[str]]:
    rule = decide_by_rules(rec, CatalogIndex(items))
    assert rule.outcome == "ambiguous"
    by_id = {i.item_id: i.model_dump() for i in items}
    shown = {c.item_id: by_id[c.item_id] for c in rule.candidates}
    return open_session(rec, rule, shown, limits or Limits())


def test_the_selection_record_has_a_row_and_a_reason_for_every_field_of_the_contract() -> None:
    session, selection, blocked = _session(record(serial="TW24-000107"), [item(1), item(2)])
    assert session is not None and blocked == []
    fields = {s["id"]: s for s in selection if s["kind"] == "field"}
    assert set(fields) == set(SourceRecord.model_fields)
    assert {k for k, s in fields.items() if s["included"]} == set(SHOWN_RECORD_FIELDS)
    assert all(s["reason"] and s["reason"] == s["reason"].upper() for s in selection)


def test_a_link_question_shows_only_items_the_identifiers_allow() -> None:
    items = [item(1), item(2), item(3)]
    session, selection, _ = _session(record(serial=None), items)
    assert session is not None
    assert (session.question, session.offered) == ("link", ("propose_link", "send_to_review"))
    assert [c.item_id for c in session.shown] == ["itm-9001"]
    assert [s for s in selection if s["kind"] == "candidate"] == [
        {
            "kind": "candidate",
            "id": "itm-9001",
            "included": True,
            "reason": "IDENTIFIERS_ALLOW_A_LINK",
        }
    ]


def test_a_new_question_shows_the_closest_similar_items_up_to_the_limit() -> None:
    items = [item(n) for n in range(1, 7)]
    session, selection, _ = _session(record(asset_tag="QM-70001", serial=None), items)
    assert session is not None
    assert (session.question, session.offered) == ("new", ("propose_new_item", "send_to_review"))
    assert len(session.shown) == 3
    assert all(s["reason"] == "CLOSEST_SIMILAR_ITEM" for s in selection if s["kind"] == "candidate")


def test_a_record_whose_identifiers_allow_neither_outcome_gets_no_session() -> None:
    # Same tag as a catalog item, another serial: not that item, and the tag is in use.
    session, selection, blocked = _session(record(serial="TW25-004000"), [item(1)])
    assert session is None and blocked == ["NO_AUTOMATIC_OUTCOME_ALLOWED"]
    assert [s["reason"] for s in selection if s["kind"] == "candidate"] == [
        "NO_AUTOMATIC_OUTCOME_ALLOWED"
    ]


def test_candidates_are_dropped_to_fit_the_context_cap_and_the_drop_is_recorded() -> None:
    items = [item(n) for n in range(1, 7)]
    rec = record(asset_tag="QM-70001", serial=None)
    full, _, _ = _session(rec, items)
    assert full is not None
    size = len(json.dumps(full.task()))
    session, selection, blocked = _session(rec, items, Limits(max_context_chars=size - 10))
    assert session is not None and blocked == [] and len(session.shown) == 2
    assert [s["reason"] for s in selection if not s["included"] and s["kind"] == "candidate"] == [
        "OVER_CONTEXT_BUDGET"
    ]


def test_the_task_tells_missing_without_saying_which_side_lacks_the_value() -> None:
    session, _, _ = _session(record(serial=None), [item(1)])
    assert session is not None
    task = session.task()
    assert task["catalog_items"][0]["compared"]["serial"] == "missing"
    assert task["catalog_items"][0]["compared"]["note"] == "missing"
