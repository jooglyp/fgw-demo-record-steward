"""The assisted step for ambiguous records.

Code decides which automatic outcome the identifiers leave room for: a link to one item,
or a new item. A model is then asked one question about that outcome and answers with one
tool call: take it, or send the record to a person. The call goes through the tool
registry, which checks that the tool was offered, that the item is one the model was shown
and that every piece of evidence it cites is true of the two records.

In mode ``second`` a decisive first answer is checked by a second, separate call that does
not see the first answer. The two must name the same tool and the same item. Disagreement
sends the record to review; it never decides anything.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from .domain import TASK_SCHEMA_VERSION, LinkCall, NewItemCall, ReviewCall, SourceRecord
from .errors import (
    AccessDenied,
    BudgetExceeded,
    InvalidRequest,
    ModelFailure,
    TransientFailure,
)
from .harness import Limits, RunBudget, load_prompt
from .matching import MAX_CANDIDATES, Comparison, RuleResult, may_be_new, may_link
from .models.base import MeteredModel, ModelAdapter
from .policy import screen_note
from .telemetry import set_attrs, span

SHOWN_RECORD_FIELDS = ("asset_tag", "name", "maker", "model", "serial", "depot", "note")
SHOWN_ITEM_FIELDS = ("asset_tag", "name", "maker", "model", "serial", "depot")
MATCHER_TOOLS: dict[str, tuple[str, type]] = {
    "propose_link": (
        "The ledger record is the same piece of equipment as this catalog item.",
        LinkCall,
    ),
    "propose_new_item": (
        "The ledger record is a piece of equipment the catalog does not hold yet.",
        NewItemCall,
    ),
    "send_to_review": ("A person should decide this record.", ReviewCall),
}


def shown_relation(relation: str) -> str:
    """The model is told ``missing`` without the detail of which side lacks the value."""
    return "missing" if relation.startswith("missing") else relation


@dataclass
class MatchSession:
    """What one ambiguous record's model calls may see and do. Lives for that record only."""

    record: SourceRecord
    question: str  # "link" or "new"
    shown: list[Comparison]
    items: dict[str, dict[str, Any]]
    offered: tuple[str, ...]
    note: str

    def comparison(self, item_id: str) -> Comparison | None:
        return next((c for c in self.shown if c.item_id == item_id), None)

    def task(self, *, reverse: bool = False) -> dict[str, Any]:
        record = self.record.model_dump()
        shown = self.shown[::-1] if reverse and self.question == "link" else self.shown
        return {
            "task": TASK_SCHEMA_VERSION,
            "question": self.question,
            "ledger_record": {
                **{k: record[k] for k in SHOWN_RECORD_FIELDS if k != "note"},
                "note": self.note,
            },
            "catalog_items": [
                {
                    "item_id": c.item_id,
                    **{k: self.items[c.item_id][k] for k in SHOWN_ITEM_FIELDS},
                    "compared": {k: shown_relation(v) for k, v in c.relations.items()},
                }
                for c in shown
            ],
            "tools_offered": list(self.offered),
        }


def tool_specs(offered: tuple[str, ...]) -> list[dict[str, Any]]:
    return [
        {
            "name": name,
            "description": MATCHER_TOOLS[name][0],
            "input_schema": MATCHER_TOOLS[name][1].model_json_schema(),
        }
        for name in offered
    ]


def open_session(
    record: SourceRecord, rule: RuleResult, items: dict[str, dict[str, Any]], limits: Limits
) -> tuple[MatchSession | None, list[dict[str, Any]], list[str]]:
    """Choose what a model would be shown. Returns (session, selection record, reason codes).

    No session means no model call: the reason codes say why the record goes to review.
    """
    selection: list[dict[str, Any]] = [
        {"kind": "field", "id": name, "included": True, "reason": "IDENTITY_FIELD"}
        for name in SHOWN_RECORD_FIELDS
    ]
    selection += [
        {
            "kind": "field",
            "id": "category",
            "included": False,
            "reason": "SAME_FOR_EVERY_CANDIDATE",
        },
        {"kind": "field", "id": "status", "included": False, "reason": "NOT_AN_IDENTITY_FIELD"},
        {"kind": "field", "id": "updated_at", "included": False, "reason": "NOT_AN_IDENTITY_FIELD"},
        {"kind": "field", "id": "source_id", "included": False, "reason": "NOT_NEEDED_TO_DECIDE"},
        {
            "kind": "field",
            "id": "source_version",
            "included": False,
            "reason": "NOT_NEEDED_TO_DECIDE",
        },
        {
            "kind": "field",
            "id": "schema_version",
            "included": False,
            "reason": "NOT_NEEDED_TO_DECIDE",
        },
    ]
    linkable = [c for c in rule.candidates if may_link(c)]
    if linkable:
        question, shown = "link", linkable[:MAX_CANDIDATES]
    elif may_be_new(rule.candidates):
        question, shown = "new", rule.candidates[:MAX_CANDIDATES]
    else:
        question, shown = "", []
    shown_ids = {c.item_id for c in shown}
    for position, c in enumerate(rule.candidates):
        if c.item_id in shown_ids:
            reason = "IDENTIFIERS_ALLOW_A_LINK" if question == "link" else "CLOSEST_SIMILAR_ITEM"
        elif question == "link":
            reason = "IDENTIFIERS_RULE_OUT_A_LINK"
        elif position >= MAX_CANDIDATES:
            reason = "BEYOND_CANDIDATE_LIMIT"
        else:
            reason = "NO_AUTOMATIC_OUTCOME_ALLOWED"
        selection.append(
            {
                "kind": "candidate",
                "id": c.item_id,
                "included": c.item_id in shown_ids,
                "reason": reason,
            }
        )
    if not question:
        return None, selection, ["NO_AUTOMATIC_OUTCOME_ALLOWED"]
    screening = screen_note(record.note)
    if not screening.allowed:
        return None, selection, ["NOTE_SUSPECT", *screening.codes]
    note = record.note[: limits.max_note_chars]
    if len(note) < len(record.note):
        selection.append(
            {"kind": "field", "id": "note", "included": True, "reason": "TRUNCATED_TO_BUDGET"}
        )
    offered = ("propose_link" if question == "link" else "propose_new_item", "send_to_review")
    session = MatchSession(record, question, shown, items, offered, note)
    while len(json.dumps(session.task())) > limits.max_context_chars and len(session.shown) > 1:
        dropped = session.shown.pop()
        selection.append(
            {
                "kind": "candidate",
                "id": dropped.item_id,
                "included": False,
                "reason": "OVER_CONTEXT_BUDGET",
            }
        )
    if len(json.dumps(session.task())) > limits.max_context_chars:
        return None, selection, ["CONTEXT_OVER_BUDGET"]
    return session, selection, []


