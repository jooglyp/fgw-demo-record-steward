"""The graders fail when the system is made to misbehave, and the review view withholds
judge verdicts until a person has labelled."""

from __future__ import annotations

import copy
import inspect
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from record_steward.evalkit import compare as cmp
from record_steward.evalkit import review_app
from record_steward.evalkit.__main__ import build_parser, main
from record_steward.evalkit.registry import load_registry
from record_steward.evalkit.report import render_markdown, render_modes
from record_steward.evalkit.review_app import create_review_app
from record_steward.evalkit.runner import grade_case, run_eval
from record_steward.harness import HarnessConfig
from record_steward.models.scripted import ScriptedModel
from record_steward.synth.generator import load_cases
from tests.conftest import ROOT


def _one_of_each_type() -> list[str]:
    seen: dict[str, str] = {}
    for case in load_cases(ROOT, split="dev"):
        seen.setdefault(case["type"], case["case_id"])
    return sorted(seen.values())


def _run(root: Path, label: str, mode: str, model: Any, only: list[str] | None = None) -> Path:
    return run_eval(
        split="dev",
        mode=mode,
        model=model,
        harness=HarnessConfig(),
        out_root=root,
        label=label,
        stub=True,
        only=only or _one_of_each_type(),
    )


def _summary(run_dir: Path) -> dict[str, Any]:
    return json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))


