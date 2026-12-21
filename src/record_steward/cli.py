"""Command line entry point: ``record-steward <command>``."""

from __future__ import annotations

import argparse
import dataclasses
import json
import logging
import shutil
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from . import telemetry
from .config import Settings, load_settings
from .domain import ChangeSetDecision, ImportRequest, Principal, ReviewDecision

ROOT = Path.cwd()
IDENTITIES = Path("fixtures/identities.json")
RESTING = ("awaiting_approval", "completed", "failed", "rejected")


def _quiet_logs() -> None:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    for noisy in ("httpx", "mcp", "opentelemetry"):
        logging.getLogger(noisy).setLevel(logging.ERROR)


def _identity(name: str) -> Principal:
    from .api.app import load_identities

    row = load_identities(IDENTITIES)[name]
    return Principal(principal_id=row["principal_id"], roles=row["roles"])


def _service(settings: Settings) -> Any:
    from .service import StewardService

    return StewardService(settings)


# -- generate ---------------------------------------------------------------------------------
def cmd_generate(args: argparse.Namespace) -> int:
    from .synth import generator

    if args.check:
        stale = generator.out_of_sync(ROOT)
        if stale:
            print("Committed fixtures differ from the generator output:", ", ".join(stale))
            return 1
        print("Fixtures match the generator.")
        return 0
    for rel in generator.write_all(ROOT):
        print("wrote", rel)
    return 0


# -- processes --------------------------------------------------------------------------------
def cmd_serve(_args: argparse.Namespace) -> int:
    import uvicorn

    from .api.app import create_app

    settings = load_settings()
    telemetry.init_tracing("api", settings.trace_dir)
    service = _service(settings)
    hosts = [h for h in settings.mcp_allowed_hosts.split(",") if h]
    app = create_app(
        service,
        identities_path=IDENTITIES,
        embedded_worker=settings.worker_mode == "embedded",
        mcp_allowed_hosts=hosts or None,
    )
    print(f"Status page: http://{settings.host}:{settings.port}/  (synthetic data)")
    uvicorn.run(
        app,
        host=settings.host,
        port=settings.port,
        log_level="warning",
        timeout_graceful_shutdown=30,
    )
    service.close()
    return 0


def cmd_worker(_args: argparse.Namespace) -> int:
    from .worker import main_loop

    settings = load_settings()
    telemetry.init_tracing("worker", settings.trace_dir)
    main_loop(_service(settings))
    return 0


def cmd_import(args: argparse.Namespace) -> int:
    """One import from start to its change set. This is what a schedule runs overnight."""
    import time

    settings = load_settings()
    telemetry.init_tracing("import", settings.trace_dir)
    service = _service(settings)
    try:
        run_id = service.start_import(ImportRequest(mode=args.mode), _identity(args.user))
        deadline = time.monotonic() + args.timeout
        while True:
            # Another worker on the same store may take the job first. Then this loop only
            # waits. This command works import steps only: it applies nothing.
            service.drain(kinds=("advance",))
            run = service.store.get_run(run_id)
            if run["status"] in RESTING or time.monotonic() >= deadline:
                break
            time.sleep(0.5)
        print(json.dumps({"run_id": run_id, "status": run["status"], **run["outcome"]}))
        return 0 if run["status"] in ("awaiting_approval", "completed") else 1
    finally:
        service.close()


def cmd_publish(args: argparse.Namespace) -> int:
    """Stand-in for the ledger's event producer: post fixture events to a running API."""
    import httpx

    from .source import FixtureLedger

    events = FixtureLedger(ROOT).events()[args.start : args.start + args.count]
    with httpx.Client(base_url=args.url, headers={"X-Demo-User": args.user}, timeout=10) as http:
        for event in events:
            reply = http.post("/api/events", content=json.dumps(event))
            print(reply.status_code, json.dumps(reply.json()))
    return 0


# -- tool (command line adapter) -----------------------------------------------------------------
def cmd_tool(args: argparse.Namespace) -> int:
    from .errors import AgentError
    from .tools import CliToolAdapter, ToolContext

    service = _service(load_settings())
    try:
        ctx = ToolContext(steward=service.steward, principal=_identity(args.user), role=args.role)
        adapter = CliToolAdapter(ctx)
        if args.name == "list":
            print(json.dumps(adapter.names()))
            return 0
        print(json.dumps(adapter.call(args.name, json.loads(args.args)), indent=2))
        return 0
    except AgentError as exc:
        print(json.dumps({"error": exc.code}))
        return 2
    finally:
        service.close()


