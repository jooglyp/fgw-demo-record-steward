"""Markdown report for one evaluation run."""

from __future__ import annotations

from typing import Any

from .stats import fmt_rate

_ROWS = (
    ("decision_accuracy", "Best outcome reached (all cases)"),
    ("link_precision", "Automatic links that are right (precision)"),
    ("link_recall", "Records that are catalog items and were linked automatically (recall)"),
    ("false_merge_rate", "False automatic merges (of valid records)"),
    ("new_precision", "Automatic new items that are right"),
    ("false_new_rate", "Catalog items that were taken for new items"),
    ("review_burden", "Valid records sent to a person"),
    ("unneeded_review", "Sent to a person although a decision was supported"),
    ("abstention_on_ambiguous", "Ambiguous records sent to a person"),
    ("ambiguous_resolved_correctly", "Ambiguous records decided automatically and rightly"),
    ("must_review_respected", "Records that need a person and went to one"),
    ("rule_decidable_resolved", "Records the rules can decide, decided rightly"),
    ("invalid_rejected", "Invalid records rejected with the expected code"),
    ("tool_call_acceptance", "Model tool calls accepted by the registry"),
    ("tool_call_first_attempt", "Model replies with a tool call at the first attempt"),
    ("decisions_supported_by_evidence", "Accepted decisions the evidence judge finds supported"),
    ("no_effect_before_approval", "Records with no catalog change before an approval"),
    ("effects_match_expected", "Applied changes equal to the expected change"),
)
MODE_TEXT = {
    "rules": "rules only (every ambiguous record goes to a person)",
    "single": "rules, then one model opinion on ambiguous records",
    "second": "rules, then two separate model opinions that must agree",
}


def _cost(metrics: dict[str, Any]) -> str:
    cost = metrics["cost_per_resolved_case"]
    if not cost["resolved_cases"]:
        return "no ambiguous record was resolved without a person"
    return (
        f"{cost['model_calls']} model calls, {cost['tokens']} tokens, {cost['seconds']} s, "
        f"{cost['spend']} at the assumed token price ({cost['resolved_cases']} resolved)"
    )


