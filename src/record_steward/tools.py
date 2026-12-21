"""One typed tool registry behind every way of calling a tool.

The matching step, the MCP endpoint and the command line all call
``ToolRegistry.call``. The HTTP API calls the same service methods the tools call, with
its own request models. Arguments are validated as they were sent; an unknown argument is
an error. Who is calling comes from the tool context, never from an argument. Each adapter
exposes the tools its role may use and nothing else.

Roles
  matcher   the model in the assisted step: three tools that state an opinion and write nothing
  viewer    read-only tools
  operator  starts and resumes imports, replays events
  feed      the ledger's event producer
  reviewer  approves change sets and proposals, resolves review items
  executor  applies approved proposals; no adapter offers this role to a person or a model
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import batch, live, review
from .assist import MatchSession, shown_relation
from .domain import (
    ChangeSetDecision,
    ImportRequest,
    LinkCall,
    NewItemCall,
    Principal,
    ProposalDecision,
    ReviewCall,
    ReviewDecision,
)
from .errors import AccessDenied, InvalidRequest
from .steward import Steward
from .telemetry import set_attrs, span

ROLES = ("matcher", "viewer", "operator", "feed", "reviewer", "executor")
READ = ("viewer", "operator", "reviewer")
# A link needs at least one of these among its evidence.
LINK_SUPPORT = {
    ("serial", "equal"),
    ("serial", "near"),
    ("asset_tag", "equal"),
    ("note", "mentions"),
}


@dataclass
class ToolContext:
    steward: Steward
    principal: Principal
    role: str
    session: MatchSession | None = None


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoArgs(_Args):
    pass


class RunArgs(_Args):
    run_id: str = Field(min_length=4, max_length=40)


class ItemArgs(_Args):
    item_id: str = Field(min_length=4, max_length=40)


class ProposalArgs(_Args):
    proposal_id: str = Field(min_length=4, max_length=40)


class OffsetArgs(_Args):
    offset: int = Field(ge=1)


class EventArgs(_Args):
    event: dict[str, Any]


class ChangeSetArgs(_Args):
    run_id: str = Field(min_length=4, max_length=40)
    action: Literal["approve", "reject"]
    digest: str = Field(min_length=8, max_length=40)


class ProposalDecisionArgs(_Args):
    proposal_id: str = Field(min_length=4, max_length=40)
    action: Literal["approve", "reject"]
    digest: str = Field(min_length=8, max_length=40)


class ReviewArgs(_Args):
    review_id: str = Field(min_length=4, max_length=40)
    resolution: Literal["link", "new", "dismiss"]
    item_id: str | None = Field(default=None, max_length=40)
    digest: str | None = Field(default=None, max_length=40)


class ApplyArgs(_Args):
    approval_id: str = Field(min_length=4, max_length=40)


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    args: type[BaseModel]
    roles: tuple[str, ...]
    read_only: bool
    run: Callable[[ToolContext, Any], dict[str, Any]]


# -- matcher tools: an opinion about one record. They validate and write nothing. ---------------
def _session(ctx: ToolContext, tool: str) -> MatchSession:
    if ctx.session is None:
        raise InvalidRequest(code="NO_MATCH_SESSION")
    if tool not in ctx.session.offered:
        raise InvalidRequest(code="TOOL_NOT_OFFERED")
    return ctx.session


def _check_evidence(evidence: list[Any], relations: dict[str, str]) -> list[dict[str, str]]:
    """Every cited relation must be the one code computed for that field."""
    for claim in evidence:
        if shown_relation(relations[claim.field]) != shown_relation(claim.relation):
            raise InvalidRequest(code="EVIDENCE_NOT_SUPPORTED")
    return [{"field": c.field, "relation": shown_relation(c.relation)} for c in evidence]


def _propose_link(ctx: ToolContext, args: LinkCall) -> dict[str, Any]:
    session = _session(ctx, "propose_link")
    comparison = session.comparison(args.item_id)
    if comparison is None:
        # The model named an item it was not shown. Nothing outside the session is reachable.
        raise InvalidRequest(code="OUT_OF_SCOPE_ITEM")
    evidence = _check_evidence(args.evidence, comparison.relations)
    if not any((e["field"], e["relation"]) in LINK_SUPPORT for e in evidence):
        raise InvalidRequest(code="EVIDENCE_DOES_NOT_SUPPORT_A_LINK")
    return {"tool": "propose_link", "item_id": comparison.item_id, "evidence": evidence}


def _propose_new_item(ctx: ToolContext, args: NewItemCall) -> dict[str, Any]:
    session = _session(ctx, "propose_new_item")
    evidence = _check_evidence(args.evidence, session.shown[0].relations)
    return {"tool": "propose_new_item", "item_id": None, "evidence": evidence}


def _send_to_review(ctx: ToolContext, args: ReviewCall) -> dict[str, Any]:
    _session(ctx, "send_to_review")
    return {"tool": "send_to_review", "item_id": None, "reason": args.reason}


# -- read-only tools ----------------------------------------------------------------------------
def _status(ctx: ToolContext, _args: NoArgs) -> dict[str, Any]:
    return review.status(ctx.steward)


def _catalog_item(ctx: ToolContext, args: ItemArgs) -> dict[str, Any]:
    item = ctx.steward.store.get_item(args.item_id)
    if item is None:
        raise InvalidRequest(code="ITEM_NOT_FOUND")
    return {"synthetic": True, **item.model_dump()}


def _run_status(ctx: ToolContext, args: RunArgs) -> dict[str, Any]:
    return batch.view(ctx.steward, args.run_id)


def _review_queue(ctx: ToolContext, _args: NoArgs) -> dict[str, Any]:
    rows = ctx.steward.store.list_reviews("open")
    return {
        "open": [
            {k: r[k] for k in ("review_id", "source_id", "source_version", "reasons", "run_id")}
            for r in rows
        ]
    }


def _dead_letters(ctx: ToolContext, _args: NoArgs) -> dict[str, Any]:
    rows = ctx.steward.store.list_events(state="dead")
    return {
        "dead_letters": [
            {k: r[k] for k in ("offset", "event_id", "origin", "result", "attempts")} for r in rows
        ]
    }


def _get_proposal(ctx: ToolContext, args: ProposalArgs) -> dict[str, Any]:
    return review.proposal_view(ctx.steward, args.proposal_id)


# -- tools that change state --------------------------------------------------------------------
def _start_import(ctx: ToolContext, args: ImportRequest) -> dict[str, Any]:
    return {"run_id": batch.start(ctx.steward, args, ctx.principal)}


def _resume_import(ctx: ToolContext, args: RunArgs) -> dict[str, Any]:
    return {"job_id": batch.resume(ctx.steward, args.run_id, ctx.principal)}


def _requeue_event(ctx: ToolContext, args: OffsetArgs) -> dict[str, Any]:
    return live.requeue(ctx.steward, args.offset, ctx.principal)


def _ingest_event(ctx: ToolContext, args: EventArgs) -> dict[str, Any]:
    return live.ingest(ctx.steward, args.event, origin=f"live:{ctx.principal.principal_id}")


def _decide_change_set(ctx: ToolContext, args: ChangeSetArgs) -> dict[str, Any]:
    return review.decide_change_set(
        ctx.steward,
        args.run_id,
        ctx.principal,
        ChangeSetDecision(action=args.action, digest=args.digest),
    )


def _decide_proposal(ctx: ToolContext, args: ProposalDecisionArgs) -> dict[str, Any]:
    return review.decide_proposal(
        ctx.steward,
        args.proposal_id,
        ctx.principal,
        ProposalDecision(action=args.action, digest=args.digest),
    )


def _decide_review(ctx: ToolContext, args: ReviewArgs) -> dict[str, Any]:
    return review.decide_review(
        ctx.steward,
        args.review_id,
        ctx.principal,
        ReviewDecision(resolution=args.resolution, item_id=args.item_id, digest=args.digest),
    )


def _apply_approval(ctx: ToolContext, args: ApplyArgs) -> dict[str, Any]:
    return review.apply_approval(ctx.steward, args.approval_id)


class ToolRegistry:
    def __init__(self, tools: list[Tool]) -> None:
        self._tools = {t.name: t for t in tools}

    def get(self, name: str) -> Tool:
        if name not in self._tools:
            raise InvalidRequest(code="UNKNOWN_TOOL")
        return self._tools[name]

    def for_role(self, role: str, *, read_only: bool | None = None) -> list[Tool]:
        return [
            t
            for t in self._tools.values()
            if role in t.roles and (read_only is None or t.read_only == read_only)
        ]

    def call(self, name: str, ctx: ToolContext, raw_args: dict[str, Any]) -> dict[str, Any]:
        tool = self.get(name)
        if ctx.role not in tool.roles:
            raise AccessDenied(code="TOOL_NOT_ALLOWED_FOR_ROLE")
        try:
            args = tool.args.model_validate(raw_args)
        except ValidationError:
            raise InvalidRequest(code="INVALID_TOOL_ARGUMENTS") from None
        with span(f"tool.{name}", **{"tool.name": name, "tool.role": ctx.role}) as current:
            try:
                return tool.run(ctx, args)
            except InvalidRequest as exc:
                set_attrs(current, **{"error.code": exc.code})
                raise


REGISTRY = ToolRegistry(
    [
        Tool(
            "propose_link",
            "Say that a ledger record is a catalog item.",
            LinkCall,
            ("matcher",),
            True,
            _propose_link,
        ),
        Tool(
            "propose_new_item",
            "Say that a ledger record is a new item.",
            NewItemCall,
            ("matcher",),
            True,
            _propose_new_item,
        ),
        Tool(
            "send_to_review",
            "Hand a ledger record to a person.",
            ReviewCall,
            ("matcher",),
            True,
            _send_to_review,
        ),
        Tool(
            "status",
            "Counts of records, proposals, review items and dead letters.",
            NoArgs,
            READ,
            True,
            _status,
        ),
        Tool(
            "catalog_item",
            "One item of the synthetic catalog.",
            ItemArgs,
            READ,
            True,
            _catalog_item,
        ),
        Tool("run_status", "State of one import run.", RunArgs, READ, True, _run_status),
        Tool("review_queue", "Records waiting for a reviewer.", NoArgs, READ, True, _review_queue),
        Tool(
            "dead_letters", "Events that could not be processed.", NoArgs, READ, True, _dead_letters
        ),
        Tool(
            "get_proposal", "One proposed catalog change.", ProposalArgs, READ, True, _get_proposal
        ),
        Tool(
            "start_import",
            "Start a batch reconciliation of the ledger snapshot.",
            ImportRequest,
            ("operator",),
            False,
            _start_import,
        ),
        Tool(
            "resume_import",
            "Resume a failed import from its last finished page, or queue the executor again for "
            "an approved change set that was not applied.",
            RunArgs,
            ("operator",),
            False,
            _resume_import,
        ),
        Tool(
            "requeue_event",
            "Put a dead letter back in the queue.",
            OffsetArgs,
            ("operator",),
            False,
            _requeue_event,
        ),
        Tool(
            "ingest_event",
            "Accept one ledger update event.",
            EventArgs,
            ("feed", "operator"),
            False,
            _ingest_event,
        ),
        Tool(
            "decide_change_set",
            "Approve or reject the change set of an import.",
            ChangeSetArgs,
            ("reviewer",),
            False,
            _decide_change_set,
        ),
        Tool(
            "decide_proposal",
            "Approve or reject one proposed change.",
            ProposalDecisionArgs,
            ("reviewer",),
            False,
            _decide_proposal,
        ),
        Tool(
            "decide_review",
            "Resolve one record that was sent to review.",
            ReviewArgs,
            ("reviewer",),
            False,
            _decide_review,
        ),
        Tool(
            "apply_approval",
            "Apply the proposals an approval covers.",
            ApplyArgs,
            ("executor",),
            False,
            _apply_approval,
        ),
    ]
)


class MatcherToolAdapter:
    """What a model may call while it decides one record: the three opinion tools."""

    def __init__(
        self, steward: Steward, session: MatchSession, registry: ToolRegistry = REGISTRY
    ) -> None:
        self._ctx = ToolContext(
            steward=steward,
            principal=Principal(principal_id="matcher", roles=["matcher"]),
            role="matcher",
            session=session,
        )
        self._registry = registry

    def names(self) -> list[str]:
        return [t.name for t in self._registry.for_role("matcher")]

    def call(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name not in self.names():
            raise AccessDenied(code="TOOL_NOT_ALLOWED_FOR_ROLE")
        return self._registry.call(name, self._ctx, args)


class CliToolAdapter:
    """The command line. The caller's roles decide what is offered; matcher and executor never are."""

    def __init__(self, ctx: ToolContext, registry: ToolRegistry = REGISTRY) -> None:
        if ctx.role not in ("viewer", "operator", "feed", "reviewer"):
            raise AccessDenied(code="ROLE_NOT_AVAILABLE_ON_THIS_ADAPTER")
        if ctx.role not in ctx.principal.roles:
            raise AccessDenied(code="ROLE_NOT_HELD")
        self._ctx = ctx
        self._registry = registry

    def names(self) -> list[str]:
        return [t.name for t in self._registry.for_role(self._ctx.role)]

    def call(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        return self._registry.call(name, self._ctx, args)
