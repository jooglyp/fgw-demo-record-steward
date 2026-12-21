"""Named regressions of the live path: duplicates, delays, order, schema drift, crashes, replay."""

from __future__ import annotations

import dataclasses
import json
import random
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from record_steward.contract import parse_record
from record_steward.errors import TransientFailure
from tests.conftest import FEED, OPERATOR, REVIEWER, Env, Killed

pytestmark = pytest.mark.regression


def _other(status: str) -> str:
    return "in_repair" if status != "in_repair" else "available"


def test_an_event_delivered_twice_is_kept_and_processed_once(env: Env) -> None:
    item = env.item()
    event = env.event(env.record(item, status=_other(item.status)))
    first = env.service.ingest(event, FEED)
    second = env.service.ingest(event, FEED)
    env.service.drain()
    assert not first["duplicate"] and second["duplicate"]
    assert first["offset"] == second["offset"]
    assert len(env.service.store.list_events()) == 1
    assert len(env.service.waiting_proposals(REVIEWER)) == 1


def test_one_record_version_under_two_event_ids_leads_to_one_proposal(env: Env) -> None:
    item = env.item()
    record = env.record(item, status=_other(item.status))
    env.send(record)
    env.send(record)
    results = [row["result"] for row in env.service.store.list_events()]
    assert results == ["linked/exact", "DUPLICATE_VERSION"]
    assert len(env.service.waiting_proposals(REVIEWER)) == 1


def _three_versions(env: Env) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    item = env.item()
    v1 = env.record(item, status=_other(item.status))
    v2 = {**v1, "source_version": 2, "status": item.status}
    v3 = {**v1, "source_version": 3, "depot": "TRN" if item.depot != "TRN" else "ASH"}
    return v1, v2, v3


def test_a_delayed_older_version_is_not_decided(env: Env) -> None:
    v1, v2, v3 = _three_versions(env)
    env.send(v1)
    env.send(v3)
    env.send(v2)
    results = [row["result"] for row in env.service.store.list_events()]
    assert results == ["linked/exact", "linked/exact", "STALE_VERSION"]
    waiting = env.service.waiting_proposals(REVIEWER)
    assert [p["source_version"] for p in waiting] == [3]
    assert env.service.store.get_decision(v1["source_id"], 2) is None
    states = Counter(p["state"] for p in env.service.store.list_proposals())
    assert states == {"proposed": 1, "superseded": 1}


def test_a_replay_does_not_decide_a_version_that_was_stale_when_it_arrived(env: Env) -> None:
    """Found by the walkthrough: a replayed stale event was decided, because the record
    version was already on file and no longer counted as stale."""
    v1, v2, v3 = _three_versions(env)
    for version in (v1, v3, v2):
        env.send(version)
    before = env.service.store.proposal_counts()
    env.service.replay(OPERATOR)
    env.service.drain()
    assert env.service.store.proposal_counts() == before
    assert env.service.store.get_decision(v1["source_id"], 2) is None
    assert env.service.store.list_events()[-1]["result"] == "STALE_VERSION"


def test_an_approved_proposal_for_an_older_version_is_not_applied(env: Env) -> None:
    v1, v2, _v3 = _three_versions(env)
    env.send(v1)
    env.approve_waiting()
    # The newer version is on file before the executor runs.
    env.service.store.stage(
        parse_record(v2, env.service.steward.depots), "live:test", env.clock.now()
    )
    env.service.drain()
    assert env.effects() == 0
    proposal = env.service.store.list_proposals()[0]
    assert (proposal["state"], proposal["refusal"]) == ("refused", "SOURCE_SUPERSEDED")


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"shelf": "B4"}, "SCHEMA_DRIFT"),
        ({"schema_version": 3}, "SCHEMA_UNSUPPORTED"),
        ({"depot": "ZZZ"}, "UNKNOWN_DEPOT"),
        ({"name": "  "}, "SCHEMA_INVALID"),
        ({"status": "lost"}, "SCHEMA_INVALID"),
        ({"category": "vehicles"}, "UNKNOWN_CATEGORY"),
    ],
)
def test_a_record_that_breaks_the_contract_goes_to_the_dead_letters(
    env: Env, change: dict[str, Any], code: str
) -> None:
    env.send({**env.record(env.item()), **change})
    dead = env.service.dead_letters(REVIEWER)
    assert [(d["result"], d["attempts"]) for d in dead] == [(code, 1)]
    assert env.service.store.proposal_counts() == {}
    note = env.service.feed()[-1]
    assert (note["kind"], note["severity"]) == ("event.dead_lettered", "error")
    assert note["detail"]["code"] == code
    # Putting it back without a fix ends in the same place, after one attempt.
    env.service.requeue_event(dead[0]["offset"], OPERATOR)
    env.service.drain()
    again = env.service.dead_letters(REVIEWER)
    assert [(d["result"], d["attempts"]) for d in again] == [(code, 1)]