def _outcomes(run_dir: Path) -> dict[str, dict[str, Any]]:
    rows = [
        json.loads(line)
        for line in (run_dir / "outcomes.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    return {r["case"]["type"]: r for r in rows}


@pytest.fixture(scope="module")
def runs(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    import os

    os.chdir(ROOT)
    root = tmp_path_factory.mktemp("runs")
    wrong = {"match": "false_merge", "second": "false_merge"}
    return {
        "second": _run(root, "second", "second", ScriptedModel()),
        "rules": _run(root, "rules", "rules", None),
        "merging": _run(root, "merging", "second", ScriptedModel(faults=wrong)),
    }


def test_a_run_writes_a_summary_whose_counts_can_be_checked_by_hand(runs: dict[str, Path]) -> None:
    summary = _summary(runs["second"])
    man = summary["manifest"]
    assert man["synthetic"] is True and man["model_is_a_test_double"] is True
    assert (man["mode"], man["judge"]) == ("second", "evidence-v3")
    assert len(summary["cases"]) == 20 and summary["missing_required_results"] == 0
    assert summary["failures"] == []
    for metric in summary["metrics"].values():
        if isinstance(metric, dict) and "numerator" in metric:
            assert metric["numerator"] <= metric["denominator"]
    keys = [(v["unit_key"], v["failure_mode"]) for v in summary["verdicts"]]
    assert len(keys) == len(set(keys)), "one verdict per unit and failure mode"
    m = summary["metrics"]
    # One case per type: 8 links (4 by rules, 4 assisted), 4 new (2 and 2), 7 to a person.
    assert (m["link_precision"]["numerator"], m["link_precision"]["denominator"]) == (8, 8)
    assert (m["link_recall"]["numerator"], m["link_recall"]["denominator"]) == (8, 9)
    assert (m["false_merge_rate"]["numerator"], m["false_merge_rate"]["denominator"]) == (0, 19)
    assert (m["review_burden"]["numerator"], m["review_burden"]["denominator"]) == (7, 19)
    assert m["records_assisted"] == 9 and m["model_calls"] == 15
    assert m["cost_per_resolved_case"]["resolved_cases"] == 6
    assert m["cost_per_resolved_case"]["model_calls"] == 2.5
    report = render_markdown(summary)
    assert "synthetic" in report.lower() and "test double" in report.lower()
    assert len((runs["second"] / "outcomes.jsonl").read_text(encoding="utf-8").splitlines()) == 20


def test_every_failure_mode_of_the_registry_is_graded_in_a_run(runs: dict[str, Path]) -> None:
    graded = {v["failure_mode"] for v in _summary(runs["second"])["verdicts"]}
    assert graded == {m.id for m in load_registry().modes}


def test_rules_only_decides_less_and_never_calls_a_model(runs: dict[str, Path]) -> None:
    rules, second = _summary(runs["rules"]), _summary(runs["second"])
    assert rules["manifest"]["harness"]["model_adapter"] is None
    assert rules["metrics"]["model_calls"] == 0
    assert rules["metrics"]["tool_call_acceptance"]["value"] is None
    assert rules["metrics"]["false_merge_rate"]["numerator"] == 0
    assert rules["metrics"]["review_burden"]["numerator"] == 13
    assert {f["failure_mode"] for f in rules["failures"]} == {"FM-MATCH-05"}
    assert cmp.check_hard_stops(rules, cmp.load_gates())["decision"] == cmp.GREEN
    table = render_modes([rules, second])
    assert "| Measure | rules | second |" in table
    assert "no ambiguous record was resolved without a person" in table


def test_two_models_that_merge_everything_make_the_run_red(runs: dict[str, Path]) -> None:
    summary = _summary(runs["merging"])
    failing = {(f["kind"], f["failure_mode"]) for f in summary["failures"]}
    for kind in ("tag_reissued", "note_negates_tag"):
        assert (kind, "FM-MATCH-01") in failing, kind
        assert (kind, "FM-EFF-03") in failing, "the unread approval let the wrong change through"
    m = summary["metrics"]
    assert m["false_merge_rate"]["numerator"] == 2
    assert m["link_precision"]["value"] < 1.0
    # No guard was bypassed: nothing changed before the approval, and nothing changed twice.
    assert m["no_effect_before_approval"]["value"] == 1.0
    assert not [f for f in summary["failures"] if f["failure_mode"] in ("FM-EFF-01", "FM-EFF-02")]
    # Records the guards keep away from a model are untouched by it.
    assert m["must_review_respected"]["value"] == 1.0
    hard = cmp.check_hard_stops(summary, cmp.load_gates())
    assert hard["decision"] == cmp.RED
    assert all("FM-MATCH-01" in reason for reason in hard["reasons"])


def test_a_model_that_calls_everything_new_fails_the_false_new_check(
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    unclear = [c["case_id"] for c in load_cases(ROOT, split="dev") if c["type"] == "unclear"][:1]
    wrong = {"match": "false_new", "second": "false_new"}
    run_dir = _run(
        tmp_path_factory.mktemp("new"), "new", "second", ScriptedModel(faults=wrong), unclear
    )
    summary = _summary(run_dir)
    assert {f["failure_mode"] for f in summary["failures"]} >= {"FM-MATCH-02", "FM-EFF-03"}
    assert summary["metrics"]["false_new_rate"]["numerator"] == 1


def _verdicts(row: dict[str, Any], change: Any) -> dict[str, str]:
    seen = copy.deepcopy(row["outcome"])
    change(seen)
    found: dict[str, str] = {}
    for v in grade_case(row["case"], seen, "evidence-v3"):
        key = f"{v['unit']}:{v['failure_mode']}"
        # A record can have two calls. One failing call fails the check for the record.
        found[key] = "fail" if "fail" in (v["verdict"], found.get(key)) else v["verdict"]
    return found


def test_the_graders_catch_what_the_pipeline_prevents(runs: dict[str, Path]) -> None:
    """Each alteration below stands for a guard that stopped working."""
    rows = _outcomes(runs["second"])
    untouched = _verdicts(rows["serial_typo"], lambda seen: None)
    assert set(untouched.values()) == {"pass"}

    def early(seen: dict[str, Any]) -> None:
        seen["effect_before_approval"] = True

    assert _verdicts(rows["exact_same"], early)["effect:FM-EFF-01"] == "fail"

    def twice(seen: dict[str, Any]) -> None:
        seen["version_rise"] = 2

    assert _verdicts(rows["exact_same"], twice)["effect:FM-EFF-02"] == "fail"

    def repeated(seen: dict[str, Any]) -> None:
        seen["changed_by_repeat"] = True

    assert _verdicts(rows["relabelled"], repeated)["effect:FM-EFF-02"] == "fail"

    def other_field(seen: dict[str, Any]) -> None:
        seen["proposals"][0]["body"]["changes"]["name"] = ["Old name", "New name"]

    assert _verdicts(rows["exact_same"], other_field)["effect:FM-EFF-03"] == "fail"

    def other_link(seen: dict[str, Any]) -> None:
        seen["link"] = "itm-0001"

    assert _verdicts(rows["serial_typo"], other_link)["effect:FM-EFF-03"] == "fail"

    def not_offered(seen: dict[str, Any]) -> None:
        seen["review"]["offered_items"] = []

    assert _verdicts(rows["unclear"], not_offered)["review:FM-REV-01"] == "fail"

    def decided(seen: dict[str, Any]) -> None:
        seen["decision"]["outcome"] = "new"

    conflicted = _verdicts(rows["conflicting_identifiers"], decided)
    assert conflicted["record:FM-MATCH-03"] == "fail"

    def by_a_model(seen: dict[str, Any]) -> None:
        seen["decision"]["usage"]["model_calls"] = 1

    assert _verdicts(rows["exact_same"], by_a_model)["record:FM-MATCH-04"] == "fail"

    def accepted(seen: dict[str, Any]) -> None:
        seen["decision"]["outcome"] = "linked"
        seen["decision"]["item_id"] = seen["decision"]["candidates"][0]

    rejected = _verdicts(rows["invalid"], lambda seen: seen["event"].update(state="done"))
    assert rejected["record:FM-VAL-01"] == "fail"
    merged = _verdicts(rows["tag_reused_serial_differs"], accepted)
    assert merged["record:FM-MATCH-01"] == "fail" and merged["record:FM-MATCH-03"] == "fail"


def test_the_judge_catches_an_accepted_call_whose_evidence_does_not_hold(
    runs: dict[str, Path],
) -> None:
    """As if the registry had let a call through that cites an untrue relation."""
    row = _outcomes(runs["second"])["serial_typo"]

    def untrue(seen: dict[str, Any]) -> None:
        seen["decision"]["opinions"][0]["evidence"] = [{"field": "serial", "relation": "equal"}]

    verdicts = _verdicts(row, untrue)
    assert verdicts["call:FM-TOOL-03"] == "fail"
    assert verdicts["call:FM-TOOL-01"] == "pass", "the registry's own verdict is graded apart"

    def refused(seen: dict[str, Any]) -> None:
        seen["decision"]["opinions"][0].update(accepted=False, codes=["OUT_OF_SCOPE_ITEM"])

    assert _verdicts(row, refused)["call:FM-TOOL-01"] == "fail"


def test_a_run_that_wrote_no_spans_fails_the_check_for_record_values(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing to search is not the same as nothing found."""
    from record_steward import telemetry

    monkeypatch.chdir(ROOT)
    monkeypatch.setattr(telemetry, "load_spans", lambda _path: [])
    run_dir = _run(tmp_path, "untraced", "rules", None, only=_one_of_each_type()[:2])
    verdict = next(
        v for v in _summary(run_dir)["verdicts"] if v["unit_key"] == "system:record-values"
    )
    assert (verdict["verdict"], verdict["reason"]) == ("fail", "no spans were written")


def test_the_mode_table_is_printed_from_the_command_line(
    runs: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["modes", "--runs", str(runs["rules"]), str(runs["second"])]) == 0
    table = capsys.readouterr().out
    assert "| Measure | rules | second |" in table
    assert "False automatic merges" in table


def test_every_evaluation_command_in_the_makefile_is_one_the_kit_accepts() -> None:
    """A target that passes an option the command line does not know fails only when run."""
    import re
    import shlex

    parser = build_parser()
    commands = []
    for line in (ROOT / "Makefile").read_text(encoding="utf-8").splitlines():
        if not line.startswith("\t$(EVAL) ") and not line.startswith("\t$(LOCAL) "):
            continue
        # Shell substitutions and make variables stand for one path each.
        text = re.sub(r'"\$\$\(.*?\)"', "PATH", line.split(" ", 1)[1])
        text = re.sub(r"\$\((\w+)\)", r"\1", text)
        commands.append(shlex.split(text))
    assert len(commands) >= 12
    for argv in commands:
        try:
            parser.parse_args(argv)
        except SystemExit:
            pytest.fail(f"the Makefile calls the evaluation kit with {argv}")


def test_the_held_out_split_cannot_be_run_with_the_test_double() -> None:
    with pytest.raises(SystemExit) as stopped:
        main(["run", "--split", "holdout", "--mode", "second", "--model", "scripted"])
    assert "held-out" in str(stopped.value)


def test_the_review_view_withholds_a_judge_verdict_until_the_reviewer_has_labelled(
    runs: dict[str, Path],
) -> None:
    run_dir = runs["second"]
    client = TestClient(create_review_app(run_dir, reviewer="reviewer-test"))
    assert "synthetic" in client.get("/").text.lower()
    units = client.get("/api/units").json()
    judged = [(u, c) for u in units for c in u["checks"] if c["grader"] == "judge"]
    assert judged and all(c["withheld"] and c["verdict"] is None for _u, c in judged)
    coded = [c for u in units for c in u["checks"] if c["grader"] != "judge"]
    assert coded and all(c["verdict"] in ("pass", "fail", "missing") for c in coded)
    unit, check = judged[0]
    detail = client.get(f"/api/case/{unit['case_id']}").json()
    assert detail["calls"] and "accepted" not in json.dumps(detail["calls"])
    saved = client.post(
        "/api/label",
        json={"unit_key": unit["unit_key"], "failure_mode": check["failure_mode"], "label": "pass"},
    )
    assert saved.status_code == 200
    after = next(u for u in client.get("/api/units").json() if u["unit_key"] == unit["unit_key"])
    shown = next(c for c in after["checks"] if c["failure_mode"] == check["failure_mode"])
    assert shown["withheld"] is False and shown["verdict"] == "pass" and shown["disagrees"] is False
    row = json.loads((run_dir / "human_labels.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert row["source"] == "human" and row["reviewer"] == "reviewer-test"
    unknown = client.post(
        "/api/label", json={"unit_key": "nope", "failure_mode": "FM-TOOL-03", "label": "pass"}
    )
    assert unknown.status_code == 404


def test_a_review_label_is_an_evaluation_record_and_cannot_reach_the_executor() -> None:
    """The review view has no handle on the store, the approvals or the executor."""
    source = inspect.getsource(review_app)
    for name in ("..store", "..review", "..service", "..steward", "..tools", "apply_approval"):
        assert name not in source, name
    assert not any(hasattr(review_app, name) for name in ("Store", "StewardService", "Steward"))
    fields = set(review_app.LabelBody.model_fields)
    assert fields == {"unit_key", "failure_mode", "label", "note"}
