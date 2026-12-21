# Runbook: records are not getting through, or the catalog looks wrong

Synthetic data. This runbook is written against the local demo. The commands work with `make serve` or the compose stack on `http://127.0.0.1:8080`. Replace the user names with real identities in a real deployment.

## What the end states mean

| Where | State | Meaning |
| --- | --- | --- |
| Inbox | `queued`, `leased` | Waiting, or in a worker's hands until the lease ends |
| Inbox | `done` | Worked. The result says what happened: an outcome and a method, `DUPLICATE_VERSION` or `STALE_VERSION` |
| Inbox | `dead` | Will not be tried again. The result is a contract code, or `RETRIES_EXHAUSTED` with the last failure |
| Import | `awaiting_approval` | The change set waits for a reviewer. Nothing is written yet |
| Import | `completed`, `rejected` | A reviewer decided. `completed` lists what was applied and what was refused |
| Import | `failed` | A page failed three times, or the worker stopped three times. The run keeps its cursor and can be resumed |
| Import | `apply_failed` | The change set was approved and the executor gave up. The approved proposals are kept and the run can be resumed |
| Proposal | `proposed`, `approved`, `applied` | Waiting, approved and queued for the executor, written to the catalog |
| Proposal | `refused`, `rejected`, `superseded` | The executor would not apply it, a reviewer said no, a newer record version replaced it |
| Review item | `open`, `resolved`, `superseded` | Waiting for a reviewer, answered, replaced by a newer record version |

## Step 1: is the service up

```bash
curl -s http://127.0.0.1:8080/readyz
curl -s -H 'X-Demo-User: viewer-1' http://127.0.0.1:8080/api/status
```

`/readyz` answers 503 when the store cannot be reached, or when the API runs the worker itself and that thread has stopped. With a separate worker, as in the compose stack, `/readyz` does not look at it: the worker touches a heartbeat file that its container health check reads, so look at `docker compose ps` for its state. In `/api/status`, a growing number under `inbox.queued` or `jobs.queued` with a ready service means the worker is alive and slower than the feed, or stuck on one item.

## Step 2: what do the notifications say

```bash
curl -s -H 'X-Demo-User: viewer-1' http://127.0.0.1:8080/api/feed
```

Read the newest entries of severity `error` and `warning` first. The kind tells you which step below applies: `event.dead_lettered` is step 3, `import.failed` is step 4, `proposal.refused` and `apply.failed` are step 5.

## Step 3: events are in the dead letters

```bash
curl -s -H 'X-Demo-User: operator-1' http://127.0.0.1:8080/api/dead-letters
```

| Result | Cause | What to do |
| --- | --- | --- |
| `EVENT_INVALID`, `SCHEMA_INVALID`, `UNKNOWN_DEPOT`, `UNKNOWN_CATEGORY` | The producer sent something outside the contract | Tell the owner of the ledger. Requeuing will fail the same way |
| `SCHEMA_DRIFT` | A record has a field the contract does not know | The producer added a field without a new schema version. Agree a version, add an upgrade function, deploy, then requeue |
| `SCHEMA_UNSUPPORTED` | A schema version the service does not know | As above |
| `RETRIES_EXHAUSTED:<code>` | The event is fine and a dependency failed three times | Fix the cause named by the code, then requeue |
| `RETRIES_EXHAUSTED:WORKER_STOPPED` | The worker stopped three times while it held this event and reported nothing | Read the worker's log for the offset. If the event makes the worker stop, do not requeue it before that is fixed |

Requeue one dead letter by its offset. Its attempts start again at zero.

```bash
curl -s -X POST -H 'X-Demo-User: operator-1' http://127.0.0.1:8080/api/dead-letters/12/requeue
```

Records of an import that fail the contract are also kept as dead letters, with the same codes. A later import does not add them a second time.

## Step 4: an import failed

```bash
curl -s -H 'X-Demo-User: operator-1' http://127.0.0.1:8080/api/imports
curl -s -H 'X-Demo-User: operator-1' http://127.0.0.1:8080/api/imports/<run_id>/audit
```

