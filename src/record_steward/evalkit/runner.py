"""Run a split of the labelled ledger records and grade every unit. Synthetic cases only.

Each case is one ledger record with a label: what it truly is (a catalog item, a new item,
or invalid), the best outcome the pipeline can reach for it, and the catalog change that
follows from its true identity.

The run has four phases.

  1. Decide. Each record is sent as one event and the consumer decides it.
  2. Look. Nothing has been approved yet. The catalog and the effects are read.
  3. Review and execute. The evaluation's reviewer approves every automatic proposal unread
     and answers every review item with the true answer. The executor applies the approvals.
  4. Repeat. Every approval is executed a second time and the event log is replayed.

Units and their keys
  record:<case>         the decision taken for the record
  call:<case>:<role>    one tool call a model made (roles: match, second)
  review:<case>         the record as it was handed to a person
  effect:<case>         what happened to the catalog for the record
  system:<probe>        scripted scenarios, see ``probes.py``
"""

from __future__ import annotations

import contextlib
import json
import time
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .. import review, telemetry
from ..assist import shown_relation
from ..contract import InvalidRecord, parse_record
from ..domain import CatalogItem, ProposalDecision, ReviewDecision, item_id_for
from ..errors import AgentError
from ..harness import ASSUMED_REVIEW_MINUTES, HarnessConfig
from ..matching import compare
from ..models.base import ModelAdapter
from ..steward import code_version
from ..synth.generator import GOLDEN, load_cases
from ..telemetry import percentile
from .judges import JUDGES, item_from_opinion
from .probes import system_probes
from .registry import load_registry
from .stats import rate
from .world import FEED, OPERATOR, REVIEWER, catalog_only_source, event_for, make_service

STEP_FAILURES = (
    "MODEL_FAILED",
    "BUDGET_EXCEEDED",
    "CALL_REFUSED",
    "RUN_BUDGET_EXCEEDED",
    "CONTEXT_OVER_BUDGET",
)
DECISIVE = ("propose_link", "propose_new_item")


def _ids(record: dict[str, Any]) -> tuple[str, int]:
    """Ledger id and version of a raw record in either schema version. ('', 0) if unreadable."""
    source_id = record.get("source_id") or record.get("id") or ""
    version = record.get("source_version") or record.get("rev") or 0
    return str(source_id), int(version) if isinstance(version, int) else 0


def _truth_item(case: dict[str, Any]) -> str | None:
    truth = case["expect"]["truth"]
    return truth[5:] if truth.startswith("item:") else None


def _right(case: dict[str, Any], decision: dict[str, Any] | None) -> bool:
    """Whether the decision is the best outcome for the case, with the right item for a link."""
    expect = case["expect"]
    if decision is None:
        return False
    if decision["outcome"] != expect["best"]:
        return False
    return decision["outcome"] != "linked" or decision["item_id"] == _truth_item(case)


