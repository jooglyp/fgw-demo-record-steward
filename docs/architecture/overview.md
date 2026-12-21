# Architecture overview

All data in this repository is synthetic. The cooperative, its depots and its equipment are invented.

Status words used on this page:

- **Tested**: implemented and covered by tests or an evaluation that runs in `make verify`.
- **Validated**: scaffolded and checked by a tool, never run against a real target.
- **Design**: described here only.

## What the system does

An equipment-lending cooperative keeps a catalog. Its depots keep their own ledger, which is a separate system. The steward reconciles the two. For each ledger record it answers one question: is this a catalog item we already have, a new item, or something a person must look at?

Records arrive on two paths that share one typed contract and one database.

The scheduled path reads the ledger's overnight export page by page. It ends with a change set: a list of proposed catalog changes that waits for a reviewer.

The live path takes one event per record update. Events can arrive twice, late or in the wrong order. Each event ends with at most one proposal that waits for a reviewer.

Deterministic steps run first on both paths: validation against the record contract, then exact matching on serial number and asset tag. A language model is asked only about records that these steps leave open, and only when the identifiers leave room for the answer it is asked about. The model answers with one tool call that records an opinion. Code checks the opinion. In the two-opinion mode a second, separately prompted opinion must make the same call.

Nothing on either path writes to the catalog. A reviewer approves a change set, a single proposal or an answer to a review item. A separate executor step computes the proposal again, checks that the record and the item have not changed since, and applies the change once.

## System context

```mermaid
C4Context
    title System context (local demo)
    Person(operator, "Operator", "Starts imports, replays events, requeues dead letters")
    Person(reviewer, "Reviewer", "Approves or rejects proposed changes, answers review items")
    System(steward, "Record steward", "Reconciles ledger records with the catalog")
    System_Ext(ledger, "Depot ledger", "External system. Here: two synthetic files behind an adapter")
    System_Ext(llm, "Language model", "Local open model, an OpenAI-compatible endpoint, or a scripted test double")
    System_Ext(mcpclient, "MCP client", "Another agent or tool host; read-only tools")
    Rel(operator, steward, "Starts and watches", "HTTP or CLI")
    Rel(reviewer, steward, "Decides", "HTTP or CLI")
    Rel(steward, ledger, "Reads the export in pages")
    Rel(ledger, steward, "Sends update events", "HTTP")
    Rel(steward, llm, "One opinion per ambiguous record")
    Rel(mcpclient, steward, "Calls read-only tools", "MCP over HTTP")
```

## Containers, local

Tested. `make serve` runs the API with the worker in the same process on SQLite. `make smoke` runs three containers on Postgres.

```mermaid
C4Container
    title Containers (compose)
    Person(user, "Operator, reviewer")
    System_Ext(feed, "Ledger feed", "Posts events")
    Container(api, "API", "FastAPI", "Status page, import and review routes, event intake, MCP endpoint at /tools/mcp")
    Container(worker, "Worker", "Python loop", "Leases jobs and events: advance an import, decide a record, apply an approval")
    Container(importer, "Import", "One-off container", "record-steward import: one import up to its change set")
    ContainerDb(db, "Store", "Postgres or SQLite", "Catalog, records, decisions, proposals, review items, approvals, effects, inbox, runs, jobs, notifications, audit")
    Container_Ext(llm, "Language model", "llama.cpp in process, or HTTP")
    Rel(user, api, "HTTP")
    Rel(feed, api, "POST /api/events")
    Rel(api, db, "SQL")
    Rel(worker, db, "SQL")
    Rel(importer, db, "SQL")
    Rel(worker, llm, "Chat call with a tool grammar")
```

The API stores an event and answers. It never decides a record. The worker decides records and applies approved changes. The import container works import steps only and applies nothing.

## Containers, target on AWS

Validated for the parts in `infra/aws` (`terraform validate` only, never planned or applied). Design for the rest.

