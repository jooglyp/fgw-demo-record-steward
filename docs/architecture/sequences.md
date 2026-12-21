# Sequences

All data is synthetic. Every path on this page is covered by a test in `tests/regression` or by a probe in the evaluation. `docs/coverage.md` names the files.

## Success path, the scheduled import

```mermaid
sequenceDiagram
    autonumber
    actor Operator
    actor Reviewer
    participant API
    participant Store
    participant Worker
    participant Ledger as Ledger export
    Operator->>API: POST /api/imports
    API->>Store: run (started), job "advance"
    API-->>Operator: 202, run id
    Worker->>Store: lease the job
    loop each page
        Worker->>Ledger: read page from the saved cursor
        Worker->>Store: each valid record version, each invalid record as a dead letter
        Worker->>Store: checkpoint: cursor after this page, lease renewed
    end
    loop each record without a decision
        Worker->>Worker: match by rules, ask a model only if left open
        Worker->>Store: decision, and a proposal or a review item
    end
    Worker->>Store: change set digest over all proposals, run "awaiting_approval"
    Worker->>Store: notification import.awaiting_approval
    Reviewer->>API: GET /api/imports/{id}/proposals
    Reviewer->>API: POST decision: approve, digest
    API->>Store: one transaction: digest checked again, approval, proposals "approved", job "apply"
    Worker->>Store: lease the job
    loop each approved proposal
        Worker->>Worker: compute the change again from the stored record and the item as it is now
        Worker->>Store: one transaction: effect row, catalog row, link, proposal "applied"
    end
    Worker->>Store: run "completed", notification import.completed
```

The catalog is unchanged until step 17. A record that is not valid goes to the dead letters in step 6 with a reason code, and the page goes on. All pages are stored before the first record is decided, so a record that the export lists twice is decided once, in its latest version.

## Success path, a live event

```mermaid
sequenceDiagram
    autonumber
    participant Feed as Ledger feed
    actor Reviewer
    participant API
    participant Store
    participant Worker
    Feed->>API: POST /api/events
    API->>Store: inbox row, unique on the event id
    API-->>Feed: 202, offset, duplicate yes or no
    Worker->>Store: lease the event for 60 seconds
    Worker->>Worker: validate the envelope and the record
    Worker->>Store: is this version above the last one decided?
    Worker->>Worker: match by rules, ask a model only if left open
    Worker->>Store: decision and proposal, older proposal for this record "superseded"
    Worker->>Store: event "done" with its result, notification proposal.waiting
    Reviewer->>API: POST /api/proposals/{id}/decision: approve, digest
    API->>Store: approval, job "apply"
    Worker->>Store: one transaction: effect row, catalog row, link, proposal "applied"
    Worker->>Store: notification proposal.applied
```

The status page polls `GET /api/feed` and shows each notification as it is stored.

## Failure and recovery paths

### The same event is delivered twice

The inbox has a unique index on the event id. The second delivery finds the row, stores nothing and answers `duplicate: true`. If the producer sends the same record version under a new event id, the worker finds that the version was decided already and marks the event done with `DUPLICATE_VERSION`. No proposal is added in either case.

### Events arrive late or in the wrong order

The worker compares the record's version with the last version it decided for that ledger id. An older one is marked done with `STALE_VERSION` and changes nothing. A newer one replaces the open proposal for that record: the old proposal becomes `superseded`. This holds whichever of the two is decided last: a decision for a version that is no longer the newest stores its proposal as `superseded` at once. If a reviewer had approved the old proposal a moment before, the executor refuses it with `SOURCE_SUPERSEDED`. The scheduled import follows the same rule, so an event that overtakes the import, or the other way round, ends in the same state.

### The worker stops between saving and acknowledging

```mermaid
sequenceDiagram
    autonumber
    participant Store
    participant W1 as Worker 1
    participant W2 as Worker 2
    W1->>Store: lease event 12 until T+60 s
    W1->>Store: decision and proposal for the record
    Note over W1: the process is killed before it marks the event done
    Note over Store: event 12 is still "leased"
    W2->>Store: lease: nothing is free
    Note over Store: T+60 s, the lease ends
    W2->>Store: lease event 12, attempt 2
    W2->>Store: this version is decided already
    W2->>Store: event "done", result DUPLICATE_VERSION
```

