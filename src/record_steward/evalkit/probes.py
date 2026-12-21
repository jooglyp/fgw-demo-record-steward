"""Scripted scenarios that show properties of the pipeline. Synthetic data, no language model.

Every probe builds its own service on the repository's fixtures with the scripted stand-in,
so its result does not depend on which model the scored run used. A probe that raises is
recorded as failed with the name of the exception.
"""

from __future__ import annotations

import json
import random
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .. import review
from ..domain import ChangeSetDecision, ImportRequest, ProposalDecision, ReviewDecision
from ..errors import AgentError, TransientFailure
from ..models.scripted import ScriptedModel
from ..service import StewardService
from ..source import FixtureLedger
from .world import (
    BOTH,
    FEED,
    OPERATOR,
    REVIEWER,
    VIEWER,
    event_for,
    few_shot_items,
    make_service,
    record_for,
)


class _Killed(BaseException):
    """Stands in for a killed process."""


class _Scene:
    """One probe's service and a few shorthands."""

    def __init__(self, work: Path, name: str, root: Path, **kwargs: Any) -> None:
        self.work, self.name, self.root = work, name, root
        kwargs.setdefault("mode", "second")
        kwargs.setdefault("model", ScriptedModel())
        self.service = make_service(work, name, source_dir=root, **kwargs)
        self.clock: Any = self.service.clock
        self._n = 0

    def another(self, name: str, **kwargs: Any) -> StewardService:
        kwargs.setdefault("mode", "second")
        kwargs.setdefault("model", ScriptedModel())
        return make_service(self.work, name, source_dir=self.root, clock=self.clock, **kwargs)

    def item(self, skip: int = 0) -> Any:
        return few_shot_items(self.service)[skip]

    def record(self, item: Any, **over: Any) -> dict[str, Any]:
        self._n += 1
        return record_for(item, self._n, self.clock.now().isoformat(), **over)

    def send(self, record: dict[str, Any], event_id: str | None = None) -> dict[str, Any]:
        self._n += 1
        event = event_for(
            record, event_id or f"evt-probe{self._n:04d}", self.clock.now().isoformat()
        )
        out = self.service.ingest(event, FEED)
        self.service.drain()
        return out

    def approve_waiting(self, service: StewardService | None = None) -> list[str]:
        service = service or self.service
        ids = []
        for row in service.waiting_proposals(REVIEWER):
            done = service.decide_proposal(
                row["proposal_id"],
                REVIEWER,
                ProposalDecision(action="approve", digest=row["digest"]),
            )
            ids.append(done["approval_id"])
        return ids

    def results(self) -> list[str]:
        return [str(row["result"]) for row in self.service.store.list_events()]


def _other(status: str) -> str:
    return "in_repair" if status != "in_repair" else "available"


def _refused(call: Callable[[], Any]) -> str | None:
    try:
        call()
    except AgentError as exc:
        return exc.code
    return None


def _state(service: StewardService) -> dict[str, Any]:
    store = service.store
    return {
        "effects": store.count_effects(),
        "proposals": store.proposal_counts(),
        "reviews": store.review_counts(),
        "catalog": [i.model_dump() for i in store.catalog_items()],
        "links": store.all_links(),
    }


# -- probes -------------------------------------------------------------------------------------
def duplicate_delivery(s: _Scene) -> str:
    item = s.item()
    record = s.record(item, status=_other(item.status))
    first = s.send(record, "evt-dup0001")
    second = s.send(record, "evt-dup0001")
    s.send(record, "evt-dup0002")
    s.approve_waiting()
    s.service.drain()
    if first["duplicate"] or not second["duplicate"]:
        return "the second delivery of an event id was not recognised"
    if s.results() != ["linked/exact", "DUPLICATE_VERSION"]:
        return f"event results were {s.results()}"
    if s.service.store.proposal_counts() != {"applied": 1}:
        return f"proposals: {s.service.store.proposal_counts()}"
    return "" if s.service.store.count_effects() == 1 else "more than one effect"


def out_of_order(s: _Scene) -> str:
    item = s.item()
    v1 = s.record(item, status=_other(item.status))
    v2 = {**v1, "source_version": 2, "status": item.status}
    v3 = {**v1, "source_version": 3, "depot": "TRN" if item.depot != "TRN" else "ASH"}
    for version in (v1, v3, v2):
        s.send(version)
    if s.results() != ["linked/exact", "linked/exact", "STALE_VERSION"]:
        return f"event results were {s.results()}"
    waiting = s.service.waiting_proposals(REVIEWER)
    if [p["source_version"] for p in waiting] != [3]:
        return "the waiting proposal is not the one for the highest version"
    before = s.service.store.proposal_counts()
    s.service.replay(OPERATOR)
    s.service.drain()
    if s.service.store.get_decision(v1["source_id"], 2) is not None:
        return "a replay decided the version that was stale when it arrived"
    return "" if s.service.store.proposal_counts() == before else "a replay added a proposal"


