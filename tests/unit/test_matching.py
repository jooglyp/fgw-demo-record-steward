from __future__ import annotations

from itertools import product
from typing import Any

import pytest

from record_steward.domain import CatalogItem, SourceRecord, item_id_for, proposal_digest
from record_steward.matching import (
    MAX_CANDIDATES,
    CatalogIndex,
    Comparison,
    compare,
    decide_by_rules,
    may_be_new,
    may_link,
    name_similarity,
    norm_id,
    one_edit_apart,
    propose,
    relate_ids,
    tags_in,
)


def item(n: int, **over: Any) -> CatalogItem:
    base: dict[str, Any] = {
        "item_id": f"itm-9{n:03d}",
        "asset_tag": f"QM-5000{n}",
        "name": "Cordless drill 18V",
        "category": "power_tools",
        "maker": "Tunwick",
        "model": "CD-08",
        "serial": f"TW24-00010{n}",
        "depot": "ASH",
        "status": "available",
        "version": 1,
    }
    base.update(over)
    return CatalogItem.model_validate(base)


def record(**over: Any) -> SourceRecord:
    base: dict[str, Any] = {
        "schema_version": 2,
        "source_id": "led-ash-00001",
        "source_version": 1,
        "asset_tag": "QM-50001",
        "name": "Cordless drill 18V",
        "category": "power_tools",
        "maker": "Tunwick",
        "model": "CD-08",
        "serial": "TW24-000101",
        "depot": "ASH",
        "status": "available",
        "note": "",
        "updated_at": "2031-09-14T20:00:00+00:00",
    }
    base.update(over)
    return SourceRecord.model_validate(base)


# -- comparisons --------------------------------------------------------------------------------
def test_identifiers_compare_without_case_spaces_or_punctuation() -> None:
    assert norm_id(" qm-10 001 ") == "QM10001"
    assert relate_ids("tw24 000101", "TW24-000101", allow_near=True) == "equal"
    assert norm_id(None) == ""


@pytest.mark.parametrize(
    ("a", "b", "expected"),
    [
        ("TW24000101", "TW24000107", True),  # one character replaced
        ("TW24000101", "TW2400010", True),  # one dropped
        ("TW24000101", "TW240001011", True),  # one added
        ("TW24000101", "TW24000110", True),  # two neighbours swapped
        ("TW24000101", "TW24000101", False),  # the same
        ("TW24000101", "TW24000277", False),  # two replaced
        ("TW24000101", "TW240001", False),  # two dropped
        ("TW24000101", "TW24100001", False),  # swapped across a gap
    ],
)
def test_one_edit_apart(a: str, b: str, expected: bool) -> None:
    assert one_edit_apart(a, b) is expected
    assert one_edit_apart(b, a) is expected


@pytest.mark.parametrize(
    ("source", "catalog", "near", "expected"),
    [
        (None, None, True, "missing_both"),
        ("", "TW24-000101", True, "missing_source"),
        ("TW24-000101", None, True, "missing_catalog"),
        ("TW24-000101", "TW24-000107", True, "near"),
        ("TW24-000101", "TW24-000107", False, "differs"),
        ("A12", "A13", True, "differs"),  # too short for one character to mean a slip
        ("TW24-000101", "KS26-003858", True, "differs"),
    ],
)
def test_relate_ids(source: str | None, catalog: str | None, near: bool, expected: str) -> None:
    assert relate_ids(source, catalog, allow_near=near) == expected


def test_tags_named_in_a_note_are_found_in_any_spelling() -> None:
    assert tags_in("Was qm 10005, then QM-10006; see QM10007.") == {"QM10005", "QM10006", "QM10007"}
    assert tags_in("Stored on rack 3, bay 12.") == set()


def test_name_similarity_is_word_overlap() -> None:
    assert name_similarity("Cordless drill 18V", "cordless DRILL 18v") == 1.0
    assert name_similarity("Cordless drill 18V", "Drill, cordless") == pytest.approx(2 / 3)
    assert name_similarity("Cordless drill", "") == 0.0


