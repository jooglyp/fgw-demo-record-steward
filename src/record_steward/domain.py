"""Typed contracts shared by the batch import, the live event path, the tools and the review screen.

Everything here describes an invented equipment-lending cooperative. The catalog holds
pieces of equipment; the depot ledger is the external system whose records are reconciled
against it. No record describes a person.
"""

from __future__ import annotations

import hashlib
import json
import unicodedata
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator

CONTRACT_VERSION = "source-record/2"
SUPPORTED_SCHEMA_VERSIONS = (1, 2)
TASK_SCHEMA_VERSION = "match-task/1"
CALL_CONTRACT_VERSION = "match-call/1"

CATEGORIES = (
    "power_tools",
    "hand_tools",
    "garden",
    "access",
    "cleaning",
    "lifting",
    "measuring",
    "lighting",
)
STATUSES = ("available", "on_loan", "in_repair", "retired")
Status = Literal["available", "on_loan", "in_repair", "retired"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Principal(Strict):
    principal_id: str
    roles: list[str]


# -- catalog (the sandbox the steward may change, through approved proposals only) ------------
class CatalogItem(Strict):
    item_id: str = Field(min_length=4, max_length=40)
    asset_tag: str | None = Field(default=None, max_length=20)
    name: str = Field(min_length=1, max_length=80)
    category: str
    maker: str = Field(default="", max_length=40)
    model: str = Field(default="", max_length=40)
    serial: str | None = Field(default=None, max_length=40)
    depot: str
    status: Status = "available"
    version: int = Field(default=1, ge=1)


# -- depot ledger records ---------------------------------------------------------------------
class SourceRecord(Strict):
    """One ledger record in the current contract (schema version 2).

    ``source_version`` grows by one with every change the ledger makes to the record. Both
    paths keep the highest version they have seen, so the order of arrival does not matter.
    """

    schema_version: Literal[2] = 2
    source_id: str = Field(pattern=r"^led-[a-z]{3}-\d{5}$")
    source_version: int = Field(ge=1, le=100000)
    asset_tag: str | None = Field(default=None, max_length=20)
    name: str = Field(min_length=1, max_length=80)
    category: str
    maker: str = Field(default="", max_length=40)
    model: str = Field(default="", max_length=40)
    serial: str | None = Field(default=None, max_length=40)
    depot: str
    status: Status
    note: str = Field(default="", max_length=240)
    updated_at: str = Field(min_length=10, max_length=40)

    @field_validator(
        "asset_tag", "name", "category", "maker", "model", "serial", "depot", "note", "updated_at"
    )
    @classmethod
    def _no_control_characters(cls, value: str | None) -> str | None:
        """A NUL, a line break or another control character is not part of a tag, a name or
        a note. A database may refuse to store one, and a screen may not show it."""
        if value is not None and any(unicodedata.category(ch) == "Cc" for ch in value):
            raise ValueError("control character in a text field")
        return value


class SourceEvent(Strict):
    """Envelope of one live update. ``record`` is in the shape of its own schema version."""

    event_id: str = Field(pattern=r"^evt-[a-z0-9]{6,24}$")
    event_type: Literal["record.upserted"]
    occurred_at: str = Field(min_length=10, max_length=40)
    record: dict[str, Any]


class Page(Strict):
    """One page of the ledger's snapshot export."""

    records: list[dict[str, Any]]
    next_cursor: str | None


# -- matching ---------------------------------------------------------------------------------
Outcome = Literal["linked", "new", "needs_review"]
# How a decision was reached. Only ``review`` involves a person.
Method = Literal["known_link", "exact", "no_candidate", "rule_conflict", "assisted", "none"]
# Relations a model may cite. Code computes finer ones and folds the three kinds of missing.
Relation = Literal["equal", "near", "differs", "missing", "mentions"]


class Evidence(Strict):
    """One claim a model makes about a record pair. Code checks it before it counts."""

    field: Literal["asset_tag", "serial", "maker", "model", "name", "depot", "note"]
    relation: Relation


def _one_pair_per_field(pairs: list[Evidence]) -> list[Evidence]:
    if len({pair.field for pair in pairs}) != len(pairs):
        raise ValueError("a field is cited more than once")
    return pairs


# At most one pair for each of the seven compared fields. A model that lists every field is
# wordy, not wrong: each pair is still checked against the computed relation.
EvidenceList = Annotated[
    list[Evidence], Field(min_length=1, max_length=7), AfterValidator(_one_pair_per_field)
]


class LinkCall(Strict):
    item_id: str = Field(min_length=4, max_length=40)
    evidence: EvidenceList


class NewItemCall(Strict):
    evidence: EvidenceList


class ReviewCall(Strict):
    reason: Literal["not_enough_information", "identifiers_disagree", "note_unclear"]


class Decision(Strict):
    """What the steward decided for one version of one ledger record."""

    source_id: str
    source_version: int
    outcome: Outcome
    method: Method
    item_id: str | None = None
    reasons: list[str] = Field(default_factory=list)
    candidates: list[str] = Field(default_factory=list)
    # Per-opinion summary: tool name, item id, validity and reason codes. No record text.
    opinions: list[dict[str, Any]] = Field(default_factory=list)
    usage: dict[str, Any] = Field(default_factory=dict)
    selection: list[dict[str, Any]] = Field(default_factory=list)
    # What decided: the versions of the contract and the rules, and for a record that went
    # to a model the prompt ids with their hashes and the model ids.
    versions: dict[str, Any] = Field(default_factory=dict)


class Proposal(Strict):
    """A proposed change to the catalog. It changes nothing until a reviewer approves it."""

    proposal_id: str
    source_id: str
    source_version: int
    kind: Literal["create", "update", "none"]
    item_id: str
    base_version: int  # catalog version the change was computed against; 0 for a create
    changes: dict[str, list[Any]]  # field -> [before, after]
    notes: list[str] = Field(default_factory=list)

    @property
    def digest(self) -> str:
        return proposal_digest(self)


def proposal_digest(p: Proposal) -> str:
    body = json.dumps(
        [p.source_id, p.source_version, p.kind, p.item_id, p.base_version, p.changes],
        sort_keys=True,
    )
    return hashlib.sha256(body.encode()).hexdigest()[:16]


def change_set_digest(digests: list[str]) -> str:
    """Digest of a batch run's change set: the sorted digests of its proposals."""
    return hashlib.sha256("\n".join(sorted(digests)).encode()).hexdigest()[:16]


def item_id_for(source_id: str) -> str:
    """The id a new item gets. It depends only on the ledger id, so a repeat creates nothing new."""
    return "itm-" + hashlib.sha256(source_id.encode()).hexdigest()[:10]


# -- requests ---------------------------------------------------------------------------------
class ImportRequest(Strict):
    """Start of a batch reconciliation. ``mode`` picks how ambiguous records are decided."""

    mode: Literal["rules", "single", "second"] | None = None
    page_size: int = Field(default=25, ge=1, le=200)


class ChangeSetDecision(Strict):
    action: Literal["approve", "reject"]
    digest: str = Field(min_length=8, max_length=40)


class ReviewDecision(Strict):
    """A reviewer's answer for one record sent to review.

    ``digest`` is the digest of the proposal the reviewer was shown for that answer. The
    service computes the proposal again and refuses when it differs.
    """

    resolution: Literal["link", "new", "dismiss"]
    item_id: str | None = Field(default=None, max_length=40)
    digest: str | None = Field(default=None, max_length=40)


class ProposalDecision(Strict):
    action: Literal["approve", "reject"]
    digest: str = Field(min_length=8, max_length=40)
