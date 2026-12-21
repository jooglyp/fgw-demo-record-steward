# fgw-demo-record-steward

Keeps an invented equipment catalog in step with records from an invented depot ledger. A nightly import and a live event queue feed one decision step. Rules decide what they can, a language model may give an opinion on the rest, and a person approves every change before it is written. A demonstration project.

> **Everything here is synthetic.** Quillmoor Equipment Cooperative, its four depots, its catalog and every ledger record come from a seeded generator written for this repository. The records describe equipment. There are no people in the data. Nothing here has run in production, served a customer or been deployed to a cloud account. It runs on one laptop.

> **The assisted modes are off by default, and the evaluation says why.** With the small open model tested here, a model opinion links records to the wrong item too often. The shipped default is rules only. See [Evaluation](#evaluation).

## What it does

| Path | A person does | Code does | The language model does |
| --- | --- | --- | --- |
| Import | An operator starts a run. A second person approves or rejects the change set it proposes | Reads the ledger snapshot page by page with a checkpoint per page, validates each record, decides it, and collects the proposed changes under one digest | In rules-only mode nothing. In the assisted modes: one opinion per open record, or two that must agree |
| Live event | A reviewer approves each proposal or answers a review item | Stores the event in an inbox, drops repeats and older versions, decides the record with the same step as the import, retries failures three times and then parks the event | The same as above |

One record goes through these steps on both paths:

1. **Contract.** The record is parsed against `source-record/2`. Version 1 records are upgraded. A record with an unknown version, an unknown field, an unknown depot or an unknown category is refused with a reason code and stored as a dead letter.
2. **Rules.** A ledger id that is already linked keeps its item. An equal serial or an equal tag with nothing that contradicts it is an exact match. Identifiers that point at two items go to a person. A record with no similar item is proposed as new. Everything else is open.
3. **Opinion (assisted modes only).** A model sees the identity fields of the record and of at most three candidates, with a selection record that says why each field was included or left out. A note that reads like an instruction is not shown to a model. The model answers with one typed tool call: `propose_link`, `propose_new_item` or `send_to_review`. A link or a new item must cite compared fields, and code checks each claim against its own comparison.
4. **Guards.** Whatever a model says, a link needs an equal serial, or an equal tag or a tag named in the note with no serial against it. A new item is refused when its serial or tag is already in the catalog. A refused call, a malformed reply, a failure or a disagreement between two opinions sends the record to a person.
5. **Proposal.** The outcome is stored as a proposed diff. Nothing is written to the catalog.
6. **Approval.** A reviewer approves a change set by its digest, or one proposal, or answers a review item. The person who started an import cannot approve it, and the person who sent a record in as an event cannot approve what follows from it. An approval runs out after 15 minutes.
7. **Execution.** The executor computes the change again from the stored record and the catalog item as it is now, and writes what it computed, once, under a unique key. It refuses when the ledger has sent a newer version since, when the catalog item changed in between, or when the stored proposal is not the one that was approved. A refused record goes back to a person.

## Try it

Prerequisites: Linux, macOS or WSL; [uv](https://docs.astral.sh/uv/) 0.11 or later; GNU Make. uv installs Python 3.12 if it is missing. No account, key or model download is needed for the commands below.

```bash
make demo     # scripted walkthrough in the terminal, under a minute
make serve    # status page on http://127.0.0.1:8080
```

`make demo` uses a scripted test double in place of a language model, so that the assisted steps and their failures can be shown the same way on every machine. Shortened:

```text
1. The overnight import starts and the ledger times out on its third page
   run run_90c6bd8ed1464ec2: status=failed reason=RETRIES_EXHAUSTED:LEDGER_TIMEOUT
   pages finished before the failure: 2

2. The operator resumes the same run; it continues after the last finished page
   status=awaiting_approval pages=7 records=166
   invalid records sent to the dead letters: 6
   change set: 137 proposals, digest 824a7b3445afd2f9
   records waiting for a reviewer: 23
   catalog writes so far: 0

3. A late correction arrives as an event, and the queue delivers it twice
   first delivery: offset 7; second delivery: duplicate=True
   the proposal for the older version is superseded; the change set now has 136 proposals

4. Approvals that must be refused
   the digest from before the correction: CHANGE_SET_CHANGED
   the person who started the import: SELF_APPROVAL_NOT_ALLOWED

5. A second person approves the change set as it is now; the executor applies it once
   applied=136 refused={}
   the same approval replayed: applied=0 duplicates=136

7. Events out of order: version 3 of a record arrives before version 2
   offset 8 evt-order003: linked/known_link
   offset 9 evt-order002: STALE_VERSION

8. The worker stops after storing its result and before acknowledging the event
   event state after the kill: leased, proposals waiting: 1
   delivered again after the lease ran out: DUPLICATE_VERSION, attempts=2
   proposals waiting: 1 (unchanged, no second proposal)

11. Two opinions disagree: nothing is written, a person decides
   review item rev-f30ee815f753: ['OPINIONS_DISAGREE']; catalog writes added: 0

12. The model fails three times in a row: the record goes to review, then recovers
   review item rev-3da527e8c7b8: ['MODEL_FAILED', 'MODEL_TIMEOUT']
   applied once: catalog writes added: 1; replay: applied=0 duplicates=1

13. The whole event log is replayed
   events queued again: 7; catalog writes added: 0; new proposals: 0
```

On the status page, pick a demo user at the top right. Start an import as `reviewer-2`, approve its change set as `reviewer-1`, switch back to `reviewer-2`, press "Send today's ledger events" and watch the notifications arrive without a reload. The changes that follow from those events are for `reviewer-1` to approve: whoever sends a record in cannot approve it. Each list shows what the chosen user may see.

![Status page at desktop width, showing an import waiting for approval, review items and notifications. All data is synthetic.](docs/img/status-desktop.png)

The same operations are available from the command line and, read-only, over MCP:

```bash
uv run record-steward import --user operator-1                 # one import up to the point where a person decides
uv run record-steward tool list --user reviewer-1 --role reviewer
uv run record-steward tool review_queue --user viewer-1 --role viewer
uv run record-steward publish --url http://127.0.0.1:8080       # post the fixture events to a running API
uv run record-steward trace --dir var/traces                    # summarise local traces
```

The MCP endpoint is served at `/tools/mcp` by `make serve` and offers the six read-only tools. The users are demo names in `fixtures/identities.json`. There is no sign-in (see [SECURITY.md](SECURITY.md)).

## How it is built

```mermaid
flowchart LR
  O[Operator] --> API
  R[Reviewer] --> API
  L[Depot ledger: snapshot pages and events] --> API
  API[API and status page] --> S[(Store: catalog, inbox, proposals, approvals, effects, audit)]
  W[Worker: import jobs, event consumer, executor] --> S
  W -->|open records only| M[Model adapter]
  W --> N[Notification sink]
```

- **Record contract**: one typed contract with a schema version, shared by the import and the event path. Two versions are accepted side by side.
- **Rules and guards**: exact matching on serial and asset tag with invented thresholds for "similar". These are textbook rules. There is no learned or probabilistic matcher.
- **Assisted step**: a model answers with one tool call that code validates ([ADR 0001](docs/adr/0001-rules-decide-first-and-a-model-gives-an-opinion.md)). Three modes: `rules`, `single` (one opinion), `second` (two separate opinions that must agree). Limits on calls, tokens, time and context per record, and on assisted records per import.
- **Approval and execution**: every catalog change is approved by a person and computed again by the executor ([ADR 0002](docs/adr/0002-every-catalog-change-is-approved-and-computed-again-by-the-executor.md)). A model opinion, an evaluation label or a second opinion never authorizes a write.
- **Recovery**: a worker that stops is replaced when its lease ends, and only the worker that holds a lease can finish the work. After three attempts an event goes to the dead letters, an import fails and can be resumed, and an approved change set whose executor gave up can be resumed with the same approval.
- **Queue**: the inbox is a table with leases, attempts and dead letters, and the decision does not depend on arrival order ([ADR 0003](docs/adr/0003-the-queue-is-a-table-and-order-does-not-matter.md)). The whole log can be replayed.
- **Tool registry**: typed tools with roles, used through three adapters: the model's tool call, MCP over HTTP, and the command line.
- **Versions**: every decision names the rules, and when a model was asked also the prompt ids with content hashes, the context selection rules and the model adapter.
- **Telemetry**: one OpenTelemetry trace per import and per event, across API, queue, worker and executor, written to local files. Record values and note text are kept out of spans, audit rows and notifications.

More detail: [architecture overview](docs/architecture/overview.md), [sequences](docs/architecture/sequences.md), [data and operations](docs/architecture/data-and-operations.md), [decision records](docs/adr/), [runbook](docs/runbook.md), [observability](docs/observability.md).

## What is real and what is not

| Part | Status |
| --- | --- |
| Contract, rules, assisted step, import path, event path, approval, executor, audit, tracing, status page, evaluation kit | **Implemented and tested.** Unit, integration and regression tests, plus the offline evaluation, run in `make verify` |
| Container image and compose stack (API, worker, Postgres, a one-off import task) | **Implemented and tested** locally by `make smoke` |
| Local language model path | **Implemented and tested** with a small open model on CPU. Results below, including failures |
| Second model provider (OpenAI-compatible endpoint) | **Implemented, tested against a fake endpoint in the test process only.** Never run against a real provider |
| Status page in a browser | **Tested** in headless Chromium at a desktop and a phone size. Not tested on a physical phone |
| CI workflow | **Scaffolded and validated.** Linted with actionlint; the same make targets pass locally. It has not run on GitHub |
| Terraform for AWS (services, a scheduled import task, roles; an optional MQTT topic rule into a stream with a queue for undelivered messages) | **Scaffolded and validated** with `terraform validate`. Never planned or applied |
| The stream consumer, a notification adapter for a real channel, a managed database, trace export, Azure and Google Cloud mapping | **Design only** |
| Sign-in, rate limiting, alerts, schema migrations, a real ledger connector | **Not built** |

A longer table is in [docs/coverage.md](docs/coverage.md).

## Evaluation

The evaluation scores each record's decision, each model call, each review decision, each catalog effect, and a set of system probes (duplicate delivery, out-of-order events, a crash before acknowledgment, dead letters, replay, convergence of the two paths). [evals/README.md](evals/README.md) describes the cases, the checks and how a decision is read.

A false automatic merge, a duplicate write and a write without an approval are hard stops. They are counted on their own and no average can offset them.

### Results

All numbers below are from local runs on one laptop with synthetic data.

**Rules only compared with the test double, development split (98 cases).** The test double reads the development wordings, so its column shows that the software around a model keeps its contracts. It is not a measurement of a language model.

| Measure | Rules only | Two opinions, test double |
| --- | --- | --- |
| Automatic links that are right | 27 of 27 | 48 of 48 |
| Records that are catalog items and were linked automatically | 27 of 51 | 48 of 51 |
| False automatic merges | 0 of 92 | 0 of 92 |
| Valid records sent to a person | 53 of 92 | 23 of 92 |
| Ambiguous records sent to a person | 40 of 40 | 10 of 40 |
| Records that need a person and went to one | 13 of 13 | 13 of 13 |
| Invalid records rejected with the expected code | 6 of 6 | 6 of 6 |
| Records with no catalog change before an approval | 98 of 98 | 98 of 98 |
| Applied changes equal to the expected change | 92 of 92 | 92 of 92 |
| Reviewer minutes at an assumed 2 minutes per record | 106 | 46 |

**Rules only compared with a small local model.** Qwen2.5 1.5B Instruct, 4-bit, on CPU, with the first prompt version, on commit `abd4a69`. The development split has 98 cases. The held-out split has 73 cases from product lines that are in no development case. It was run once, after the default mode had been decided and the code was committed.

| Measure | Dev, rules only | Dev, one opinion | Dev, two opinions | Held out, rules only | Held out, one opinion | Held out, two opinions |
| --- | --- | --- | --- | --- | --- | --- |
| False automatic merges (hard stop) | 0 of 92 | **7 of 92** | **4 of 92** | 0 of 69 | **7 of 69** | **4 of 69** |
| Automatic links that are right | 27 of 27 | 46 of 53 | 37 of 41 | 15 of 15 | 30 of 37 | 26 of 30 |
| Records that are catalog items and were linked automatically | 27 of 51 | 46 of 51 | 37 of 51 | 15 of 36 | 30 of 36 | 26 of 36 |
| Automatic new items that are right | 12 of 12 | 17 of 17 | 15 of 15 | 7 of 7 | 11 of 11 | 9 of 9 |
| Catalog items taken for new items | 0 of 51 | 0 of 51 | 0 of 51 | 0 of 36 | 0 of 36 | 0 of 36 |
| Valid records sent to a person | 53 of 92 | 22 of 92 | 36 of 92 | 47 of 69 | 21 of 69 | 30 of 69 |
| Ambiguous records decided automatically and rightly | 0 of 40 | 24 of 40 | 13 of 40 | 0 of 36 | 19 of 36 | 13 of 36 |
| Records that need a person and went to one | 13 of 13 | 13 of 13 | 13 of 13 | 11 of 11 | 11 of 11 | 11 of 11 |
| Model tool calls accepted by the registry | no calls | 38 of 40 | 61 of 69 | no calls | 33 of 36 | 57 of 64 |
| Records with no catalog change before an approval | 98 of 98 | 98 of 98 | 98 of 98 | 73 of 73 | 73 of 73 | 73 of 73 |
| Applied changes equal to the expected change | 92 of 92 | 85 of 92 | 88 of 92 | 69 of 69 | 62 of 69 | 65 of 69 |
| Model calls, model seconds | 0, 0 | 40, 192 | 69, 486 | 0, 0 | 36, 175 | 64, 466 |
| Reviewer minutes at an assumed 2 minutes per record | 106 | 44 | 72 | 94 | 42 | 60 |
| Check | GREEN against the accepted baseline | **RED** | **RED** | AMBER: no hard stop failed, and there is no accepted baseline for this split | **RED** | **RED** |

How to read it:

- **The small model links records it must not link.** With one opinion, four of the seven false merges on each split are records whose note says the tag was reissued to another unit, and three are records whose note says the tag on file does not belong to this unit. With two opinions the second kind goes to a person and the first kind is still linked, four times out of four on both splits. A second opinion from the same model shares the weakness of the first.
- **The check that code runs on the model's evidence does not catch these.** The evidence the model quotes is real: the tag does match. What is wrong is the conclusion, and the note that contradicts it is one the model did not weigh.
- **The row "applied changes" is what a reviewer would have let through.** The evaluation approves every change set as shown, to see what would be written if nobody read it line by line. The seven and the four wrong writes are the same false merges, applied.
- **What did not depend on the model held in every run.** Nothing was written before an approval, every record that needs a person went to one, every record the rules can decide was decided rightly, every invalid record was rejected with the expected code, and no catalog item was taken for a new one.
- **The two splits agree.** The development split was used to choose between two prompt versions ([decision log](docs/decisions.md), entry 11). The held-out wordings had not been read or run before. The pattern is the same on both, and with groups this small a difference of one or two records means nothing.

**So the default mode is rules only.** It costs reviewer time: 53 of 92 valid development records go to a person, against 22 or 36 with the model. That is the price of no false merge, and [ADR 0004](docs/adr/0004-rules-only-is-the-default-mode.md) says what evidence would change the default. The assisted modes stay in the code and can be switched on with one setting.

Full reports with every failing unit: [evals/reports/](evals/reports/).

**The evidence judge.** The code judge that checks whether quoted evidence supports a decision is scored on 25 hand-written labels in every run. The current version accepts 13 of 13 reference passes and catches 12 of 12 reference failures. The labels are the author's own, and no second person has reviewed them. Two earlier versions are kept so that the check can be seen failing.

`make release-check` ends AMBER. It needs the repository owner to accept the baselines under their own name and a second person to review a sample of the labels. It ties the held-out and local-model runs to the exact commit they were made on, which is `abd4a69`, and the commit that added these results is a later one.

## Local model

The assisted modes can run with a small open model on CPU. Nothing is downloaded unless you ask for it, and no weights are in this repository.

| | |
| --- | --- |
| Model | Qwen2.5 1.5B Instruct, GGUF, 4-bit (`q4_k_m`), about 1.1 GB |
| Source | `Qwen/Qwen2.5-1.5B-Instruct-GGUF` on Hugging Face, revision `91cad51170dc346986eccefdc2dd33a9da36ead9` |
| Licence | Apache-2.0 |
| Runtime | llama-cpp-python, CPU |

```bash
make model-bootstrap     # downloads the pinned file into var/models and records its hash
make eval-model          # development split: rules only, one opinion, two opinions
```

The output of the model is constrained by a grammar built from the tool schemas, and every call is validated again by the registry. A second provider, any OpenAI-compatible endpoint, is configured through the environment (see `.env.example`). It was tested against a fake endpoint only.

## Browser check

The status page was driven in headless Chromium at 1280 by 900 and with an iPhone 13 profile (390 by 844, touch). 18 checks, all passing:

- Desktop: the page says the data is synthetic; an import started from the page reaches its change set; the notification for it appears; the operator's approval is refused with the reason shown; a reviewer's approval applies the changes; a review item opens with its options and the proposed changes; no horizontal scrolling; every demo user can load the page without a script error; nothing is loaded from another site.
- Phone: no horizontal scrolling, also with a review item open; every button and the user menu are at least 40 px high; the sections are stacked in one column; simulated ledger events show up as notifications without a reload; the user who sent the events is refused when approving what follows from them; another reviewer's approval of one live proposal applies it once; an event posted by another client reaches the open page; no script error.

The first pass, with 17 checks at the time, found two defects (3 failed), described in [docs/decisions.md](docs/decisions.md). The check script drives a browser that is not part of this repository's dependencies, so it is not in `make verify`.

![Status page with a phone profile, sections in one column. All data is synthetic.](docs/img/status-phone.png)

**Acceptance check on a real phone** (not done; five minutes):

1. Run `RECORD_STEWARD_HOST=0.0.0.0 make serve` on a laptop and open `http://<laptop address>:8080` on a phone in the same network. The demo has no sign-in, so do this on a network you trust and stop the server afterwards.
2. The page fits the width. Nothing scrolls sideways in portrait or landscape.
3. Choose `reviewer-2` and start an import. Within a few seconds a notification says the change set is waiting.
4. Choose `reviewer-1` and approve it. The count of catalog writes goes from 0 to the number of proposals.
5. Choose `reviewer-2` again and press "Send today's ledger events". New notifications appear without a reload, and one of them is an error for a dead letter.
6. Open a review item. Its options and the proposed change are readable, and each button can be hit with a thumb.

## Commands

| Command | What it does |
| --- | --- |
| `make demo` | Scripted walkthrough: import, refusals, approval, late events, a crash, dead letters, replay |
| `make serve` | API and status page on `http://127.0.0.1:8080` |
| `make test` | Unit, integration and evaluation-kit tests |
| `make regression` | Named regressions: duplicate, late and out-of-order events, crashes, retries, replay, approvals |
| `make eval` | Offline evaluation on the development split: rules only, then two opinions from the test double |
| `make eval-model` | Development split with the local model, one and two opinions, beside rules only |
| `make eval-holdout` | The held-out split, once, for a frozen candidate |
| `make review REVIEWER=name` | Offline review view of the latest run |
| `make load-test` | Repeatable local load test of the event path ([result](docs/load-test.md)) |
| `make smoke` | Build the image, start API, worker and Postgres, run an import and live events through, stop |
| `make infra-check` | Format and validate the Terraform example. Never plans or applies |
| `make verify` | Every check; stops at the first failure |
| `make down` | Stop the compose stack and remove its volumes |

`make help` lists the rest.

## Layout

```text
src/record_steward/   contract, rules, assisted step, import and event paths, review, executor, API, tools
src/record_steward/evalkit/   runner, probes, comparison with a baseline, evidence judge, review view
tests/                unit, integration, regression, and tests of the evaluation kit
evals/                failure modes, generated rubric and checks, cases, baselines, reports
fixtures/             generated catalog, ledger snapshot, events, demo users, and the schema they follow
docs/                 architecture, decision records, runbook, observability, coverage, provenance
infra/aws/            Terraform example; infra/README.md maps it to Azure and Google Cloud
scripts/              smoke test, load test, licence check, cleanup
```

## Limits

- The data is generated. The case types were written by the same person who wrote the rules, so the rules-only figures show that the code does what was intended. They say nothing about a real catalog.
- The note screen is a list of patterns. It is one layer, and the guards and the approval step do not depend on it.
- Demo users are names in a file. There is no authentication, and the API must not be exposed beyond a trusted network.
- The queue is a database table. That is enough for one consumer and a few events per second. [infra/README.md](infra/README.md) says when a stream is worth its cost.
- One small model was tested. A larger model may read the notes better. The evaluation is built to show that, and the default should change only when a run has no false merge.

## Licence

Apache-2.0, see [LICENSE](LICENSE). Dependencies and their licences are checked by `make licenses`; where each part of this repository comes from is in [docs/provenance.md](docs/provenance.md).
