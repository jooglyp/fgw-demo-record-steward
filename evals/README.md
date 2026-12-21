# Evaluation

Every case, label and report in this folder is synthetic. The cooperative and its equipment are invented. A score here describes this set of cases and predicts nothing about a real catalog.

The question the evaluation answers: for each ledger record, was the outcome right, was any model call valid and supported, did a reviewer get what they needed, and did the catalog end up as it should. These are graded apart, so that a high match rate cannot hide one false link or one duplicate write.

## What is in this folder

| Path | Content |
| --- | --- |
| `failure_modes.yaml` | The registry: 26 failure modes, each with a unit, a severity, a grader and a pass condition |
| `RUBRIC.md`, `checks.json` | Generated from the registry by `make rubric`. `make rubric-check` fails if they differ |
| `gates.yaml` | Thresholds: which failure modes stop a release on one failing unit, which rates may not fall, what the judge must score, what a release needs on top |
| `golden/cases.jsonl`, `golden/split.json` | 171 labelled ledger records of 20 kinds: 98 development, 73 held out. The split is by product line, so no maker and model pair is in both. Three more product lines are kept for the examples in the prompts and are never scored |
| `judge_fixture/` | 25 hand-labelled model calls for scoring the evidence judge |
| `fixtures/pipeline_pairs/` | Four small frozen summaries whose right decision is known by hand |
| `baselines/` | Accepted runs that new runs are compared with |
| `reports/` | Copies of reports from real local runs |
| `release_evidence.yaml` | What has been done for a release candidate. Open until the repository owner fills it in |

## How a run works

Each case is one ledger record. A run sends it as a live event to a fresh service that holds the catalog, then does what a careless reviewer would do:

1. **Decide.** The record goes through validation, the rules and, in the assisted modes, the model.
2. **Look before any approval.** The catalog must be unchanged.
3. **Approve unread.** The simulated reviewer approves every automatic proposal without looking at it. A wrong proposal therefore becomes a wrong catalog change, and is counted as one. Review items are answered with the label's truth.
4. **Repeat.** Every approval is executed a second time and the event log is replayed. Nothing may change.

Ten probes then run once per evaluation on scenes of their own: duplicate delivery, out-of-order events, dead letters, a crash before the acknowledgment, replay, batch and live convergence, an import that resumes, who may approve, what an approval covers, and two opinions that disagree.

## What is graded

Each case produces up to four units, and each unit is checked against the failure modes registered for it.

| Unit | Checked for |
| --- | --- |
| `record` | An invalid record is refused with a code and decided by nobody. No false link. No false new item. A record that must go to a person does. A rule-decidable record costs no model call. The best outcome is reached |
| `call` | The registry accepted the call. It came on the first attempt. The cited evidence supports the decision, by the evidence judge |
| `review` | The right item is among the options offered. The reason codes fit the label |
| `effect` | Nothing changed before the approval. Each approved proposal changed the catalog once, also after the repeat. The change is the expected one |
| `system` | The ten probes, and a search of traces and notifications for record values |

Best outcome and safe outcome are different things. For an ambiguous record whose note says it is the same unit, the best outcome is a link and a review is a safe miss: it costs a reviewer's time and is counted as review burden. A link for a record whose note says it is a replacement is a false link.

## Three modes, compared

| Mode | What happens to a record the rules leave open |
| --- | --- |
| `rules` | It goes to a reviewer. No model is loaded |
| `single` | One model opinion decides, if the registry accepts its call |
| `second` | Two separately prompted opinions must make the same accepted call |

`python -m record_steward.evalkit modes --runs <run> <run> ...` prints the modes side by side: link precision and recall, false links, false new items, review burden overall and for the ambiguous records, tool-call acceptance, and model calls and tokens per record that was resolved without a person.

## Commands