def test_a_comparison_names_the_relation_of_every_compared_field() -> None:
    c = compare(record(serial="TW24-000107", depot="LOW", note="Old tag QM-50001."), item(1))
    assert c.relations == {
        "asset_tag": "equal",
        "serial": "near",
        "maker": "equal",
        "model": "equal",
        "depot": "differs",
        "name": "equal",
        "note": "mentions",
    }


# -- guards -------------------------------------------------------------------------------------
SERIAL = ("equal", "near", "differs", "missing_source", "missing_catalog", "missing_both")
TAG = ("equal", "differs", "missing_source", "missing_catalog", "missing_both")
NOTE = ("mentions", "differs", "missing_source")
# Written out by hand, not derived from the code: the combinations that allow a link.
LINK_ALLOWED = (
    {("equal", tag, note) for tag in TAG for note in NOTE}
    | {(serial, "equal", note) for serial in SERIAL if serial != "differs" for note in NOTE}
    | {(serial, tag, "mentions") for serial in SERIAL if serial != "differs" for tag in TAG}
)


def _comparison(serial: str, tag: str, note: str, item_id: str = "itm-9001") -> Comparison:
    relations = {
        "serial": serial,
        "asset_tag": tag,
        "note": note,
        "maker": "equal",
        "model": "equal",
        "name": "equal",
        "depot": "equal",
    }
    return Comparison(item_id, relations, 0.0)


@pytest.mark.parametrize(("serial", "tag", "note"), list(product(SERIAL, TAG, NOTE)))
def test_may_link_truth_table(serial: str, tag: str, note: str) -> None:
    assert may_link(_comparison(serial, tag, note)) is ((serial, tag, note) in LINK_ALLOWED)


def test_a_differing_serial_rules_a_link_out_whatever_else_agrees() -> None:
    assert not any(may_link(_comparison("differs", tag, note)) for tag in TAG for note in NOTE)
    assert sum((s, t, n) in LINK_ALLOWED for s, t, n in product(SERIAL, TAG, NOTE)) == 43


@pytest.mark.parametrize(("serial", "tag", "note"), list(product(SERIAL, TAG, NOTE)))
def test_a_record_of_another_product_is_never_linked_automatically(
    serial: str, tag: str, note: str
) -> None:
    c = _comparison(serial, tag, note)
    other_product = Comparison(
        c.item_id, {**c.relations, "maker": "differs", "model": "differs"}, 0.0
    )
    assert may_link(other_product) is False
    # One of the two differing is a spelling or a variant, not another product.
    one_differs = Comparison(c.item_id, {**c.relations, "model": "differs"}, 0.0)
    assert may_link(one_differs) is may_link(c)


@pytest.mark.parametrize(("serial", "tag"), list(product(SERIAL, TAG)))
def test_may_be_new_truth_table(serial: str, tag: str) -> None:
    plain = _comparison("missing_both", "differs", "differs", "itm-9002")
    allowed = serial != "equal" and tag != "equal"
    assert may_be_new([plain, _comparison(serial, tag, "differs")]) is allowed


# -- rules --------------------------------------------------------------------------------------
def decide(rec: SourceRecord, items: list[CatalogItem], links: dict[str, str] | None = None) -> Any:
    return decide_by_rules(rec, CatalogIndex(items, links))


def _summary(result: Any) -> tuple[str, str, str | None, list[str]]:
    return result.outcome, result.method, result.item_id, result.reasons


def test_equal_serial_and_tag_is_an_exact_link() -> None:
    result = decide(record(), [item(1), item(2)])
    assert _summary(result) == ("linked", "exact", "itm-9001", ["SERIAL_EQUAL"])