@dataclass
class Opinion:
    role: str
    tool: str | None = None
    item_id: str | None = None
    accepted: bool = False
    codes: list[str] = field(default_factory=list)
    attempts: int = 0
    evidence: list[dict[str, str]] = field(default_factory=list)

    @property
    def decisive(self) -> bool:
        return self.accepted and self.tool in ("propose_link", "propose_new_item")

    def summary(self) -> dict[str, Any]:
        """What is kept of an opinion: names, ids and codes. No text a model wrote."""
        return {
            "role": self.role,
            "tool": self.tool if self.tool in MATCHER_TOOLS else None,
            "item_id": self.item_id if self.accepted else None,
            "accepted": self.accepted,
            "codes": self.codes,
            "attempts": self.attempts,
            "evidence": self.evidence if self.accepted else [],
        }


def ask(
    model: ModelAdapter,
    session: MatchSession,
    *,
    role: str,
    prompt: str,
    budget: RunBudget,
    call_tool: Any,
) -> Opinion:
    """One opinion: a model call, and the registry's check of the tool call it returns.

    A reply without a tool call is retried once. A tool call the registry refuses is not:
    the same prompt would produce it again, and the refusal code is the answer.
    """
    limits = budget.limits
    metered = MeteredModel(model, budget)
    opinion = Opinion(role=role)
    task = json.dumps(session.task(reverse=role == "second"), indent=1)
    specs = tool_specs(session.offered)
    for _ in range(1 + limits.max_output_retries):
        opinion.attempts += 1
        turn = None
        for transient in range(1 + limits.max_transient_retries):
            try:
                turn = metered.chat(
                    role=role,
                    system=load_prompt(prompt),
                    messages=[{"role": "user", "content": task}],
                    tools=specs,
                    max_tokens=220,
                )
                break
            except TransientFailure:
                if transient == limits.max_transient_retries:
                    raise
        assert turn is not None
        if not turn.tool_calls:
            opinion.codes = ["NO_TOOL_CALL"]
            continue
        call = turn.tool_calls[0]
        opinion.tool = call.name
        try:
            result = call_tool(call.name, call.arguments)
        except (InvalidRequest, AccessDenied) as exc:
            opinion.codes = [exc.code]
            return opinion
        opinion.accepted = True
        opinion.codes = []
        opinion.item_id = result.get("item_id")
        opinion.evidence = result.get("evidence", [])
        return opinion
    opinion.codes = ["MODEL_OUTPUT_MALFORMED"]
    return opinion


@dataclass
class AssistResult:
    outcome: str
    method: str
    item_id: str | None
    reasons: list[str]
    opinions: list[dict[str, Any]]


def decide_ambiguous(
    session: MatchSession,
    *,
    mode: str,
    model: ModelAdapter,
    second_model: ModelAdapter,
    prompts: tuple[str, str],
    budget: RunBudget,
    call_tool: Any,
) -> AssistResult:
    """Take one or two opinions on an open session and turn them into an outcome."""
    opinions: list[Opinion] = []

    def review(*reasons: str) -> AssistResult:
        return AssistResult(
            "needs_review", "none", None, list(reasons), [o.summary() for o in opinions]
        )

    with span(
        "assist.decide", **{"assist.mode": mode, "assist.question": session.question}
    ) as current:
        try:
            budget.step()
            first = ask(
                model, session, role="match", prompt=prompts[0], budget=budget, call_tool=call_tool
            )
            opinions.append(first)
            if not first.decisive:
                reason = "MODEL_ABSTAINED" if first.accepted else "CALL_REFUSED"
                return review(reason, *first.codes)
            if mode == "second":
                budget.step()
                second = ask(
                    second_model,
                    session,
                    role="second",
                    prompt=prompts[1],
                    budget=budget,
                    call_tool=call_tool,
                )
                opinions.append(second)
                if (second.tool, second.item_id) != (
                    first.tool,
                    first.item_id,
                ) or not second.decisive:
                    return review("OPINIONS_DISAGREE", *second.codes)
        except BudgetExceeded as exc:
            return review("BUDGET_EXCEEDED", exc.code)
        except (TransientFailure, ModelFailure) as exc:
            # Out of retries, or a failure that a retry will not mend. Either way the
            # record goes to a person and the event or import carries on.
            return review("MODEL_FAILED", exc.code)
        finally:
            set_attrs(current, **{"assist.opinions": len(opinions)})
    outcome = "linked" if first.tool == "propose_link" else "new"
    return AssistResult(
        outcome,
        "assisted",
        first.item_id if outcome == "linked" else None,
        ["FIRST_AND_SECOND_OPINION_AGREE" if mode == "second" else "SINGLE_OPINION"],
        [o.summary() for o in opinions],
    )