```mermaid
C4Container
    title Target on AWS (not deployed)
    Person(user, "Users")
    Container(alb, "Load balancer", "ALB")
    Container(api, "API service", "ECS Fargate", "Event intake, review routes")
    Container(worker, "Worker service", "ECS Fargate", "Decides records, applies approvals")
    Container(task, "Import task", "ECS task", "record-steward import")
    Container(sched, "Schedule", "EventBridge rule, disabled by default")
    Container(flow, "State machine", "Step Functions", "Runs the import task once and reports failure")
    ContainerDb(db, "Database", "Postgres (RDS, design only)")
    Container(iot, "MQTT rule", "IoT Core (off by default)")
    Container(stream, "Event stream", "Kinesis (off by default)")
    Container(consumer, "Stream consumer", "Design only")
    Container(topic, "Notification topic", "SNS (off by default; adapter is design only)")
    Rel(user, alb, "HTTPS")
    Rel(alb, api, "HTTP")
    Rel(sched, flow, "Starts")
    Rel(flow, task, "RunTask")
    Rel(task, db, "SQL")
    Rel(api, db, "SQL")
    Rel(worker, db, "SQL")
    Rel(iot, stream, "PutRecord")
    Rel(stream, consumer, "Reads in order per shard")
    Rel(consumer, api, "Same ingest function")
    Rel(worker, topic, "Publish after the row is stored")
```

`infra/README.md` maps each resource to Azure and Google Cloud, says when a simpler queue is enough and lists what the example leaves out.

## Components

```mermaid
flowchart LR
    subgraph intake[Two paths in]
        batch[batch.py<br/>pages, checkpoints, change set]
        live[live.py<br/>inbox, leases, attempts, dead letters, replay]
    end
    subgraph decide[One decision step]
        contract[contract.py<br/>validate, upgrade schema 1 to 2]
        matching[matching.py<br/>exact rules, candidates, guards]
        policy[policy.py<br/>note check before any model call]
        assist[assist.py<br/>context selection, one or two opinions]
        tools[tools.py<br/>typed tool registry]
        reconcile[reconcile.py<br/>decision, proposal or review item]
    end
    subgraph out[One way out]
        review[review.py<br/>approvals bound to a digest]
        executor[review.apply_approval<br/>checks again, applies once]
    end
    harness[harness.py<br/>versions, budgets, limits]
    store[(store.py)]
    notify[notify.py<br/>feed table and local file]
    batch --> reconcile
    live --> reconcile
    reconcile --> contract --> matching --> policy --> assist --> tools
    reconcile --> store
    review --> store
    executor --> store
    reconcile --> notify
    executor --> notify
    harness -.-> assist
```

The three adapters over the tool registry are the assisted step (three opinion tools as the `matcher` role), the MCP endpoint (`mcp_server.py`, six read-only tools as a viewer), and the command line (`record-steward tool`, tools by the caller's role, never the executor role). `tests/integration/test_tool_adapters.py` checks that the adapters give the same result and refuse the same calls.

## Trust boundaries

| Boundary | What crosses it | What is enforced |
| --- | --- | --- |
| Ledger to service, export | Pages of records | Record contract with a schema version. Unknown fields, unknown depots and unsupported versions are refused with a reason code and kept as dead letters |
| Ledger to service, events | One event per update | Body size limit, event id unique in the inbox, record contract as above, record version compared with the last one decided |
| Service to language model | One record, at most three catalog items, a computed comparison per field | Selection record with a reason code per field. A note that reads like an instruction stops the call. Caps on calls, tokens and time per record and per run |
| Language model to service | One tool call | Only the offered tools. The item must be one that was shown. Every cited relation must be the computed one. A link needs a tie and is refused when the serials differ or when maker and model both differ |
| Second opinion to first | Nothing | The second call does not see the first answer. Disagreement, a refused call or an abstention sends the record to a reviewer |
| Reviewer to executor | An approval record | Bound to the digest of what was shown, expires, cannot come from the person who started the import. The executor computes the proposal again from the stored record and item |
| Executor to catalog | One change | One effect row per proposal, in the same transaction as the catalog row |
| MCP client to service | Tool calls | Read-only tools only, host header allowlist, arguments validated as sent |

Identity in the demo is a header that names a fixture user. That is a stand-in for real authentication and is listed as a gap in `SECURITY.md`.

## Related pages

- `docs/architecture/sequences.md`: success and failure paths
- `docs/architecture/data-and-operations.md`: data ownership, retention, scaling, rollout and rollback
- `docs/adr/`: decisions and their costs
- `infra/README.md`: the Terraform example, the streaming variant and the cloud mapping