def test_a_version_1_record_is_upgraded_and_decided_like_any_other(env: Env) -> None:
    item = env.item(lambda i: i.depot == "FEN")
    raw = {
        "schema_version": 1,
        "id": "led-fen-80001",
        "rev": 1,
        "tag": item.asset_tag,
        "title": item.name,
        "kind": item.category,
        "make_model": f"{item.maker} {item.model}",
        "serial_no": item.serial,
        "site": "Fenner Yard",
        "state": "repair",
        "remarks": "",
        "ts": env.clock.now().isoformat(),
    }
    env.send(raw)
    detail = env.decision_for("led-fen-80001")
    assert (detail["outcome"], detail["method"], detail["item_id"]) == (
        "linked",
        "exact",
        item.item_id,
    )
    proposal = env.service.waiting_proposals(REVIEWER)[0]
    assert (
        proposal["changes"] == {"status": [item.status, "in_repair"]} or item.status == "in_repair"
    )


def test_an_event_without_an_id_or_a_record_is_kept_and_dead_lettered(env: Env) -> None:
    out = env.service.ingest({"event_type": "record.upserted"}, FEED)
    env.service.drain()
    assert out["event_id"].startswith("evt-x")
    dead = env.service.dead_letters(REVIEWER)
    assert [d["result"] for d in dead] == ["EVENT_INVALID"]


def _hooked(env: Env, point: str, error: type[BaseException], times: int = 1) -> Any:
    state = {"left": times}

    def hook(name: str) -> None:
        if name == point and state["left"] > 0:
            state["left"] -= 1
            raise Killed() if error is Killed else TransientFailure(code="STORE_BUSY")

    return env.new_service(fault_hook=hook), state


def test_a_worker_killed_between_persistence_and_acknowledgment_repeats_nothing(env: Env) -> None:
    service, _state = _hooked(env, "event.before_ack", Killed)
    item = env.item()
    service.ingest(env.event(env.record(item, status=_other(item.status))), FEED)
    with pytest.raises(Killed):
        service.work_once()
    assert service.store.list_events()[0]["state"] == "leased"
    assert len(service.waiting_proposals(REVIEWER)) == 1
    service.drain()
    assert service.store.list_events()[0]["state"] == "leased", "the lease still holds"
    env.clock.advance(seconds=61)
    service.drain()
    row = service.store.list_events()[0]
    assert (row["state"], row["result"], row["attempts"]) == ("done", "DUPLICATE_VERSION", 2)
    assert len(service.waiting_proposals(REVIEWER)) == 1
    decided = [a for a in service.store.list_audit() if a["event"] == "record.decided"]
    assert len(decided) == 1


def test_a_worker_killed_between_staging_and_deciding_decides_on_redelivery(env: Env) -> None:
    service, _state = _hooked(env, "event.after_stage", Killed)
    item = env.item()
    service.ingest(env.event(env.record(item, status=_other(item.status))), FEED)
    with pytest.raises(Killed):
        service.work_once()
    assert service.store.proposal_counts() == {}
    env.clock.advance(seconds=61)
    service.drain()
    row = service.store.list_events()[0]
    assert (row["state"], row["result"]) == ("done", "linked/exact")
    assert len(service.waiting_proposals(REVIEWER)) == 1


