"""The scheduled path: one import run reconciles the ledger's snapshot export.

Steps: fetch the snapshot page by page, validate and stage every record, decide every
record that has no decision, then put the resulting proposals forward as one change set.
The run's state is saved after every page and every decision is stored on its own, so a
run that stops in the middle continues from the last finished page and repeats no decision.

The run changes nothing in the catalog. Its change set waits for a reviewer.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Callable
from typing import Any

from .contract import InvalidRecord, parse_record
from .domain import ImportRequest, Principal, change_set_digest
from .errors import AccessDenied, InvalidRequest
from .reconcile import decide_and_propose
from .steward import Steward
from .telemetry import current_traceparent, span, trace_id_of

RESUMABLE = ("failed",)
# How much a mode lets a model decide. A request may ask for less than the service allows.
_PERMITS = {"rules": 0, "second": 1, "single": 2}


class LeaseLost(Exception):
    """Another worker holds this job now. The work in hand stops without touching it."""


def start(steward: Steward, request: ImportRequest, principal: Principal) -> str:
    if "operator" not in principal.roles:
        raise AccessDenied(code="OPERATOR_ROLE_REQUIRED")
    allowed = steward.settings.match_mode
    mode = request.mode or allowed
    if mode not in _PERMITS or allowed not in _PERMITS:
        raise InvalidRequest(code="UNKNOWN_MATCH_MODE")
    if _PERMITS[mode] > _PERMITS[allowed]:
        # The service setting is the ceiling. One import cannot switch a model on.
        raise InvalidRequest(code="MATCH_MODE_NOT_ENABLED")
    now = steward.clock.now()
    with span("import.start"):
        traceparent = current_traceparent()
        trace_id = trace_id_of(traceparent)
        run_id = steward.store.create_run(
            "import",
            principal.principal_id,
            now,
            traceparent=traceparent,
            trace_id=trace_id,
            state={
                "mode": mode,
                "page_size": request.page_size,
                "cursor": None,
                "fetch_done": False,
                "pages": 0,
                "seen": 0,
                "staged": 0,
                "unchanged": 0,
                "invalid": 0,
                "assisted": 0,
                "harness": steward.harness.manifest(steward.model_id(mode), mode),
            },
        )
        steward.store.enqueue(run_id, "advance", {}, now)
        steward.store.audit(
            "import.started",
            actor=principal.principal_id,
            now=now,
            run_id=run_id,
            trace_id=trace_id,
            detail={"mode": mode, "page_size": request.page_size},
        )
    return run_id


def resume(steward: Steward, run_id: str, principal: Principal) -> str:
    """Queue a failed run again. It continues after the last page it finished.

    A run whose approved change set could not be applied is resumed here too: the executor
    is queued again for the same approval.
    """
    if "operator" not in principal.roles:
        raise AccessDenied(code="OPERATOR_ROLE_REQUIRED")
    run = steward.store.get_run(run_id)
    if run["status"] == "apply_failed":
        from .review import resume_apply

        return resume_apply(steward, run_id, principal)
    now = steward.clock.now()
    if not steward.store.update_run(run_id, now, status="queued", expect_status=RESUMABLE):
        raise InvalidRequest(code="RUN_NOT_RESUMABLE")
    job_id = steward.store.enqueue(run_id, "advance", {}, now)
    steward.store.audit(
        "import.resumed",
        actor=principal.principal_id,
        now=now,
        run_id=run_id,
        trace_id=run["trace_id"],
        detail={"pages_done": run["state"]["pages"]},
    )
    return job_id


def _dead_letter_id(raw: object) -> str:
    """The same invalid record gets the same id in every page read and every import."""
    canonical = json.dumps(raw, sort_keys=True, separators=(",", ":"), default=str)
    return "evt-" + hashlib.sha256(canonical.encode()).hexdigest()[:16]


def advance(steward: Steward, run_id: str, beat: Callable[[], None] | None = None) -> None:
    """Carry a queued or running import as far as its change set.

    ``beat`` is called after every page and every decision, so that a long import keeps
    its job lease.
    """
    beat = beat or (lambda: None)
    store = steward.store
    run = store.get_run(run_id)
    if run["status"] not in ("queued", "running"):
        return
    state = run["state"]
    trace_id = run["trace_id"]
    store.update_run(run_id, steward.clock.now(), status="running")
    origin = f"batch:{run_id}"

    while not state["fetch_done"]:
        with span("import.page", **{"run.id": run_id, "page.index": state["pages"]}):
            page = steward.ledger.page(state["cursor"], state["page_size"])
            now = steward.clock.now()
            for raw in page.records:
                try:
                    record = parse_record(raw, steward.depots)
                except InvalidRecord as exc:
                    # The record goes to the dead letters with its reason. Its id depends on
                    # its content, so a page read twice or a later import adds it once.
                    event_id = _dead_letter_id(raw)
                    envelope = {
                        "event_id": event_id,
                        "event_type": "record.upserted",
                        "occurred_at": now.isoformat(),
                        "record": raw,
                    }
                    store.enqueue_event(
                        event_id, json.dumps(envelope), origin, now, state="dead", result=exc.code
                    )
                    state["invalid"] += 1
                    continue
                staged = store.stage(record, origin, now)
                state["staged" if staged == "latest" else "unchanged"] += 1
            state["seen"] += len(page.records)
            state["cursor"] = page.next_cursor
            state["pages"] += 1
            state["fetch_done"] = page.next_cursor is None
            store.update_run(run_id, now, state=state)
        steward.fault_hook("import.after_page")
        beat()

    limit = steward.harness.max_assisted_records_per_run
    for source_id, version in store.undecided_latest():
        detail = decide_and_propose(
            steward,
            source_id,
            version,
            run_id=run_id,
            mode=state["mode"],
            actor="import",
            trace_id=trace_id,
            assisted_allowed=state["assisted"] < limit,
        )
        if detail.get("usage", {}).get("model_calls", 0) and not detail["already_decided"]:
            state["assisted"] += 1
            store.update_run(run_id, steward.clock.now(), state=state)
        steward.fault_hook("import.after_decision")
        beat()

    now = steward.clock.now()
    waiting = store.list_proposals(run_id=run_id, states=("proposed",), limit=None)
    by_kind = Counter(p["kind"] for p in waiting)
    by_method = Counter(p["method"] for p in waiting)
    open_reviews = store.count_reviews(run_id)
    outcome = {
        "records_seen": state["seen"],
        "staged": state["staged"],
        "unchanged": state["unchanged"],
        "invalid": state["invalid"],
        "assisted_records": state["assisted"],
        "review_items": open_reviews,
        "change_set": {
            "digest": change_set_digest([p["digest"] for p in waiting]),
            "proposals": len(waiting),
            "by_kind": dict(sorted(by_kind.items())),
            "by_method": dict(sorted(by_method.items())),
        },
    }
    status = "awaiting_approval" if waiting else "completed"
    store.update_run(run_id, now, status=status, outcome=outcome, expect_status="running")
    store.audit(
        "import.proposed",
        actor="import",
        now=now,
        run_id=run_id,
        trace_id=trace_id,
        detail={k: v for k, v in outcome.items() if k != "change_set"}
        | {"proposals": len(waiting), "digest": outcome["change_set"]["digest"]},
    )
    steward.notifier.send(
        "import.awaiting_approval" if waiting else "import.completed",
        now=now,
        run_id=run_id,
        detail={"proposals": len(waiting), "review_items": open_reviews},
    )
    if state["invalid"] or open_reviews:
        steward.notifier.send(
            "import.exceptions",
            now=now,
            severity="warning",
            run_id=run_id,
            detail={"invalid_records": state["invalid"], "review_items": open_reviews},
        )


def current_change_set(steward: Steward, run_id: str) -> dict[str, Any]:
    """The proposals of a run that still wait, and their digest as of now."""
    waiting = steward.store.list_proposals(run_id=run_id, states=("proposed",), limit=None)
    return {
        "digest": change_set_digest([p["digest"] for p in waiting]),
        "proposal_ids": [p["proposal_id"] for p in waiting],
        "proposals": len(waiting),
    }


def view(steward: Steward, run_id: str) -> dict[str, Any]:
    run = steward.store.get_run(run_id)
    states = Counter(p["state"] for p in steward.store.list_proposals(run_id=run_id, limit=None))
    return {
        "run_id": run_id,
        "synthetic": True,
        "status": run["status"],
        "requested_by": run["requested_by"],
        "trace_id": run["trace_id"],
        "mode": run["state"].get("mode"),
        "progress": {
            k: run["state"].get(k) for k in ("pages", "seen", "staged", "invalid", "assisted")
        },
        "outcome": run["outcome"],
        "change_set": current_change_set(steward, run_id),
        "proposal_states": dict(sorted(states.items())),
        "approvals": [
            {k: a[k] for k in ("approval_id", "reviewer", "action", "digest", "expires_at")}
            for a in steward.store.approvals_for_run(run_id)
        ],
    }
