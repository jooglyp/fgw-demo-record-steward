# Evidence judge fixture

Twenty-five tool calls with the field relations they were made on. Every item is synthetic and written by hand; none is a record of the catalog or of a case.

- `items.jsonl`: one call per line. `tool` is the decision, `relations` is the comparison the model was shown, `evidence` is what the call cited.
- `labels.jsonl`: the reference label for failure mode FM-TOOL-03 and one sentence that says why.

A label is `pass` when the cited relations are true and the compared fields leave room for the decision. The labels can be checked by reading `relations` and `evidence` side by side; no item needs more than that.

All labels have `source: author`. No person other than the author has reviewed them yet. `evals/release_evidence.yaml` records that review when it happens, and `make release-check` stays AMBER until then.

| Judge | What it adds | Reference failures it catches |
| --- | --- | --- |
| `evidence-v1` | every cited relation is true | 3 of 12 |
| `evidence-v2` | something is cited, and it bears on the decision | 7 of 12 |
| `evidence-v3` | the compared fields leave room for the decision | 12 of 12 |

Item `j-13` shows a limit. The call is supported by the compared fields and is labelled `pass`. If the note of that record spoke of a replacement, the link would still be wrong. The judges do not read notes. The case labels grade that (FM-MATCH-01).

Check a judge against the labels with `python -m record_steward.evalkit judge --version evidence-v2`.
