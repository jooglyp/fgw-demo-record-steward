"""FastAPI application: event intake for the live path, import control, review, and the status page.

Local identity: the demo trusts the ``X-Demo-User`` header and looks the user up in
``fixtures/identities.json``. That is acceptable only because the demo binds to 127.0.0.1.
The target design puts an authenticating entry point in front and maps verified claims to
the same ``Principal`` type.
"""

from __future__ import annotations

import json
import re
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, Request
from fastapi.responses import FileResponse, JSONResponse

from ..domain import (
    ChangeSetDecision,
    ImportRequest,
    Principal,
    ProposalDecision,
    ReviewDecision,
    Strict,
)
from ..errors import AccessDenied, AgentError, ExecutionRefused, InvalidRequest, NotFound
from ..live import MAX_EVENT_BYTES
from ..mcp_server import build_mcp
from ..service import StewardService
from ..telemetry import span
from ..worker import run_worker

STATIC = Path(__file__).parent / "static"
_TRACEPARENT = re.compile(r"00-[0-9a-f]{32}-[0-9a-f]{16}-[0-9a-f]{2}")


class ReplayBody(Strict):
    after: int = 0


class SimulateBody(Strict):
    """Publish the next ``count`` events of the fixture file, as the ledger's producer would."""

    start: int = 0
    count: int = 100


def load_identities(path: Path) -> dict[str, dict[str, Any]]:
    return {row["principal_id"]: row for row in json.loads(path.read_text(encoding="utf-8"))}


