"""The live path: update events go into a durable inbox and are consumed one at a time.

The inbox is the replayable queue. An event id is stored once, so a producer that sends an
event twice adds nothing. The consumer takes a lease on an event, processes it, and only
then acknowledges it. If it stops in between, the lease runs out and the event is
delivered again; processing it a second time finds the stored record version and its
decision and changes nothing.

Order does not matter either. Every event carries the whole record with a version number,
and the steward acts only on the highest version it has seen.

An event that can never succeed (unknown schema version, missing fields) goes to the dead
letters at once. One that fails for a reason that may pass is retried a bounded number of
times and then goes there too. An operator can put a dead letter back in the queue.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from .contract import InvalidRecord, parse_event, parse_record
from .domain import Principal
from .errors import AccessDenied, InvalidRequest
from .reconcile import decide_and_propose
from .steward import Steward
from .telemetry import current_traceparent, set_attrs, span, trace_id_of

MAX_EVENT_ATTEMPTS = 3
# Largest event that is kept. The API refuses a longer request body before parsing it.
MAX_EVENT_BYTES = 16_000
_EVENT_ID_CHARS = set("abcdefghijklmnopqrstuvwxyz0123456789-")


def ingest(steward: Steward, raw: Any, *, origin: str) -> dict[str, Any]:
    """Store one event for the consumer. Nothing is validated here except that it can be kept."""
    try:
        payload = json.dumps(raw, sort_keys=True)
    except (TypeError, ValueError):
        raise InvalidRequest(code="EVENT_NOT_JSON") from None
    if len(payload) > MAX_EVENT_BYTES:
        raise InvalidRequest(code="EVENT_TOO_LARGE")
    event_id = raw.get("event_id") if isinstance(raw, dict) else None
    usable = (
        isinstance(event_id, str) and 4 <= len(event_id) <= 40 and set(event_id) <= _EVENT_ID_CHARS
    )
    if not usable:
        # Kept under an id made from its content, so it reaches the dead letters and is seen.
        event_id = "evt-x" + hashlib.sha256(payload.encode()).hexdigest()[:16]
    now = steward.clock.now()
    with span("event.ingest", **{"event.id": event_id}):
        offset, duplicate = steward.store.enqueue_event(
            str(event_id), payload, origin, now, traceparent=current_traceparent()
        )
    return {"offset": offset, "event_id": event_id, "duplicate": duplicate}


def requeue(steward: Steward, offset: int, principal: Principal) -> dict[str, Any]:
    if "operator" not in principal.roles:
        raise AccessDenied(code="OPERATOR_ROLE_REQUIRED")
    if not steward.store.requeue_event(offset):
        raise InvalidRequest(code="EVENT_NOT_REQUEUABLE")
    steward.store.audit(
        "event.requeued",
        actor=principal.principal_id,
        now=steward.clock.now(),
        detail={"offset": offset},
    )
    return {"offset": offset, "state": "queued"}


def replay(steward: Steward, principal: Principal, *, after: int = 0) -> dict[str, Any]:
    """Queue every finished event after an offset again. Processing them changes nothing."""
    if "operator" not in principal.roles:
        raise AccessDenied(code="OPERATOR_ROLE_REQUIRED")
    count = 0
    for row in steward.store.list_events(state="done", after=after, limit=10000):
        count += int(steward.store.requeue_event(row["offset"]))
    steward.store.audit(
        "inbox.replayed",
        actor=principal.principal_id,
        now=steward.clock.now(),
        detail={"after": after, "events": count},
    )
    return {"requeued": count}


def _process(steward: Steward, row: dict[str, Any], trace_id: str | None) -> str:
    event = parse_event(json.loads(row["payload"]))
    record = parse_record(event.record, steward.depots)
    now = steward.clock.now()
    steward.store.stage(record, row["origin"], now)
    if steward.store.latest_version(record.source_id) != record.source_version:
        # A higher version is on file. This also holds when the event is delivered again
        # later, for example in a replay: an old version is never decided.
        return "STALE_VERSION"
    steward.fault_hook("event.after_stage")
    detail = decide_and_propose(
        steward,
        record.source_id,
        record.source_version,
        run_id=None,
        mode=steward.settings.match_mode,
        actor="consumer",
        trace_id=trace_id,
    )
    if detail["already_decided"]:
        return "DUPLICATE_VERSION"
    return f"{detail['outcome']}/{detail['method']}"


def consume_once(steward: Steward, worker_id: str) -> bool:
    """Lease and process one event. Returns False when the queue was empty."""
    store = steward.store
    row = store.lease_event(worker_id, steward.clock.now())
    if row is None:
        return False
    offset = row["offset"]
    trace_id = trace_id_of(row["traceparent"])
    if row["attempts"] > MAX_EVENT_ATTEMPTS:
        # The worker stopped every time before it could report a failure, and the lease ran
        # out again and again. The event ends where a reported failure would have put it.
        _dead(steward, row, "RETRIES_EXHAUSTED:WORKER_STOPPED", trace_id, worker_id)
        return True
    with span(
        "event.process",
        traceparent=row["traceparent"],
        **{"event.offset": offset, "event.attempt": row["attempts"]},
    ) as current:
        try:
            result = _process(steward, row, trace_id)
        except InvalidRequest as exc:
            # The same event would fail the same way. Not retried.
            _dead(steward, row, exc.code, trace_id, worker_id)
            set_attrs(current, **{"event.result": "dead", "error.code": exc.code})
            return True
        except Exception as exc:
            code = getattr(exc, "code", None) or f"UNEXPECTED_ERROR:{type(exc).__name__}"
            if row["attempts"] >= MAX_EVENT_ATTEMPTS:
                _dead(steward, row, f"RETRIES_EXHAUSTED:{code}", trace_id, worker_id)
                set_attrs(current, **{"event.result": "dead", "error.code": code})
            else:
                store.release_event(offset, code, worker_id)
                set_attrs(current, **{"event.result": "retry", "error.code": code})
            return True
        # Everything the event leads to is stored by now. A stop between here and the
        # acknowledgment below delivers the event again, which is safe.
        steward.fault_hook("event.before_ack")
        if not store.finish_event(offset, "done", result, worker_id):
            # Slower than the lease: another worker has the event and will acknowledge it.
            set_attrs(current, **{"event.result": "lease_lost"})
            return True
        set_attrs(current, **{"event.result": result})
        store.audit(
            "event.processed",
            actor=worker_id,
            now=steward.clock.now(),
            trace_id=trace_id,
            detail={"offset": offset, "result": result, "attempt": row["attempts"]},
        )
    return True


def _dead(
    steward: Steward, row: dict[str, Any], code: str, trace_id: str | None, worker_id: str
) -> None:
    now = steward.clock.now()
    if not steward.store.finish_event(row["offset"], "dead", code, worker_id):
        return  # the lease went to another worker, which will report its own result
    steward.store.audit(
        "event.dead_lettered",
        actor="consumer",
        now=now,
        trace_id=trace_id,
        detail={"offset": row["offset"], "code": code, "attempts": row["attempts"]},
    )
    steward.notifier.send(
        "event.dead_lettered",
        now=now,
        severity="error",
        ref=str(row["offset"]),
        detail={"code": code, "event_id": row["event_id"], "attempts": row["attempts"]},
    )


__all__ = ["InvalidRecord", "consume_once", "ingest", "replay", "requeue"]