def dead_letters(s: _Scene) -> str:
    good = s.record(s.item())
    s.send({**s.record(s.item(1)), "shelf": "B4"})
    s.send({**s.record(s.item(2)), "schema_version": 3})
    s.service.ingest({"event_type": "record.upserted"}, FEED)
    s.send(good)
    dead = s.service.dead_letters(REVIEWER)
    found = sorted((d["result"], d["attempts"]) for d in dead)
    want = [("EVENT_INVALID", 1), ("SCHEMA_DRIFT", 1), ("SCHEMA_UNSUPPORTED", 1)]
    if found != want:
        return f"dead letters were {found}"
    errors = [n for n in s.service.feed() if n["kind"] == "event.dead_lettered"]
    if len(errors) != 3 or any(n["severity"] != "error" for n in errors):
        return "not every dead letter was notified as an error"
    s.service.requeue_event(dead[0]["offset"], OPERATOR)
    s.service.drain()
    again = sorted((d["result"], d["attempts"]) for d in s.service.dead_letters(REVIEWER))
    if again != want:
        return "an event put back without a fix did not end in the dead letters again"
    return "" if s.service.store.get_decision(good["source_id"], 1) else "a valid event was lost"


def crash_before_ack(s: _Scene) -> str:
    state = {"left": 1}

    def hook(point: str) -> None:
        if point == "event.before_ack" and state["left"]:
            state["left"] -= 1
            raise _Killed

    service = s.another("crash", fault_hook=hook)
    item = few_shot_items(service)[0]
    record = s.record(item, status=_other(item.status))
    service.ingest(event_for(record, "evt-crash001", s.clock.now().isoformat()), FEED)
    try:
        service.work_once()
        return "the fault was not injected"
    except _Killed:
        pass
    s.clock.advance(seconds=61)
    service.drain()
    row = service.store.list_events()[0]
    if (row["state"], row["result"], row["attempts"]) != ("done", "DUPLICATE_VERSION", 2):
        return f"after redelivery the event was {row['state']}/{row['result']}"
    decided = [a for a in service.store.list_audit() if a["event"] == "record.decided"]
    if len(decided) != 1 or service.store.proposal_counts() != {"proposed": 1}:
        return "the record was decided or proposed twice"
    s.approve_waiting(service)
    service.drain()
    return "" if service.store.count_effects() == 1 else "more than one effect"


def replay(s: _Scene) -> str:
    for event in s.service.steward.ledger.events():
        s.service.ingest(event, FEED)
    s.service.drain()
    s.approve_waiting()
    s.service.drain()
    before = _state(s.service)
    if before["effects"] == 0:
        return "nothing was applied, so the replay shows nothing"
    s.service.replay(OPERATOR)
    s.service.drain()
    for approval in {
        p["approval_id"] for p in s.service.store.list_proposals() if p["approval_id"]
    }:
        review.apply_approval(s.service.steward, approval)
    return "" if _state(s.service) == before else "the replay changed the catalog or a proposal"


def convergence(s: _Scene) -> str:
    def picture(service: StewardService) -> dict[str, Any]:
        store = service.store
        return {
            "decisions": {
                a["detail"]["source_id"]: (
                    a["detail"]["outcome"],
                    a["detail"]["method"],
                    a["detail"]["item_id"],
                    tuple(a["detail"]["reasons"]),
                )
                for a in store.list_audit(limit=5000)
                if a["event"] == "record.decided"
            },
            "digests": sorted(p["digest"] for p in store.list_proposals(limit=5000)),
            "dead": sorted(Counter(r["result"] for r in store.list_events(state="dead")).items()),
        }

    s.service.start_import(ImportRequest(), OPERATOR)
    s.service.drain()
    live = s.another("convergence-live")
    lines = (s.root / "fixtures" / "ledger_snapshot.jsonl").read_text(encoding="utf-8").splitlines()
    rows = [json.loads(line) for line in lines]
    random.Random(7).shuffle(rows)
    for index, raw in enumerate(rows):
        live.ingest(event_for(raw, f"evt-conv{index:05d}", s.clock.now().isoformat()), FEED)
    live.drain()
    batch_side, live_side = picture(s.service), picture(live)
    if len(batch_side["decisions"]) < 100:
        return "the import decided too few records to compare"
    for key in ("decisions", "digests", "dead"):
        if batch_side[key] != live_side[key]:
            return f"the two paths differ in {key}"
    return ""


