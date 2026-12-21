"""Decide one version of one ledger record and store what follows from the decision.

Both paths end here. The batch import calls it for every staged record that has no
decision; the event consumer calls it for the record an event carried. A record version is
decided once: a second call finds the stored decision and returns it.

A decision never writes to the catalog. It stores a proposal, which waits for a reviewer,
or a review item, which waits for a reviewer's answer.
"""

from __future__ import annotations

import hashlib
from typing import Any

from .assist import AssistResult, decide_ambiguous, open_session
from .domain import Decision, Proposal, SourceRecord
from .harness import RunBudget
from .matching import CatalogIndex, RuleResult, compare, decide_by_rules, propose
from .steward import Steward
from .telemetry import set_attrs, span


def _key(*parts: object) -> str:
    return hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()[:12]


def proposal_id_for(source_id: str, source_version: int) -> str:
    return "prp-" + _key(source_id, source_version)


def review_id_for(source_id: str, source_version: int, why: str = "") -> str:
    return "rev-" + _key(source_id, source_version, why)


def candidate_rows(
    record: SourceRecord, index: CatalogIndex, item_ids: list[str]
) -> list[dict[str, Any]]:
    """What a review item keeps about each candidate: the id and the field relations."""
    rows = []
    for item_id in item_ids:
        item = index.items.get(item_id)
        if item is not None:
            rows.append({"item_id": item_id, "relations": compare(record, item).relations})
    return rows


def decide(
    steward: Steward, record: SourceRecord, *, mode: str, assisted_allowed: bool = True
) -> tuple[Decision, RuleResult]:
    """Rules first; the assisted step only for what the rules call ambiguous."""
    index = steward.index()
    rule = decide_by_rules(record, index)
    budget = RunBudget(steward.harness.limits)
    selection: list[dict[str, Any]] = []
    opinions: list[dict[str, Any]] = []
    outcome, method, item_id, reasons = rule.outcome, rule.method, rule.item_id, list(rule.reasons)
    if rule.outcome == "ambiguous":
        items = {c.item_id: index.items[c.item_id].model_dump() for c in rule.candidates}
        session, selection, blocked = open_session(record, rule, items, steward.harness.limits)
        assisted: AssistResult
        if session is None:
            assisted = AssistResult("needs_review", "none", None, blocked, [])
        elif mode == "rules":
            assisted = AssistResult("needs_review", "none", None, ["AMBIGUOUS"], [])
        elif not assisted_allowed:
            assisted = AssistResult("needs_review", "none", None, ["RUN_BUDGET_EXCEEDED"], [])
        else:
            from .tools import MatcherToolAdapter

            adapter = MatcherToolAdapter(steward, session)
            assisted = decide_ambiguous(
                session,
                mode=mode,
                model=steward.model,
                second_model=steward.second_model,
                prompts=(steward.harness.match_prompt, steward.harness.second_prompt),
                budget=budget,
                call_tool=adapter.call,
            )
        outcome, method, item_id = assisted.outcome, assisted.method, assisted.item_id
        reasons, opinions = assisted.reasons, assisted.opinions
    decision = Decision(
        source_id=record.source_id,
        source_version=record.source_version,
        outcome=outcome,  # type: ignore[arg-type]
        method=method,  # type: ignore[arg-type]
        item_id=item_id,
        reasons=reasons,
        candidates=[c.item_id for c in rule.candidates],
        opinions=opinions,
        usage=budget.snapshot(),
        selection=selection,
        versions=_versions(steward, mode, asked=bool(opinions)),
    )
    return decision, rule


def _versions(steward: Steward, mode: str, *, asked: bool) -> dict[str, Any]:
    """What a decision was made with. Both paths store it, so a decision explains itself."""
    full = steward.harness.manifest(steward.model_id(mode), mode)
    kept = ("harness", "record_contract", "matching_rules", "diff_policy", "match_mode")
    versions: dict[str, Any] = {key: full[key] for key in kept}
    if asked:
        for key in ("note_policy", "selection_rules", "task_schema", "output_contract", "prompts"):
            versions[key] = full[key]
        versions["model_adapter"] = full["model_adapter"]
        if mode == "second":
            versions["second_model_adapter"] = steward.second_model.model_id
    return versions


def decide_and_propose(
    steward: Steward,
    source_id: str,
    source_version: int,
    *,
    run_id: str | None,
    mode: str,
    actor: str,
    trace_id: str | None = None,
    assisted_allowed: bool = True,
) -> dict[str, Any]:
    """Decide a staged record version and store the proposal or the review item. Idempotent."""
    store = steward.store
    known = store.get_decision(source_id, source_version)
    if known is not None:
        return {**known["detail"], "already_decided": True}
    record = store.get_record(source_id, source_version)
    with span(
        "reconcile.record", **{"source.id": source_id, "source.version": source_version}
    ) as current:
        decision, _rule = decide(steward, record, mode=mode, assisted_allowed=assisted_allowed)
        set_attrs(
            current,
            **{
                "decision.outcome": decision.outcome,
                "decision.method": decision.method,
                "decision.reasons": decision.reasons,
                "model.calls": decision.usage.get("model_calls", 0),
            },
        )
        index = steward.index()
        proposal: Proposal | None = None
        review: dict[str, Any] | None = None
        if decision.outcome == "linked":
            assert decision.item_id is not None
            proposal = propose(
                record, index.items[decision.item_id], proposal_id_for(source_id, source_version)
            )
            if decision.method == "known_link" and proposal.kind == "none":
                # Already linked and nothing differs: there is nothing to approve.
                proposal = None
        elif decision.outcome == "new":
            proposal = propose(record, None, proposal_id_for(source_id, source_version))
        else:
            review = {
                "review_id": review_id_for(source_id, source_version),
                "reasons": decision.reasons,
                "candidates": candidate_rows(record, index, decision.candidates),
            }
        detail = decision.model_dump()
        now = steward.clock.now()
        stored = store.save_outcome(
            decision=detail, proposal=proposal, review=review, run_id=run_id, now=now
        )
        if stored == "duplicate":
            # Another worker decided this version between the lookup and the write.
            again = store.get_decision(source_id, source_version)
            assert again is not None
            return {**again["detail"], "already_decided": True}
        # A newer version arrived while this one was being decided. The decision is kept
        # for the record; its proposal or review item is stored as superseded and nobody
        # is told that something waits.
        waits = stored == "waiting"
        store.audit(
            "record.decided",
            actor=actor,
            now=now,
            run_id=run_id,
            trace_id=trace_id,
            detail={
                "source_id": source_id,
                "source_version": source_version,
                "outcome": decision.outcome,
                "method": decision.method,
                "reasons": decision.reasons,
                "item_id": decision.item_id,
                "model_calls": decision.usage.get("model_calls", 0),
                "proposal_id": proposal.proposal_id if proposal else None,
                "review_id": review["review_id"] if review else None,
            },
        )
        if review is not None and run_id is None and waits:
            steward.notifier.send(
                "review.needed",
                now=now,
                severity="warning",
                ref=review["review_id"],
                detail={"source_id": source_id, "reasons": decision.reasons},
            )
        if proposal is not None and run_id is None and waits:
            steward.notifier.send(
                "proposal.waiting",
                now=now,
                ref=proposal.proposal_id,
                detail={
                    "source_id": source_id,
                    "kind": proposal.kind,
                    "fields": sorted(proposal.changes),
                },
            )
    return {
        **detail,
        "already_decided": False,
        "proposal_id": proposal.proposal_id if proposal else None,
        "review_id": review["review_id"] if review else None,
    }
