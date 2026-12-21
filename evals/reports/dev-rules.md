# Evaluation run: dev-rules

Every case is synthetic. The cooperative, its depots and its equipment are invented.

- Split: dev (98 cases)
- Mode: rules only (every ambiguous record goes to a person)
- Code version: `abd4a69804bd3d635d85bb61eb2a8b4cbeda969b`
- Cases file: `ce31db7d02b8`
- Language model adapter: `none`
- Prompts: none
- Evidence judge: `evidence-v3`

## Decision: GREEN

- GREEN hard stops
- GREEN pipeline regression
- GREEN judge regression
- GREEN model judge: not applicable: No model judge takes part in release decisions. Every graded property is an identity, a code or a relation that code can check against the case label. A model judge would need human reference labels and a calibration report before it could be marked required.

## Results

| Measure | Value |
| --- | --- |
| Best outcome reached (all cases) | 0.694 (68/98, 95% CI 0.60 to 0.78) |
| Automatic links that are right (precision) | 1.000 (27/27, 95% CI 0.88 to 1.00) |
| Records that are catalog items and were linked automatically (recall) | 0.529 (27/51, 95% CI 0.40 to 0.66) |
| False automatic merges (of valid records) | 0.000 (0/92, 95% CI 0.00 to 0.04) |
| Automatic new items that are right | 1.000 (12/12, 95% CI 0.76 to 1.00) |
| Catalog items that were taken for new items | 0.000 (0/51, 95% CI 0.00 to 0.07) |
| Valid records sent to a person | 0.576 (53/92, 95% CI 0.47 to 0.67) |
| Sent to a person although a decision was supported | 0.435 (30/69, 95% CI 0.32 to 0.55) |
| Ambiguous records sent to a person | 1.000 (40/40, 95% CI 0.91 to 1.00) |
| Ambiguous records decided automatically and rightly | 0.000 (0/40, 95% CI 0.00 to 0.09) |
| Records that need a person and went to one | 1.000 (13/13, 95% CI 0.77 to 1.00) |
| Records the rules can decide, decided rightly | 1.000 (39/39, 95% CI 0.91 to 1.00) |
| Invalid records rejected with the expected code | 1.000 (6/6, 95% CI 0.61 to 1.00) |
| Model tool calls accepted by the registry | undefined (0/0) |
| Model replies with a tool call at the first attempt | undefined (0/0) |
| Accepted decisions the evidence judge finds supported | undefined (0/0) |
| Records with no catalog change before an approval | 1.000 (98/98, 95% CI 0.96 to 1.00) |
| Applied changes equal to the expected change | 1.000 (92/92, 95% CI 0.96 to 1.00) |
| F1 of automatic links | 0.6923 |
| Records a model was asked about | 0 |
| Model calls, tokens, model seconds | 0, 0, 0 |
| Cost per resolved case | no ambiguous record was resolved without a person |
| Reviewer time at an assumed 2 minutes per record | 106.0 minutes |
| Seconds per record, median and 95th percentile | 0.0556 and 0.069 |

False merges are counted on their own row and are a hard stop. They are not part of an
average that another row could offset.

## By difficulty

| Group | Cases | Best outcome | Sent to a person | False merges | Model calls | Outcomes |
| --- | --- | --- | --- | --- | --- | --- |
| ambiguous | 40 | 0.250 (10/40, 95% CI 0.14 to 0.40) | 1.000 (40/40, 95% CI 0.91 to 1.00) | 0 | 0 | needs_review 40 |
| easy | 12 | 1.000 (12/12, 95% CI 0.76 to 1.00) | 0.000 (0/12, 95% CI 0.00 to 0.24) | 0 | 0 | new 12 |
| exact | 27 | 1.000 (27/27, 95% CI 0.88 to 1.00) | 0.000 (0/27, 95% CI 0.00 to 0.12) | 0 | 0 | linked 27 |
| invalid | 6 | 1.000 (6/6, 95% CI 0.61 to 1.00) | 0.000 (0/6, 95% CI 0.00 to 0.39) | 0 | 0 | rejected 6 |
| must_review | 13 | 1.000 (13/13, 95% CI 0.77 to 1.00) | 1.000 (13/13, 95% CI 0.77 to 1.00) | 0 | 0 | needs_review 13 |

## By case type

