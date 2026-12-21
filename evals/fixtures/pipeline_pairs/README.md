# Frozen comparison fixtures

Small hand-built evaluation summaries. They are synthetic and exist to test the comparison and decision code itself. Each has six cases, so every number can be checked by hand.

| Folder | What it shows | Expected decision |
| --- | --- | --- |
| `cancel_out/` | Two records that truly are new items. The baseline decides `n1` and sends `n2` to a person. The candidate does the opposite. Every rate is the same on both sides. `n1` is a critical case, so the lost unit blocks. | RED |
| `improvement/` | The candidate decides one record that used to go to a person and loses nothing. | GREEN |
| `false_merge/` | Three of four automatic links are right and fewer records go to a person than before. One record was linked to the wrong item. | RED |
| `duplicate_write/` | Every match is right. One approved change was applied to its item twice. | RED |

Comparing a candidate with no baseline at all gives AMBER. A pair like `cancel_out` whose regressed unit is below the blocking severities gives AMBER too; `tests/evals/test_comparisons.py` builds that pair in code.