# -- trace ------------------------------------------------------------------------------------
def render_trace(spans: list[dict[str, Any]], trace_id: str) -> str:
    mine = [s for s in spans if s["trace_id"] == trace_id]
    ids = {s["span_id"] for s in mine}
    children: dict[str | None, list[dict[str, Any]]] = {}
    for s in mine:
        parent = s["parent_id"] if s["parent_id"] in ids else None
        children.setdefault(parent, []).append(s)
    lines: list[str] = [f"trace {trace_id}"]

    def walk(parent: str | None, depth: int) -> None:
        for s in sorted(children.get(parent, []), key=lambda x: x["start_ns"]):
            attrs = {k: v for k, v in s["attributes"].items() if k not in ("run.id",)}
            shown = " ".join(
                f"{k}={v}" for k, v in sorted(attrs.items()) if not isinstance(v, list)
            )
            lines.append(
                f"{'  ' * depth}- {s['name']} [{s['service']}] {s['duration_ms']} ms {s['status']} {shown}".rstrip()
            )
            walk(s["span_id"], depth + 1)

    walk(None, 1)
    return "\n".join(lines)


def cmd_trace(args: argparse.Namespace) -> int:
    spans = telemetry.load_spans(Path(args.dir))
    if args.trace_id:
        print(render_trace(spans, args.trace_id))
    else:
        print(json.dumps(telemetry.summarise(spans), indent=2))
    return 0