The run's outcome names the reason, for example `RETRIES_EXHAUSTED:LEDGER_TIMEOUT`, and the number of pages that were finished. When the cause is gone, resume the same run. It continues after the last finished page.

```bash
curl -s -X POST -H 'X-Demo-User: operator-1' http://127.0.0.1:8080/api/imports/<run_id>/resume
```

Do not start a second import to get around a failed one. It would work, because records that were decided resolve to the decisions they have, but the failed run would stay open and its change set would never be approved.

## Step 5: an approved change was not applied

If the feed shows `apply.failed`, the executor's job failed three times. Its code names the last failure. For a change set the import is in `apply_failed`: fix the cause and resume the run, as in step 4. The same approval is used, what was applied before is skipped, and if the approval ran out in the meantime the rest come back as review items. For a single proposal the refusal is `APPLY_FAILED` and a review item was opened.

```bash
curl -s -H 'X-Demo-User: reviewer-1' http://127.0.0.1:8080/api/proposals/<proposal_id>
```

| Refusal | Cause | What to do |
| --- | --- | --- |
| `SOURCE_SUPERSEDED` | A newer version of the record arrived after the approval | Nothing. The newer version has its own proposal |
| `ITEM_CHANGED`, `ITEM_LINKED_TO_ANOTHER_LEDGER_ID`, `ITEM_EXISTS` | The catalog changed between proposal and approval | A review item was opened for the record. Answer it |
| `APPROVAL_EXPIRED` | The executor reached the approval more than 15 minutes after it was given | A review item was opened. Check why the worker was slow (step 1) |
| `APPLY_FAILED` | The executor's job for a single proposal failed three times | A review item was opened. Fix the cause named in the `apply.failed` notification, then answer it |
| `CHANGE_SET_CHANGED`, `PROPOSAL_CHANGED` as an answer with status 409 | The reviewer sent a digest that is no longer current | Load the change set or the proposal again and decide on what it shows now |
| `CHANGE_SET_CHANGED`, `PROPOSAL_CHANGED` as a stored refusal | What is stored under the approval is not what was approved, or not what the record and the item give. This does not happen in normal operation | Review items were opened. Find out what wrote to the proposals table before answering them |

## Step 6: the catalog looks wrong

Find out how the item got its values. Every change has a proposal, a decision and an approval.

```bash
uv run record-steward tool catalog_item --user viewer-1 --role viewer --args '{"item_id": "itm-0031"}'
curl -s -H 'X-Demo-User: viewer-1' http://127.0.0.1:8080/api/imports/<run_id>/audit
```

The decision of the record names its method. `exact` and `known_link` came from the rules. `assisted` came from a model, and the decision lists the prompt ids and the model id.

- A wrong change from an **assisted** decision: set `RECORD_STEWARD_MATCH_MODE=rules` and restart the API and the worker. From then on every ambiguous record goes to a reviewer, and an import that asks for an assisted mode is refused with `MATCH_MODE_NOT_ENABLED`. This needs no deployment and is the first thing to do when assisted decisions are in doubt.
- A wrong change from a **rule**: the rule is wrong or the ledger's data is. Stop approving change sets until that is understood.
- Put the item right through a new proposal. There is no way to edit the catalog around the approval step, and a rollback of the image does not undo a change.

## Step 7: confirm recovery

- `/readyz` answers 200.
- `/api/status` shows no growing queue, and the dead letters hold only items someone has looked at.
- A replay adds nothing: run the command below as an operator, then the proposal counts and `effects_applied` in `/api/status` are unchanged.

```bash
curl -s -X POST -H 'X-Demo-User: operator-1' -H 'Content-Type: application/json' -d '{}' http://127.0.0.1:8080/api/replay
```

## After the incident

Write down the trace id of one failing item (`uv run record-steward trace --trace-id <id>` prints it as a tree), the reason codes and what was done. If a model decision was wrong, add the record as a labelled case to the generator and run `make eval`, so that the next change to a prompt or a model is measured against it.
