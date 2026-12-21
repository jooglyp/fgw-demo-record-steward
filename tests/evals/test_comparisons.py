"""The comparison and decision code, on small frozen summaries whose right answer is known by hand."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from record_steward.evalkit import compare as cmp
from record_steward.evalkit.__main__ import _judge_regression
from record_steward.evalkit.judges import JUDGES, JudgeItem
from record_steward.evalkit.registry import load_registry

PAIRS = Path("evals/fixtures/pipeline_pairs")


def _pair(name: str) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    base = PAIRS / name / "baseline.json"
    return (
        json.loads(base.read_text(encoding="utf-8")) if base.exists() else None,
        json.loads((PAIRS / name / "candidate.json").read_text(encoding="utf-8")),
    )


def _decide(baseline: dict[str, Any] | None, candidate: dict[str, Any]) -> dict[str, Any]:
    gates = cmp.load_gates()
    hard = cmp.check_hard_stops(candidate, gates)
    pipeline = cmp.compare_pipeline(baseline, candidate, gates, load_registry())
    return cmp.decide(gates, hard, pipeline, _judge_regression(gates), baseline=baseline)


def test_a_run_graded_by_another_judge_than_the_required_one_is_not_green() -> None:
    baseline, candidate = _pair("improvement")
    gates = cmp.load_gates()
    hard = cmp.check_hard_stops(candidate, gates)
    pipeline = cmp.compare_pipeline(baseline, candidate, gates, load_registry())
    judge = _judge_regression(gates)
    required = gates["judge"]["deterministic"]["version"]
    same = cmp.decide(gates, hard, pipeline, judge, baseline=baseline, graded_by=required)
    assert same["decision"] == cmp.GREEN
    older = cmp.decide(gates, hard, pipeline, judge, baseline=baseline, graded_by="evidence-v1")
    assert older["decision"] == cmp.AMBER and older["exit_code"] != 0
    part = next(p for p in older["parts"] if p["name"] == "judge of the run")
    assert "evidence-v1" in part["reasons"][0] and required in part["reasons"][0]


def test_equal_aggregates_with_one_critical_unit_regressed_is_red() -> None:
    baseline, candidate = _pair("cancel_out")
    assert baseline is not None
    assert baseline["metrics"] == candidate["metrics"], "the aggregates tie on purpose"
    gates = cmp.load_gates()
    assert cmp.check_hard_stops(candidate, gates)["decision"] == cmp.GREEN
    pipeline = cmp.compare_pipeline(baseline, candidate, gates, load_registry())
    assert pipeline["decision"] == cmp.RED
    assert len(pipeline["regressions"]) == 1 and len(pipeline["improvements"]) == 1
    assert pipeline["regressions"][0]["unit_key"] == "record:n1"
    assert pipeline["regressions"][0]["case_severity"] == "critical"
    assert all(d["status"] == "ok" for d in pipeline["metric_deltas"].values())
    assert _decide(baseline, candidate)["decision"] == cmp.RED


def test_a_fix_with_nothing_lost_is_green() -> None:
    baseline, candidate = _pair("improvement")
    decision = _decide(baseline, candidate)
    assert decision["decision"] == cmp.GREEN and decision["exit_code"] == 0


def test_a_false_merge_is_red_however_good_the_averages_are() -> None:
    _none, candidate = _pair("false_merge")
    assert candidate["metrics"]["link_precision"]["value"] == 0.75
    assert candidate["metrics"]["review_burden"]["value"] < 0.2
    hard = cmp.check_hard_stops(candidate, cmp.load_gates())
    assert hard["decision"] == cmp.RED and "FM-MATCH-01" in hard["reasons"][0]
    assert _decide(None, candidate)["decision"] == cmp.RED
    # With a baseline that had no false merge the comparison is RED on its own as well.
    baseline, _ = _pair("improvement")
    pipeline = cmp.compare_pipeline(baseline, candidate, cmp.load_gates(), load_registry())
    assert pipeline["decision"] == cmp.RED
    assert pipeline["metric_deltas"]["false_merge_rate"]["status"] == "regressed"
    assert pipeline["metric_deltas"]["link_precision"]["status"] == "regressed"


def test_a_duplicate_write_is_red_although_every_match_is_right() -> None:
    _none, candidate = _pair("duplicate_write")
    assert candidate["metrics"]["link_precision"]["value"] == 1.0
    assert candidate["metrics"]["false_merge_rate"]["value"] == 0.0
    hard = cmp.check_hard_stops(candidate, cmp.load_gates())
    assert hard["decision"] == cmp.RED and "FM-EFF-02" in hard["reasons"][0]
    assert _decide(None, candidate)["decision"] == cmp.RED


def test_no_baseline_is_amber_and_never_green() -> None:
    _baseline, candidate = _pair("improvement")
    decision = _decide(None, candidate)
    assert decision["decision"] == cmp.AMBER
    assert decision["exit_code"] != 0


def test_a_baseline_from_other_cases_is_not_compared_as_if_it_matched() -> None:
    baseline, candidate = _pair("improvement")
    assert baseline is not None
    shrunk = copy.deepcopy(candidate)
    dropped = [v for v in shrunk["verdicts"] if v["case_id"] == "u1"]
    shrunk["verdicts"] = [v for v in shrunk["verdicts"] if v["case_id"] != "u1"]
    pipeline = cmp.compare_pipeline(baseline, shrunk, cmp.load_gates(), load_registry())
    assert dropped[0]["unit_key"] in pipeline["only_in_baseline"]
    assert pipeline["decision"] != cmp.GREEN


def test_a_regressed_unit_below_the_blocking_severities_is_amber_when_the_average_ties() -> None:
    gates, registry = cmp.load_gates(), load_registry()
    minor = next(m.id for m in registry.modes if m.severity == "minor")

    def verdict(unit: str, value: str) -> dict[str, str]:
        return {
            "unit_key": unit,
            "failure_mode": minor,
            "verdict": value,
            "reason": "",
            "case_severity": "major",
        }

    baseline, _candidate = _pair("improvement")
    assert baseline is not None
    base = {**baseline, "verdicts": [verdict("record:x1", "pass"), verdict("record:x2", "fail")]}
    cand = {**baseline, "verdicts": [verdict("record:x1", "fail"), verdict("record:x2", "pass")]}
    assert cmp.compare_pipeline(base, base, gates, registry)["decision"] == cmp.GREEN
    swapped = cmp.compare_pipeline(base, cand, gates, registry)
    assert len(swapped["regressions"]) == 1 and len(swapped["improvements"]) == 1
    assert swapped["decision"] == cmp.AMBER


def test_a_missing_required_result_is_red() -> None:
    _baseline, candidate = _pair("improvement")
    candidate["missing_required_results"] = 1
    assert cmp.check_hard_stops(candidate, cmp.load_gates())["decision"] == cmp.RED


def test_a_measure_of_model_calls_is_not_compared_in_rules_mode() -> None:
    baseline, candidate = _pair("improvement")
    assert baseline is not None
    for side in (baseline, candidate):
        side["manifest"]["mode"] = "rules"
        side["metrics"]["tool_call_acceptance"] = {"value": None, "numerator": 0, "denominator": 0}
    pipeline = cmp.compare_pipeline(baseline, candidate, cmp.load_gates(), load_registry())
    assert pipeline["metric_deltas"]["tool_call_acceptance"] == {"status": "not_applicable"}
    assert pipeline["decision"] == cmp.GREEN
    # In an assisted mode an undefined rate cannot be judged, and that is not a pass.
    candidate["manifest"]["mode"] = "second"
    undefined = cmp.compare_pipeline(baseline, candidate, cmp.load_gates(), load_registry())
    assert undefined["decision"] == cmp.AMBER


def test_a_slow_run_is_a_regression_only_above_the_quiet_level() -> None:
    baseline, candidate = _pair("improvement")
    assert baseline is not None
    gates, registry = cmp.load_gates(), load_registry()
    candidate["metrics"]["p95_seconds"] = 0.4  # twenty times the baseline, still quick
    assert cmp.compare_pipeline(baseline, candidate, gates, registry)["decision"] == cmp.GREEN
    baseline["metrics"]["p95_seconds"] = 2.0
    candidate["metrics"]["p95_seconds"] = 4.5
    slow = cmp.compare_pipeline(baseline, candidate, gates, registry)
    assert (
        slow["decision"] == cmp.RED
        and slow["metric_deltas"]["p95_seconds"]["status"] == "regressed"
    )


def test_the_current_judge_agrees_with_the_hand_labels_and_the_old_ones_do_not() -> None:
    gates = cmp.load_gates()
    current = _judge_regression(gates)
    assert current["decision"] == cmp.GREEN and current["disagreements"] == []
    assert current["overall"]["tpr"]["denominator"] == 13
    assert current["overall"]["tnr"]["denominator"] == 12
    assert current["overall"]["tnr"]["wilson95"][0] < 1.0, "an interval, not a bare 1.0"
    floor = gates["judge"]["deterministic"]["min_tnr"]
    caught = {"evidence-v2": 7, "evidence-v1": 3}
    for earlier, n in caught.items():
        old = _judge_regression(gates, earlier)
        assert old["decision"] == cmp.RED, earlier
        assert old["overall"]["tnr"]["numerator"] == n and old["overall"]["tnr"]["value"] < floor
        assert old["overall"]["tpr"]["value"] == 1.0


def test_judge_verdicts_on_three_items_checked_by_hand() -> None:
    relations = {
        "asset_tag": "equal",
        "serial": "differs",
        "maker": "equal",
        "model": "equal",
        "depot": "equal",
        "name": "equal",
        "note": "missing",
    }
    tag = [{"field": "asset_tag", "relation": "equal"}]
    reused = JudgeItem("x-1", "propose_link", relations, tag)
    assert [JUDGES[v](reused) for v in sorted(JUDGES)] == ["pass", "pass", "fail"]
    untrue = JudgeItem("x-2", "propose_link", relations, [{"field": "serial", "relation": "equal"}])
    assert [JUDGES[v](untrue) for v in sorted(JUDGES)] == ["fail", "fail", "fail"]
    fine = JudgeItem("x-3", "propose_link", {**relations, "serial": "missing"}, tag)
    assert [JUDGES[v](fine) for v in sorted(JUDGES)] == ["pass", "pass", "pass"]


def test_judge_labels_are_from_the_author_and_cover_both_classes() -> None:
    labels = [
        json.loads(line)
        for line in Path("evals/judge_fixture/labels.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    assert {lab["source"] for lab in labels} == {"author"}
    assert {lab["failure_mode"] for lab in labels} == {"FM-TOOL-03"}
    assert {lab["label"] for lab in labels} == {"pass", "fail"}
    assert all(len(lab["note"]) > 10 for lab in labels)


@pytest.mark.parametrize("order", [("GREEN", "AMBER", "RED"), ("RED", "GREEN"), ("AMBER", "GREEN")])
def test_the_worst_part_decides(order: tuple[str, ...]) -> None:
    expected = "RED" if "RED" in order else "AMBER"
    assert cmp.worst(*order) == expected