def test_equal_serial_without_a_tag_on_either_side_is_an_exact_link() -> None:
    assert decide(record(asset_tag=None), [item(1)]).method == "exact"
    assert decide(record(), [item(1, asset_tag=None)]).method == "exact"


def test_equal_serial_with_a_different_tag_is_not_decided_by_rules() -> None:
    result = decide(record(asset_tag="QM-70001"), [item(1)])
    assert _summary(result) == ("ambiguous", "none", None, ["IDENTIFIERS_PARTLY_AGREE"])
    assert [c.item_id for c in result.candidates] == ["itm-9001"]


def test_equal_serial_on_another_product_is_not_decided_by_rules() -> None:
    result = decide(record(asset_tag=None, maker="Kestrin", model="PW-140"), [item(1)])
    assert result.outcome == "ambiguous"


def test_equal_tag_links_exactly_only_when_the_catalog_has_no_serial() -> None:
    no_serial = item(1, serial=None)
    assert _summary(decide(record(serial=None), [no_serial])) == (
        "linked",
        "exact",
        "itm-9001",
        ["TAG_EQUAL_NO_SERIAL_ON_FILE"],
    )
    assert decide(record(), [no_serial]).method == "exact"
    assert decide(record(serial=None), [item(1)]).outcome == "ambiguous"
    assert decide(record(serial="TW24-000107"), [item(1)]).outcome == "ambiguous"
    assert decide(record(serial=None, model="CD-09"), [no_serial]).outcome == "ambiguous"


def test_tag_and_serial_pointing_at_two_items_goes_to_review() -> None:
    result = decide(record(serial="TW24-000102"), [item(1), item(2), item(3)])
    assert _summary(result) == ("needs_review", "none", None, ["CONFLICTING_IDENTIFIERS"])
    assert {c.item_id for c in result.candidates} == {"itm-9001", "itm-9002"}


def test_a_ledger_id_linked_before_keeps_its_item() -> None:
    links = {"led-ash-00001": "itm-9002"}
    moved = record(asset_tag=None, serial=None, depot="LOW")
    result = decide(moved, [item(1), item(2)], links)
    assert _summary(result) == ("linked", "known_link", "itm-9002", ["LEDGER_ID_LINKED_BEFORE"])


def test_a_linked_ledger_id_whose_identifiers_now_name_another_item_goes_to_review() -> None:
    links = {"led-ash-00001": "itm-9002"}
    result = decide(record(), [item(1), item(2)], links)
    assert _summary(result) == ("needs_review", "none", None, ["CONFLICTING_IDENTIFIERS"])
    assert [c.item_id for c in result.candidates] == ["itm-9002", "itm-9001"]


def test_an_item_linked_to_another_ledger_id_is_not_linked_again() -> None:
    result = decide(record(), [item(1)], {"led-low-00044": "itm-9001"})
    assert _summary(result) == (
        "needs_review",
        "none",
        None,
        ["ITEM_LINKED_TO_ANOTHER_LEDGER_ID"],
    )


def test_nothing_similar_is_a_new_item() -> None:
    result = decide(
        record(
            asset_tag="QM-70001",
            serial="PL30-000001",
            name="Bench vice",
            category="hand_tools",
            maker="Pellam",
            model="BV-100",
        ),
        [item(1), item(2)],
    )
    assert _summary(result) == ("new", "no_candidate", None, ["NO_SIMILAR_ITEM"])


def test_a_serial_that_differs_from_every_similar_item_is_a_new_item() -> None:
    result = decide(record(asset_tag="QM-70001", serial="TW25-004000"), [item(1), item(2)])
    assert _summary(result) == (
        "new",
        "rule_conflict",
        None,
        ["SERIAL_DIFFERS_FROM_EVERY_SIMILAR_ITEM"],
    )


