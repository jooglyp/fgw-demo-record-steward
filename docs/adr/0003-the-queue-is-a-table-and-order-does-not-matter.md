# 3. The event queue is a table, and nothing depends on the order of arrival

Status: accepted. Implemented and tested. The streaming variant in `infra/aws/streaming.tf` is scaffolded and validated; its consumer is design only.

## Context

The ledger sends an event for each change to a record. Delivery is at least once: an event can arrive twice. It is not ordered: version 3 of a record can arrive before version 2, and a correction can arrive while the overnight import is still reading the export. The worker can stop at any point, including after it saved a decision and before it marked the event done.

## Decision

**The inbox is a table in the service's own database.** The API stores the raw event with a unique event id and answers. A worker leases a row for 60 seconds, works it, and marks it done with a result. A transient failure queues it again and counts the attempt. After three attempts, or at once when the event is not valid, it becomes a dead letter with a reason code. A worker that stops without reporting anything is covered too: when the lease of an event has run out three times, the next worker moves it to the dead letters. Only the worker that holds a lease can mark the event done or give it back. An operator can requeue a dead letter or replay every finished event.

**Idempotency sits on the record, not on the delivery.** Each ledger record carries a version that rises with every change. The service stores each version once, decides only the highest version it has seen, and keys the decision and the proposal by ledger id and version. An event for a version that is decided already ends as `DUPLICATE_VERSION`. An event for an older version ends as `STALE_VERSION`. A newer version replaces the open proposal of the older one.

**The import and the events use the same step.** Both validate a record with one function, store its version in one table, and call one function that decides and proposes. The import first reads every page and stores the records, with a checkpoint after each page, and then decides every record that has no decision yet.

## Consequences

- Duplicates, late events, wrong order, a crash before the acknowledgment and a full replay all end in the same state. Each is a regression test. An evaluation probe sends the records of the export through the import in one service and as shuffled events in another, and checks that both reach the same decisions, the same proposals and the same dead letters. It compares proposals, not an applied catalog.
- The event log can be run again after a consumer bug is fixed, without a second system that keeps the events.
- No broker is needed to run or test the demo.
- Throughput is bounded by one database. The load test measures it on one machine.
- A producer must send a version with each record. A ledger that cannot do that would need another way to order its changes, for example a timestamp it guarantees to be monotonic per record.
- Leases need clocks that roughly agree. A worker that is slower than its lease can overlap with a second one, which is safe here because the work is idempotent, and wasteful.

## Alternatives considered

- **A broker with ordered delivery (a stream partitioned by record id, or a FIFO queue).** Order then comes from the transport. The consumer would still need to be idempotent for redelivery, and the import would still race with the events, so the version check stays necessary. `infra/README.md` says when a stream is worth its cost.
- **Deduplicate on the event id only.** Simple, and wrong when a producer retries with a new id or when the import and an event carry the same version.
- **Acknowledge before processing.** No redelivery, and an event is lost when the worker stops in between.
