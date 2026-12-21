"""Named regressions of approval and execution: who may approve, what an approval covers,
and that a proposal changes the catalog at most once."""

from __future__ import annotations

import threading
from typing import Any

import pytest

from record_steward import review
from record_steward.domain import (
    ChangeSetDecision,
    ImportRequest,
    ProposalDecision,
    ReviewDecision,
)
from record_steward.errors import AccessDenied, ExecutionRefused, InvalidRequest
from tests.conftest import BOTH, FEED, OPERATOR, REVIEWER, VIEWER, Env, Killed

pytestmark = pytest.mark.regression


def _other(status: str) -> str:
    return "in_repair" if status != "in_repair" else "available"


def _catalog(env: Env) -> list[dict[str, Any]]:
    return [i.model_dump() for i in env.service.store.catalog_items()]


def test_the_person_who_started_an_import_cannot_approve_it_or_resolve_its_items(env: Env) -> None:
    run_id = env.import_to_review(who=BOTH)
    digest = env.service.run_view(run_id, BOTH)["change_set"]["digest"]
    with pytest.raises(AccessDenied) as refused:
        env.service.decide_change_set(
            run_id, BOTH, ChangeSetDecision(action="approve", digest=digest)
        )
    assert refused.value.code == "SELF_APPROVAL_NOT_ALLOWED"
    item = env.service.review_queue(BOTH)[0]
    with pytest.raises(AccessDenied) as refused:
        env.resolve(item["review_id"], "new", who=BOTH)
    assert refused.value.code == "SELF_APPROVAL_NOT_ALLOWED"
    assert env.effects() == 0
    env.approve_change_set(run_id, REVIEWER)
    env.service.drain()
    assert env.effects() > 100


@pytest.mark.parametrize("who", [OPERATOR, VIEWER, FEED])
def test_only_a_reviewer_can_approve(env: Env, who: Any) -> None:
    run_id = env.import_to_review()
    digest = env.service.store.get_run(run_id)["outcome"]["change_set"]["digest"]
    with pytest.raises(AccessDenied) as refused:
        env.service.decide_change_set(
            run_id, who, ChangeSetDecision(action="approve", digest=digest)
        )
    assert refused.value.code == "REVIEWER_ROLE_REQUIRED"
    assert env.effects() == 0


def test_an_approval_covers_the_change_set_the_reviewer_saw_and_no_other(env: Env) -> None:
    run_id = env.import_to_review()
    seen = env.service.run_view(run_id, REVIEWER)["change_set"]["digest"]
    proposal = env.service.store.list_proposals(run_id=run_id, states=("proposed",))[0]
    newer = env.service.store.get_record(proposal["source_id"], 1).model_dump(mode="json")
    newer.update(source_version=2, status=_other(newer["status"]))
    env.send(newer)  # a late correction: the proposal for version 1 is superseded
    with pytest.raises(ExecutionRefused) as refused:
        env.service.decide_change_set(
            run_id, REVIEWER, ChangeSetDecision(action="approve", digest=seen)
        )
    assert refused.value.code == "CHANGE_SET_CHANGED"
    assert env.effects() == 0
    env.approve_change_set(run_id)
    env.service.drain()
    superseded = env.service.store.get_proposal(proposal["proposal_id"])
    assert superseded["state"] == "superseded"
    assert env.service.store.get_effect(proposal["proposal_id"]) is None


def test_an_approval_for_one_import_does_not_apply_proposals_of_another_run(env: Env) -> None:
    run_id = env.import_to_review()
    item = env.item()
    env.send(env.record(item, status=_other(item.status)))  # a live-path proposal, no run
    out = env.approve_change_set(run_id)
    env.service.drain()
    covered = env.service.store.list_proposals(approval_id=out["approval_id"], limit=5000)
    assert {p["run_id"] for p in covered} == {run_id}
    live = env.service.waiting_proposals(REVIEWER)
    assert len(live) == 1 and live[0]["state"] == "proposed"
    assert env.service.store.get_effect(live[0]["proposal_id"]) is None


def test_a_rejected_change_set_applies_nothing_and_cannot_be_executed(env: Env) -> None:
    run_id = env.import_to_review()
    before = _catalog(env)
    digest = env.service.run_view(run_id, REVIEWER)["change_set"]["digest"]
    out = env.service.decide_change_set(
        run_id, REVIEWER, ChangeSetDecision(action="reject", digest=digest)
    )
    env.service.drain()
    assert env.service.store.get_run(run_id)["status"] == "rejected"
    with pytest.raises(ExecutionRefused) as refused:
        review.apply_approval(env.service.steward, out["approval_id"])
    assert refused.value.code == "NOT_AN_APPROVAL"
    assert env.effects() == 0 and _catalog(env) == before
    with pytest.raises(InvalidRequest):
        env.approve_change_set(run_id)


