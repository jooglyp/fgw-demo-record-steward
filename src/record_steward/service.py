"""The application as its callers see it: the scheduled path, the live path, review, and the worker.

Scheduled: ``start_import`` queues a run; the worker carries it to a change set.
Live: ``ingest`` stores an event; the worker consumes it.
The two paths share the record contract, the decision function and the store. Neither
writes to the catalog: that happens in ``review.apply_approval`` after a reviewer's approval.
"""

from __future__ import annotations

from typing import Any

from . import batch, live, review
from .clock import Clock
from .config import Settings
from .domain import (
    ChangeSetDecision,
    ImportRequest,
    Principal,
    ProposalDecision,
    ReviewDecision,
)
from .errors import AccessDenied, InvalidRequest
from .harness import HarnessConfig
from .models.base import ModelAdapter
from .source import Ledger
from .steward import Steward
from .telemetry import span

MAX_JOB_ATTEMPTS = 3
READ_ROLES = {"viewer", "operator", "reviewer"}


class StewardService:
    def __init__(
        self,
        settings: Settings,
        *,
        clock: Clock | None = None,
        model: ModelAdapter | None = None,
        second_model: ModelAdapter | None = None,
        harness: HarnessConfig | None = None,
        ledger: Ledger | None = None,
        fault_hook: Any = None,
    ) -> None:
        self.steward = Steward(
            settings,
            clock=clock,
            model=model,
            second_model=second_model,
            harness=harness,
            ledger=ledger,
            fault_hook=fault_hook,
        )
        self.settings = settings
        self.store = self.steward.store
        self.clock = self.steward.clock

    def close(self) -> None:
        self.steward.close()

    @staticmethod
    def _reader(principal: Principal) -> None:
        if not READ_ROLES & set(principal.roles):
            raise AccessDenied(code="NOT_ALLOWED")

    # -- scheduled path ------------------------------------------------------------------------
    def start_import(self, request: ImportRequest, principal: Principal) -> str:
        return batch.start(self.steward, request, principal)

    def resume_import(self, run_id: str, principal: Principal) -> str:
        return batch.resume(self.steward, run_id, principal)

    def run_view(self, run_id: str, viewer: Principal) -> dict[str, Any]:
        self._reader(viewer)
        return batch.view(self.steward, run_id)

    def list_runs(self, viewer: Principal) -> list[dict[str, Any]]:
        self._reader(viewer)
        return [
            {
                "run_id": r["run_id"],
                "status": r["status"],
                "requested_by": r["requested_by"],
                "created_at": r["created_at"],
                "mode": r["state"].get("mode"),
                "outcome": r["outcome"],
            }
            for r in self.store.list_runs()
        ]

    # -- live path -----------------------------------------------------------------------------
    def ingest(self, raw: Any, principal: Principal) -> dict[str, Any]:
        if not {"feed", "operator"} & set(principal.roles):
            raise AccessDenied(code="FEED_ROLE_REQUIRED")
        return live.ingest(self.steward, raw, origin=f"live:{principal.principal_id}")

    def requeue_event(self, offset: int, principal: Principal) -> dict[str, Any]:
        return live.requeue(self.steward, offset, principal)

    def replay(self, principal: Principal, after: int = 0) -> dict[str, Any]:
        return live.replay(self.steward, principal, after=after)

    def dead_letters(self, viewer: Principal) -> list[dict[str, Any]]:
        self._reader(viewer)
        return [
            {k: r[k] for k in ("offset", "event_id", "origin", "result", "attempts", "received_at")}
            for r in self.store.list_events(state="dead")
        ]

    # -- review --------------------------------------------------------------------------------
    def decide_change_set(
        self, run_id: str, principal: Principal, body: ChangeSetDecision
    ) -> dict[str, Any]:
        return review.decide_change_set(self.steward, run_id, principal, body)

    def decide_proposal(
        self, proposal_id: str, principal: Principal, body: ProposalDecision
    ) -> dict[str, Any]:
        return review.decide_proposal(self.steward, proposal_id, principal, body)

    def decide_review(
        self, review_id: str, principal: Principal, body: ReviewDecision
    ) -> dict[str, Any]:
        return review.decide_review(self.steward, review_id, principal, body)

    def review_queue(self, viewer: Principal) -> list[dict[str, Any]]:
        self._reader(viewer)
        return [
            {k: r[k] for k in ("review_id", "source_id", "source_version", "reasons", "run_id")}
            for r in self.store.list_reviews("open")
        ]

    def review_item(self, review_id: str, viewer: Principal) -> dict[str, Any]:
        if "reviewer" not in viewer.roles:
            raise AccessDenied(code="REVIEWER_ROLE_REQUIRED")
        return review.review_options(self.steward, review_id)

    def waiting_proposals(
        self, viewer: Principal, run_id: str | None = None
    ) -> list[dict[str, Any]]:
        """Proposals that wait for an approval: of one run, or those from the live path."""
        self._reader(viewer)
        rows = self.store.list_proposals(
            run_id=run_id, standalone=run_id is None, states=("proposed",)
        )
        return [review.proposal_view(self.steward, r["proposal_id"]) for r in rows]

    def proposal(self, proposal_id: str, viewer: Principal) -> dict[str, Any]:
        self._reader(viewer)
        return review.proposal_view(self.steward, proposal_id)

    def status(self) -> dict[str, Any]:
        return review.status(self.steward)

    def feed(self, after: int = 0) -> list[dict[str, Any]]:
        """Notifications after a sequence number; without one, the most recent."""
        if after:
            return self.store.notifications_after(after)
        return self.store.last_notifications()

    # -- worker --------------------------------------------------------------------------------
    def work_once(self, worker_id: str = "worker-1", kinds: tuple[str, ...] | None = None) -> bool:
        """Do one unit of work: a job if one is runnable, else one event. False when idle."""
        if self._job_once(worker_id, kinds):
            return True
        if kinds is None or "event" in kinds:
            return live.consume_once(self.steward, worker_id)
        return False

    def _job_once(self, worker_id: str, kinds: tuple[str, ...] | None) -> bool:
        job_kinds = None if kinds is None else tuple(k for k in kinds if k != "event")
        if job_kinds == ():
            return False
        job = self.store.lease_job(worker_id, self.clock.now(), kinds=job_kinds)
        if job is None:
            return False
        if job["attempts"] > MAX_JOB_ATTEMPTS:
            # The worker stopped every time before it could report a failure. The lease
            # ran out again and again; this is the same end as a failure that was reported.
            self._fail(job, worker_id, "RETRIES_EXHAUSTED:WORKER_STOPPED")
            return True
        run = self.store.get_run(job["run_id"]) if job["run_id"] else None

        def beat() -> None:
            if not self.store.renew_job(job["job_id"], worker_id, self.clock.now()):
                raise batch.LeaseLost

        try:
            with span(
                "worker.job",
                traceparent=run["traceparent"] if run else None,
                **{
                    "run.id": job["run_id"],
                    "job.kind": job["kind"],
                    "job.attempt": job["attempts"],
                },
            ):
                if job["kind"] == "advance":
                    batch.advance(self.steward, job["run_id"], beat)
                elif job["kind"] == "apply":
                    review.apply_approval(self.steward, job["payload"]["approval_id"], beat)
                else:
                    raise InvalidRequest(code="UNKNOWN_JOB_KIND")
        except batch.LeaseLost:
            # Another worker has the job. It will finish it; nothing here is reported.
            return True
        except InvalidRequest as exc:
            # The same input would fail the same way. Not retried.
            self._fail(job, worker_id, exc.code)
            return True
        except Exception as exc:
            code = getattr(exc, "code", None) or f"UNEXPECTED_ERROR:{type(exc).__name__}"
            if job["attempts"] >= MAX_JOB_ATTEMPTS:
                self._fail(job, worker_id, f"RETRIES_EXHAUSTED:{code}")
            else:
                self.store.requeue_job(job["job_id"], code, worker_id)
            return True
        self.store.finish_job(job["job_id"], "done", worker_id)
        return True

    def _fail(self, job: dict[str, Any], worker_id: str, code: str) -> None:
        now = self.clock.now()
        if not self.store.finish_job(job["job_id"], "failed", worker_id, code[:120]):
            return  # the lease went to another worker, which will report its own result
        run_id = job["run_id"]
        trace_id = None
        if run_id and job["kind"] == "advance":
            run = self.store.get_run(run_id)
            trace_id = run["trace_id"]
            self.store.update_run(
                run_id, now, status="failed", outcome={**run["outcome"], "reason": code}
            )
        elif job["kind"] == "apply":
            # Nothing may be left waiting for an executor that will not come back.
            review.apply_failed(self.steward, job["payload"]["approval_id"], code)
        self.store.audit(
            "job.failed",
            actor=worker_id,
            now=now,
            run_id=run_id,
            trace_id=trace_id,
            detail={"kind": job["kind"], "code": code, "attempts": job["attempts"]},
        )
        self.steward.notifier.send(
            "import.failed" if job["kind"] == "advance" else "apply.failed",
            now=now,
            severity="error",
            run_id=run_id,
            detail={"code": code, "attempts": job["attempts"]},
        )

    def drain(
        self,
        worker_id: str = "worker-1",
        max_units: int = 5000,
        kinds: tuple[str, ...] | None = None,
    ) -> int:
        done = 0
        while done < max_units and self.work_once(worker_id, kinds):
            done += 1
        return done