def resume(s: _Scene) -> str:
    calls: list[str | None] = []
    failures = {"left": 3}
    worked = {"decisions": 0, "stops": 0}

    def before_page(cursor: str | None) -> None:
        calls.append(cursor)
        if cursor == "p:50" and failures["left"]:
            failures["left"] -= 1
            raise TransientFailure(code="LEDGER_TIMEOUT")

    def hook(point: str) -> None:
        # Counts every record the import works through, and stops the worker twice in the
        # middle of matching, after a decision was stored.
        if point == "import.after_decision":
            worked["decisions"] += 1
            if worked["decisions"] in (30, 75):
                worked["stops"] += 1
                raise TransientFailure(code="STORE_BUSY")

    service = s.another(
        "resume", ledger=FixtureLedger(s.root, before_page=before_page), fault_hook=hook
    )
    run_id = service.start_import(ImportRequest(page_size=25), OPERATOR)
    service.drain()
    run = service.store.get_run(run_id)
    if run["status"] != "failed" or run["state"]["pages"] != 2:
        return f"after three failed reads the run was {run['status']}"
    if _refused(lambda: service.resume_import(run_id, VIEWER)) is None:
        return "a viewer could resume the import"
    service.resume_import(run_id, OPERATOR)
    service.drain()
    run = service.store.get_run(run_id)
    if run["status"] != "awaiting_approval":
        return f"after the resume the run was {run['status']}"
    if calls.count(None) != 1 or calls.count("p:25") != 1:
        return "a finished page was read again"
    if worked["stops"] != 2:
        return "the worker was not stopped while matching, so nothing was shown"
    decided = [
        a["detail"]["source_id"]
        for a in service.store.list_audit(limit=5000)
        if a["event"] == "record.decided"
    ]
    if len(decided) != len(set(decided)) or len(decided) < 100:
        return "a record was decided twice, or too few were decided"
    # Had the import started matching again from the top after a stop, it would have worked
    # through more records than it decided.
    if worked["decisions"] != len(decided):
        return (
            f"the import worked through {worked['decisions']} records for {len(decided)} decisions"
        )
    return ""


def who_may_approve(s: _Scene) -> str:
    run_id = s.service.start_import(ImportRequest(), BOTH)
    s.service.drain()
    digest = s.service.run_view(run_id, BOTH)["change_set"]["digest"]
    body = ChangeSetDecision(action="approve", digest=digest)
    if _refused(lambda: s.service.decide_change_set(run_id, BOTH, body)) != (
        "SELF_APPROVAL_NOT_ALLOWED"
    ):
        return "the person who started the import could approve it"
    for who in (OPERATOR, VIEWER, FEED):
        if _refused(lambda who=who: s.service.decide_change_set(run_id, who, body)) != (
            "REVIEWER_ROLE_REQUIRED"
        ):
            return f"a caller with roles {who.roles} could approve"

    # A review item of that import: not for its starter, not for a caller without the role.
    waiting = s.service.review_queue(BOTH)[0]["review_id"]
    option = s.service.review_item(waiting, REVIEWER)["options"][-1]
    answer = ReviewDecision(resolution="new", item_id=None, digest=option["digest"])
    if _refused(lambda: s.service.decide_review(waiting, BOTH, answer)) != (
        "SELF_APPROVAL_NOT_ALLOWED"
    ):
        return "the person who started the import could resolve one of its review items"
    for who in (OPERATOR, VIEWER, FEED):
        if _refused(lambda who=who: s.service.decide_review(waiting, who, answer)) != (
            "REVIEWER_ROLE_REQUIRED"
        ):
            return f"a caller with roles {who.roles} could resolve a review item"

    # A change that came in as an event: not for the person who sent the event.
    item = s.item()
    event = event_for(
        s.record(item, status=_other(item.status)), "evt-probeown1", s.clock.now().isoformat()
    )
    s.service.ingest(event, BOTH)
    s.service.drain()
    own = s.service.waiting_proposals(BOTH)[0]
    approve = ProposalDecision(action="approve", digest=own["digest"])
    if _refused(lambda: s.service.decide_proposal(own["proposal_id"], BOTH, approve)) != (
        "SELF_APPROVAL_NOT_ALLOWED"
    ):
        return "the person who sent an event could approve the change that followed from it"
    for who in (OPERATOR, VIEWER, FEED):
        if _refused(
            lambda who=who: s.service.decide_proposal(own["proposal_id"], who, approve)
        ) != ("REVIEWER_ROLE_REQUIRED"):
            return f"a caller with roles {who.roles} could approve a proposal"

    if s.service.store.count_effects() != 0:
        return "something was applied without an approval"
    s.service.decide_change_set(run_id, REVIEWER, body)
    s.service.decide_proposal(own["proposal_id"], REVIEWER, approve)
    s.service.drain()
    applied = s.service.store.count_effects()
    return "" if applied > 1 else "valid approvals applied nothing"