def test_an_approval_executed_twice_changes_the_catalog_once(env: Env) -> None:
    run_id = env.import_to_review()
    out = env.approve_change_set(run_id)
    env.service.drain()
    effects, catalog = env.effects(), _catalog(env)
    assert effects == out["proposals"]
    again = review.apply_approval(env.service.steward, out["approval_id"])
    assert (again["applied"], again["duplicates"], again["refused"]) == (0, effects, {})
    assert env.effects() == effects and _catalog(env) == catalog
    applied = [
        a for a in env.service.store.list_audit(limit=5000) if a["event"] == "proposal.applied"
    ]
    assert len(applied) == effects


def test_an_executor_killed_part_way_finishes_without_applying_anything_twice(env: Env) -> None:
    seen = {"applies": 0}

    def hook(point: str) -> None:
        if point == "executor.before_apply":
            seen["applies"] += 1
            if seen["applies"] == 40:
                raise Killed

    service = env.new_service(fault_hook=hook)
    run_id = service.start_import(ImportRequest(), OPERATOR)
    service.drain()
    digest = service.run_view(run_id, REVIEWER)["change_set"]["digest"]
    out = service.decide_change_set(
        run_id, REVIEWER, ChangeSetDecision(action="approve", digest=digest)
    )
    with pytest.raises(Killed):
        service.drain()
    assert service.store.count_effects() == 39
    assert service.store.get_run(run_id)["status"] == "applying"
    env.clock.advance(seconds=301)
    restarted = env.new_service()
    restarted.drain()
    run = restarted.store.get_run(run_id)
    assert run["status"] == "completed"
    assert restarted.store.count_effects() == out["proposals"]
    assert run["outcome"]["applied"]["duplicates"] == 39
    versions = [i.version for i in restarted.store.catalog_items()]
    assert max(versions) == 2, "no item was updated twice"


def test_two_executors_racing_on_one_approval_apply_each_proposal_once(env: Env) -> None:
    item = env.item()
    env.send(env.record(item, status=_other(item.status)))
    (approval_id,) = env.approve_waiting()
    gate = threading.Barrier(2, timeout=10)

    def hook(point: str) -> None:
        if point == "executor.before_apply":
            gate.wait()

    results: list[dict[str, Any]] = []
    workers = [env.new_service(fault_hook=hook) for _ in range(2)]

    def run(service: Any) -> None:
        results.append(review.apply_approval(service.steward, approval_id))

    threads = [threading.Thread(target=run, args=(w,)) for w in workers]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert sorted((r["applied"], r["duplicates"]) for r in results) == [(0, 1), (1, 0)]
    assert [r["refused"] for r in results] == [{}, {}], "the loser saw a replay, not a refusal"
    assert env.effects() == 1
    after = env.service.store.get_item(item.item_id)
    assert after is not None and after.version == item.version + 1
    assert env.open_reviews() == []


def test_an_approval_that_ran_out_is_refused_and_the_record_goes_back_to_a_person(
    env: Env,
) -> None:
    item = env.item()
    record = env.record(item, status=_other(item.status))
    env.send(record)
    row = env.service.waiting_proposals(REVIEWER)[0]
    env.service.decide_proposal(
        row["proposal_id"], REVIEWER, ProposalDecision(action="approve", digest=row["digest"])
    )
    env.clock.advance(seconds=env.settings.approval_ttl_seconds + 1)
    env.service.drain()
    refused = env.service.store.get_proposal(row["proposal_id"])
    assert (refused["state"], refused["refusal"]) == ("refused", "APPROVAL_EXPIRED")
    assert env.effects() == 0
    (item_again,) = env.open_reviews(record["source_id"])
    assert item_again["reasons"] == ["REFUSED:APPROVAL_EXPIRED"]
    assert [c["item_id"] for c in item_again["candidates"]] == [item.item_id]
    kinds = [n["kind"] for n in env.service.feed()]
    assert kinds[-2:] == ["review.needed", "proposal.refused"]

    env.resolve(item_again["review_id"], "link")
    env.service.drain()
    assert env.effects() == 1
    after = env.service.store.get_item(item.item_id)
    assert after is not None and after.status == record["status"]
    # The expired approval is still on file. Running it again does nothing.
    again = review.apply_approval(env.service.steward, refused["approval_id"])
    assert again["applied"] == 0 and env.effects() == 1