The decision and the proposal are written in one transaction, keyed by ledger id and version. The second attempt finds them and adds nothing. The same holds for an import that stops while matching: the next attempt asks the store which records have no decision and goes on with those.

### An import stops part way

A page fails three times, for example because the ledger adapter cannot be reached. The run becomes `failed` with the reason and the cursor of the last finished page, and `import.failed` appears in the feed. An operator calls `POST /api/imports/{id}/resume`. The run goes on from the saved cursor. Pages that were finished are not read again. A worker that stops without reporting a failure is covered too: when the lease of the job has run out three times, the next worker fails the run with `RETRIES_EXHAUSTED:WORKER_STOPPED`, and it can be resumed in the same way. A long import renews its lease after every page and every decision, so a second worker does not take it while it is being worked.

### An event keeps failing

A transient failure puts the event back in the queue with its attempt count. After three attempts it moves to the dead letters with `RETRIES_EXHAUSTED` and the last reason code, and `event.dead_lettered` appears in the feed. An event whose worker stopped three times without reporting anything ends there too, with `RETRIES_EXHAUSTED:WORKER_STOPPED`. An event that is not valid moves there on the first attempt, because trying again would fail the same way. An operator can requeue a dead letter, which sets its attempts to zero. When the cause is gone, the event goes through and produces its proposal once.

### A record cannot be decided automatically

The rules find conflicting identifiers, or the model abstains, or its call is refused, or two opinions differ, or a budget runs out. In each case the record gets a review item with reason codes and the candidate items. A reviewer answers with link, new or dismiss. The answer becomes a proposal with an approval bound to its digest, and the executor applies it like any other. A record that failed on the way to a decision and was later answered by a reviewer changes the catalog once.

### The approval does not fit what the executor finds

| What changed after the approval | Executor result |
| --- | --- |
| A newer version of the record arrived | `SOURCE_SUPERSEDED` |
| The catalog item was changed by another proposal | `ITEM_CHANGED`, and a review item is opened |
| The item is now linked to another ledger id | `ITEM_LINKED_TO_ANOTHER_LEDGER_ID`, and a review item is opened |
| The approval is older than 15 minutes | `APPROVAL_EXPIRED`, and a review item is opened |
| The stored proposal is not what the record and the item give, or not the one that was approved | `PROPOSAL_CHANGED`, and a review item is opened |
| The proposals stored under a change set approval do not add up to the approved digest | `CHANGE_SET_CHANGED` for every proposal of the set, and a review item is opened for each |

A refusal is recorded on the proposal and shown in the feed as `proposal.refused`. Nothing is written to the catalog. The same two codes are also the answer to a reviewer who sends a digest that is no longer current: the decision is refused with status 409 and nothing is stored.

### The executor gives up

The executor's job fails three times, for example because the store cannot be written. `apply.failed` appears in the feed. For a change set the run goes to `apply_failed` and keeps its approved proposals. An operator calls `POST /api/imports/{id}/resume`, which queues the executor again for the same approval. Proposals that were applied before the failure are skipped. If the approval ran out in the meantime, the rest go back to a reviewer as review items. A single approved proposal has no run to resume: it is refused with `APPLY_FAILED` and a review item is opened.

### Two executors take the same approval

Both start a transaction. The first statement of the transaction is a write to the proposal row, which makes the second executor wait. When the first commits, the second reads the effect row that now exists and reports the same result without writing. A regression test runs two executors against one approval on SQLite. Two executors were not run against Postgres. `make smoke` has two reviewers approve one proposal at the same moment on Postgres, which shows that one approval is recorded and the change is applied once.

### An operator replays the event log

`POST /api/replay` queues every stored event again. Each one resolves to a decision that exists, so the replay adds no proposal and no catalog write. It exists so that a consumer bug can be fixed and the log run again.

### The language model fails

A reply without a tool call is asked for once more. A model error that looks transient is retried within the record's budget. An error that a retry will not mend, such as a rejected key or an exception inside a local runtime, is not retried. In both cases the record goes to review with `MODEL_FAILED` and a code, or with `MODEL_OUTPUT_MALFORMED` or a `BUDGET_` code. A model failure does not fail the event or the import the record belongs to.