# -- model bootstrap --------------------------------------------------------------------------
def cmd_model_bootstrap(_args: argparse.Namespace) -> int:
    """Download the local open model once and record the exact revision that was fetched."""
    from huggingface_hub import HfApi, hf_hub_download  # pyright: ignore[reportMissingImports]

    from .models import llamacpp

    settings = load_settings()
    settings.model_dir.mkdir(parents=True, exist_ok=True)
    sha = HfApi().model_info(llamacpp.LLM_REPO_ID, revision=llamacpp.LLM_REVISION).sha
    path = hf_hub_download(
        llamacpp.LLM_REPO_ID, llamacpp.LLM_FILENAME, revision=sha, local_dir=settings.model_dir
    )
    record = {
        "language_model": {
            "repo_id": llamacpp.LLM_REPO_ID,
            "file": llamacpp.LLM_FILENAME,
            "revision": sha,
            "license": llamacpp.LLM_LICENSE,
            "bytes": Path(path).stat().st_size,
        }
    }
    (settings.model_dir / "MODELS.json").write_text(
        json.dumps(record, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(record, indent=2))
    return 0


# -- demo -------------------------------------------------------------------------------------
class _Killed(BaseException):
    """Stands in for a process that is killed. Not an Exception, so no handler in the worker sees it."""


def cmd_demo(args: argparse.Namespace) -> int:
    """Walk through both paths, including failures and refusals. No network, no model download."""
    from .clock import ManualClock
    from .errors import AgentError, TransientFailure
    from .models.scripted import ScriptedModel
    from .service import StewardService
    from .source import FixtureLedger

    work = Path(args.dir)
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    settings = dataclasses.replace(
        load_settings(),
        database_url=f"sqlite:///{work}/demo.db",
        trace_dir=work / "traces",
        notify_file=str(work / "notifications.jsonl"),
        model_provider="scripted",
        match_mode="second",
    )
    telemetry.init_tracing("demo", settings.trace_dir)
    clock = ManualClock()
    faults: dict[str, Any] = {"page_failures": 0, "kill_at": None}

    def before_page(cursor: str | None) -> None:
        if cursor == "p:50" and faults["page_failures"] > 0:
            faults["page_failures"] -= 1
            raise TransientFailure(code="LEDGER_TIMEOUT")

    def fault_hook(point: str) -> None:
        if faults["kill_at"] == point:
            faults["kill_at"] = None
            raise _Killed

    service = StewardService(
        settings,
        clock=clock,
        model=ScriptedModel(),
        ledger=FixtureLedger(ROOT, before_page=before_page),
        fault_hook=fault_hook,
    )
    store = service.store
    starter, reviewer, feed = (
        _identity("reviewer-2"),
        _identity("reviewer-1"),
        _identity("ledger-feed"),
    )
    events = service.steward.ledger.events()

    def say(text: str = "") -> None:
        print(text)

    def step(title: str) -> None:
        say()
        say(title)

    def refused(action: Any) -> str:
        try:
            action()
        except AgentError as exc:
            return exc.code
        return "NOT REFUSED"

    def decisions(run_id: str | None = None) -> Counter[str]:
        seen: Counter[str] = Counter()
        for row in store.list_audit(run_id):
            if row["event"] == "record.decided":
                seen[f"{row['detail']['outcome']} by {row['detail']['method']}"] += 1
        return seen

    say("fgw-demo-record-steward walkthrough. Every record is synthetic.")
    say(f"Cooperative: {service.steward.cooperative}. Matching mode: second opinion.")
    say("The language model is replaced by a scripted test double in this walkthrough.")

    step("1. The overnight import starts and the ledger times out on its third page")
    faults["page_failures"] = 3
    run_id = service.start_import(ImportRequest(page_size=25), starter)
    service.drain()
    run = store.get_run(run_id)
    say(f"   run {run_id}: status={run['status']} reason={run['outcome'].get('reason')}")
    say(f"   pages finished before the failure: {run['state']['pages']}")

    step("2. The operator resumes the same run; it continues after the last finished page")
    service.resume_import(run_id, starter)
    service.drain()
    view = service.run_view(run_id, starter)
    out = view["outcome"]
    say(
        f"   status={view['status']} pages={view['progress']['pages']} records={out['records_seen']}"
    )
    say(f"   invalid records sent to the dead letters: {out['invalid']}")
    for label, count in sorted(decisions(run_id).items()):
        say(f"   {count:>4} {label}")
    say(
        f"   change set: {out['change_set']['proposals']} proposals, digest {out['change_set']['digest']}"
    )
    say(f"   records waiting for a reviewer: {out['review_items']}")
    say(f"   catalog writes so far: {store.count_effects()}")
    digest_before = out["change_set"]["digest"]

    step("3. A late correction arrives as an event, and the queue delivers it twice")
    clock.advance(hours=6)
    first = service.ingest(events[0], feed)
    second = service.ingest(events[1], feed)
    say(
        f"   first delivery: offset {first['offset']}; second delivery: duplicate={second['duplicate']}"
    )
    service.drain()
    current = service.run_view(run_id, starter)["change_set"]
    say(
        f"   the proposal for the older version is superseded; the change set now has {current['proposals']} proposals"
    )

    step("4. Approvals that must be refused")
    say(
        "   the digest from before the correction: "
        + refused(
            lambda: service.decide_change_set(
                run_id, reviewer, ChangeSetDecision(action="approve", digest=digest_before)
            )
        )
    )
    say(
        "   the person who started the import: "
        + refused(
            lambda: service.decide_change_set(
                run_id, starter, ChangeSetDecision(action="approve", digest=current["digest"])
            )
        )
    )

    step("5. A second person approves the change set as it is now; the executor applies it once")
    approval = service.decide_change_set(
        run_id, reviewer, ChangeSetDecision(action="approve", digest=current["digest"])
    )
    service.drain()
    applied = service.run_view(run_id, starter)["outcome"]["applied"]
    say(f"   applied={applied['applied']} refused={applied['refused']}")
    from . import review as review_module

    again = review_module.apply_approval(service.steward, approval["approval_id"])
    say(
        f"   the same approval replayed: applied={again['applied']} duplicates={again['duplicates']}"
    )
    say(f"   catalog writes so far: {store.count_effects()}")

    step("6. The corrected record waits for its own approval")
    for row in service.waiting_proposals(reviewer):
        say(f"   {row['proposal_id']} {row['kind']} fields={sorted(row['changes'])}")
        service.decide_proposal(row["proposal_id"], reviewer, _proposal_approval(row["digest"]))
    service.drain()
    say(f"   catalog writes so far: {store.count_effects()}")

    step("7. Events out of order: version 3 of a record arrives before version 2")
    clock.advance(minutes=20)
    service.ingest(events[2], feed)
    service.ingest(events[3], feed)
    service.drain()
    for row in store.list_events()[-2:]:
        say(f"   offset {row['offset']} {row['event_id']}: {row['result']}")

    step("8. The worker stops after storing its result and before acknowledging the event")
    service.ingest(events[4], feed)
    faults["kill_at"] = "event.before_ack"
    try:
        service.work_once()
    except _Killed:
        say("   worker killed between the stored decision and the acknowledgment")
    row = store.list_events()[-1]
    waiting_after_kill = len(service.waiting_proposals(reviewer))
    say(f"   event state after the kill: {row['state']}, proposals waiting: {waiting_after_kill}")
    clock.advance(seconds=120)
    service.drain()
    row = store.list_events()[-1]
    say(f"   delivered again after the lease ran out: {row['result']}, attempts={row['attempts']}")
    say(
        f"   proposals waiting: {len(service.waiting_proposals(reviewer))} (unchanged, no second proposal)"
    )

    step("9. Events that can never be processed go to the dead letters")
    service.ingest(events[5], feed)
    service.ingest(events[6], feed)
    service.drain()
    for row in service.dead_letters(reviewer)[-2:]:
        say(
            f"   offset {row['offset']} {row['event_id']}: {row['result']} after {row['attempts']} attempt"
        )
    say(
        f"   notifications of severity error: {sum(1 for n in store.notifications_after(0) if n['severity'] == 'error')}"
    )

    step("10. A correction whose identifiers point at two items goes to a person")
    service.ingest(events[7], feed)
    service.drain()
    queue = [r for r in service.review_queue(reviewer) if r["run_id"] is None]
    say(f"   review item {queue[-1]['review_id']}: {queue[-1]['reasons']}")

    step("11. Two opinions disagree: nothing is written, a person decides")
    service.steward.use_models(second_model=ScriptedModel(faults={"second": "abstain"}))
    target = service.steward.index().by_tag("QM-10061")[0]
    assert target.serial is not None
    typo = target.serial[:-1] + ("0" if target.serial[-1] != "0" else "1")
    disputed = {
        "event_id": "evt-demo0011",
        "event_type": "record.upserted",
        "occurred_at": clock.now().isoformat(),
        "record": {
            "schema_version": 2,
            "source_id": "led-ash-90001",
            "source_version": 1,
            "asset_tag": target.asset_tag,
            "name": target.name,
            "category": target.category,
            "maker": target.maker,
            "model": target.model,
            "serial": typo,
            "depot": target.depot,
            "status": "in_repair",
            "note": "",
            "updated_at": clock.now().isoformat(),
        },
    }
    before = store.count_effects()
    service.ingest(disputed, feed)
    service.drain()
    item = next(r for r in service.review_queue(reviewer) if r["source_id"] == "led-ash-90001")
    say(
        f"   review item {item['review_id']}: {item['reasons']}; catalog writes added: {store.count_effects() - before}"
    )
    options = service.review_item(item["review_id"], reviewer)
    choice = next(o for o in options["options"] if o["resolution"] == "link")
    say(
        f"   the reviewer is shown: link to {choice['item_id']} would change {sorted(choice['changes'])}"
    )
    service.decide_review(
        item["review_id"],
        reviewer,
        ReviewDecision(resolution="link", item_id=choice["item_id"], digest=choice["digest"]),
    )
    service.drain()
    say(f"   after the reviewer's answer: catalog writes added: {store.count_effects() - before}")

    step("12. The model fails three times in a row: the record goes to review, then recovers")
    service.steward.use_models(model=ScriptedModel(faults={"match": "transient"}))
    other = service.steward.index().by_tag("QM-10065")[0]
    failing = json.loads(json.dumps(disputed))
    failing["event_id"] = "evt-demo0012"
    failing["record"].update(
        source_id="led-fen-90002",
        asset_tag=other.asset_tag,
        serial=None,
        depot=other.depot,
        status=other.status,
        name=other.name,
        maker=other.maker,
        model=other.model,
        category=other.category,
    )
    before = store.count_effects()
    service.ingest(failing, feed)
    service.drain()
    service.steward.use_models(model=ScriptedModel())
    item = next(r for r in service.review_queue(reviewer) if r["source_id"] == "led-fen-90002")
    say(f"   review item {item['review_id']}: {item['reasons']}")
    options = service.review_item(item["review_id"], reviewer)
    choice = next(o for o in options["options"] if o["resolution"] == "link")
    done = service.decide_review(
        item["review_id"],
        reviewer,
        ReviewDecision(resolution="link", item_id=choice["item_id"], digest=choice["digest"]),
    )
    service.drain()
    again = review_module.apply_approval(service.steward, done["approval_id"])
    say(
        f"   applied once: catalog writes added: {store.count_effects() - before}; replay: applied={again['applied']} duplicates={again['duplicates']}"
    )

    step("13. The whole event log is replayed")
    before = store.count_effects()
    waiting = len(service.waiting_proposals(reviewer))
    replayed = service.replay(starter)
    service.drain()
    say(
        f"   events queued again: {replayed['requeued']}; catalog writes added: {store.count_effects() - before}; new proposals: {len(service.waiting_proposals(reviewer)) - waiting}"
    )

    step("14. Where things stand")
    status = service.status()
    say(f"   proposals: {status['proposals']}")
    say(f"   review items: {status['review_items']}")
    say(f"   inbox: {status['inbox']}")
    say(f"   catalog writes: {status['effects_applied']}")

    step("15. Audit trail of the import, without the per-record lines")
    for row in store.list_audit(run_id):
        if row["event"] in ("record.decided", "proposal.applied"):
            continue
        detail = {
            k: v
            for k, v in row["detail"].items()
            if k in ("code", "action", "proposals", "digest", "pages_done", "attempts", "mode")
        }
        say(
            f"   {row['ts'][11:19]} {row['actor']:<12} {row['event']:<20} {json.dumps(detail) if detail else ''}".rstrip()
        )
    say()
    say(
        f"Trace of the import: record-steward trace --dir {settings.trace_dir} --trace-id {view['trace_id']}"
    )
    say(f"Notification sink: {settings.notify_file}")
    service.close()
    return 0


def _proposal_approval(digest: str) -> Any:
    from .domain import ProposalDecision

    return ProposalDecision(action="approve", digest=digest)


def main(argv: list[str] | None = None) -> int:
    _quiet_logs()
    parser = argparse.ArgumentParser(
        prog="record-steward", description="Synthetic record-steward demo."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("generate", help="write the synthetic catalog, ledger files and match cases")
    p.add_argument(
        "--check", action="store_true", help="fail if committed files differ from generator output"
    )
    p.set_defaults(fn=cmd_generate)
    sub.add_parser("serve", help="run the API and the status page").set_defaults(fn=cmd_serve)
    sub.add_parser("worker", help="run the external worker").set_defaults(fn=cmd_worker)
    p = sub.add_parser("import", help="one import run up to the point where a person decides")
    p.add_argument("--mode", default=None, choices=["rules", "single", "second"])
    p.add_argument("--user", default="operator-1")
    p.add_argument(
        "--timeout", type=float, default=900.0, help="seconds to wait for the run to rest"
    )
    p.set_defaults(fn=cmd_import)
    p = sub.add_parser("publish", help="post fixture events to a running API")
    p.add_argument("--url", default="http://127.0.0.1:8080")
    p.add_argument("--user", default="ledger-feed")
    p.add_argument("--start", type=int, default=0)
    p.add_argument("--count", type=int, default=100)
    p.set_defaults(fn=cmd_publish)
    p = sub.add_parser("demo", help="scripted walkthrough with failures and refusals")
    p.add_argument("--dir", default="var/demo")
    p.set_defaults(fn=cmd_demo)
    p = sub.add_parser("tool", help="call a registry tool as a person")
    p.add_argument("name", help="tool name, or 'list'")
    p.add_argument("--user", required=True)
    p.add_argument("--role", required=True, choices=["viewer", "operator", "feed", "reviewer"])
    p.add_argument("--args", default="{}")
    p.set_defaults(fn=cmd_tool)
    p = sub.add_parser("trace", help="summarise local traces or print one trace")
    p.add_argument("--dir", default="var/traces")
    p.add_argument("--trace-id")
    p.set_defaults(fn=cmd_trace)
    sub.add_parser("model-bootstrap", help="download the local open model").set_defaults(
        fn=cmd_model_bootstrap
    )

    args = parser.parse_args(argv)
    return int(args.fn(args))


if __name__ == "__main__":
    sys.exit(main())