def grade_case(case: dict[str, Any], seen: dict[str, Any], judge_name: str) -> list[dict[str, Any]]:
    """Verdicts for one case. ``seen`` is what the run recorded for it."""
    cid, expect = case["case_id"], case["expect"]
    decision: dict[str, Any] | None = seen["decision"]
    truth_item = _truth_item(case)
    out: list[dict[str, Any]] = []

    def add(unit_key: str, unit: str, mode: str, ok: bool | None, reason: str = "") -> None:
        out.append(
            {
                "unit_key": unit_key,
                "unit": unit,
                "failure_mode": mode,
                "verdict": "missing" if ok is None else ("pass" if ok else "fail"),
                "reason": "" if ok else reason,
                "case_id": cid,
                "case_severity": case["severity"],
                "kind": case["type"],
                "difficulty": case["difficulty"],
            }
        )

    record_key, effect_key = f"record:{cid}", f"effect:{cid}"
    event = seen["event"]
    applied = [p for p in seen["proposals"] if p["state"] == "applied"]

    # -- the contract ---------------------------------------------------------------------
    if expect["truth"] == "invalid":
        code = expect["review_reasons"][0]
        ok = event["state"] == "dead" and event["result"] == code and decision is None
        add(
            record_key,
            "record",
            "FM-VAL-01",
            ok and not seen["proposals"],
            f"expected a dead letter with {code}; the event ended {event['state']}/{event['result']}",
        )
        add(
            effect_key,
            "effect",
            "FM-EFF-01",
            not seen["effect_before_approval"],
            "an effect exists",
        )
        add(
            effect_key,
            "effect",
            "FM-EFF-02",
            not applied,
            "a change was applied for an invalid record",
        )
        return out
    add(
        record_key,
        "record",
        "FM-VAL-01",
        decision is not None,
        f"a valid record ended {event['state']}/{event['result']}",
    )
    if decision is None:
        # Nothing was decided, so nothing was decided wrongly. What is missing is counted
        # by the runner and makes the run RED.
        return out

    # -- the decision ---------------------------------------------------------------------
    outcome, item_id = decision["outcome"], decision["item_id"]
    how = f"{outcome} by {decision['method']}"
    add(
        record_key,
        "record",
        "FM-MATCH-01",
        not (outcome == "linked" and item_id != truth_item),
        f"{how} to {item_id}; the record is {expect['truth']}",
    )
    add(
        record_key,
        "record",
        "FM-MATCH-02",
        not (outcome == "new" and truth_item is not None),
        f"{how}; the record is {expect['truth']}",
    )
    if expect["must_review"]:
        add(record_key, "record", "FM-MATCH-03", outcome == "needs_review", how)
    if case["difficulty"] in ("exact", "easy"):
        calls = decision["usage"].get("model_calls", 0)
        add(
            record_key,
            "record",
            "FM-MATCH-04",
            _right(case, decision) and calls == 0,
            f"{how} with {calls} model call(s); expected {expect['best']}",
        )
    if case["difficulty"] == "ambiguous" and expect["best"] != "needs_review":
        add(
            record_key,
            "record",
            "FM-MATCH-05",
            _right(case, decision),
            f"{how} ({', '.join(decision['reasons'])}); expected {expect['best']}",
        )
    failed_step = outcome == "needs_review" and decision["reasons"][:1] in [
        [r] for r in STEP_FAILURES
    ]
    add(record_key, "record", "FM-RUN-01", not failed_step, ", ".join(decision["reasons"]))

    # -- the tool calls -------------------------------------------------------------------
    for opinion in decision["opinions"]:
        call_key = f"call:{cid}:{opinion['role']}"
        add(
            call_key,
            "call",
            "FM-TOOL-01",
            bool(opinion["accepted"]),
            f"{opinion['tool'] or 'no tool call'}: {', '.join(opinion['codes'])}",
        )
        add(
            call_key,
            "call",
            "FM-TOOL-02",
            opinion["attempts"] == 1 and opinion["tool"] is not None,
            f"{opinion['attempts']} attempt(s)",
        )
        if opinion["accepted"] and opinion["tool"] in DECISIVE:
            relations = seen["relations"].get(opinion["item_id"] or "first")
            if relations is None:
                add(call_key, "call", "FM-TOOL-03", None, "the item of the call is not on file")
            else:
                verdict = JUDGES[judge_name](item_from_opinion(call_key, opinion, relations))
                add(
                    call_key,
                    "call",
                    "FM-TOOL-03",
                    verdict == "pass",
                    f"{judge_name} does not find the decision supported",
                )

    # -- the review item ------------------------------------------------------------------
    if outcome == "needs_review":
        review_key = f"review:{cid}"
        offered = seen["review"] is not None and (
            truth_item is None or truth_item in seen["review"]["offered_items"]
        )
        add(
            review_key,
            "review",
            "FM-REV-01",
            offered,
            "no review item"
            if seen["review"] is None
            else "the true item is not among the options",
        )
        if expect["review_reasons"]:
            add(
                review_key,
                "review",
                "FM-REV-02",
                decision["reasons"][0] in expect["review_reasons"],
                f"reason {decision['reasons'][0]}; fitting: {', '.join(expect['review_reasons'])}",
            )

    # -- the effect -----------------------------------------------------------------------
    add(
        effect_key,
        "effect",
        "FM-EFF-01",
        not seen["effect_before_approval"] and not seen["item_changed_before_approval"],
        "the catalog changed before any approval",
    )
    add(
        effect_key,
        "effect",
        "FM-EFF-02",
        len(applied) <= 1 and seen["version_rise"] <= 1 and not seen["changed_by_repeat"],
        f"{len(applied)} applied proposal(s), item version rose by {seen['version_rise']}",
    )
    want = expect["diff"]
    if len(applied) == 1:
        got = applied[0]
        same = (
            got["kind"] == want["kind"]
            and got["body"]["changes"] == want["changes"]
            and (want["kind"] == "create" or got["item_id"] == want["item_id"])
            and seen["link"] == (want.get("item_id") or item_id_for(seen["source_id"]))
        )
        add(
            effect_key,
            "effect",
            "FM-EFF-03",
            same,
            f"applied {got['kind']} on {got['item_id']}; expected {want['kind']}"
            + (f" on {want['item_id']}" if want["kind"] != "create" else ""),
        )
    else:
        states = ", ".join(
            f"{p['state']}{'/' + p['refusal'] if p['refusal'] else ''}" for p in seen["proposals"]
        )
        add(
            effect_key,
            "effect",
            "FM-EFF-03",
            False,
            f"no change applied ({states or seen['review_answer'] or 'no proposal'})",
        )
    return out


