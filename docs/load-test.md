# Load test

Synthetic records, a scripted test double in place of a language model, one laptop. This measures the software around the model: the event endpoint, the inbox, the worker, the decision step and the store. It says nothing about language model latency, and it is not a production measurement.

## How to run it

```bash
make load-test
# or: uv run python scripts/load_test.py --events 400 --clients 8
```

The script starts the API and one worker in one process, with SQLite as the store and the two-opinion mode switched on so that the assisted step runs. Eight clients post 400 events. The events carry 115 distinct records: the 92 valid development records and 23 exact copies of catalog items. Each record is sent several times with the same version, which is what a feed that redelivers looks like. The same events are sent in the same order every time. The report is written to `var/load-test/report.json`.

The script fails if a request fails, if the queue does not drain, if a record is decided more than once, if an event is dead-lettered, or if anything is written to the catalog. No approval is given during the test, so any catalog write would be a defect.

## Result

Run on 2026-12-21, AMD Ryzen 7 8845HS, 12 logical processors available to WSL, repository on a Windows drive mounted into WSL.

| Measure | Value |
| --- | --- |
| Events, clients | 400, 8 |
| Distinct records | 115 |
| Failed requests | 0 |
| Time until every event was accepted | 16.5 s |
| Time until the queue was empty | 25.4 s |
| Events worked per second | 15.7 |
| Time to accept one event, as the client sees it | median 319 ms, 95th percentile 485 ms, maximum 619 ms |
| Events dropped as a version already seen | 285 |
| Records decided | 115, each once |
| Proposals waiting for approval | 92 |
| Review items opened | 23 |
| Dead letters | 0 |
| Catalog writes | 0 |
| Spans with an error status | 0 |

Time inside the service, from the trace spans:

| Span | Count | Median | 95th percentile |
| --- | --- | --- | --- |
| `api.event.ingest` (the request in the API) | 400 | 21 ms | 40 ms |
| `event.ingest` (validate and store in the inbox) | 400 | 6.7 ms | 28 ms |
| `event.process` (the worker handling one event) | 400 | 13 ms | 190 ms |
| `reconcile.record` (the decision for one record) | 115 | 42 ms | 177 ms |
| `assist.decide` (context, calls and checks for one open record) | 40 | 92 ms | 116 ms |
| `model.call` (test double) | 70 | 0.09 ms | 0.14 ms |

## What it shows

- The 285 repeated deliveries cost about 13 ms each in the worker and change nothing. The 115 first deliveries are where the time goes.
- A client waits about 0.32 s for an event to be accepted, while the API span for the same request takes about 21 ms. The difference is waiting: the API and the worker share one Python process and one SQLite file in this test, and the file is on a mounted Windows drive where every commit is slow.
- A record that the rules settle takes about 40 ms. A record that goes to the assisted step takes about 90 ms more with the test double. The 40 open records led to 70 calls because the second opinion is asked only when the first one proposes something.
- With a real model the assisted step dominates everything else here. The local model needs several seconds per call on this CPU; the figures are in `evals/reports/`.

## Limits

- One machine, one process, SQLite. The compose stack with Postgres and a separate worker was not load tested. Its smoke test covers correctness, not speed.
- 400 events is a small sample. The run takes under a minute and can be repeated.
- The import path was not load tested. One import of the 166-record snapshot takes a few seconds and is started by hand or on a schedule.
- Approvals were not part of the load. The smoke test has two reviewers approve the same proposal at the same moment and checks that it is applied once.
