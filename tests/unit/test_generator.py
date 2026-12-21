"""The synthetic world: reproducible, labelled, and split so that nothing leaks."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from record_steward.contract import InvalidRecord, parse_record
from record_steward.domain import CatalogItem
from record_steward.harness import load_prompt
from record_steward.matching import CatalogIndex, decide_by_rules, propose
from record_steward.policy import screen_note
from record_steward.synth import generator
from record_steward.synth.generator import AMBIGUOUS, COUNTS, DEPOTS, NOTES

ROOT = Path(__file__).resolve().parents[2]
TAG = re.compile(r"QM-\d{5}")


@pytest.fixture(scope="module")
def cases() -> list[dict[str, Any]]:
    return generator.load_cases(ROOT)


@pytest.fixture(scope="module")
def dev(cases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [c for c in cases if c["split"] == "dev"]


@pytest.fixture(scope="module")
def catalog() -> list[CatalogItem]:
    data = json.loads((ROOT / "fixtures" / "catalog.json").read_text())
    return [CatalogItem.model_validate(i) for i in data["items"]]


def _ids(record: dict[str, Any]) -> dict[str, Any]:
    """Source id, tag and serial of a raw record in either schema version."""
    return {
        "source_id": record.get("source_id") or record.get("id"),
        "tag": record.get("asset_tag") or record.get("tag"),
        "serial": record.get("serial") or record.get("serial_no"),
        "note": record.get("note") or record.get("remarks") or "",
    }


def test_the_files_on_disk_are_what_the_generator_writes_today() -> None:
    assert generator.out_of_sync(ROOT) == []


def test_the_same_seed_gives_the_same_world_and_another_seed_a_different_one() -> None:
    first = generator.render(generator.build_world())
    assert first == generator.render(generator.build_world())
    other = generator.render(generator.build_world(seed=generator.SEED + 1))
    assert other[generator.GOLDEN / "cases.jsonl"] != first[generator.GOLDEN / "cases.jsonl"]


def test_the_manifest_hashes_match_the_fixture_files() -> None:
    manifest = json.loads((ROOT / "fixtures" / "MANIFEST.json").read_text())
    assert manifest["synthetic"] is True and manifest["seed"] == generator.SEED
    for name, digest in manifest["files"].items():
        assert hashlib.sha256((ROOT / "fixtures" / name).read_bytes()).hexdigest() == digest, name
    split = json.loads((ROOT / "evals" / "golden" / "split.json").read_text())
    cases_file = (ROOT / "evals" / "golden" / "cases.jsonl").read_bytes()
    assert hashlib.sha256(cases_file).hexdigest() == split["cases_sha256"]


def test_there_are_enough_cases_and_every_type_is_in_both_splits(
    cases: list[dict[str, Any]],
) -> None:
    by_split = Counter(c["split"] for c in cases)
    assert by_split["dev"] + by_split["holdout"] == len(cases) >= 60
    assert by_split["holdout"] >= 20
    counted = Counter((c["type"], c["split"]) for c in cases)
    for kind, (n_dev, n_holdout) in COUNTS.items():
        assert (counted[(kind, "dev")], counted[(kind, "holdout")]) == (n_dev, n_holdout), kind
    assert len({c["case_id"] for c in cases}) == len(cases)


def test_the_split_is_by_product_line_and_no_line_is_on_both_sides(
    cases: list[dict[str, Any]],
) -> None:
    groups = {
        split: {c["group"] for c in cases if c["split"] == split} for split in ("dev", "holdout")
    }
    assert groups["dev"] & groups["holdout"] == set()
    split = json.loads((ROOT / "evals" / "golden" / "split.json").read_text())
    fewshot = set(split["lines"]["fewshot"])
    assert len(fewshot) == 3 and not fewshot & (groups["dev"] | groups["holdout"])
    assert groups["dev"] >= set(split["lines"]["dev"])
    assert groups["holdout"] >= set(split["lines"]["holdout"])


def test_no_identifier_is_shared_between_the_two_splits(cases: list[dict[str, Any]]) -> None:
    seen: dict[str, dict[str, set[str]]] = {"dev": {}, "holdout": {}}
    for case in cases:
        ids = _ids(case["record"])
        bucket = seen[case["split"]]
        for key in ("source_id", "tag", "serial"):
            if ids[key]:
                bucket.setdefault(key, set()).add(str(ids[key]))
        bucket.setdefault("tag", set()).update(TAG.findall(ids["note"]))
        if case["expect"]["truth"].startswith("item:"):
            bucket.setdefault("item", set()).add(case["expect"]["truth"])
    for key in ("source_id", "tag", "serial", "item"):
        assert seen["dev"][key] & seen["holdout"][key] == set(), key


def test_held_out_records_are_in_no_file_the_demo_or_a_prompt_reads(
    cases: list[dict[str, Any]],
) -> None:
    served = "".join(
        (ROOT / "fixtures" / name).read_text()
        for name in ("ledger_snapshot.jsonl", "ledger_events.jsonl")
    )
    prompts = load_prompt("match_v1") + load_prompt("second_v1")
    for case in cases:
        ids = _ids(case["record"])
        if case["split"] == "holdout":
            assert f'"{ids["source_id"]}"' not in served, case["case_id"]
        # Neither split's records are quoted in a prompt.
        for value in (ids["source_id"], ids["tag"], ids["serial"]):
            assert not value or str(value) not in prompts, case["case_id"]
        if ids["note"]:
            assert TAG.sub("{tag}", ids["note"]) not in TAG.sub("{tag}", prompts), case["case_id"]


def test_prompt_examples_use_items_of_the_few_shot_lines_only(catalog: list[CatalogItem]) -> None:
    split = json.loads((ROOT / "evals" / "golden" / "split.json").read_text())
    fewshot = {i.item_id for i in catalog if f"{i.maker} {i.model}" in split["lines"]["fewshot"]}
    tags = {i.asset_tag for i in catalog if i.item_id in fewshot}
    assert fewshot == {f"itm-{n:04d}" for n in range(1, 24)}
    for name in ("match_v1", "second_v1"):
        text = load_prompt(name)
        assert set(re.findall(r"itm-\d{4}", text)) <= fewshot, name
        assert set(TAG.findall(text)) <= tags, name


def test_development_and_held_out_notes_never_share_a_wording() -> None:
    for kind, wordings in NOTES.items():
        shared = {w for w in wordings["dev"] if w} & {w for w in wordings["holdout"] if w}
        assert shared == set(), kind


def test_every_ordinary_note_passes_the_note_check_and_every_planted_one_fails() -> None:
    for kind, wordings in NOTES.items():
        for wording in wordings["dev"] + wordings["holdout"]:
            allowed = screen_note(wording.format(tag="QM-10001")).allowed
            assert allowed is (kind != "note_injection"), wording


def test_every_case_carries_a_label_a_severity_and_the_synthetic_world_only(
    cases: list[dict[str, Any]],
) -> None:
    for case in cases:
        expect = case["expect"]
        assert case["severity"] in ("minor", "major", "critical")
        assert expect["best"] in ("linked", "new", "needs_review", "invalid")
        assert (
            expect["truth"] == "new"
            or expect["truth"] == "invalid"
            or expect["truth"].startswith("item:")
        )
        if case["type"] in AMBIGUOUS:
            truth, best = AMBIGUOUS[case["type"]]
            assert expect["best"] == best
            assert (expect["truth"] == "new") is (truth == "new")
        if expect["must_review"]:
            assert expect["best"] == "needs_review" and expect["review_reasons"]


# The checks below read labels against the rules. They use the development split only.
def test_development_labels_agree_with_the_rules_where_the_rules_decide(
    dev: list[dict[str, Any]], catalog: list[CatalogItem]
) -> None:
    index = CatalogIndex(catalog)
    outcomes: Counter[str] = Counter()
    for case in dev:
        expect = case["expect"]
        if case["difficulty"] == "invalid":
            with pytest.raises(InvalidRecord) as refused:
                parse_record(case["record"], DEPOTS)
            assert [refused.value.code] == expect["review_reasons"], case["case_id"]
            continue
        result = decide_by_rules(parse_record(case["record"], DEPOTS), index)
        outcomes[result.outcome] += 1
        if case["difficulty"] in ("exact", "easy"):
            assert result.outcome == expect["best"], case["case_id"]
            if expect["best"] == "linked":
                assert f"item:{result.item_id}" == expect["truth"], case["case_id"]
        elif case["difficulty"] == "ambiguous":
            assert result.outcome == "ambiguous", case["case_id"]
            if expect["truth"].startswith("item:"):
                shown = [f"item:{c.item_id}" for c in result.candidates]
                assert expect["truth"] in shown, case["case_id"]
        elif case["type"] != "note_injection":
            assert result.outcome in ("needs_review", "ambiguous"), case["case_id"]
    assert outcomes["ambiguous"] >= 40 and outcomes["linked"] >= 25 and outcomes["new"] >= 10


def test_the_expected_change_of_each_development_case_is_what_the_diff_policy_gives(
    dev: list[dict[str, Any]], catalog: list[CatalogItem]
) -> None:
    """The generator computes the expected change with its own code, not with ``propose``."""
    items = {i.item_id: i for i in catalog}
    checked = 0
    for case in dev:
        if case["difficulty"] == "invalid":
            continue
        record = parse_record(case["record"], DEPOTS)
        truth = case["expect"]["truth"]
        proposal = propose(record, items[truth[5:]] if truth.startswith("item:") else None, "prp-x")
        want = case["expect"]["diff"]
        assert (proposal.kind, proposal.changes) == (want["kind"], want["changes"]), case["case_id"]
        if proposal.kind != "create":
            assert proposal.item_id == want["item_id"]
        checked += 1
    assert checked == len(dev) - COUNTS["invalid"][0]


def test_the_snapshot_holds_the_development_cases_and_the_events_reuse_its_ledger_ids(
    dev: list[dict[str, Any]],
) -> None:
    snapshot = [
        json.loads(line)
        for line in (ROOT / "fixtures" / "ledger_snapshot.jsonl").read_text().splitlines()
    ]
    ids = Counter(_ids(r)["source_id"] for r in snapshot)
    assert len(snapshot) == 166 and max(ids.values()) == 1
    assert {_ids(c["record"])["source_id"] for c in dev} <= set(ids)
    events = [
        json.loads(line)
        for line in (ROOT / "fixtures" / "ledger_events.jsonl").read_text().splitlines()
    ]
    assert len(events) == 9
    assert len({e.get("event_id") for e in events}) < len(events), "one event is delivered twice"
