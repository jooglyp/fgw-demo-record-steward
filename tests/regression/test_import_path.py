"""Named regressions of the scheduled path: partial failure, restart, repeated pages, caps."""

from __future__ import annotations

import dataclasses
from typing import Any

import pytest

from record_steward.domain import ImportRequest
from record_steward.errors import AccessDenied, InvalidRequest, TransientFailure
from record_steward.harness import HarnessConfig
from record_steward.models.scripted import ScriptedModel
from record_steward.source import FixtureLedger
from tests.conftest import FEED, OPERATOR, REVIEWER, ROOT, VIEWER, Env, Killed

pytestmark = pytest.mark.regression


def _decided(service: Any) -> list[dict[str, Any]]:
    return [a for a in service.store.list_audit(limit=5000) if a["event"] == "record.decided"]


def test_a_failed_page_fails_the_run_and_a_resume_continues_after_the_last_finished_page(
    env: Env,
) -> None:
    calls: list[str | None] = []
    failures = {"left": 3}

    def before_page(cursor: str | None) -> None:
        calls.append(cursor)
        if cursor == "p:50" and failures["left"] > 0:
            failures["left"] -= 1
            raise TransientFailure(code="LEDGER_TIMEOUT")

    service = env.new_service(ledger=FixtureLedger(ROOT, before_page=before_page))
    run_id = service.start_import(ImportRequest(page_size=25), OPERATOR)
    service.drain()
    run = service.store.get_run(run_id)
    assert run["status"] == "failed"
    assert run["outcome"]["reason"] == "RETRIES_EXHAUSTED:LEDGER_TIMEOUT"
    assert run["state"]["pages"] == 2
    assert service.store.proposal_counts() == {}
    assert service.feed()[-1]["kind"] == "import.failed"
    with pytest.raises(AccessDenied):
        service.resume_import(run_id, VIEWER)

    service.resume_import(run_id, OPERATOR)
    service.drain()
    run = service.store.get_run(run_id)
    assert run["status"] == "awaiting_approval"
    assert run["outcome"]["records_seen"] == 166
    assert calls.count(None) == 1 and calls.count("p:25") == 1, "finished pages are not read again"
    assert calls.count("p:50") == 4
    with pytest.raises(InvalidRequest):
        service.resume_import(run_id, OPERATOR)


def test_a_run_killed_while_matching_continues_without_repeating_a_decision(env: Env) -> None:
    clean = env.new_service(
        settings=dataclasses.replace(env.settings, database_url="sqlite://"),
        model=(reference := ScriptedModel()),
    )
    clean.start_import(ImportRequest(), OPERATOR)
    clean.drain()

    seen = {"decisions": 0}

    def hook(point: str) -> None:
        if point == "import.after_decision":
            seen["decisions"] += 1
            if seen["decisions"] == 60:
                raise Killed

    first_model, second_model = ScriptedModel(), ScriptedModel()
    service = env.new_service(model=first_model, fault_hook=hook)
    run_id = service.start_import(ImportRequest(), OPERATOR)
    with pytest.raises(Killed):
        service.work_once()
    assert len(_decided(service)) == 60
    assert service.store.get_run(run_id)["status"] == "running"

    env.clock.advance(seconds=301)  # the dead worker's lease on the job runs out
    restarted = env.new_service(model=second_model)
    restarted.drain()
    assert restarted.store.get_run(run_id)["status"] == "awaiting_approval"
    decided = _decided(restarted)
    assert len(decided) == 160
    assert len({a["detail"]["source_id"] for a in decided}) == 160
    assert len(first_model.calls) + len(second_model.calls) == len(reference.calls)
    assert restarted.store.proposal_counts() == clean.store.proposal_counts()


def test_a_page_read_twice_stages_and_dead_letters_its_records_once(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = env.service
    real = service.store.update_run
    state = {"killed": False}

    def update_run(run_id: str, now: Any, **kwargs: Any) -> bool:
        if kwargs.get("state") and kwargs["state"]["pages"] == 1 and not state["killed"]:
            state["killed"] = True
            raise Killed  # the page's records are stored, its checkpoint is not
        return real(run_id, now, **kwargs)

    monkeypatch.setattr(service.store, "update_run", update_run)
    run_id = service.start_import(ImportRequest(page_size=40), OPERATOR)
    with pytest.raises(Killed):
        service.work_once()
    env.clock.advance(seconds=301)
    service.drain()
    run = service.store.get_run(run_id)
    assert run["status"] == "awaiting_approval"
    assert service.store.record_counts() == {"ledger_records": 160, "versions": 160}
    assert service.store.inbox_counts() == {"dead": 6}
    assert run["outcome"]["invalid"] == 6


def test_an_import_writes_nothing_to_the_catalog_or_the_links(env: Env) -> None:
    before = [i.model_dump() for i in env.service.store.catalog_items()]
    run_id = env.import_to_review()
    view = env.service.run_view(run_id, OPERATOR)
    assert view["status"] == "awaiting_approval"
    assert view["change_set"]["proposals"] > 100
    assert env.effects() == 0
    assert env.service.store.all_links() == {}
    assert [i.model_dump() for i in env.service.store.catalog_items()] == before


def test_work_limited_to_import_steps_applies_nothing_and_consumes_no_event(env: Env) -> None:
    """The scheduled task runs with this limit: it must leave approvals and events alone."""
    run_id = env.service.start_import(ImportRequest(), OPERATOR)
    env.service.drain(kinds=("advance",))
    env.approve_change_set(run_id)
    env.service.ingest(env.event(env.record(env.item())), FEED)
    assert env.service.drain(kinds=("advance",)) == 0
    assert env.effects() == 0
    assert env.service.store.inbox_counts() == {"dead": 6, "queued": 1}
    assert env.service.drain() == 2
    assert env.effects() > 100


def test_a_second_import_of_the_same_snapshot_proposes_nothing(env: Env) -> None:
    run_id = env.import_to_review()
    env.approve_change_set(run_id)
    env.service.drain()
    effects = env.effects()
    second = env.import_to_review()
    view = env.service.run_view(second, OPERATOR)
    assert view["status"] == "completed"
    assert view["outcome"]["invalid"] == 6, "the run still reports the invalid records it saw"
    assert view["change_set"]["proposals"] == 0
    assert view["outcome"]["staged"] == 0 and view["outcome"]["unchanged"] == 160
    assert env.effects() == effects
    assert env.service.store.inbox_counts() == {"dead": 6}


def test_the_cap_on_assisted_records_sends_the_rest_to_review(env: Env) -> None:
    model = ScriptedModel()
    service = env.new_service(model=model, harness=HarnessConfig(max_assisted_records_per_run=5))
    run_id = service.start_import(ImportRequest(), OPERATOR)
    service.drain()
    reasons = [a["detail"]["reasons"] for a in _decided(service)]
    assert sum(1 for r in reasons if r == ["RUN_BUDGET_EXCEEDED"]) > 20
    assert service.store.get_run(run_id)["state"]["assisted"] == 5
    assert len(model.calls) <= 10


def test_rules_mode_imports_without_loading_or_calling_a_model(env: Env) -> None:
    model = ScriptedModel()
    service = env.new_service(model=model)
    run_id = service.start_import(ImportRequest(mode="rules"), OPERATOR)
    service.drain()
    view = service.run_view(run_id, REVIEWER)
    assert view["status"] == "awaiting_approval" and model.calls == []
    assert view["outcome"]["change_set"]["by_method"].get("assisted") is None
    assert service.store.get_run(run_id)["state"]["harness"]["model_adapter"] is None
