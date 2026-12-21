# Security

This is a demonstration project that runs on one machine with synthetic data. It has not been reviewed for production use.

## Reporting a problem

Open an issue on the repository. Do not include secrets or personal data in the report. There is no private reporting channel and no response time is promised.

## What to keep in mind when running it

- **There is no sign-in.** A request names a fixture user in the `X-Demo-User` header and the service believes it. Roles are enforced after that, so the checks on who may start an import, approve a change or replay events are real, and the identity behind them is not. Do not expose the port beyond your machine. `make serve` and the compose file bind to 127.0.0.1.
- The compose database password has a default that is fit for a local demo only.
- `make model-bootstrap` downloads a model file from Hugging Face. Nothing else in the repository calls the network, and the default profile needs no download.
- The "depot ledger" is two files in `fixtures/`. No connector to a real system exists in this repository.

## Controls the repository demonstrates

Each of these is checked by a test, by an evaluation probe or by `make smoke`. The file names are in `docs/coverage.md`.

| Control | How |
| --- | --- |
| Nothing changes the catalog without an approval | The import and the event path only write proposals. One function writes to the catalog, and it runs only for an approved proposal |
| A model cannot write, approve or apply | The model is offered three tools, and each one only records an opinion. The tools that decide and apply belong to other roles, and the registry refuses a call from the wrong role |
| A model's claim is checked before it counts | A proposed link must name an item the model was shown and cite relations that code computed. A link is refused when the serial numbers differ or when maker and model both differ, whatever the model says |
| Two opinions that disagree authorize nothing | In the two-opinion mode a record is proposed automatically only when both opinions make the same accepted call. Anything else goes to a reviewer |
| The person who starts an import cannot approve it, and the person who sends an event cannot approve what follows from it | Checked when the reviewer's decision is recorded. The executor acts only on a stored approval and does not check the person again |
| One import cannot switch on a model | The service setting is the ceiling for the matching mode. A request may ask for less |
| An approval covers one change set or one proposal, for a limited time | Bound to the digest of what the reviewer was shown, expires after 15 minutes by default. The executor computes the change again from the stored record and the item, writes what it computed, and refuses if the record, the item or the digest changed |
| An approved change is applied once | Unique effect key per proposal, written in one transaction with the catalog row. The transaction takes the row lock before it reads |
| An event delivered twice, late or out of order adds nothing | Event ids are unique in the inbox, and a record version at or below the last one decided is ignored |
| Text in a ledger note cannot instruct the model unnoticed | A note that addresses the reader, names a tool or asks to skip review sends the record to a reviewer before any model call. These are pattern checks and can be evaded; see the gaps below |
| A model sees the fields it needs and no more | Each call has a selection record that lists every field as included or excluded with a reason code. At most three candidate items are shown |
| Record values stay out of logs | The audit trail, the notifications and the trace attributes hold ids, counts and reason codes. An evaluation check searches traces and notifications for record values |
| A request body has a size limit | An event body over 16,000 bytes is refused. A note over 240 characters, or a control character in any text field, fails the record contract |
| The MCP endpoint is read-only and rejects unknown host names | Six read-only tools. Host allowlist against DNS rebinding, tested with a request under another host name |
| Containers run without privileges | Non-root user 10001, read-only root file system, all capabilities dropped. `make smoke` checks all three in the running containers |
| No secret is committed | `.env` is ignored, `make secrets-scan` runs gitleaks over the tree and the history |

## Known gaps

- No authentication, no TLS and no rate limiting.
- The note check is a short list of patterns. A determined person can phrase around it. What it protects against is limited in any case, because a model has no tool that changes state and its call is checked by code.
- A reviewer who approves a change set without reading it lets a wrong proposal through. The evaluation measures this on purpose: its simulated reviewer approves every automatic proposal unread, so a false link shows up as a wrong catalog change. Nothing in the service verifies that a person read what they approved.
- The catalog in this demo is a table in the application's own database. Writing to a real system of record would need its own idempotency key and its own failure handling.
- Dead letters keep the raw body of an event that could not be read, so that an operator can look at it. With real data that body could hold sensitive values and would need a retention rule.
- Dependencies are pinned in `uv.lock` and their licences are checked. There is no vulnerability scan in CI.
- The Terraform example has been validated and never applied. Its security groups and roles have not been tested against a real account.