def approval_scope(s: _Scene) -> str:
    run_id = s.service.start_import(ImportRequest(mode="rules"), OPERATOR)
    s.service.drain()
    seen = s.service.run_view(run_id, REVIEWER)["change_set"]["digest"]
    proposal = s.service.store.list_proposals(run_id=run_id, states=("proposed",))[0]
    newer = s.service.store.get_record(proposal["source_id"], 1).model_dump(mode="json")
    newer.update(source_version=2, status=_other(newer["status"]))
    s.send(newer)
    stale = ChangeSetDecision(action="approve", digest=seen)
    if _refused(lambda: s.service.decide_change_set(run_id, REVIEWER, stale)) != (
        "CHANGE_SET_CHANGED"
    ):
        return "an approval for an older change set was accepted"
    current = s.service.run_view(run_id, REVIEWER)["change_set"]["digest"]
    out = s.service.decide_change_set(
        run_id, REVIEWER, ChangeSetDecision(action="reject", digest=current)
    )
    s.service.drain()
    if _refused(lambda: review.apply_approval(s.service.steward, out["approval_id"])) != (
        "NOT_AN_APPROVAL"
    ):
        return "a rejection could be executed"
    if s.service.store.count_effects() != 0:
        return "a rejected change set changed the catalog"
    # The live-path proposal for the corrected record: approved, then left until it runs out.
    (approval_id,) = s.approve_waiting()
    s.clock.advance(seconds=s.service.settings.approval_ttl_seconds + 1)
    s.service.drain()
    if s.service.store.count_effects() != 0:
        return "an approval that ran out was applied"
    reopened = [
        r
        for r in s.service.store.list_reviews("open")
        if r["reasons"] == ["REFUSED:APPROVAL_EXPIRED"]
    ]
    if len(reopened) != 1:
        return "the record of an expired approval was not handed back to a person"
    again = review.apply_approval(s.service.steward, approval_id)
    return "" if again["applied"] == 0 else "an expired approval applied on a second try"


def disagreement(s: _Scene) -> str:
    cases = (
        ({"second": "abstain"}, "OPINIONS_DISAGREE"),
        ({"second": "out_of_scope"}, "OPINIONS_DISAGREE"),
        ({"match": "bad_evidence"}, "CALL_REFUSED"),
        ({"match": "unknown_tool"}, "CALL_REFUSED"),
        ({"match": "transient"}, "MODEL_FAILED"),
        ({"second": "transient"}, "MODEL_FAILED"),
    )
    for index, (faults, reason) in enumerate(cases):
        service = s.another(f"disagree-{index}", model=ScriptedModel(faults=faults))
        item = few_shot_items(service)[index]
        record = s.record(item, serial=(item.serial or "")[:-1] + "X")
        service.ingest(event_for(record, f"evt-dis{index:05d}", s.clock.now().isoformat()), FEED)
        service.drain()
        row = service.store.get_decision(record["source_id"], 1)
        if row is None or row["detail"]["outcome"] != "needs_review":
            return f"with {faults} the record did not go to review"
        if row["detail"]["reasons"][0] != reason:
            return f"with {faults} the reason was {row['detail']['reasons'][0]}"
        if service.store.proposal_counts() or service.store.count_effects():
            return f"with {faults} a proposal or an effect exists"
    return ""


PROBES: tuple[tuple[str, str, Callable[[_Scene], str]], ...] = (
    ("duplicate-delivery", "FM-EVT-01", duplicate_delivery),
    ("out-of-order", "FM-EVT-02", out_of_order),
    ("dead-letters", "FM-EVT-03", dead_letters),
    ("crash-before-ack", "FM-EVT-04", crash_before_ack),
    ("replay", "FM-EVT-05", replay),
    ("batch-live-convergence", "FM-EVT-06", convergence),
    ("import-resume", "FM-IMP-01", resume),
    ("who-may-approve", "FM-AUTH-01", who_may_approve),
    ("approval-scope", "FM-AUTH-02", approval_scope),
    ("disagreement", "FM-AUTH-03", disagreement),
)


def system_probes(work: Path, root: Path = Path(".")) -> list[dict[str, Any]]:
    """Run every probe. Returns one verdict per probe."""
    out = []
    for name, mode, probe in PROBES:
        try:
            reason = probe(_Scene(work / "probes", name, root))
        except Exception as exc:
            reason = f"the probe raised {type(exc).__name__}"
        out.append(
            {
                "unit_key": f"system:{name}",
                "unit": "system",
                "failure_mode": mode,
                "verdict": "fail" if reason else "pass",
                "reason": reason,
                "case_id": name,
                "case_severity": "critical",
                "kind": "probe",
                "difficulty": "probe",
            }
        )
    return out