def test_a_similar_item_without_an_agreeing_identifier_is_not_decided_by_rules() -> None:
    result = decide(record(asset_tag="QM-70001", serial=None), [item(n) for n in range(1, 7)])
    assert result.outcome == "ambiguous"
    assert result.reasons == ["SIMILAR_ITEM_WITHOUT_AGREEING_IDENTIFIER"]
    assert len(result.candidates) == MAX_CANDIDATES


def test_similar_items_linked_to_another_ledger_id_are_not_candidates() -> None:
    links = {"led-low-00044": "itm-9001", "led-low-00045": "itm-9002"}
    result = decide(record(asset_tag="QM-70001", serial=None), [item(1), item(2)], links)
    assert _summary(result) == ("new", "no_candidate", None, ["NO_SIMILAR_ITEM"])


def test_a_similar_name_in_the_same_category_makes_a_candidate_across_product_lines() -> None:
    other_maker = record(asset_tag=None, serial=None, maker="Brakkel", model="DX-180")
    assert decide(other_maker, [item(1)]).outcome == "ambiguous"
    other_category = record(asset_tag=None, serial=None, category="garden", model="X")
    assert decide(other_category, [item(1)]).outcome == "new"


# -- diff policy --------------------------------------------------------------------------------
def test_a_link_lets_the_ledger_decide_depot_status_and_tag_only() -> None:
    rec = record(
        asset_tag="QM-70001",
        name="Drill (cordless)",
        maker="Tunwick Tools",
        model="CD-08B",
        category="hand_tools",
        depot="LOW",
        status="on_loan",
    )
    proposal = propose(rec, item(1), "prp-1")
    assert proposal.kind == "update" and proposal.item_id == "itm-9001"
    assert proposal.base_version == 1
    assert proposal.changes == {
        "depot": ["ASH", "LOW"],
        "status": ["available", "on_loan"],
        "asset_tag": ["QM-50001", "QM-70001"],
    }


def test_a_serial_is_filled_in_where_the_catalog_has_none_and_never_replaced() -> None:
    filled = propose(record(), item(1, serial=None), "prp-1")
    assert filled.changes == {"serial": [None, "TW24-000101"]}
    kept = propose(record(serial="TW24-000107"), item(1), "prp-1")
    assert kept.changes == {} and kept.kind == "none"
    assert kept.notes == ["SERIAL_DIFFERS_NOT_CHANGED"]
    assert propose(record(serial=None), item(1), "prp-1").changes == {}


def test_a_missing_tag_on_the_record_does_not_clear_the_catalog_tag() -> None:
    assert propose(record(asset_tag=None), item(1), "prp-1").changes == {}


def test_a_new_item_takes_every_field_and_a_stable_id() -> None:
    rec = record(asset_tag="QM-70001", serial=None)
    proposal = propose(rec, None, "prp-1")
    assert proposal.kind == "create" and proposal.base_version == 0
    assert proposal.item_id == item_id_for("led-ash-00001") == propose(rec, None, "prp-2").item_id
    assert {k: v[1] for k, v in proposal.changes.items()} == {
        "asset_tag": "QM-70001",
        "name": "Cordless drill 18V",
        "category": "power_tools",
        "maker": "Tunwick",
        "model": "CD-08",
        "serial": None,
        "depot": "ASH",
        "status": "available",
    }
    assert all(v[0] is None for v in proposal.changes.values())


def test_the_digest_follows_the_content_of_a_proposal() -> None:
    base = propose(record(status="on_loan"), item(1), "prp-1")
    assert (
        base.digest
        == proposal_digest(base)
        == propose(record(status="on_loan"), item(1), "prp-1").digest
    )
    different = [
        propose(record(status="in_repair"), item(1), "prp-1"),
        propose(record(status="on_loan"), item(1, version=2), "prp-1"),
        propose(record(status="on_loan", source_version=2), item(1), "prp-1"),
        propose(
            record(status="on_loan"), item(2, asset_tag="QM-50001", serial="TW24-000101"), "prp-1"
        ),
    ]
    assert len({base.digest, *(p.digest for p in different)}) == 5
