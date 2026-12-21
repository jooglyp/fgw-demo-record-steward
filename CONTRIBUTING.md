# Contributing

This is a demonstration project. Issues and pull requests are welcome, and replies may be slow.

## Ground rules

1. **Synthetic data only.** Every fixture, case, label and example in this repository is invented. The cooperative, its depots, the makers, the equipment and the serial numbers do not exist. Do not add real inventory, real organisations, records about people, or data derived from any of them. New fixtures come from the seeded generator in `src/record_steward/synth`, and `fixtures/MANIFEST.json` records their hashes.
2. **No secrets.** Do not commit keys, tokens, `.env` files, state files, traces or run outputs. `make secrets-scan` checks the tree and the history.
3. **State what was run.** A pull request should say which `make` targets were run and what they printed. If a check was skipped, say so.
4. **Dependencies and models need a licence.** Add new ones to `docs/provenance.md` with their source and licence. `make licenses` must pass.

## Setup

```bash
make install      # locked dependencies into .venv
make demo         # scripted walkthrough
make verify       # every check; needs Docker and Terraform
```

Without Docker or Terraform, run the parts: `make lint types test regression eval licenses`.

## Changing behaviour

- **A bug in the import path, the event path or the executor.** Add a failing test under `tests/regression` first, then fix it.
- **A matching rule or a guard.** The rules in `src/record_steward/matching.py` decide what is exact, what goes to a person and what a model may be asked. Add the case to the generator if no labelled case covers it, run `make generate` and `make eval`, and include the comparison with the accepted baselines. A change that lets a record be linked without a person must come with cases that show it does not create a false merge.
- **A prompt, the context that is sent to a model, or a language model.** Run `make eval` and `make eval-model`, and include the table that compares rules only, one opinion and two opinions. Changes are chosen on the development split. The held-out split is run once for a candidate that is otherwise finished.
- **A new way to fail.** Add it to `evals/failure_modes.yaml`, run `make rubric`, and add cases, a probe or a check for it.
- **A new tool.** Add it to the registry in `src/record_steward/tools.py` with a typed argument model, the roles that may call it and whether it is read-only. A read-only viewer tool also appears on the MCP endpoint, so update `src/record_steward/mcp_server.py` and the tool list in `scripts/smoke.py`. Add regression tests for its refusals and its argument checks.
- **Approval or execution rules.** Add a regression test for the refusal first: self-approval, a missing role, another digest, an expired approval, an approval used twice, a record or an item that changed after the approval.
- **The record contract.** A new schema version gets an upgrade function in `src/record_steward/contract.py` and tests for records in the old and the new version. A record that cannot be read goes to the dead letters with a reason code.
- **A threshold in `evals/gates.yaml`.** Explain the new number in the file's `why` field.
- **Fixtures.** Edit the generator, run `make generate`, and commit the generator and its output together. `make rubric-check` fails if they differ.
- **The container, the compose stack or the Terraform example.** Run `make smoke` and `make infra-check`. The Terraform under `infra/aws` is validated and never applied. Do not add state, account ids or credentials.

## Baselines

`python -m record_steward.evalkit baseline-accept` writes a baseline with the name of the person who accepted it. Accept a baseline only after reading the run's report and its list of failures. The release check requires the repository owner's name on the baseline.

## Style

- Python 3.12, formatted and linted with Ruff, type checked with Pyright (`make lint types`).
- Documentation uses plain sentences. Say what was measured and how. Mark each capability as implemented and tested, scaffolded and validated, or design only.
