"""Validation of ledger records and the upgrade from schema version 1 to version 2.

Both paths call ``parse_record`` first. A record that fails here fails the same way every
time, so it is an ``InvalidRecord`` and is never retried. The reason code names what was
wrong without quoting any value of the record.

Unknown fields are refused. A producer that adds a field without a new schema version has
drifted from the contract, and dropping the field silently would hide that.
"""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from .domain import CATEGORIES, SUPPORTED_SCHEMA_VERSIONS, SourceEvent, SourceRecord
from .errors import InvalidRequest

UPGRADER_VERSION = "upgrade-1-to-2/1"

V1_FIELDS = (
    "schema_version",
    "id",
    "rev",
    "tag",
    "title",
    "kind",
    "make_model",
    "serial_no",
    "site",
    "state",
    "remarks",
    "ts",
)
V1_STATES = {"ok": "available", "out": "on_loan", "repair": "in_repair", "scrapped": "retired"}


class InvalidRecord(InvalidRequest):
    """A ledger record or event that does not satisfy the contract."""

    code = "SCHEMA_INVALID"


def schema_version_of(raw: Any) -> int | None:
    if not isinstance(raw, dict):
        return None
    version = raw.get("schema_version")
    return version if isinstance(version, int) and not isinstance(version, bool) else None


def upgrade_v1(raw: dict[str, Any], depot_names: dict[str, str]) -> dict[str, Any]:
    """Version 1 named the depot in words, joined maker and model, and used other state words."""
    unknown = sorted(set(raw) - set(V1_FIELDS))
    if unknown:
        raise InvalidRecord(code="SCHEMA_DRIFT")
    missing = [f for f in ("id", "rev", "title", "kind", "site", "state", "ts") if f not in raw]
    if missing:
        raise InvalidRecord(code="SCHEMA_INVALID")
    by_name = {name.lower(): code for code, name in depot_names.items()}
    depot = by_name.get(str(raw["site"]).strip().lower())
    if depot is None:
        raise InvalidRecord(code="UNKNOWN_DEPOT")
    state = V1_STATES.get(str(raw["state"]))
    if state is None:
        raise InvalidRecord(code="SCHEMA_INVALID")
    maker, _, model = str(raw.get("make_model") or "").strip().partition(" ")
    return {
        "schema_version": 2,
        "source_id": raw["id"],
        "source_version": raw["rev"],
        "asset_tag": raw.get("tag") or None,
        "name": raw["title"],
        "category": raw["kind"],
        "maker": maker,
        "model": model.strip(),
        "serial": raw.get("serial_no") or None,
        "depot": depot,
        "status": state,
        "note": raw.get("remarks") or "",
        "updated_at": raw["ts"],
    }


def parse_record(raw: Any, depot_names: dict[str, str]) -> SourceRecord:
    """Return the record in the current contract or raise ``InvalidRecord`` with a reason code."""
    version = schema_version_of(raw)
    if version is None:
        raise InvalidRecord(code="SCHEMA_INVALID")
    if version not in SUPPORTED_SCHEMA_VERSIONS:
        raise InvalidRecord(code="SCHEMA_UNSUPPORTED")
    body = upgrade_v1(raw, depot_names) if version == 1 else raw
    try:
        record = SourceRecord.model_validate(body)
    except ValidationError as exc:
        kinds = {e["type"] for e in exc.errors()}
        raise InvalidRecord(
            code="SCHEMA_DRIFT" if "extra_forbidden" in kinds else "SCHEMA_INVALID"
        ) from None
    if record.depot not in depot_names:
        raise InvalidRecord(code="UNKNOWN_DEPOT")
    if record.category not in CATEGORIES:
        raise InvalidRecord(code="UNKNOWN_CATEGORY")
    if not record.name.strip():
        raise InvalidRecord(code="SCHEMA_INVALID")
    return record


def parse_event(raw: Any) -> SourceEvent:
    try:
        return SourceEvent.model_validate(raw)
    except ValidationError:
        raise InvalidRecord(code="EVENT_INVALID") from None