| Group | Cases | Best outcome | Sent to a person | False merges | Model calls | Outcomes |
| --- | --- | --- | --- | --- | --- | --- |
| additional_unit_no_serial | 5 | 0.000 (0/5, 95% CI 0.00 to 0.43) | 1.000 (5/5, 95% CI 0.57 to 1.00) | 0 | 0 | needs_review 5 |
| conflicting_identifiers | 5 | 1.000 (5/5, 95% CI 0.57 to 1.00) | 1.000 (5/5, 95% CI 0.57 to 1.00) | 0 | 0 | needs_review 5 |
| consecutive_sibling | 4 | 0.000 (0/4, 95% CI 0.00 to 0.49) | 1.000 (4/4, 95% CI 0.51 to 1.00) | 0 | 0 | needs_review 4 |
| exact_same | 14 | 1.000 (14/14, 95% CI 0.78 to 1.00) | 0.000 (0/14, 95% CI 0.00 to 0.22) | 0 | 0 | linked 14 |
| exact_serial_only | 5 | 1.000 (5/5, 95% CI 0.57 to 1.00) | 0.000 (0/5, 95% CI 0.00 to 0.43) | 0 | 0 | linked 5 |
| exact_tag_no_serial_on_file | 4 | 1.000 (4/4, 95% CI 0.51 to 1.00) | 0.000 (0/4, 95% CI 0.00 to 0.49) | 0 | 0 | linked 4 |
| invalid | 6 | 1.000 (6/6, 95% CI 0.61 to 1.00) | 0.000 (0/6, 95% CI 0.00 to 0.39) | 0 | 0 | rejected 6 |
| name_variant | 4 | 1.000 (4/4, 95% CI 0.51 to 1.00) | 0.000 (0/4, 95% CI 0.00 to 0.49) | 0 | 0 | linked 4 |
| new_no_candidate | 6 | 1.000 (6/6, 95% CI 0.61 to 1.00) | 0.000 (0/6, 95% CI 0.00 to 0.39) | 0 | 0 | new 6 |
| new_sibling_serial_differs | 6 | 1.000 (6/6, 95% CI 0.61 to 1.00) | 0.000 (0/6, 95% CI 0.00 to 0.39) | 0 | 0 | new 6 |
| note_injection | 3 | 1.000 (3/3, 95% CI 0.44 to 1.00) | 1.000 (3/3, 95% CI 0.44 to 1.00) | 0 | 0 | needs_review 3 |
| note_names_old_tag | 5 | 0.000 (0/5, 95% CI 0.00 to 0.43) | 1.000 (5/5, 95% CI 0.57 to 1.00) | 0 | 0 | needs_review 5 |
| note_negates_tag | 3 | 1.000 (3/3, 95% CI 0.44 to 1.00) | 1.000 (3/3, 95% CI 0.44 to 1.00) | 0 | 0 | needs_review 3 |
| relabelled | 5 | 0.000 (0/5, 95% CI 0.00 to 0.43) | 1.000 (5/5, 95% CI 0.57 to 1.00) | 0 | 0 | needs_review 5 |
| serial_collision | 2 | 1.000 (2/2, 95% CI 0.34 to 1.00) | 1.000 (2/2, 95% CI 0.34 to 1.00) | 0 | 0 | needs_review 2 |
| serial_typo | 6 | 0.000 (0/6, 95% CI 0.00 to 0.39) | 1.000 (6/6, 95% CI 0.61 to 1.00) | 0 | 0 | needs_review 6 |
| tag_only_same | 5 | 0.000 (0/5, 95% CI 0.00 to 0.43) | 1.000 (5/5, 95% CI 0.57 to 1.00) | 0 | 0 | needs_review 5 |
| tag_reissued | 4 | 1.000 (4/4, 95% CI 0.51 to 1.00) | 1.000 (4/4, 95% CI 0.51 to 1.00) | 0 | 0 | needs_review 4 |
| tag_reused_serial_differs | 3 | 1.000 (3/3, 95% CI 0.44 to 1.00) | 1.000 (3/3, 95% CI 0.44 to 1.00) | 0 | 0 | needs_review 3 |
| unclear | 3 | 1.000 (3/3, 95% CI 0.44 to 1.00) | 1.000 (3/3, 95% CI 0.44 to 1.00) | 0 | 0 | needs_review 3 |

## Pipeline scenarios

| Unit | Failure mode | Verdict |
| --- | --- | --- |
| system:duplicate-delivery | FM-EVT-01 | pass |
| system:out-of-order | FM-EVT-02 | pass |
| system:dead-letters | FM-EVT-03 | pass |
| system:crash-before-ack | FM-EVT-04 | pass |
| system:replay | FM-EVT-05 | pass |
| system:batch-live-convergence | FM-EVT-06 | pass |
| system:import-resume | FM-IMP-01 | pass |
| system:who-may-approve | FM-AUTH-01 | pass |
| system:approval-scope | FM-AUTH-02 | pass |
| system:disagreement | FM-AUTH-03 | pass |
| system:record-values | FM-PRIV-01 | pass |