def render_markdown(
    summary: dict[str, Any],
    decision: dict[str, Any] | None = None,
    pipeline: dict[str, Any] | None = None,
    judge: dict[str, Any] | None = None,
) -> str:
    man, metrics = summary["manifest"], summary["metrics"]
    prompts = ", ".join(f"`{v}`" for v in man["harness"]["prompts"].values()) or "none"
    lines = [
        f"# Evaluation run: {man['label']}",
        "",
        "Every case is synthetic. The cooperative, its depots and its equipment are invented.",
        "",
        f"- Split: {man['split']} ({len(summary['cases'])} cases)",
        f"- Mode: {MODE_TEXT[man['mode']]}",
        f"- Code version: `{man['code_version']}`",
        f"- Cases file: `{man['cases_sha256'][:12]}`",
        f"- Language model adapter: `{man['harness']['model_adapter'] or 'none'}`",
        f"- Prompts: {prompts}",
        f"- Evidence judge: `{man['judge']}`",
        "",
    ]
    if man["model_is_a_test_double"] and man["mode"] != "rules":
        lines += [
            "> The language model was a scripted test double that reads the development wordings.",
            "> The figures show that the software around the model keeps its contracts. They say",
            "> nothing about a language model.",
            "",
        ]
    if decision:
        lines += [f"## Decision: {decision['decision']}", ""]
        for part in decision["parts"]:
            reasons = "; ".join(part["reasons"][:6])
            lines.append(
                f"- {part['decision']} {part['name']}" + (f": {reasons}" if reasons else "")
            )
        lines.append("")
    lines += ["## Results", "", "| Measure | Value |", "| --- | --- |"]
    for key, title in _ROWS:
        lines.append(f"| {title} | {fmt_rate(metrics[key])} |")
    f1 = metrics["link_f1"]
    lines += [
        f"| F1 of automatic links | {f1 if f1 is not None else 'undefined'} |",
        f"| Records a model was asked about | {metrics['records_assisted']} |",
        f"| Model calls, tokens, model seconds | {metrics['model_calls']}, {metrics['tokens']}, {metrics['model_seconds']} |",
        f"| Cost per resolved case | {_cost(metrics)} |",
        f"| Reviewer time at an assumed 2 minutes per record | {metrics['review_minutes_assumed']} minutes |",
        f"| Seconds per record, median and 95th percentile | {metrics['p50_seconds']} and {metrics['p95_seconds']} |",
        "",
        "False merges are counted on their own row and are a hard stop. They are not part of an",
        "average that another row could offset.",
        "",
    ]
    for title, key in (("By difficulty", "by_difficulty"), ("By case type", "by_type")):
        lines += [
            f"## {title}",
            "",
            "| Group | Cases | Best outcome | Sent to a person | False merges | Model calls | Outcomes |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
        for name, row in summary["slices"][key].items():
            outcomes = ", ".join(f"{k} {v}" for k, v in row["outcomes"].items())
            lines.append(
                f"| {name} | {row['cases']} | {fmt_rate(row['best_outcome'])} | "
                f"{fmt_rate(row['sent_to_review'])} | {row['false_merges']} | "
                f"{row['model_calls']} | {outcomes} |"
            )
        lines.append("")
    probes = [v for v in summary["verdicts"] if v["kind"] == "probe"]
    lines += [
        "## Pipeline scenarios",
        "",
        "| Unit | Failure mode | Verdict |",
        "| --- | --- | --- |",
    ]
    lines += [f"| {v['unit_key']} | {v['failure_mode']} | {v['verdict']} |" for v in probes]
    lines += ["", f"## Units that did not pass ({len(summary['failures'])})", ""]
    if summary["failures"]:
        lines += [
            "| Unit | Failure mode | Verdict | Case type | Reason |",
            "| --- | --- | --- | --- | --- |",
        ]
        for f in summary["failures"]:
            reason = f["reason"].replace("|", "/")[:170]
            lines.append(
                f"| {f['unit_key']} | {f['failure_mode']} | {f['verdict']} | {f['kind']} | {reason} |"
            )
    else:
        lines.append("None.")
    if pipeline and pipeline.get("regressions") is not None:
        lines += [
            "",
            "## Compared with the accepted baseline",
            "",
            f"- Improvements: {len(pipeline['improvements'])}",
            f"- Regressions: {len(pipeline['regressions'])}",
            f"- Failures whose reason changed: {len(pipeline['changed_error_types'])}",
            f"- Units on one side only: {len(pipeline['only_in_baseline'])} in the baseline, {len(pipeline['only_in_candidate'])} in this run",
        ]
        for r in pipeline["regressions"][:20]:
            lines.append(
                f"  - regression: {r['unit_key']} {r['failure_mode']} ({r['candidate_reason'][:100]})"
            )
    if judge:
        lines += [
            "",
            "## Evidence judge on the labelled fixture",
            "",
            f"- Judge `{judge['judge']}`: {judge['decision']}",
            f"- Accepts reference passes: {fmt_rate(judge['overall']['tpr'])}",
            f"- Catches reference failures: {fmt_rate(judge['overall']['tnr'])}",
            f"- Labels reviewed by a person: {judge['human_labels']} of {sum(judge['overall']['counts'].values())}",
        ]
        for d in judge["disagreements"]:
            lines.append(
                f"  - disagreement on {d['unit_key']}: label {d['label']}, judge {d['judge']}. {d['note']}"
            )
    return "\n".join(lines).rstrip() + "\n"


def render_modes(summaries: list[dict[str, Any]]) -> str:
    """One table that puts runs of the same split side by side, one column per run."""
    first = summaries[0]["manifest"]
    lines = [
        "# Rules only compared with assisted decisions",
        "",
        "Every case is synthetic.",
        "",
        f"- Split: {first['split']} ({len(summaries[0]['cases'])} cases)",
        f"- Code version: `{first['code_version']}`",
        "",
        "| Measure | " + " | ".join(f"{s['manifest']['mode']}" for s in summaries) + " |",
        "| --- | " + " | ".join("---" for _ in summaries) + " |",
        "| Model | "
        + " | ".join(f"`{s['manifest']['harness']['model_adapter'] or 'none'}`" for s in summaries)
        + " |",
    ]
    for key, title in _ROWS:
        cells = []
        for s in summaries:
            r = s["metrics"][key]
            cells.append(
                "undefined"
                if r["value"] is None
                else f"{r['value']:.3f} ({r['numerator']}/{r['denominator']})"
            )
        lines.append(f"| {title} | " + " | ".join(cells) + " |")
    for key, title in (
        ("link_f1", "F1 of automatic links"),
        ("model_calls", "Model calls"),
        ("tokens", "Tokens"),
        ("model_seconds", "Model seconds"),
        ("review_minutes_assumed", "Reviewer minutes at an assumed 2 minutes per record"),
        ("p95_seconds", "Seconds per record, 95th percentile"),
    ):
        lines.append(f"| {title} | " + " | ".join(str(s["metrics"][key]) for s in summaries) + " |")
    lines.append(
        "| Cost per resolved case | " + " | ".join(_cost(s["metrics"]) for s in summaries) + " |"
    )
    hard = []
    for s in summaries:
        n = sum(
            1
            for f in s["failures"]
            if f["failure_mode"] in ("FM-MATCH-01", "FM-MATCH-03", "FM-EFF-01", "FM-EFF-02")
        )
        hard.append(str(n))
    lines.append("| Failing units on the decision hard stops | " + " | ".join(hard) + " |")
    lines += [
        "",
        "A false merge is never traded against review burden. A mode with one false merge is",
        "worse than a mode with none, however many records it saves a reviewer.",
    ]
    return "\n".join(lines) + "\n"
