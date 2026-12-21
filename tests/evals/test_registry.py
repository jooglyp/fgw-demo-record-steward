"""The failure-mode registry, the files generated from it and the thresholds that name it."""

from __future__ import annotations

import json
from pathlib import Path

from record_steward.evalkit import compare as cmp
from record_steward.evalkit.registry import (
    CHECKS_PATH,
    RUBRIC_PATH,
    UNIT_TYPES,
    load_registry,
    out_of_sync,
    render_checks,
    render_rubric,
)


def test_the_rubric_and_the_checks_are_what_the_registry_generates() -> None:
    assert out_of_sync() == []


def test_a_changed_registry_is_noticed(tmp_path: Path) -> None:
    (tmp_path / "evals").mkdir()
    text = Path("evals/failure_modes.yaml").read_text(encoding="utf-8")
    (tmp_path / "evals" / "failure_modes.yaml").write_text(
        text.replace("False automatic merge", "False automatic link"), encoding="utf-8"
    )
    for path in (RUBRIC_PATH, CHECKS_PATH):
        (tmp_path / path).write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    assert out_of_sync(tmp_path) == [str(RUBRIC_PATH)]


def test_every_failure_mode_is_in_both_generated_files() -> None:
    registry = load_registry()
    rubric, checks = render_rubric(registry), json.loads(render_checks(registry))
    assert len({m.id for m in registry.modes}) == len(registry.modes) == 26
    assert len({m.check for m in registry.modes}) == len(registry.modes)
    assert {m.unit for m in registry.modes} == set(UNIT_TYPES)
    for mode in registry.modes:
        assert f"### {mode.id}: {mode.title}" in rubric
        assert mode.pass_when in rubric
    assert [c["failure_mode"] for c in checks["checks"]] == [m.id for m in registry.modes]
    assert "synthetic" in rubric


def test_the_hard_stops_are_exactly_the_critical_failure_modes() -> None:
    registry, gates = load_registry(), cmp.load_gates()
    critical = {m.id for m in registry.modes if m.severity == "critical"}
    assert set(gates["hard_stops"]["failure_modes"]) == critical
    # Three stops that must always be in the list: a false automatic merge, an effect
    # without authorization, a record value in telemetry.
    assert {"FM-MATCH-01", "FM-EFF-01", "FM-EFF-02", "FM-PRIV-01"} <= critical
    assert gates["hard_stops"]["missing_required_results_allowed"] == 0


def test_only_the_evidence_check_is_graded_by_a_judge_and_the_judge_is_required() -> None:
    registry, gates = load_registry(), cmp.load_gates()
    assert [m.id for m in registry.modes if m.grader == "judge"] == ["FM-TOOL-03"]
    assert gates["judge"]["deterministic"]["status"] == "required"
    assert gates["judge"]["model"]["status"] == "not_applicable"
    assert gates["judge"]["model"]["reason"]


def test_every_compared_measure_has_a_direction_a_tolerance_and_a_reason() -> None:
    for name, rule in cmp.load_gates()["pipeline_regression"]["metrics"].items():
        assert rule["direction"] in ("higher_is_better", "lower_is_better"), name
        assert any(k.startswith("max_") for k in rule), name
        assert len(rule["why"]) > 20, name