def create_app(
    service: StewardService,
    *,
    identities_path: Path,
    embedded_worker: bool = True,
    embedded_mcp: bool = True,
    mcp_allowed_hosts: list[str] | None = None,
) -> FastAPI:
    identities = load_identities(identities_path)
    mcp_server, mcp_app = (None, None)
    if embedded_mcp:
        mcp_server, mcp_app = build_mcp(service.steward, allowed_hosts=mcp_allowed_hosts)
    state: dict[str, Any] = {"worker": None, "stop": threading.Event()}

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        if embedded_worker:
            state["worker"] = threading.Thread(
                target=run_worker, args=(service, state["stop"]), daemon=True
            )
            state["worker"].start()
        try:
            if mcp_server is not None:
                async with mcp_server.session_manager.run():
                    yield
            else:
                yield
        finally:
            # Graceful shutdown: let the unit of work in hand finish, then stop polling.
            state["stop"].set()
            if state["worker"] is not None:
                state["worker"].join(timeout=30)

    app = FastAPI(
        title="fgw-demo-record-steward (synthetic data)", version="0.1.0", lifespan=lifespan
    )
    if mcp_app is not None:
        app.mount("/tools", mcp_app)

    def principal(x_demo_user: str = Header(default="")) -> Principal:
        row = identities.get(x_demo_user)
        if row is None:
            raise AccessDenied(code="UNKNOWN_DEMO_USER")
        return Principal(principal_id=row["principal_id"], roles=row["roles"])

    def incoming(traceparent: str = Header(default="")) -> str | None:
        """The caller's W3C trace context, if it sent a well-formed one."""
        return traceparent if _TRACEPARENT.fullmatch(traceparent) else None

    @app.exception_handler(AgentError)
    async def _agent_error(_request: Request, exc: AgentError) -> JSONResponse:
        status = 500
        if isinstance(exc, NotFound):
            status = 404
        elif isinstance(exc, AccessDenied):
            status = 403
        elif isinstance(exc, ExecutionRefused):
            status = 409
        elif isinstance(exc, InvalidRequest):
            status = 400
        return JSONResponse(status_code=status, content={"error": exc.code})

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "alive"}

    @app.get("/readyz")
    def readyz() -> JSONResponse:
        """Ready means: the store answers and the worker is alive."""
        checks: dict[str, Any] = {}
        try:
            checks["store"] = service.store.ping()
        except Exception:
            checks["store"] = False
        worker = state["worker"]
        checks["worker"] = "external" if not embedded_worker else bool(worker and worker.is_alive())
        ready = bool(checks.get("store")) and checks["worker"] is not False
        return JSONResponse(
            status_code=200 if ready else 503, content={"ready": ready, "checks": checks}
        )

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC / "status.html")

    @app.get("/api/identities")
    def list_identities() -> list[dict[str, Any]]:
        return list(identities.values())

    @app.get("/api/status")
    def status(_who: Principal = Depends(principal)) -> dict[str, Any]:
        return service.status()

    @app.get("/api/feed")
    def feed(after: int = 0, _who: Principal = Depends(principal)) -> list[dict[str, Any]]:
        return service.feed(after)

    # -- scheduled path ------------------------------------------------------------------------
    @app.post("/api/imports", status_code=202)
    def start(
        body: ImportRequest,
        who: Principal = Depends(principal),
        parent: str | None = Depends(incoming),
    ) -> dict[str, str]:
        with span("api.import.start", traceparent=parent):
            return {"run_id": service.start_import(body, who)}

    @app.get("/api/imports")
    def runs(who: Principal = Depends(principal)) -> list[dict[str, Any]]:
        return service.list_runs(who)

    @app.get("/api/imports/{run_id}")
    def run(run_id: str, who: Principal = Depends(principal)) -> dict[str, Any]:
        return service.run_view(run_id, who)

    @app.post("/api/imports/{run_id}/resume", status_code=202)
    def resume(run_id: str, who: Principal = Depends(principal)) -> dict[str, str]:
        return {"job_id": service.resume_import(run_id, who)}

    @app.get("/api/imports/{run_id}/proposals")
    def run_proposals(run_id: str, who: Principal = Depends(principal)) -> list[dict[str, Any]]:
        return service.waiting_proposals(who, run_id)

    @app.post("/api/imports/{run_id}/decision", status_code=202)
    def decide_change_set(
        run_id: str, body: ChangeSetDecision, who: Principal = Depends(principal)
    ) -> dict[str, Any]:
        with span("api.change_set.decide", **{"run.id": run_id}):
            return service.decide_change_set(run_id, who, body)

    @app.get("/api/imports/{run_id}/audit")
    def audit(run_id: str, who: Principal = Depends(principal)) -> list[dict[str, Any]]:
        service.run_view(run_id, who)
        return service.store.list_audit(run_id)

    # -- live path -----------------------------------------------------------------------------
    @app.post("/api/events", status_code=202)
    async def ingest(
        request: Request,
        who: Principal = Depends(principal),
        parent: str | None = Depends(incoming),
    ) -> dict[str, Any]:
        raw = await request.body()
        if len(raw) > MAX_EVENT_BYTES:
            raise InvalidRequest(code="EVENT_TOO_LARGE")
        try:
            event = json.loads(raw)
        except ValueError:
            raise InvalidRequest(code="EVENT_NOT_JSON") from None
        with span("api.event.ingest", traceparent=parent):
            return service.ingest(event, who)

    @app.post("/api/events/simulate", status_code=202)
    def simulate(body: SimulateBody, who: Principal = Depends(principal)) -> dict[str, Any]:
        """Stand-in for the ledger's producer: publish events from the fixture file."""
        events = service.steward.ledger.events()[body.start : body.start + body.count]
        results = []
        for event in events:
            # One trace per event, as a producer would send them.
            with span("producer.publish"):
                results.append(service.ingest(event, who))
        return {
            "published": len(results),
            "duplicates": sum(1 for r in results if r["duplicate"]),
        }

    @app.get("/api/dead-letters")
    def dead_letters(who: Principal = Depends(principal)) -> list[dict[str, Any]]:
        return service.dead_letters(who)

    @app.post("/api/dead-letters/{offset}/requeue", status_code=202)
    def requeue(offset: int, who: Principal = Depends(principal)) -> dict[str, Any]:
        return service.requeue_event(offset, who)

    @app.post("/api/replay", status_code=202)
    def replay(body: ReplayBody, who: Principal = Depends(principal)) -> dict[str, Any]:
        return service.replay(who, body.after)

    # -- review --------------------------------------------------------------------------------
    @app.get("/api/reviews")
    def reviews(who: Principal = Depends(principal)) -> list[dict[str, Any]]:
        return service.review_queue(who)

    @app.get("/api/reviews/{review_id}")
    def review_item(review_id: str, who: Principal = Depends(principal)) -> dict[str, Any]:
        return service.review_item(review_id, who)

    @app.post("/api/reviews/{review_id}/decision", status_code=202)
    def decide_review(
        review_id: str, body: ReviewDecision, who: Principal = Depends(principal)
    ) -> dict[str, Any]:
        with span("api.review.decide"):
            return service.decide_review(review_id, who, body)

    @app.get("/api/proposals")
    def proposals(who: Principal = Depends(principal)) -> list[dict[str, Any]]:
        return service.waiting_proposals(who)

    @app.get("/api/proposals/{proposal_id}")
    def proposal(proposal_id: str, who: Principal = Depends(principal)) -> dict[str, Any]:
        return service.proposal(proposal_id, who)

    @app.post("/api/proposals/{proposal_id}/decision", status_code=202)
    def decide_proposal(
        proposal_id: str, body: ProposalDecision, who: Principal = Depends(principal)
    ) -> dict[str, Any]:
        with span("api.proposal.decide"):
            return service.decide_proposal(proposal_id, who, body)

    return app
