# 2. Every catalog change is approved by a person and computed again by the executor

Status: accepted. Implemented and tested.

## Context

Both paths end with a proposed change to the catalog: link this ledger record to that item and update these fields, or create a new item. Something has to turn a proposal into a change. If the path that decides also writes, a bug in a rule or a wrong model opinion changes the catalog with nobody looking. If a person approves and the stored proposal is then applied as it is, the catalog may have changed in between, or a newer version of the record may have arrived.

## Decision

Three separate steps, each with its own record.

1. **Propose.** The import and the event path write a decision and a proposal. A proposal holds the item, the catalog version it was computed against and a before and after value for each changed field. Its digest covers all of that.
2. **Approve.** A person with the reviewer role approves a change set by its digest, a single proposal by its digest, or answers a review item, which creates a proposal and its approval together. The person who started an import cannot approve its change set or answer its review items, and the person who sent a record in as an event cannot approve what follows from it. An approval names the reviewer and expires. The approval, the new state of the proposals and the executor's job are written in one transaction, and the digest of a change set is computed again inside it.
3. **Apply.** The executor is a code path with no human and no model input. It reads the approval and checks that the proposals stored under it still add up to the approved digest. For each proposal it computes the change again from the stored record version and the catalog item as it is now, and compares the digest with the stored one. The values it writes are the ones it computed; the stored list of changes is not read. It refuses when a newer record version exists, when the item changed, when the item is now linked to another ledger id, when the digests differ, or when the approval expired. It then writes the effect row, the catalog row and the link in one transaction. The effect row is unique on the proposal id, and the transaction takes the proposal's row lock before it reads.

A label saved in the evaluation's review view is a separate record in a separate file. Nothing in the executor reads it.

## Consequences

- A catalog change can be traced to a ledger record version, a decision with its rules and model versions, an approval and a reviewer.
- An approval used twice, or taken by two workers at once, changes the catalog once. The second attempt finds the effect row and reports the first result.
- An approval given before the world changed is refused. For every refusal except a newer record version a review item is opened so that the record is not lost.
- An executor job that fails three times leaves something a person can act on. The run of a change set goes to `apply_failed` and an operator resumes it with the same approval. A single proposal is refused with `APPLY_FAILED` and goes back to a reviewer.
- Every change needs a person, including the ones the rules decide exactly. The change set lets a reviewer approve an import in one step, which keeps this bearable and also means a reviewer may approve without reading. The evaluation's simulated reviewer does exactly that, so that a wrong proposal is counted as a wrong catalog change.
- There is no faster path for urgent corrections.

## Alternatives considered

- **Apply exact matches automatically and ask a person only for the rest.** Much less reviewer time. It was left out because the rule of this demo is that only an explicit review changes the catalog, and because "exact" depends on rules that can be wrong.
- **Apply the stored proposal without computing it again.** One less computation. A proposal that was tampered with, or computed against an item that has since changed, would be carried out. `tests/regression/test_execution_and_recovery.py` rewrites the stored list of changes after the approval and expects the approved change to be written and the rewritten one ignored. It rewrites the stored digest, item and kind and expects a refusal and a review item.
- **Optimistic check only, no row lock.** It works on Postgres. On SQLite the reads ran before the write lock was taken, and the executor that lost a race reported that the item had changed, which would have opened a false review item. A test runs two executors against one approval.