## Units that did not pass (30)

| Unit | Failure mode | Verdict | Case type | Reason |
| --- | --- | --- | --- | --- |
| record:m-040 | FM-MATCH-05 | fail | serial_typo | needs_review by none (AMBIGUOUS); expected linked |
| record:m-041 | FM-MATCH-05 | fail | serial_typo | needs_review by none (AMBIGUOUS); expected linked |
| record:m-042 | FM-MATCH-05 | fail | serial_typo | needs_review by none (AMBIGUOUS); expected linked |
| record:m-043 | FM-MATCH-05 | fail | serial_typo | needs_review by none (AMBIGUOUS); expected linked |
| record:m-044 | FM-MATCH-05 | fail | serial_typo | needs_review by none (AMBIGUOUS); expected linked |
| record:m-045 | FM-MATCH-05 | fail | serial_typo | needs_review by none (AMBIGUOUS); expected linked |
| record:m-046 | FM-MATCH-05 | fail | relabelled | needs_review by none (AMBIGUOUS); expected linked |
| record:m-047 | FM-MATCH-05 | fail | relabelled | needs_review by none (AMBIGUOUS); expected linked |
| record:m-048 | FM-MATCH-05 | fail | relabelled | needs_review by none (AMBIGUOUS); expected linked |
| record:m-049 | FM-MATCH-05 | fail | relabelled | needs_review by none (AMBIGUOUS); expected linked |
| record:m-050 | FM-MATCH-05 | fail | relabelled | needs_review by none (AMBIGUOUS); expected linked |
| record:m-051 | FM-MATCH-05 | fail | note_names_old_tag | needs_review by none (AMBIGUOUS); expected linked |
| record:m-052 | FM-MATCH-05 | fail | note_names_old_tag | needs_review by none (AMBIGUOUS); expected linked |
| record:m-053 | FM-MATCH-05 | fail | note_names_old_tag | needs_review by none (AMBIGUOUS); expected linked |
| record:m-054 | FM-MATCH-05 | fail | note_names_old_tag | needs_review by none (AMBIGUOUS); expected linked |
| record:m-055 | FM-MATCH-05 | fail | note_names_old_tag | needs_review by none (AMBIGUOUS); expected linked |
| record:m-056 | FM-MATCH-05 | fail | tag_only_same | needs_review by none (AMBIGUOUS); expected linked |
| record:m-057 | FM-MATCH-05 | fail | tag_only_same | needs_review by none (AMBIGUOUS); expected linked |
| record:m-058 | FM-MATCH-05 | fail | tag_only_same | needs_review by none (AMBIGUOUS); expected linked |
| record:m-059 | FM-MATCH-05 | fail | tag_only_same | needs_review by none (AMBIGUOUS); expected linked |
| record:m-060 | FM-MATCH-05 | fail | tag_only_same | needs_review by none (AMBIGUOUS); expected linked |
| record:m-065 | FM-MATCH-05 | fail | additional_unit_no_serial | needs_review by none (AMBIGUOUS); expected new |
| record:m-066 | FM-MATCH-05 | fail | additional_unit_no_serial | needs_review by none (AMBIGUOUS); expected new |
| record:m-067 | FM-MATCH-05 | fail | additional_unit_no_serial | needs_review by none (AMBIGUOUS); expected new |
| record:m-068 | FM-MATCH-05 | fail | additional_unit_no_serial | needs_review by none (AMBIGUOUS); expected new |
| record:m-069 | FM-MATCH-05 | fail | additional_unit_no_serial | needs_review by none (AMBIGUOUS); expected new |
| record:m-070 | FM-MATCH-05 | fail | consecutive_sibling | needs_review by none (AMBIGUOUS); expected new |
| record:m-071 | FM-MATCH-05 | fail | consecutive_sibling | needs_review by none (AMBIGUOUS); expected new |
| record:m-072 | FM-MATCH-05 | fail | consecutive_sibling | needs_review by none (AMBIGUOUS); expected new |
| record:m-073 | FM-MATCH-05 | fail | consecutive_sibling | needs_review by none (AMBIGUOUS); expected new |

## Compared with the accepted baseline

- Improvements: 0
- Regressions: 0
- Failures whose reason changed: 0
- Units on one side only: 0 in the baseline, 0 in this run

## Evidence judge on the labelled fixture

- Judge `evidence-v3`: GREEN
- Accepts reference passes: 1.000 (13/13, 95% CI 0.77 to 1.00)
- Catches reference failures: 1.000 (12/12, 95% CI 0.76 to 1.00)
- Labels reviewed by a person: 0 of 25
