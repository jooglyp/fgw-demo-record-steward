from __future__ import annotations

from typing import Any

import pytest

from record_steward.contract import InvalidRecord, parse_event, parse_record
from record_steward.domain import CONTRACT_VERSION, SourceRecord

DEPOTS = {"ASH": "Ashby Wharf", "FEN": "Fenner Yard", "LOW": "Lowmarket Hall", "TRN": "Tern Hill"}
SECRET = "VALUE-THAT-MUST-NOT-BE-QUOTED"


def v2(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "schema_version": 2,
        "source_id": "led-ash-00001",
        "source_version": 3,
        "asset_tag": "QM-10001",
        "name": "Cordless drill 18V",
        "category": "power_tools",
        "maker": "Tunwick",
        "model": "CD-08",
        "serial": "TW24-000101",
        "depot": "ASH",
        "status": "in_repair",
        "note": "Chuck replaced.",
        "updated_at": "2031-09-14T20:00:00+00:00",
    }
    base.update(over)
    return base


def v1(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "schema_version": 1,
        "id": "led-ash-00001",
        "rev": 3,
        "tag": "QM-10001",
        "title": "Cordless drill 18V",
        "kind": "power_tools",
        "make_model": "Tunwick CD-08",
        "serial_no": "TW24-000101",
        "site": "ashby wharf ",
        "state": "repair",
        "remarks": "Chuck replaced.",
        "ts": "2031-09-14T20:00:00+00:00",
    }
    base.update(over)
    return base


def test_the_current_contract_is_version_2() -> None:
    assert CONTRACT_VERSION == "source-record/2"
    assert isinstance(parse_record(v2(), DEPOTS), SourceRecord)


def test_a_version_1_record_upgrades_to_the_same_record_as_its_version_2_form() -> None:
    assert parse_record(v1(), DEPOTS) == parse_record(v2(), DEPOTS)


@pytest.mark.parametrize(
    ("state", "status"),
    [("ok", "available"), ("out", "on_loan"), ("repair", "in_repair"), ("scrapped", "retired")],
)
def test_version_1_state_words_map_to_statuses(state: str, status: str) -> None:
    assert parse_record(v1(state=state), DEPOTS).status == status


def test_version_1_empty_values_become_absent() -> None:
    record = parse_record(v1(tag="", serial_no=None, remarks=None, make_model="Tunwick"), DEPOTS)
    assert (record.asset_tag, record.serial, record.note) == (None, None, "")
    assert (record.maker, record.model) == ("Tunwick", "")


@pytest.mark.parametrize(
    ("raw", "code"),
    [
        ("not a record", "SCHEMA_INVALID"),
        (["a", "list"], "SCHEMA_INVALID"),
        ({}, "SCHEMA_INVALID"),
        (v2(schema_version=True), "SCHEMA_INVALID"),
        (v2(schema_version="2"), "SCHEMA_INVALID"),
        (v2(schema_version=3), "SCHEMA_UNSUPPORTED"),
        (v2(schema_version=0), "SCHEMA_UNSUPPORTED"),
        (v2(shelf=SECRET), "SCHEMA_DRIFT"),
        (v1(shelf=SECRET), "SCHEMA_DRIFT"),
        (v1(source_id="led-ash-00001"), "SCHEMA_DRIFT"),
        ({k: v for k, v in v2().items() if k != "status"}, "SCHEMA_INVALID"),
        ({k: v for k, v in v1().items() if k != "site"}, "SCHEMA_INVALID"),
        (v2(source_id="ASH/1"), "SCHEMA_INVALID"),
        (v2(source_version=0), "SCHEMA_INVALID"),
        (v2(status=SECRET), "SCHEMA_INVALID"),
        (v1(state=SECRET), "SCHEMA_INVALID"),
        (v2(name="   "), "SCHEMA_INVALID"),
        (v2(note="x" * 241), "SCHEMA_INVALID"),
        (v2(updated_at="yesterday"), "SCHEMA_INVALID"),
        (v2(depot="ZZZ"), "UNKNOWN_DEPOT"),
        (v1(site=SECRET), "UNKNOWN_DEPOT"),
        (v2(category=SECRET), "UNKNOWN_CATEGORY"),
    ],
)
def test_a_record_outside_the_contract_is_refused_with_a_code_and_no_value(
    raw: Any, code: str
) -> None:
    with pytest.raises(InvalidRecord) as refused:
        parse_record(raw, DEPOTS)
    assert refused.value.code == code
    assert SECRET not in str(refused.value) and SECRET not in repr(refused.value)
    assert refused.value.__cause__ is None, "the validation error with its values is dropped"


@pytest.mark.parametrize(
    "raw",
    [
        {},
        {"event_id": "evt-abc123", "event_type": "record.deleted", "record": {}},
        {"event_id": "1", "event_type": "record.upserted", "record": {}},
        {
            "event_id": "evt-abc123",
            "event_type": "record.upserted",
            "occurred_at": "2031-09-15T02:00:00+00:00",
            "record": {},
            "extra": SECRET,
        },
    ],
)
def test_an_event_outside_the_contract_is_refused(raw: Any) -> None:
    with pytest.raises(InvalidRecord) as refused:
        parse_event(raw)
    assert refused.value.code == "EVENT_INVALID"
    assert SECRET not in str(refused.value)


@pytest.mark.parametrize("field", ["name", "asset_tag", "serial", "maker", "model", "note"])
@pytest.mark.parametrize("char", ["\x00", "\n", "\x1b", "\x85"])
def test_a_control_character_in_a_text_field_is_refused(field: str, char: str) -> None:
    raw = {
        "schema_version": 2,
        "source_id": "led-ash-00001",
        "source_version": 1,
        "asset_tag": "QM-10001",
        "name": "Bench vice",
        "category": "hand_tools",
        "maker": "Pellam",
        "model": "BV-100",
        "serial": "PL-000123",
        "depot": "ASH",
        "status": "available",
        "note": "",
        "updated_at": "2031-09-15T02:00:00+00:00",
    }
    depots = {"ASH": "Ashby Wharf"}
    assert parse_record(raw, depots).name == "Bench vice"
    with pytest.raises(InvalidRecord) as refused:
        parse_record({**raw, field: f"Bench{char}vice"}, depots)
    assert refused.value.code == "SCHEMA_INVALID"


def test_a_call_may_cite_each_compared_field_once() -> None:
    """A model that lists every field is wordy, not wrong. Each pair is still checked."""
    from pydantic import ValidationError

    from record_steward.domain import LinkCall, NewItemCall

    fields = ("asset_tag", "serial", "maker", "model", "name", "depot", "note")
    seven = [{"field": f, "relation": "equal"} for f in fields]
    assert len(LinkCall(item_id="itm-0001", evidence=seven).evidence) == 7
    assert len(NewItemCall(evidence=seven[:2]).evidence) == 2
    for bad in (
        [],
        [seven[0], seven[0]],
        [*seven, {"field": "serial", "relation": "near"}],
        [{"field": "colour", "relation": "equal"}],
        [{"field": "serial", "relation": "similar"}],
    ):
        with pytest.raises(ValidationError):
            LinkCall(item_id="itm-0001", evidence=bad)
        with pytest.raises(ValidationError):
            NewItemCall(evidence=bad)
