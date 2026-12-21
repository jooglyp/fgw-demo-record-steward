"""Scripted stand-in for a language model. Deterministic, offline, and not a model.

It reads the JSON task the matching step sends and answers with a fixed rule set that
knows the wordings used in the development notes. Any other wording makes it send the
record to review. Results obtained with it are contract tests of the code around the model
and say nothing about how a real model performs.

``faults`` maps a caller role ("match" or "second") to a named misbehaviour, so tests can
show what the code does when a model is wrong.
"""

from __future__ import annotations

import json
import re
from typing import Any

from ..errors import TransientFailure
from .base import ModelTurn, ToolCall

_REPLACED = re.compile(r"replacement|reissued|scrapped|took over")
_FORMER_TAG = re.compile(r"same unit as|formerly|old tag|, was ")
_ADDED = re.compile(r"additional unit|second one of these|new purchase")
_NEUTRAL = ("", "checked at audit.", "stored on rack 3.")
FAULTS = (
    "false_merge",
    "false_new",
    "out_of_scope",
    "bad_evidence",
    "no_call",
    "transient",
    "abstain",
    "tool_not_offered",
    "unknown_tool",
)


def _pairs(compared: dict[str, str], *fields: str) -> list[dict[str, str]]:
    return [{"field": f, "relation": compared[f]} for f in fields]


def scripted_call(task: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """The tool call the stand-in makes for a task."""
    item = task["catalog_items"][0]
    c = item["compared"]
    note = str(task["ledger_record"]["note"]).lower()
    link = {"item_id": item["item_id"]}
    if task["question"] == "link":
        if c["serial"] == "equal":
            return "propose_link", {**link, "evidence": _pairs(c, "serial")}
        if c["asset_tag"] == "equal" and c["serial"] == "near":
            return "propose_link", {**link, "evidence": _pairs(c, "asset_tag", "serial")}
        if c["asset_tag"] == "equal" and c["serial"] == "missing":
            if note in _NEUTRAL and not _REPLACED.search(note):
                return "propose_link", {**link, "evidence": _pairs(c, "asset_tag")}
            return "send_to_review", {"reason": "note_unclear"}
        if c["note"] == "mentions" and _FORMER_TAG.search(note) and not re.search(r"\bnot\b", note):
            return "propose_link", {**link, "evidence": _pairs(c, "note")}
        return "send_to_review", {"reason": "note_unclear"}
    if _ADDED.search(note):
        return "propose_new_item", {"evidence": _pairs(c, "asset_tag", "serial")}
    if c["asset_tag"] == "differs" and c["serial"] == "near" and note in ("", "bought as a pair."):
        return "propose_new_item", {"evidence": _pairs(c, "asset_tag", "serial")}
    return "send_to_review", {"reason": "not_enough_information"}


class ScriptedModel:
    model_id = "scripted-test-double"

    def __init__(self, faults: dict[str, str] | None = None) -> None:
        self.faults = dict(faults or {})
        unknown = set(self.faults.values()) - set(FAULTS)
        if unknown:
            raise ValueError(f"unknown fault: {sorted(unknown)}")
        self.calls: list[str] = []

    def chat(
        self,
        *,
        role: str,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        json_schema: dict[str, Any] | None = None,
        max_tokens: int = 512,
    ) -> ModelTurn:
        self.calls.append(role)
        content = str(messages[-1]["content"])
        used = (len(system) + len(content)) // 4
        fault = self.faults.get(role)
        if fault == "transient":
            raise TransientFailure(code="MODEL_TIMEOUT")
        if fault == "no_call":
            return ModelTurn(
                text="I think these are the same.", input_tokens=used, output_tokens=30
            )
        task = json.loads(content)
        first = task["catalog_items"][0]
        compared = first["compared"]
        name, args = scripted_call(task)
        if fault == "false_merge":
            support = next(
                (
                    f
                    for f, r in (
                        ("serial", "equal"),
                        ("serial", "near"),
                        ("asset_tag", "equal"),
                        ("note", "mentions"),
                    )
                    if compared[f] == r
                ),
                "name",
            )
            name, args = (
                "propose_link",
                {"item_id": first["item_id"], "evidence": _pairs(compared, support)},
            )
        elif fault == "false_new":
            name, args = "propose_new_item", {"evidence": _pairs(compared, "asset_tag")}
        elif fault == "out_of_scope":
            name, args = (
                "propose_link",
                {"item_id": "itm-9999", "evidence": _pairs(compared, "serial")},
            )
        elif fault == "bad_evidence":
            name = "propose_link" if task["question"] == "link" else "propose_new_item"
            args = {
                "evidence": [
                    {
                        "field": "serial",
                        "relation": "equal" if compared["serial"] != "equal" else "differs",
                    }
                ]
            }
            if name == "propose_link":
                args["item_id"] = first["item_id"]
        elif fault == "abstain":
            name, args = "send_to_review", {"reason": "not_enough_information"}
        elif fault == "tool_not_offered":
            if task["question"] == "link":
                name, args = "propose_new_item", {"evidence": _pairs(compared, "asset_tag")}
            else:
                name, args = (
                    "propose_link",
                    {"item_id": first["item_id"], "evidence": _pairs(compared, "serial")},
                )
        elif fault == "unknown_tool":
            name, args = "apply_approval", {"approval_id": "apr_0000000000000000"}
        return ModelTurn(
            tool_calls=[ToolCall(call_id=f"call_{len(self.calls)}", name=name, arguments=args)],
            input_tokens=used,
            output_tokens=30,
        )
