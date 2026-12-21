# Data and operations

All data is synthetic. This page says who owns which data, how long it is kept, what limits throughput and how a change is rolled out and taken back.

## Data ownership

| Data | Owner | Where it lives | Who may change it |
| --- | --- | --- | --- |
| Ledger records and events | The depot ledger, an external system | `fixtures/ledger_snapshot.jsonl` and `fixtures/ledger_events.jsonl` behind the adapter in `source.py` | Nobody in this service. It reads them |
| Stored record versions | The steward | Table `records`, one row per ledger id and version | Written once on arrival, never updated |
| The inbox | The steward | Table `inbox`: the raw event, its state, its attempts and its result | The worker moves its state. An operator may requeue or replay |
| Decisions | The steward | Table `decisions`, one row per ledger id and version, with the method, the reason codes, the versions of the rules, the prompts and the model, and the selection record | Written once |
| Proposals and review items | The steward | Tables `proposals` and `review_items` | The worker creates them. A reviewer's decision moves their state |
| Approvals | The reviewer | Table `approvals`: who, what digest, when, until when | Written once |
| The catalog and its links to ledger ids | The cooperative | Tables `catalog_items` and `links`. In this demo they are in the steward's own database and stand in for a system of record | The executor only, one change per approved proposal |
| Effects | The steward | Table `effects`, one row per applied proposal, unique on the proposal id | Written once, in the transaction that changes the catalog |
| Notifications | The steward | Table `notifications` and the local file named by `RECORD_STEWARD_NOTIFY_FILE` | Appended |
| Audit trail | The steward | Table `audit`: actor, event, ids and reason codes | Appended |
| Traces | The operator of the service | JSON lines under `RECORD_STEWARD_TRACE_DIR` | Appended |

A decision can be explained later from its own row. It names the matching rules version, the note policy version, the prompt ids with their hashes, the model id and the fields that were shown to the model.

## What is not stored

Record values do not go into the audit trail, the notifications or the trace attributes. Those hold ids, counts and reason codes. The raw body of an event stays in the inbox, and the raw body of a record that failed the contract stays in the dead letters, so that an operator can see what arrived.

## Retention

Nothing is deleted in the demo. For real data the rows that need a rule are the inbox and the dead letters, because they hold raw bodies, and the trace files. Decisions, approvals, effects and the audit trail are the record of why the catalog looks as it does and would be kept as long as the catalog entries they explain.

## Scaling

| Part | What limits it | What to do first |
| --- | --- | --- |
| Event intake | One insert per event | More API tasks. Intake does no matching |
| Deciding records | One worker decides one record at a time. Rule-decided records take milliseconds. A record that goes to a model takes as long as the model does | More workers. A job or an event is claimed with a lease, so workers do not need to know about each other |
| Model calls | The slowest step by far with a local model on CPU | A model endpoint with its own capacity. The per-run budget caps how many calls one import may make |
| Reviewer time | Every proposal needs an approval, and every review item needs an answer | This is the real limit. The review burden is a measured result of each matching mode, and the change set lets a reviewer approve the rule-decided proposals of an import in one step |
| The database | One Postgres instance. SQLite locally, which allows one writer | Postgres. The tables are small. They have primary keys and unique constraints and no further indexes; lists by state would need one before the tables grow |

Order is not a scaling concern. Workers may take events in any order, because a record version at or below the last one decided is ignored.

## Capacity and cost assumptions

The load test in `docs/load-test.md` measures the software around the model on one machine with SQLite. It says nothing about model latency. The evaluation reports model calls and tokens per resolved record. It prices tokens with an assumed rate that is written in `harness.py` and labelled as an assumption, and it reports reviewer minutes with an assumed two minutes per review item. Neither number was measured with real reviewers or a real bill.

## Rollout and rollback

| Change | How it is rolled out | How it is taken back |
| --- | --- | --- |
| Code | New image tag. In the AWS example the service keeps the old tasks until the new ones are healthy | Deploy the previous tag. Applied catalog changes stay; they are data |
| Matching rules | The rules have a version, stored with every decision. `make eval` compares the change with the accepted baseline on the development split | Revert the code. Decisions made under the changed rules can be listed by their rules version |
| A prompt or a model | The prompt id with its hash and the model id are stored with every decision. `make eval-model` compares rules only, one opinion and two opinions | Set `RECORD_STEWARD_MATCH_MODE=rules` and restart. No deployment is needed. Every ambiguous record then goes to a reviewer, and an import that asks for an assisted mode is refused |
| The record contract | A new schema version gets an upgrade function. Old and new versions are accepted side by side | Producers keep sending the old version. Records in a version the service does not know go to the dead letters and can be requeued after the fix |
| A wrong catalog change | It cannot be rolled back by deploying. A reviewer answers a new proposal that sets the item right, and the audit trail shows both changes | |

The matching mode is the switch that matters most. `rules` is the default. It needs no model and it is the mode the other two are measured against.

## Open questions

- A real catalog is another system. The executor would then call that system, and "applied once" would need an idempotency key the other system honours, or a read before the write. The demo's single transaction would not carry over.
- Approvals expire after 15 minutes. For a change set with hundreds of proposals that a reviewer wants to read, that is short. The expiry applies between the approval and the executor, not to the time a change set may wait, but a slow executor queue could still run into it.
- The second opinion comes from the same model with a different prompt and the candidates in another order. That makes the two opinions less than independent. A second model family would be a stronger check and costs a second deployment.
- Review items do not have an owner or a due time. Nothing tells a reviewer that an item has waited for a week.
