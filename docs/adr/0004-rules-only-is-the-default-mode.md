# 4. Rules only is the default mode

Status: accepted. The default is set in `config.py`, `.env.example`, `compose.yaml` and the Terraform variable `match_mode`.

## Context

The service can decide open records in three modes. In `rules` every open record goes to a person. In `single` one model opinion may settle it. In `second` two separate opinions must agree. In every mode a person approves each change before it is written, so a wrong opinion does not reach the catalog on its own. It reaches a reviewer as a proposal that looks like the others in a change set of a hundred or more.

The evaluation counts a false automatic merge as a hard stop: a record linked to an item it is not. It is counted before approval, because a reviewer who approves a change set by its digest will not read every line.

## Evidence

Development split, 98 cases, of which 40 are open after the rules. The model is Qwen2.5 1.5B Instruct, 4-bit, on CPU, with the first prompt version.

| Measure | Rules only | One opinion | Two opinions |
| --- | --- | --- | --- |
| False automatic merges | 0 of 92 | 7 of 92 | 4 of 92 |
| Automatic links that are right | 27 of 27 | 46 of 53 | 37 of 41 |
| Open records decided automatically and rightly | 0 of 40 | 24 of 40 | 13 of 40 |
| Valid records sent to a person | 53 of 92 | 22 of 92 | 36 of 92 |
| Model seconds for the split | 0 | 192 | 486 |

The false merges are of two kinds. In one a tag was reissued to another unit and the note says so. In the other the note says the tag on file does not belong to this unit. With two opinions the second kind goes to a person and the first kind is still linked, four times out of four. A second prompt version that asks for the note first gave seven false merges with two opinions ([decision log](../decisions.md), entry 11).

The held-out split was run once after this decision was written down: 0, 7 and 4 false merges of 69 valid records, of the same two kinds. The full table is in the README.

## Decision

**`rules` is the default mode everywhere.** The assisted modes stay in the code, are tested with a test double that misbehaves in each way the contract knows, and can be switched on with one setting.

**The default changes only on evidence.** A candidate, meaning a model with its prompts and a mode, replaces rules only when a run of the development split and one run of the held-out split show no false merge and no other hard stop, and when it sends fewer records to a person than rules do. `evals/gates.yaml` encodes the first part. A lower review burden never offsets a false merge.

## Consequences

- With the default, a model is neither loaded nor called. `test_rules_mode_imports_without_loading_or_calling_a_model` checks that.
- Reviewers see 53 of 92 valid development records instead of 22 or 36. At an assumed two minutes per record that is 106 minutes instead of 44 or 72. This is the cost of the decision, stated in the mode comparison of every evaluation run.
- The assisted path is not what runs by default. It is kept because the question it answers will come up again with every better model, and the evaluation that answers it is already there.
- A second opinion from the same model is a weak check. The two calls share the weakness that matters here, reading a note. The four reissued tags show it.

## Alternatives considered

- **Ship `second` as the default and rely on the approval step.** The approval step is there for mistakes that nobody foresaw. Sending it mistakes that are measured and known uses up the reviewer's attention.
- **Add a rule that refuses a link whenever the note mentions a reissued tag.** It would remove these four false merges and would be written for these cases. The next wording would get through. If notes carry identity information that often, the ledger should send it as a field.
- **Try a larger model.** Reasonable, and not done here: the demo is limited to a model that runs on a laptop CPU without an account. The evaluation takes any model behind the adapter interface.
- **Let a model only veto.** Rules propose, a model may send a proposal to a person and may never add one. This cannot produce a false merge by construction. It also cannot reduce the review queue, which is the reason to ask a model at all.