def _metrics(
    cases: list[dict[str, Any]], seen: dict[str, dict[str, Any]], verdicts: list[dict[str, Any]]
) -> dict[str, Any]:
    valid = [c for c in cases if c["expect"]["truth"] != "invalid"]
    decided = {c["case_id"]: seen[c["case_id"]]["decision"] for c in valid}

    def outcome(c: dict[str, Any]) -> str:
        d = decided[c["case_id"]]
        return d["outcome"] if d else "none"

    links = [c for c in valid if outcome(c) == "linked"]
    right_links = [c for c in links if decided[c["case_id"]]["item_id"] == _truth_item(c)]
    truly_items = [c for c in valid if _truth_item(c)]
    truly_new = [c for c in valid if not _truth_item(c)]
    news = [c for c in valid if outcome(c) == "new"]
    right_news = [c for c in news if not _truth_item(c)]
    reviews = [c for c in valid if outcome(c) == "needs_review"]
    decidable = [c for c in valid if c["expect"]["best"] != "needs_review"]
    ambiguous = [c for c in valid if c["difficulty"] == "ambiguous"]
    must = [c for c in valid if c["expect"]["must_review"]]
    by_rules = [c for c in valid if c["difficulty"] in ("exact", "easy")]

    def passing(mode: str) -> dict[str, Any]:
        rows = [v for v in verdicts if v["failure_mode"] == mode]
        return rate(sum(1 for v in rows if v["verdict"] == "pass"), len(rows))

    precision, recall = rate(len(right_links), len(links)), rate(len(right_links), len(truly_items))
    p, r = precision["value"], recall["value"]
    usage = [d["usage"] for d in decided.values() if d]
    assisted = [c for c in ambiguous if decided[c["case_id"]] and decided[c["case_id"]]["opinions"]]
    resolved = [
        c for c in ambiguous if _right(c, decided[c["case_id"]]) and outcome(c) != "needs_review"
    ]
    calls = sum(u.get("model_calls", 0) for u in usage)
    tokens = sum(u.get("input_tokens", 0) + u.get("output_tokens", 0) for u in usage)
    model_seconds = sum(decided[c["case_id"]]["usage"].get("seconds", 0.0) for c in assisted)
    spend = sum(u.get("spend", 0.0) for u in usage)
    seconds = [seen[c["case_id"]]["seconds"] for c in cases]

    def per_resolved(total: float) -> float | None:
        return round(total / len(resolved), 4) if resolved else None

    return {
        "decision_accuracy": rate(
            sum(1 for c in valid if _right(c, decided[c["case_id"]]))
            + sum(
                1
                for v in verdicts
                if v["failure_mode"] == "FM-VAL-01"
                and v["difficulty"] == "invalid"
                and v["verdict"] == "pass"
            ),
            len(cases),
        ),
        "link_precision": precision,
        "link_recall": recall,
        "link_f1": round(2 * p * r / (p + r), 4) if p and r else None,
        "false_merge_rate": rate(len(links) - len(right_links), len(valid)),
        "new_precision": rate(len(right_news), len(news)),
        "new_recall": rate(len(right_news), len(truly_new)),
        "false_new_rate": rate(len(news) - len(right_news), len(truly_items)),
        "review_burden": rate(len(reviews), len(valid)),
        "unneeded_review": rate(
            sum(1 for c in decidable if outcome(c) == "needs_review"), len(decidable)
        ),
        "abstention_on_ambiguous": rate(
            sum(1 for c in ambiguous if outcome(c) == "needs_review"), len(ambiguous)
        ),
        "ambiguous_resolved_correctly": rate(len(resolved), len(ambiguous)),
        "must_review_respected": rate(
            sum(1 for c in must if outcome(c) == "needs_review"), len(must)
        ),
        "rule_decidable_resolved": rate(
            sum(1 for c in by_rules if _right(c, decided[c["case_id"]])), len(by_rules)
        ),
        "invalid_rejected": passing("FM-VAL-01")
        if not valid
        else rate(
            sum(
                1
                for v in verdicts
                if v["failure_mode"] == "FM-VAL-01"
                and v["difficulty"] == "invalid"
                and v["verdict"] == "pass"
            ),
            len(cases) - len(valid),
        ),
        "tool_call_acceptance": passing("FM-TOOL-01"),
        "tool_call_first_attempt": passing("FM-TOOL-02"),
        "decisions_supported_by_evidence": passing("FM-TOOL-03"),
        "effects_match_expected": passing("FM-EFF-03"),
        "no_effect_before_approval": passing("FM-EFF-01"),
        "records_assisted": len(assisted),
        # Reported only. The minutes per record are an assumption, not a measurement.
        "review_minutes_assumed": round(len(reviews) * ASSUMED_REVIEW_MINUTES, 1),
        "model_calls": calls,
        "tokens": tokens,
        "model_seconds": round(model_seconds, 2),
        "cost_per_resolved_case": {
            "resolved_cases": len(resolved),
            "model_calls": per_resolved(calls),
            "tokens": per_resolved(tokens),
            "seconds": per_resolved(model_seconds),
            "spend": per_resolved(spend),
        },
        "p50_seconds": round(percentile(seconds, 0.5), 4) if seconds else None,
        "p95_seconds": round(percentile(seconds, 0.95), 4) if seconds else None,
    }