def test_an_event_that_keeps_failing_is_retried_three_times_then_recovers_once(env: Env) -> None:
    service, state = _hooked(env, "event.after_stage", TransientFailure, times=99)
    item = env.item()
    service.ingest(env.event(env.record(item, status=_other(item.status))), FEED)
    service.drain()
    row = service.store.list_events()[0]
    assert (row["state"], row["result"], row["attempts"]) == (
        "dead",
        "RETRIES_EXHAUSTED:STORE_BUSY",
        3,
    )
    assert service.feed()[-1]["kind"] == "event.dead_lettered"
    assert service.store.proposal_counts() == {}

    state["left"] = 0  # the cause is gone
    service.requeue_event(row["offset"], OPERATOR)
    service.drain()
    assert service.store.list_events()[0]["result"] == "linked/exact"
    for row in service.waiting_proposals(REVIEWER):
        from record_steward.domain import ProposalDecision

        service.decide_proposal(
            row["proposal_id"], REVIEWER, ProposalDecision(action="approve", digest=row["digest"])
        )
    service.drain()
    assert service.store.count_effects() == 1
    # Put the finished event back once more: nothing is applied a second time.
    service.requeue_event(service.store.list_events()[0]["offset"], OPERATOR)
    service.drain()
    assert service.store.list_events()[0]["result"] == "DUPLICATE_VERSION"
    assert service.store.count_effects() == 1


def _snapshot(service: Any) -> dict[str, Any]:
    store = service.store
    return {
        "effects": store.count_effects(),
        "proposals": store.proposal_counts(),
        "reviews": store.review_counts(),
        "catalog": [i.model_dump() for i in store.catalog_items()],
        "links": store.all_links(),
    }


def test_replaying_the_whole_inbox_changes_nothing(env: Env) -> None:
    for event in env.service.steward.ledger.events():
        env.service.ingest(event, FEED)
    env.service.drain()
    env.approve_waiting()
    env.service.drain()
    before = _snapshot(env.service)
    assert before["effects"] > 0
    out = env.service.replay(OPERATOR)
    env.service.drain()
    assert out["requeued"] >= 4
    assert _snapshot(env.service) == before
    assert env.service.store.inbox_counts().get("queued", 0) == 0


def test_batch_and_live_reach_the_same_decisions_and_proposals(env: Env, tmp_path: Path) -> None:
    """The same records through the import and, in another order, through the event queue."""
    env.import_to_review()
    live_settings = dataclasses.replace(
        env.settings,
        database_url=f"sqlite:///{tmp_path}/live.db",
        notify_file=str(tmp_path / "live-notifications.jsonl"),
    )
    live = env.new_service(settings=live_settings)
    lines = (
        (env.settings.source_dir / "fixtures" / "ledger_snapshot.jsonl").read_text().splitlines()
    )
    rows = [json.loads(line) for line in lines]
    random.Random(7).shuffle(rows)
    for index, raw in enumerate(rows):
        live.ingest(
            {
                "event_id": f"evt-conv{index:05d}",
                "event_type": "record.upserted",
                "occurred_at": env.clock.now().isoformat(),
                "record": raw,
            },
            FEED,
        )
    live.drain()

    def picture(service: Any) -> dict[str, Any]:
        store = service.store
        decided = {
            a["detail"]["source_id"]: (
                a["detail"]["outcome"],
                a["detail"]["method"],
                a["detail"]["item_id"],
                tuple(a["detail"]["reasons"]),
            )
            for a in store.list_audit(limit=5000)
            if a["event"] == "record.decided"
        }
        return {
            "decisions": decided,
            "proposal_digests": sorted(p["digest"] for p in store.list_proposals(limit=5000)),
            "dead": sorted(Counter(r["result"] for r in store.list_events(state="dead")).items()),
            "reviews": sorted((r["source_id"], tuple(r["reasons"])) for r in store.list_reviews()),
        }

    batch_side, live_side = picture(env.service), picture(live)
    assert len(batch_side["decisions"]) == 160
    assert batch_side == live_side
