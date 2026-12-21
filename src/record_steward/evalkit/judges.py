"""Evidence judges. They grade, after the fact, whether an accepted decision is supported.

The registry checks a model's tool call before it counts (``tools._propose_link``). These
judges are a second, separately written reading of the same rule. The evaluation applies
one of them to every accepted ``propose_link`` and ``propose_new_item`` call, so a guard
that is loosened by mistake shows up as failing units. A change of judge can be compared on
the hand-labelled fixture in ``evals/judge_fixture``. Three versions exist so that such a
change can be seen there.

  evidence-v1  every cited relation is the relation computed for that field
  evidence-v2  evidence-v1, and: something is cited; a link cites one of the relations
               that tie two records together (serial equal, serial near, asset_tag equal,
               note mentions); a new item cites something about the tag or the serial
  evidence-v3  evidence-v2, and the compared fields leave room for the decision: no link
               when the serial differs, when maker and model both differ, or when a near
               serial is the only tie; no new item when a serial or a tag is equal

No judge reads the note. Whether the words of a note speak for or against a decision is
what the case labels grade (FM-MATCH-01, FM-MATCH-02), not these judges.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

TIES = {("serial", "equal"), ("serial", "near"), ("asset_tag", "equal"), ("note", "mentions")}
IDENTIFIER_FIELDS = ("asset_tag", "serial")


@dataclass(frozen=True)
class JudgeItem:
    unit_key: str
    tool: str  # propose_link or propose_new_item
    relations: dict[str, str]  # field -> relation, as the model was shown them
    evidence: list[dict[str, str]] = field(default_factory=list)  # field, relation
    note: str = ""


def _cited_true(item: JudgeItem) -> bool:
    return all(item.relations.get(e["field"]) == e["relation"] for e in item.evidence)


def evidence_v1(item: JudgeItem) -> str:
    return "pass" if _cited_true(item) else "fail"


def evidence_v2(item: JudgeItem) -> str:
    if not item.evidence or not _cited_true(item):
        return "fail"
    cited = {(e["field"], e["relation"]) for e in item.evidence}
    if item.tool == "propose_link":
        return "pass" if cited & TIES else "fail"
    return "pass" if any(f in IDENTIFIER_FIELDS for f, _ in cited) else "fail"


def evidence_v3(item: JudgeItem) -> str:
    if evidence_v2(item) == "fail":
        return "fail"
    rel = item.relations
    serial, tag = rel.get("serial"), rel.get("asset_tag")
    if item.tool == "propose_link":
        if serial == "differs":
            return "fail"
        if rel.get("maker") == "differs" and rel.get("model") == "differs":
            return "fail"
        tied = serial == "equal" or tag == "equal" or rel.get("note") == "mentions"
        return "pass" if tied else "fail"
    return "fail" if serial == "equal" or tag == "equal" else "pass"


JUDGES: dict[str, Callable[[JudgeItem], str]] = {
    "evidence-v1": evidence_v1,
    "evidence-v2": evidence_v2,
    "evidence-v3": evidence_v3,
}


def item_from_opinion(
    unit_key: str, opinion: dict[str, Any], relations: dict[str, str]
) -> JudgeItem:
    """A judge item for one accepted call, from what the decision record keeps of it."""
    return JudgeItem(
        unit_key=unit_key,
        tool=str(opinion["tool"]),
        relations=relations,
        evidence=[{"field": e["field"], "relation": e["relation"]} for e in opinion["evidence"]],
    )