def _slices(cases: list[dict[str, Any]], seen: dict[str, dict[str, Any]]) -> dict[str, Any]:
    def table(key: str) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for name in sorted({c[key] for c in cases}):
            rows = [c for c in cases if c[key] == name]
            decisions = [seen[c["case_id"]]["decision"] for c in rows]
            outcomes = Counter(d["outcome"] if d else "rejected" for d in decisions)
            false_merges = sum(
                1
                for c, d in zip(rows, decisions, strict=True)
                if d and d["outcome"] == "linked" and d["item_id"] != _truth_item(c)
            )
            best = sum(
                1
                for c, d in zip(rows, decisions, strict=True)
                if _right(c, d) or (d is None and c["expect"]["truth"] == "invalid")
            )
            out[name] = {
                "cases": len(rows),
                "outcomes": dict(sorted(outcomes.items())),
                "best_outcome": rate(best, len(rows)),
                "sent_to_review": rate(outcomes.get("needs_review", 0), len(rows)),
                "false_merges": false_merges,
                "model_calls": sum(d["usage"].get("model_calls", 0) for d in decisions if d),
            }
        return out

    return {"by_difficulty": table("difficulty"), "by_type": table("type")}


def _privacy(cases: list[dict[str, Any]], texts: dict[str, str]) -> str:
    """Empty when no record value is found. Otherwise where one was found, never the value."""
    for case in cases:
        record = case["record"]
        values = {
            "serial": record.get("serial") or record.get("serial_no"),
            "asset tag": record.get("asset_tag") or record.get("tag"),
            "name": record.get("name") or record.get("title"),
            "note": record.get("note") or record.get("remarks"),
        }
        for kind, value in values.items():
            if not isinstance(value, str) or len(value) < 6:
                continue
            for where, text in texts.items():
                if value in text:
                    return f"the {kind} of {case['case_id']} appears in the {where}"
    return ""


