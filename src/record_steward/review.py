"""Review and execution: the only way a proposal reaches the catalog.

A reviewer approves a change set (every waiting proposal of one import), a single proposal
(from the live path), or resolves a record that was sent to review. Each approval names
the digest of what the reviewer saw. The executor applies approved proposals and nothing
else, once each.

Rules that hold here whatever was decided upstream
  * the person who started an import, or who sent a record in as an event, cannot approve
    what follows from it;
  * an approval is for one digest; if the proposals changed since, it is refused;
  * an approval expires;
  * the executor computes each change again from the stored record version and the catalog
    item as it is now, and writes that. A stored proposal that no longer matches what it
    computes is refused;
  * a proposal for an older version of a record than the ledger's latest is not applied;
  * an item that changed since the proposal was computed is not overwritten.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from . import batch
from .domain import (
    ChangeSetDecision,
    Principal,
    Proposal,
    ProposalDecision,
    ReviewDecision,
    change_set_digest,
    proposal_digest,
)
from .errors import AccessDenied, ExecutionRefused, InvalidRequest, NotFound
from .matching import propose
from .reconcile import review_id_for
from .steward import Steward
from .store import new_id
from .telemetry import span

# A refused proposal with one of these codes goes back to a person as a review item.
REOPEN_ON = (
    "ITEM_CHANGED",
    "APPROVAL_EXPIRED",
    "ITEM_LINKED_TO_ANOTHER_LEDGER_ID",
    "ITEM_EXISTS",
    "PROPOSAL_CHANGED",
    "CHANGE_SET_CHANGED",
    "APPLY_FAILED",
)


def _require_reviewer(principal: Principal) -> None:
    if "reviewer" not in principal.roles:
        raise AccessDenied(code="REVIEWER_ROLE_REQUIRED")


def _started(steward: Steward, origin: str | None, principal: Principal) -> bool:
    """Whether this person brought a record version in: as an event, or by starting the
    import that staged it."""
    if not origin:
        return False
    kind, _, ref = origin.partition(":")
    if kind == "live":
        return ref == principal.principal_id
    if kind == "batch":
        try:
            return steward.store.get_run(ref)["requested_by"] == principal.principal_id
        except NotFound:
            return False
    return False


def _not_the_starter(
    steward: Steward,
    run_id: str | None,
    principal: Principal,
    *,
    record: tuple[str, int] | None = None,
) -> None:
    """Refuse a decision by the person whose own action led to what is being decided."""
    store = steward.store
    if run_id is not None and store.get_run(run_id)["requested_by"] == principal.principal_id:
        raise AccessDenied(code="SELF_APPROVAL_NOT_ALLOWED")
    origins: set[str | None] = set()
    if record is not None:
        origins = {store.record_origin(*record)}
    elif run_id is not None:
        origins = set(store.waiting_origins(run_id))
    if any(_started(steward, origin, principal) for origin in origins):
        raise AccessDenied(code="SELF_APPROVAL_NOT_ALLOWED")


def _approval(
    steward: Steward,
    *,
    scope: str,
    run_id: str | None,
    subject: str,
    digest: str,
    reviewer: str,
    action: str,
) -> dict[str, Any]:
    now = steward.clock.now()
    return {
        "approval_id": new_id("apr"),
        "scope": scope,
        "run_id": run_id,
        "subject": subject,
        "digest": digest,
        "reviewer": reviewer,
        "action": action,
        "expires_at": (now + timedelta(seconds=steward.settings.approval_ttl_seconds)).isoformat(),
        "created_at": now.isoformat(),
    }


def decide_change_set(
    steward: Steward, run_id: str, principal: Principal, body: ChangeSetDecision
) -> dict[str, Any]:
    _require_reviewer(principal)
    store = steward.store
    run = store.get_run(run_id)
    if run["status"] != "awaiting_approval":
        raise InvalidRequest(code="RUN_NOT_AWAITING_APPROVAL")
    _not_the_starter(steward, run_id, principal)
    current = batch.current_change_set(steward, run_id)
    if body.digest != current["digest"]:
        # Proposals were superseded or decided one by one since the reviewer looked.
        raise ExecutionRefused(code="CHANGE_SET_CHANGED")
    row = _approval(
        steward,
        scope="change_set",
        run_id=run_id,
        subject=run_id,
        digest=body.digest,
        reviewer=principal.principal_id,
        action=body.action,
    )
    now = steward.clock.now()
    # The run's status, the approval, the proposals and the executor's job are one
    # transaction. The digest is checked again inside it.
    moved = store.decide_change_set(run_id=run_id, digest=body.digest, approval=row, now=now)
    store.audit(
        "change_set.decided",
        actor=principal.principal_id,
        now=now,
        run_id=run_id,
        trace_id=run["trace_id"],
        detail={
            "action": body.action,
            "digest": body.digest,
            "proposals": moved,
            "approval_id": row["approval_id"],
        },
    )
    if body.action != "approve":
        steward.notifier.send(
            "import.rejected", now=now, run_id=run_id, detail={"proposals": moved}
        )
    return {"approval_id": row["approval_id"], "proposals": moved}


def decide_proposal(
    steward: Steward, proposal_id: str, principal: Principal, body: ProposalDecision
) -> dict[str, Any]:
    _require_reviewer(principal)
    store = steward.store
    row = store.get_proposal(proposal_id)
    if row["state"] != "proposed":
        raise InvalidRequest(code="PROPOSAL_NOT_WAITING")
    _not_the_starter(
        steward, row["run_id"], principal, record=(row["source_id"], row["source_version"])
    )
    if body.digest != row["digest"]:
        raise ExecutionRefused(code="PROPOSAL_CHANGED")
    approval = _approval(
        steward,
        scope="proposal",
        run_id=row["run_id"],
        subject=proposal_id,
        digest=body.digest,
        reviewer=principal.principal_id,
        action=body.action,
    )
    now = steward.clock.now()
    store.decide_proposal(proposal_id=proposal_id, approval=approval, now=now)
    store.audit(
        "proposal.decided",
        actor=principal.principal_id,
        now=now,
        run_id=row["run_id"],
        detail={
            "proposal_id": proposal_id,
            "action": body.action,
            "approval_id": approval["approval_id"],
        },
    )
    return {"approval_id": approval["approval_id"]}


def _reviewed_proposal(
    steward: Steward, review: dict[str, Any], resolution: str, item_id: str | None
) -> Proposal:
    record = steward.store.get_record(review["source_id"], review["source_version"])
    key = hashlib.sha256(f"{review['review_id']}|{resolution}|{item_id}".encode()).hexdigest()[:12]
    if resolution == "new":
        return propose(record, None, "prp-" + key)
    allowed = {c["item_id"] for c in review["candidates"]}
    if item_id not in allowed:
        raise InvalidRequest(code="ITEM_NOT_A_CANDIDATE")
    item = steward.store.get_item(str(item_id))
    if item is None:
        raise InvalidRequest(code="ITEM_NOT_FOUND")
    return propose(record, item, "prp-" + key)


def review_options(steward: Steward, review_id: str) -> dict[str, Any]:
    """A review item with the proposal each possible answer would lead to."""
    store = steward.store
    review = store.get_review(review_id)
    record = store.get_record(review["source_id"], review["source_version"])
    options: list[dict[str, Any]] = []
    for cand in review["candidates"]:
        item = store.get_item(cand["item_id"])
        if item is None:
            continue
        proposal = _reviewed_proposal(steward, review, "link", cand["item_id"])
        options.append(
            {
                "resolution": "link",
                "item_id": cand["item_id"],
                "item": item.model_dump(),
                "relations": cand["relations"],
                "kind": proposal.kind,
                "changes": proposal.changes,
                "digest": proposal.digest,
            }
        )
    new = _reviewed_proposal(steward, review, "new", None)
    options.append(
        {
            "resolution": "new",
            "item_id": None,
            "kind": new.kind,
            "changes": new.changes,
            "digest": new.digest,
        }
    )
    return {
        "review_id": review_id,
        "state": review["state"],
        "reasons": review["reasons"],
        "run_id": review["run_id"],
        "synthetic": True,
        "record": record.model_dump(),
        "options": options,
    }


def decide_review(
    steward: Steward, review_id: str, principal: Principal, body: ReviewDecision
) -> dict[str, Any]:
    _require_reviewer(principal)
    store = steward.store
    review = store.get_review(review_id)
    if review["state"] != "open":
        raise InvalidRequest(code="REVIEW_ITEM_NOT_OPEN")
    _not_the_starter(
        steward,
        review["run_id"],
        principal,
        record=(review["source_id"], review["source_version"]),
    )
    now = steward.clock.now()
    if body.resolution == "dismiss":
        if not store.resolve_review(review_id, "dismiss", principal.principal_id):
            raise InvalidRequest(code="REVIEW_ITEM_NOT_OPEN")
        store.audit(
            "review.resolved",
            actor=principal.principal_id,
            now=now,
            run_id=review["run_id"],
            detail={"review_id": review_id, "resolution": "dismiss"},
        )
        return {"resolution": "dismiss", "approval_id": None, "proposal_id": None}
    proposal = _reviewed_proposal(steward, review, body.resolution, body.item_id)
    if body.digest != proposal_digest(proposal):
        # The reviewer answered for a proposal that is no longer what this answer leads to.
        raise ExecutionRefused(code="PROPOSAL_CHANGED")
    approval = _approval(
        steward,
        scope="proposal",
        run_id=review["run_id"],
        subject=proposal.proposal_id,
        digest=proposal.digest,
        reviewer=principal.principal_id,
        action="approve",
    )
    # Closing the item, storing the proposal with its approval and queuing the executor's
    # job are one transaction.
    store.resolve_review_with_proposal(
        review_id=review_id,
        resolution=body.resolution,
        proposal=proposal,
        run_id=review["run_id"],
        approval=approval,
        now=now,
    )
    store.audit(
        "review.resolved",
        actor=principal.principal_id,
        now=now,
        run_id=review["run_id"],
        detail={
            "review_id": review_id,
            "resolution": body.resolution,
            "item_id": proposal.item_id,
            "proposal_id": proposal.proposal_id,
            "approval_id": approval["approval_id"],
        },
    )
    return {
        "resolution": body.resolution,
        "approval_id": approval["approval_id"],
        "proposal_id": proposal.proposal_id,
    }


def _computed_again(steward: Steward, row: dict[str, Any]) -> Proposal:
    """The change a stored proposal stands for, derived again from its inputs.

    The inputs are the stored record version and the catalog item as it is now. The stored
    list of changes is not read. A proposal whose digest differs from the digest of this
    result is not what the reviewer's approval was given for.
    """
    store = steward.store
    if store.latest_version(row["source_id"]) != row["source_version"]:
        raise ExecutionRefused(code="SOURCE_SUPERSEDED")
    record = store.get_record(row["source_id"], row["source_version"])
    if row["kind"] == "create":
        fresh = propose(record, None, row["proposal_id"])
    else:
        item = store.get_item(row["item_id"])
        if item is None or item.version != row["base_version"]:
            raise ExecutionRefused(code="ITEM_CHANGED")
        fresh = propose(record, item, row["proposal_id"])
    if fresh.digest != row["digest"]:
        raise ExecutionRefused(code="PROPOSAL_CHANGED")
    return fresh


def _covers(approval: dict[str, Any], covered: list[dict[str, Any]]) -> str | None:
    """A refusal code when the proposals under an approval are not what it was given for."""
    if approval["scope"] == "change_set":
        if change_set_digest([p["digest"] for p in covered]) != approval["digest"]:
            return "CHANGE_SET_CHANGED"
        return None
    one = len(covered) == 1 and covered[0]["proposal_id"] == approval["subject"]
    if not one or covered[0]["digest"] != approval["digest"]:
        return "PROPOSAL_CHANGED"
    return None


def apply_approval(
    steward: Steward, approval_id: str, beat: Callable[[], None] | None = None
) -> dict[str, Any]:
    """The executor. Applies every proposal the approval covers; each one at most once.

    ``beat`` is called between proposals so that a long change set keeps its job lease.
    """
    store = steward.store
    approval = store.get_approval(approval_id)
    if approval["action"] != "approve":
        raise ExecutionRefused(code="NOT_AN_APPROVAL")
    now = steward.clock.now()
    covered = store.list_proposals(approval_id=approval_id, limit=None)
    expired = now.isoformat() > approval["expires_at"]
    unbound = _covers(approval, covered)
    counts: Counter[str] = Counter()
    refused: Counter[str] = Counter()
    with span("executor.apply", **{"approval.id": approval_id, "proposals": len(covered)}):
        for row in covered:
            proposal_id = row["proposal_id"]
            if beat is not None:
                beat()
            if row["state"] == "applied":
                counts["duplicate"] += 1
                continue
            if row["state"] != "approved":
                refused[row["refusal"] or "PROPOSAL_NOT_APPROVED"] += 1
                continue
            try:
                try:
                    if expired:
                        raise ExecutionRefused(code="APPROVAL_EXPIRED")
                    if unbound is not None:
                        raise ExecutionRefused(code=unbound)
                    fresh = _computed_again(steward, row)
                except ExecutionRefused as exc:
                    store.mark_proposals(
                        [proposal_id], state="refused", expect="approved", refusal=exc.code
                    )
                    raise
                steward.fault_hook("executor.before_apply")
                done = store.apply(proposal_id, approval_id, now, fresh)
            except ExecutionRefused as exc:
                refused[exc.code] += 1
                store.audit(
                    "proposal.refused",
                    actor="executor",
                    now=now,
                    run_id=row["run_id"],
                    detail={"proposal_id": proposal_id, "code": exc.code},
                )
                if exc.code in REOPEN_ON:
                    _reopen(steward, row, exc.code)
                continue
            counts["duplicate" if done["duplicate"] else "applied"] += 1
            if not done["duplicate"]:
                store.audit(
                    "proposal.applied",
                    actor="executor",
                    now=now,
                    run_id=row["run_id"],
                    detail={
                        "proposal_id": proposal_id,
                        "approval_id": approval_id,
                        "item_id": done["item_id"],
                        "kind": done["kind"],
                        "item_version": done["item_version"],
                    },
                )
    result = {
        "approval_id": approval_id,
        "applied": counts["applied"],
        "duplicates": counts["duplicate"],
        "refused": dict(sorted(refused.items())),
    }
    run_id = approval["run_id"]
    if approval["scope"] == "change_set" and run_id:
        run = store.get_run(run_id)
        if store.update_run(
            run_id,
            now,
            status="completed",
            outcome={**run["outcome"], "applied": result},
            expect_status="applying",
        ):
            steward.notifier.send(
                "import.completed",
                now=now,
                severity="warning" if refused else "info",
                run_id=run_id,
                detail={"applied": result["applied"], "refused": result["refused"]},
            )
    elif counts["applied"] or refused:
        steward.notifier.send(
            "proposal.applied" if counts["applied"] else "proposal.refused",
            now=now,
            severity="warning" if refused else "info",
            run_id=run_id,
            ref=approval["subject"],
            detail={"applied": result["applied"], "refused": result["refused"]},
        )
    return result


def apply_failed(steward: Steward, approval_id: str, code: str) -> None:
    """The executor's job for an approval gave up. Leave something a person can act on.

    A change set keeps its approved proposals and its run goes to ``apply_failed``, from
    where an operator can resume it. A single proposal has no run to resume, so it is
    refused and goes back to a reviewer as a review item.
    """
    store = steward.store
    approval = store.get_approval(approval_id)
    now = steward.clock.now()
    run_id = approval["run_id"]
    if approval["scope"] == "change_set" and run_id:
        run = store.get_run(run_id)
        store.update_run(
            run_id,
            now,
            status="apply_failed",
            outcome={**run["outcome"], "reason": code},
            expect_status="applying",
        )
        return
    for row in store.list_proposals(approval_id=approval_id, states=("approved",), limit=None):
        moved = store.mark_proposals(
            [row["proposal_id"]], state="refused", expect="approved", refusal="APPLY_FAILED"
        )
        if not moved:
            continue
        store.audit(
            "proposal.refused",
            actor="executor",
            now=now,
            run_id=row["run_id"],
            detail={"proposal_id": row["proposal_id"], "code": "APPLY_FAILED"},
        )
        _reopen(steward, row, "APPLY_FAILED")


def resume_apply(steward: Steward, run_id: str, principal: Principal) -> str:
    """Queue the executor again for a run whose apply job gave up. Same approval, same
    proposals: what was applied before is skipped, and an approval that ran out meanwhile
    sends the rest back to a reviewer."""
    store = steward.store
    run = store.get_run(run_id)
    given = [
        a
        for a in store.approvals_for_run(run_id)
        if a["scope"] == "change_set" and a["action"] == "approve"
    ]
    now = steward.clock.now()
    if not given or not store.update_run(
        run_id, now, status="applying", expect_status="apply_failed"
    ):
        raise InvalidRequest(code="RUN_NOT_RESUMABLE")
    approval_id = given[-1]["approval_id"]
    job_id = store.enqueue(run_id, "apply", {"approval_id": approval_id}, now)
    store.audit(
        "apply.resumed",
        actor=principal.principal_id,
        now=now,
        run_id=run_id,
        trace_id=run["trace_id"],
        detail={"approval_id": approval_id},
    )
    return job_id


def _reopen(steward: Steward, row: dict[str, Any], code: str) -> None:
    """A refused proposal goes back to a person, with the item it was meant for as candidate."""
    from .reconcile import candidate_rows

    store = steward.store
    if store.latest_version(row["source_id"]) != row["source_version"]:
        return
    record = store.get_record(row["source_id"], row["source_version"])
    index = steward.index()
    review_id = review_id_for(row["source_id"], row["source_version"], row["proposal_id"])
    ids = [row["item_id"]] if row["item_id"] in index.items else []
    now = steward.clock.now()
    opened = store.open_review(
        review_id=review_id,
        source_id=row["source_id"],
        source_version=row["source_version"],
        reasons=[f"REFUSED:{code}"],
        candidates=candidate_rows(record, index, ids),
        run_id=row["run_id"],
        now=now,
    )
    if not opened:
        return  # the review item for this refusal exists already
    steward.notifier.send(
        "review.needed",
        now=now,
        severity="warning",
        run_id=row["run_id"],
        ref=review_id,
        detail={"source_id": row["source_id"], "reasons": [f"REFUSED:{code}"]},
    )


def proposal_view(steward: Steward, proposal_id: str) -> dict[str, Any]:
    row = steward.store.get_proposal(proposal_id)
    return {
        "proposal_id": proposal_id,
        "state": row["state"],
        "method": row["method"],
        "kind": row["kind"],
        "item_id": row["item_id"],
        "source_id": row["source_id"],
        "source_version": row["source_version"],
        "base_version": row["base_version"],
        "changes": row["body"]["changes"],
        "notes": row["body"]["notes"],
        "digest": row["digest"],
        "run_id": row["run_id"],
        "refusal": row["refusal"],
        "synthetic": True,
    }


def status(steward: Steward) -> dict[str, Any]:
    store = steward.store
    return {
        "synthetic": True,
        "cooperative": steward.cooperative,
        "match_mode": steward.settings.match_mode,
        "records": store.record_counts(),
        "proposals": store.proposal_counts(),
        "review_items": store.review_counts(),
        "inbox": store.inbox_counts(),
        "jobs": store.job_counts(),
        "effects_applied": store.count_effects(),
    }
