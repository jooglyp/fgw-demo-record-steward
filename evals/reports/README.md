# Reports

Copies of reports from local runs. Every case and every number is synthetic. A score describes this set of cases on one laptop and predicts nothing about a real system.

| File | What was run | Code version | Decision |
| --- | --- | --- | --- |
| `dev-rules.md` | 98 development cases, rules only | `abd4a69` | GREEN against `baselines/dev-rules.json` |
| `dev-offline.md` | 98 development cases, two opinions from the scripted test double | `9d662d2` | GREEN against `baselines/dev-offline.json`, which was accepted from this run |
| `dev-local-single.md` | 98 development cases, one opinion from the local model | `abd4a69` | RED: 7 false merges |
| `dev-local-second.md` | 98 development cases, two opinions from the local model | `abd4a69` | RED: 4 false merges |
| `modes-dev-local.md` | The three development runs on `abd4a69` side by side | `abd4a69` | None. It is a comparison |
| `holdout-rules.md` | 73 held-out cases, rules only. Run once | `abd4a69` | AMBER: no hard stop failed, no accepted baseline exists for this split |
| `holdout-local-single.md` | 73 held-out cases, one opinion from the local model. Run once | `abd4a69` | RED: 7 false merges |
| `holdout-local-second.md` | 73 held-out cases, two opinions from the local model. Run once | `abd4a69` | RED: 4 false merges |
| `modes-holdout-local.md` | The three held-out runs side by side | `abd4a69` | None. It is a comparison |

Notes for reading them:

- The local model is Qwen2.5 1.5B Instruct, 4-bit, on a laptop CPU. The model seconds were measured while nothing else of weight ran on the machine. They show the order of magnitude only.
- The test double in `dev-offline.md` reads the development wordings and answers by fixed rules. Its report shows that the software around a model keeps its contracts. It is not a measurement of a language model.
- The development split was used to choose between two prompt versions before the runs recorded here (see `docs/decisions.md`, entry 11). The held-out cases were not read or run before the one run recorded here.
- "Applied changes equal to the expected change" is measured after the evaluation approves every change set as shown. A false merge therefore appears twice: as a wrong decision and as a wrong write.
- The local-model runs have no accepted baseline, so the comparison part of their decision is AMBER. Their decision is RED because of the hard stop.
- The code version of a report is the commit the run was made on. `9d662d2` and `abd4a69` differ only in the two baseline files. The reports were added to the repository in a later commit.
- Earlier local-model runs on the development split were made on uncommitted code. They are summarised in the decision log and are not kept here.
