"""Repeatable local load test of the event path. Synthetic data, scripted stand-in model, no network.

Usage: python scripts/load_test.py [--events 400] [--clients 8]

What it does: starts the API in this process on a free local port with SQLite as the store
and the worker in the same process, then posts ledger events from several clients at once.
The events are the valid records of the development cases and exact copies of catalog
items, sent in a fixed order. The list is shorter than the number of events, so most
records arrive several times, as they would from a producer that redelivers.

What it measures: how long the API takes to accept an event, how long the worker takes to
work the queue down, and whether redelivery added anything. What it does not measure:
language model latency. The stand-in model answers in microseconds, so the numbers describe
the software around the model. Results go to var/load-test/report.json and are printed.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import logging
import shutil
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx

from record_steward import telemetry
from record_steward.api.app import create_app
from record_steward.config import Settings
from record_steward.evalkit.world import catalog_only_source, event_for, few_shot_items, record_for
from record_steward.localserver import free_port, serve_in_thread
from record_steward.service import StewardService
from record_steward.synth.generator import load_cases

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "var" / "load-test"
IDENTITIES = ROOT / "fixtures" / "identities.json"
NOTE = (
    "Local run on one machine with synthetic data. A scripted test double stands in for the "
    "language model, so these figures say nothing about model latency."
)
NOW = "2031-09-15T09:00:00+00:00"
SPANS = (
    "api.event.ingest",
    "event.ingest",
    "event.process",
    "reconcile.record",
    "assist.decide",
    "model.call",
)
BUSY = ("queued", "leased")


def distinct_records(service: StewardService) -> list[dict[str, Any]]:
    """The records the test sends: labelled development records, then exact copies."""
    records = [
        case["record"] for case in load_cases(ROOT, split="dev") if case["difficulty"] != "invalid"
    ]
    for number, item in enumerate(few_shot_items(service)):
        records.append(record_for(item, number, NOW))
    return records


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--events", type=int, default=400)
    parser.add_argument("--clients", type=int, default=8)
    args = parser.parse_args()

    for noisy in ("httpx", "mcp"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    settings = dataclasses.replace(
        Settings(),
        database_url=f"sqlite:///{OUT}/load.db",
        trace_dir=OUT / "traces",
        notify_file=str(OUT / "notifications.jsonl"),
        source_dir=catalog_only_source(OUT, ROOT),
        model_provider="scripted",
        profile="offline",
        match_mode="second",
        clock="system",
    )
    telemetry.init_tracing("load-test", settings.trace_dir)
    service = StewardService(settings)
    print(NOTE)
    records = distinct_records(service)
    events = [
        event_for(records[i % len(records)], f"evt-load{i:06d}", NOW) for i in range(args.events)
    ]
    app = create_app(service, identities_path=IDENTITIES, embedded_worker=True)
    results: list[dict[str, Any]] = []
    lock = threading.Lock()

    with (
        serve_in_thread(app, free_port()) as base_url,
        httpx.Client(
            base_url=base_url,
            timeout=30,
            headers={"X-Demo-User": "ledger-feed"},
            limits=httpx.Limits(max_connections=args.clients),
        ) as client,
    ):

        def one(event: dict[str, Any]) -> None:
            begun = time.perf_counter()
            try:
                status = str(client.post("/api/events", json=event).status_code)
            except httpx.HTTPError as exc:
                status = f"error_{type(exc).__name__}"
            with lock:
                results.append({"status": status, "ms": (time.perf_counter() - begun) * 1000})

        wall = time.perf_counter()
        with ThreadPoolExecutor(max_workers=args.clients) as pool:
            list(pool.map(one, events))
        accepted_after = time.perf_counter() - wall
        deadline = time.monotonic() + 600
        while time.monotonic() < deadline:
            inbox = service.store.inbox_counts()
            if sum(inbox.get(state, 0) for state in BUSY) == 0:
                break
            time.sleep(0.05)
        drained_after = time.perf_counter() - wall
    status = service.status()
    worked: dict[str, int] = {}
    for state in ("done", "dead"):
        for row in service.store.list_events(state=state, limit=args.events):
            key = str(row["result"]).split(":")[0]
            worked[key] = worked.get(key, 0) + 1
    service.close()

    latencies = [r["ms"] for r in results]
    errors = sum(1 for r in results if r["status"] != "202")
    waiting = sum(status["proposals"].values()) + sum(status["review_items"].values())
    spans = telemetry.summarise(telemetry.load_spans(settings.trace_dir))
    report = {
        "synthetic": True,
        "note": NOTE,
        "model": "scripted stand-in (not a language model)",
        "store": "sqlite",
        "match_mode": settings.match_mode,
        "events": len(results),
        "distinct_records": len(records),
        "clients": args.clients,
        "errors": errors,
        "seconds_until_all_accepted": round(accepted_after, 2),
        "seconds_until_queue_empty": round(drained_after, 2),
        "events_worked_per_second": round(len(results) / drained_after, 1),
        "accept_latency_ms": {
            "p50": round(telemetry.percentile(latencies, 0.5), 1),
            "p95": round(telemetry.percentile(latencies, 0.95), 1),
            "max": round(max(latencies), 1),
        },
        "event_results": dict(sorted(worked.items())),
        "inbox": status["inbox"],
        "proposals": status["proposals"],
        "review_items": status["review_items"],
        "catalog_writes": status["effects_applied"],
        "spans": {name: row for name, row in spans["spans"].items() if name in SPANS},
        "span_errors": sum(row["errors"] for row in spans["spans"].values()),
    }
    (OUT / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    print(
        f"{report['events']} events, {errors} errors, accepted at p50 "
        f"{report['accept_latency_ms']['p50']} ms and p95 {report['accept_latency_ms']['p95']} ms, "
        f"queue empty after {report['seconds_until_queue_empty']} s. "
        f"Report written to {(OUT / 'report.json').relative_to(ROOT)}."
    )
    problems = []
    if errors:
        problems.append(f"{errors} events were not accepted")
    if sum(status["inbox"].get(state, 0) for state in BUSY):
        problems.append("the queue was not worked down in time")
    if waiting > len(records):
        problems.append(f"{waiting} proposals and review items for {len(records)} records")
    if status["inbox"].get("dead", 0):
        problems.append("events that should have been read went to the dead letters")
    if status["effects_applied"]:
        problems.append("the catalog was written to without an approval")
    for line in problems:
        print("FAILED:", line)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