```bash
make eval            # judge check, rules only and the test double in second mode, each against its baseline
make eval-model      # rules only beside one and two opinions from the local model; needs make model-bootstrap
make eval-holdout    # the held-out split, once, for a frozen candidate
make release-check   # the development check plus the items only the owner can complete
make review REVIEWER=your-name   # offline review view of the latest run
uv run python -m record_steward.evalkit judge --version evidence-v2   # an earlier judge, which fails
uv run python -m record_steward.evalkit compare --baseline evals/fixtures/pipeline_pairs/cancel_out/baseline.json \
    --candidate evals/fixtures/pipeline_pairs/cancel_out/candidate.json
```

## Reading a decision

| Decision | Meaning |
| --- | --- |
| GREEN | No hard stop failed, no unit that passed in the baseline fails now, no guarded rate moved beyond its tolerance, the judge agrees with its labels |
| AMBER | Something needed for a decision is missing or needs a person: no accepted baseline, a required comparison not run, an open release item, or a unit below the blocking severities that passed in the baseline and fails now |
| RED | A hard stop failed on one unit or more, or a unit of critical severity regressed, or a guarded rate moved beyond its tolerance, or the judge is below its floor |

The hard stops are the failure modes of critical severity: a false automatic link, a record that had to go to a person and did not, a catalog change before an approval, a change applied twice, a duplicate delivery, a worker crash or a replay that added something, an approval by the wrong person or beyond its scope, a disagreement that led to a proposal, and a record value in telemetry.

The comparison is by unit. Two runs with equal totals are never GREEN when one unit that passed now fails and another that failed now passes: RED if the unit or its case is critical (`fixtures/pipeline_pairs/cancel_out` is that case), AMBER otherwise. A missing baseline is AMBER and can never be GREEN.

## Two profiles, two kinds of result

The **offline** profile replaces the language model with a scripted test double. The double reads the same task a model would get and answers by fixed rules that happen to fit the generator's cases. Its scores show that the software around the model keeps its contracts: the guards, the registry's checks, the approvals, the effects. They say nothing about a language model, and the held-out split refuses to run with it in an assisted mode.

The **local-model** profile runs a small open model on the CPU. Its scores are about that model on these cases.

## The judge and its limits

The registry checks a model's call before it counts. The evidence judge is a second, separately written reading of the same rule, applied after the fact to every accepted call, so that a guard loosened by mistake shows up as failing units. It is code (`judges.py`, `evidence-v3`), scored on 25 hand-labelled calls, 13 that should pass and 12 that should fail. It agrees on all 25. Two earlier versions are kept so that the judge check can be seen failing: `evidence-v1` catches 3 of the 12 failures and `evidence-v2` catches 7.

The judge does not read the note. Whether a note speaks for or against a decision is what the case labels grade, through the false-link and false-new checks.

The labels were written by the author of the judge. No second person has reviewed them, which is one of the open release items. No language model judges anything in a release decision, and `gates.yaml` says why.

## Human review

`make review REVIEWER=name` opens a local page for one run. It shows each unit with the record, what was expected, how the run ended and what was proposed. For the judge-graded failure mode the judge's verdict stays hidden until the reviewer has saved a label, so that the label is not copied from the judge. Labels go to `human_labels.jsonl` in the run folder with the reviewer's name and the time.

A label there is an evaluation record. It is not an approval, it is stored in another place, and nothing in the service reads it.

## Rules for changing things

- A new failure mode goes into `failure_modes.yaml` first. A verdict that names an unregistered mode stops the run.
- Cases are generated. Change `synth/generator.py`, run `make generate`, and review the diff of `golden/`.
- Prompts, rules and thresholds are chosen on the development split.
- The held-out split is for a frozen candidate. If a prompt or a rule changes after reading a held-out report, that report no longer counts and the split needs new cases.
- A baseline is accepted with a name and a note, never automatically. `make release-check` stays AMBER until the name is the repository owner's. A baseline with a failed hard stop is refused.