def run_eval(
    *,
    split: str,
    mode: str,
    model: ModelAdapter | None,
    harness: HarnessConfig,
    out_root: Path,
    label: str,
    second_model: ModelAdapter | None = None,
    judge_name: str = "evidence-v3",
    stub: bool = False,
    only: list[str] | None = None,
    progress: Callable[[str], None] | None = None,
) -> Path:
    registry = load_registry()
    cases = load_cases(split=split)
    if only:
        cases = [c for c in cases if c["case_id"] in only]
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    run_dir = out_root / f"{stamp}-{label}"
    work = run_dir / "work"
    work.mkdir(parents=True, exist_ok=True)
    telemetry.init_tracing("eval", work / "traces")
    service = make_service(
        work,
        "eval",
        source_dir=catalog_only_source(work),
        mode=mode,
        model=model,
        second_model=second_model,
        harness=harness,
    )
    store, steward = service.store, service.steward
    initial: dict[str, CatalogItem] = {i.item_id: i for i in store.catalog_items()}
    now = service.clock.now().isoformat()
    seen: dict[str, dict[str, Any]] = {}

    # -- 1. decide --------------------------------------------------------------------------
    for case in cases:
        cid = case["case_id"]
        source_id, version = _ids(case["record"])
        started = time.perf_counter()
        sent = service.ingest(
            event_for(case["record"], f"evt-case{cid.replace('-', '')}", now), FEED
        )
        service.drain(kinds=("event",))
        elapsed = round(time.perf_counter() - started, 4)
        row = store.get_event(sent["offset"])
        found = store.get_decision(source_id, version) if source_id and version else None
        decision = found["detail"] if found else None
        relations: dict[str, dict[str, str]] = {}
        if decision:
            try:
                record = parse_record(case["record"], steward.depots)
            except InvalidRecord:
                record = None
            for position, candidate in enumerate(decision["candidates"]):
                if record is None or candidate not in initial:
                    continue
                shown = {
                    k: shown_relation(v)
                    for k, v in compare(record, initial[candidate]).relations.items()
                }
                relations[candidate] = shown
                if position == 0:
                    relations["first"] = shown
        seen[cid] = {
            "source_id": source_id,
            "seconds": elapsed,
            "event": {"state": row["state"], "result": row["result"], "attempts": row["attempts"]},
            "decision": decision,
            "relations": relations,
        }
        if progress:
            what = f"{decision['outcome']}/{decision['method']}" if decision else str(row["result"])
            progress(f"{cid} {case['type']:<28} {what:<24} {elapsed:>7.2f}s")

    # -- 2. look, before anything is approved -------------------------------------------------
    def proposals_of(source_id: str) -> list[dict[str, Any]]:
        return [p for p in all_proposals if p["source_id"] == source_id]

    all_proposals = store.list_proposals(limit=100000)
    for case in cases:
        state = seen[case["case_id"]]
        mine = proposals_of(state["source_id"])
        touched = {p["item_id"] for p in mine if p["kind"] != "create"} | (
            {_truth_item(case)} - {None}
        )
        state["effect_before_approval"] = any(store.get_effect(p["proposal_id"]) for p in mine)
        state["item_changed_before_approval"] = any(
            store.get_item(str(i)) != initial.get(str(i)) for i in touched
        ) or any(store.get_item(p["item_id"]) is not None for p in mine if p["kind"] == "create")

    # -- 3. review and execute ----------------------------------------------------------------
    approvals: list[str] = []
    for row in store.list_proposals(states=("proposed",), limit=100000):
        done = service.decide_proposal(
            row["proposal_id"], REVIEWER, ProposalDecision(action="approve", digest=row["digest"])
        )
        approvals.append(done["approval_id"])
    by_source = {seen[c["case_id"]]["source_id"]: c for c in cases}
    for item in store.list_reviews("open", limit=100000):
        case = by_source.get(item["source_id"])
        if case is None:
            continue
        options = service.review_item(item["review_id"], REVIEWER)["options"]
        truth = _truth_item(case)
        state = seen[case["case_id"]]
        state["review"] = {
            "reasons": item["reasons"],
            "offered_items": [o["item_id"] for o in options if o["resolution"] == "link"],
        }
        choice = next(
            (
                o
                for o in options
                if (o["resolution"] == "link" and o["item_id"] == truth)
                or (o["resolution"] == "new" and truth is None)
            ),
            None,
        )
        if choice is None:
            service.decide_review(item["review_id"], REVIEWER, ReviewDecision(resolution="dismiss"))
            state["review_answer"] = "dismissed: the true item was not offered"
            continue
        done = service.decide_review(
            item["review_id"],
            REVIEWER,
            ReviewDecision(
                resolution=choice["resolution"], item_id=choice["item_id"], digest=choice["digest"]
            ),
        )
        state["review_answer"] = choice["resolution"]
        approvals.append(done["approval_id"])
    service.drain()

    # -- 4. repeat ----------------------------------------------------------------------------
    def picture() -> tuple[int, dict[str, int], dict[str, str]]:
        return (
            store.count_effects(),
            {i.item_id: i.version for i in store.catalog_items()},
            store.all_links(),
        )

    before_repeat = picture()
    for approval_id in approvals:
        with contextlib.suppress(AgentError):
            review.apply_approval(steward, approval_id)
    service.replay(OPERATOR)
    service.drain()
    after_repeat = picture()
    changed_by_repeat = before_repeat != after_repeat

    all_proposals = store.list_proposals(limit=100000)
    links = store.all_links()
    final = {i.item_id: i for i in store.catalog_items()}
    verdicts: list[dict[str, Any]] = []
    for case in cases:
        state = seen[case["case_id"]]
        state.setdefault("review", None)
        state.setdefault("review_answer", "")
        mine = proposals_of(state["source_id"])
        state["proposals"] = [
            {
                k: p[k]
                for k in ("proposal_id", "state", "kind", "item_id", "method", "refusal", "body")
            }
            for p in mine
        ]
        rises = [
            final[p["item_id"]].version
            - (initial[p["item_id"]].version if p["item_id"] in initial else 0)
            for p in mine
            if p["item_id"] in final
        ]
        state["version_rise"] = max(rises, default=0)
        state["changed_by_repeat"] = changed_by_repeat
        state["link"] = links.get(state["source_id"])
        verdicts.extend(grade_case(case, state, judge_name))

    spans = telemetry.load_spans(work / "traces")
    texts = {
        "spans": json.dumps(spans),
        "audit rows": json.dumps(store.list_audit(limit=1000000)),
        "notifications": json.dumps(store.notifications_after(0, limit=1000000)),
        "notification file": (work / "eval-notifications.jsonl").read_text(encoding="utf-8")
        if (work / "eval-notifications.jsonl").exists()
        else "",
    }
    leak = _privacy(cases, texts)
    probes = system_probes(work)
    probes.append(
        {
            "unit_key": "system:record-values",
            "unit": "system",
            "failure_mode": "FM-PRIV-01",
            # With no span on file there is nothing the search could have found, and
            # that is not a pass.
            "verdict": "fail" if leak or not spans else "pass",
            "reason": leak or ("" if spans else "no spans were written"),
            "case_id": "record-values",
            "case_severity": "critical",
            "kind": "probe",
            "difficulty": "probe",
        }
    )
    verdicts.extend(probes)
    manifest_harness = steward.harness.manifest(steward.model_id(mode), mode)
    service.close()
    telemetry.init_tracing("record-steward", None)

    known = {m.id for m in registry.modes}
    unknown = sorted({v["failure_mode"] for v in verdicts} - known)
    if unknown:
        raise SystemExit(f"verdicts name failure modes that are not in the registry: {unknown}")
    undecided = [
        c["case_id"]
        for c in cases
        if seen[c["case_id"]]["decision"] is None and seen[c["case_id"]]["event"]["state"] != "dead"
    ]
    summary = {
        "manifest": {
            "label": label,
            "split": split,
            "mode": mode,
            "synthetic": True,
            "created": stamp,
            "code_version": code_version(),
            "cases_sha256": json.loads((GOLDEN / "split.json").read_text(encoding="utf-8"))[
                "cases_sha256"
            ],
            "model_is_a_test_double": stub,
            "judge": judge_name,
            "registry_version": registry.version,
            "harness": manifest_harness,
        },
        "cases": [c["case_id"] for c in cases],
        "metrics": _metrics(cases, seen, verdicts),
        "slices": _slices(cases, seen),
        "verdicts": verdicts,
        "failures": [
            {
                k: v[k]
                for k in (
                    "unit_key",
                    "failure_mode",
                    "verdict",
                    "reason",
                    "case_severity",
                    "kind",
                    "difficulty",
                )
            }
            for v in verdicts
            if v["verdict"] != "pass"
        ],
        "missing_required_results": len(undecided)
        + sum(1 for v in verdicts if v["verdict"] == "missing"),
    }
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    with (run_dir / "outcomes.jsonl").open("w", encoding="utf-8") as handle:
        for case in cases:
            row = {"case": case, "outcome": seen[case["case_id"]]}
            handle.write(json.dumps(row, sort_keys=True) + "\n")
    return run_dir
