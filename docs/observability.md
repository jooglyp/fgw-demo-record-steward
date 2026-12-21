# Observability

Synthetic data. What exists is local: spans written to files, a notification feed, an audit table and two health routes. Export to a collector and alerting are design only.

## What is implemented and tested

| Signal | Where | Notes |
| --- | --- | --- |
| Traces | OpenTelemetry SDK. Spans are written as JSON lines to `var/traces/spans-<service>-<pid>.jsonl` | One trace per event and one per import. The trace context is stored with the inbox row and with the import run, and whoever works it later continues the same trace, also after a restart and in another process. A caller that sends a W3C `traceparent` header has its trace continued |
| Span names | `api.import.start`, `api.event.ingest`, `producer.publish`, `event.ingest`, `event.process`, `import.page`, `worker.job`, `reconcile.record`, `assist.decide`, `model.call`, `tool.<name>`, `executor.apply` | `event.process` carries the offset, the attempt and the result. `reconcile.record` carries the ledger id, the version, the outcome, the method, the reason codes and the number of model calls. `model.call` carries the model id, its role (match or second) and token counts |
| What spans never hold | Field values of a record, note text, model output | Attributes are ids, counts and codes. Tested in `tests/regression/test_assisted_step.py`, and the evaluation searches the traces of every run for record values (FM-PRIV-01) |
| Notifications | Table `notifications`, served by `GET /api/feed`, and one JSON line each in the file named by `RECORD_STEWARD_NOTIFY_FILE` | Kinds: `import.awaiting_approval`, `import.completed`, `import.exceptions`, `import.failed`, `import.rejected`, `proposal.waiting`, `proposal.applied`, `proposal.refused`, `review.needed`, `event.dead_lettered`, `apply.failed`. Each has a severity, ids and counts. The status page polls the feed |
| Audit trail | Table `audit`: event, actor, run id, time, a small detail record | `import.started`, `import.resumed`, `import.proposed`, `record.decided`, `change_set.decided`, `proposal.decided`, `review.resolved`, `proposal.applied`, `proposal.refused`, `job.failed`, `apply.resumed`, `event.processed`, `event.dead_lettered`, `event.requeued`, `inbox.replayed`. `GET /api/imports/{id}/audit` returns the rows of one import |
| Usage per record | Stored with the decision: steps, model calls, input and output tokens, seconds, assumed spend | The spend uses two invented prices and exists so that a budget can be enforced |
| Queue depth | `GET /api/status`: counts of inbox rows, jobs, proposals and review items by state, and the number of catalog writes | The same counts are a read-only tool on the MCP endpoint |
| Health | `/healthz` (the process answers), `/readyz` (store reachable, and the worker thread alive when the API runs the worker itself) | A separate worker is not seen by `/readyz`. It touches a heartbeat file that its container health check reads |
| Local summary | `uv run record-steward trace` | Count, errors, median and 95th percentile per span name; model and tool call totals |

## A sample trace: a worker stops before the acknowledgment

From `make demo`, printed by `uv run record-steward trace --dir var/demo/traces --trace-id <id>`. The walkthrough kills the worker after it stored its decision for an event and before it marked the event done.

```text
trace f92d36cea36cc708ecacafbe3aed02e4
  - event.ingest [demo] 4.42 ms UNSET event.id=evt-new00004
    - event.process [demo] 54.996 ms UNSET event.attempt=1 event.offset=10
      - reconcile.record [demo] 37.612 ms UNSET decision.method=rule_conflict decision.outcome=new model.calls=0 source.id=led-trn-00059 source.version=1
    - event.process [demo] 18.393 ms UNSET event.attempt=2 event.offset=10 event.result=DUPLICATE_VERSION
    - event.process [demo] 21.933 ms UNSET event.attempt=1 event.offset=10 event.result=DUPLICATE_VERSION
```

How to read it:

1. The first `event.process` has no `event.result`. The decision under it was stored (`reconcile.record` ended), and the span closed without a result because the process stopped there. That is the failure.
2. The second `event.process` is attempt 2, after the 60 second lease ran out. It found the decision for version 1 of `led-trn-00059` and ended with `DUPLICATE_VERSION`. It has no `reconcile.record` under it: nothing was decided twice.
3. The third is the replay of the whole event log at the end of the walkthrough. Its attempt count starts again at 1 and it also ends with `DUPLICATE_VERSION`.

The recovery decision this trace supports: do nothing. The event was worked once, the retry was absorbed, and the proposal count did not change (the walkthrough prints "proposals waiting: 1 (unchanged, no second proposal)"). If the second span had shown `RETRIES_EXHAUSTED`, the next step would be the dead letters in `docs/runbook.md`.

The times are from one laptop and one run with the test double in place of a language model. With the local language model a `model.call` span takes seconds and everything else stays as it is.

## What is design only

- Export to a collector. The exporter is a file writer. Replacing it with an OTLP exporter is a change in `telemetry.init_tracing`; it has not been done or tested.
- Metrics. There are no counters or histograms, only what can be computed from spans, the status counts and the audit table.
- Dashboards and alerts.
- Notifications to people. The feed is a table and a file. Publishing to a topic, a chat channel or a pager needs an adapter that has not been written. `infra/README.md` describes where it would go.
- Log shipping. The containers write to stdout; the Terraform example sends that to CloudWatch and has never been applied.

## Suggested alerts (design only)

These are starting points with no production history behind them.

| Condition | Why |
| --- | --- |
| Any `event.dead_lettered` with `RETRIES_EXHAUSTED` | Something the service depends on kept failing. Dead letters with a schema code point at the producer instead |
| Dead letters with `SCHEMA_DRIFT` or `SCHEMA_UNSUPPORTED` above zero | A producer changed its records without a new schema version, or sends a version the service does not know |
| Oldest queued inbox row older than a few minutes | The worker is down or slower than the feed |
| An import in `failed`, or in `awaiting_approval` for longer than a working day | The overnight import did not finish, or nobody has looked at it |
| Any `proposal.refused` | Someone approved something the executor would not carry out. Worth a look every time |
| Share of records that end in review rises sharply | A rule, a prompt or the model changed, or the ledger's data did |
| Share of model calls refused by the registry rises | The model stopped following the output contract. Records still go to review, so this is a quality alert and not an outage |
| Worker heartbeat older than a minute | Events, imports and approvals are not being processed, and approvals will expire |