def test_two_ledger_ids_for_one_item_do_not_both_get_applied(env: Env) -> None:
    item = env.item()
    first = env.record(item, status=_other(item.status))
    second = env.record(item, depot="TRN" if item.depot != "TRN" else "ASH")
    env.send(first)
    env.send(second)
    env.approve_waiting()
    env.service.drain()
    states = {
        p["source_id"]: (p["state"], p["refusal"]) for p in env.service.store.list_proposals()
    }
    assert states == {
        first["source_id"]: ("applied", None),
        second["source_id"]: ("refused", "ITEM_CHANGED"),
    }
    assert env.effects() == 1
    assert env.service.store.all_links() == {first["source_id"]: item.item_id}
    (reopened,) = env.open_reviews(second["source_id"])
    assert reopened["reasons"] == ["REFUSED:ITEM_CHANGED"]
    # A person insists on the link: the executor still refuses, because the item belongs
    # to the other ledger id, and asks again.
    env.resolve(reopened["review_id"], "link")
    env.service.drain()
    assert env.effects() == 1
    assert [r["reasons"] for r in env.open_reviews(second["source_id"])] == [
        ["REFUSED:ITEM_LINKED_TO_ANOTHER_LEDGER_ID"]
    ]
    # A third ledger id for the same item is not even proposed.
    third = env.record(item)
    env.send(third)
    detail = env.decision_for(third["source_id"])
    assert (detail["outcome"], detail["reasons"]) == (
        "needs_review",
        ["ITEM_LINKED_TO_ANOTHER_LEDGER_ID"],
    )


def test_a_review_answer_is_bound_to_the_proposal_the_reviewer_was_shown(env: Env) -> None:
    item = env.item()
    record = env.record(item, asset_tag=None, serial=None)  # nothing identifies it: review
    env.send(record)
    (waiting,) = env.open_reviews(record["source_id"])
    shown = env.service.review_item(waiting["review_id"], REVIEWER)
    choice = next(o for o in shown["options"] if o["item_id"] == item.item_id)
    stranger = env.item(lambda i: i.model != item.model)
    with pytest.raises(InvalidRequest) as bad:
        env.service.decide_review(
            waiting["review_id"],
            REVIEWER,
            ReviewDecision(resolution="link", item_id=stranger.item_id, digest=choice["digest"]),
        )
    assert bad.value.code == "ITEM_NOT_A_CANDIDATE"
    new_option = next(o for o in shown["options"] if o["resolution"] == "new")
    with pytest.raises(ExecutionRefused) as stale:
        env.service.decide_review(
            waiting["review_id"],
            REVIEWER,
            ReviewDecision(resolution="link", item_id=item.item_id, digest=new_option["digest"]),
        )
    assert stale.value.code == "PROPOSAL_CHANGED"
    with pytest.raises(AccessDenied):
        env.resolve(waiting["review_id"], "link", who=OPERATOR)
    assert env.effects() == 0

    env.resolve(waiting["review_id"], "link")
    with pytest.raises(InvalidRequest) as twice:
        env.resolve(waiting["review_id"], "link")
    assert twice.value.code == "REVIEW_ITEM_NOT_OPEN"
    env.service.drain()
    assert env.effects() == 1
    assert env.service.store.all_links() == {record["source_id"]: item.item_id}


def test_dismissing_a_review_item_writes_nothing(env: Env) -> None:
    item = env.item()
    record = env.record(item, asset_tag=None, serial=None)
    env.send(record)
    (waiting,) = env.open_reviews(record["source_id"])
    before = _catalog(env)
    out = env.service.decide_review(
        waiting["review_id"], REVIEWER, ReviewDecision(resolution="dismiss")
    )
    env.service.drain()
    assert out == {"resolution": "dismiss", "approval_id": None, "proposal_id": None}
    assert env.effects() == 0 and _catalog(env) == before
    assert env.service.store.proposal_counts() == {}


def test_a_review_item_for_an_older_version_cannot_be_answered(env: Env) -> None:
    item = env.item()
    record = env.record(item, asset_tag=None, serial=None)
    env.send(record)
    (old,) = env.open_reviews(record["source_id"])
    shown = env.service.review_item(old["review_id"], REVIEWER)
    env.send({**record, "source_version": 2, "note": "Checked at audit."})
    choice = shown["options"][0]
    with pytest.raises(InvalidRequest) as closed:
        env.service.decide_review(
            old["review_id"],
            REVIEWER,
            ReviewDecision(resolution="link", item_id=choice["item_id"], digest=choice["digest"]),
        )
    assert closed.value.code == "REVIEW_ITEM_NOT_OPEN"
    assert [r["source_version"] for r in env.open_reviews(record["source_id"])] == [2]
    assert env.effects() == 0
