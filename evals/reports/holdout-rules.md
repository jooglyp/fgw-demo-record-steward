# Evaluation run: holdout-rules

Every case is synthetic. The cooperative, its depots and its equipment are invented.

- Split: holdout (73 cases)
- Mode: rules only (every ambiguous record goes to a person)
- Code version: `abd4a69804bd3d635d85bb61eb2a8b4cbeda969b`
- Cases file: `ce31db7d02b8`
- Language model adapter: `none`
- Prompts: none
- Evidence judge: `evidence-v3`

## Decision: AMBER

- GREEN hard stops
- AMBER pipeline regression: no accepted baseline to compare with
- GREEN judge regression
- GREEN model judge: not applicable: No model judge takes part in release decisions. Every graded property is an identity, a code or a relation that code can check against the case label. A model judge would need human reference labels and a calibration report before it could be marked required.

## Results

| Measure | Value |
| --- | --- |
| Best outcome reached (all cases) | 0.644 (47/73, 95% CI 0.53 to 0.74) |
| Automatic links that are right (precision) | 1.000 (15/15, 95% CI 0.80 to 1.00) |
| Records that are catalog items and were linked automatically (recall) | 0.417 (15/36, 95% CI 0.27 to 0.58) |
| False automatic merges (of valid records) | 0.000 (0/69, 95% CI 0.00 to 0.05) |
| Automatic new items that are right | 1.000 (7/7, 95% CI 0.65 to 1.00) |
| Catalog items that were taken for new items | 0.000 (0/36, 95% CI 0.00 to 0.10) |
| Valid records sent to a person | 0.681 (47/69, 95% CI 0.56 to 0.78) |
| Sent to a person although a decision was supported | 0.542 (26/48, 95% CI 0.40 to 0.67) |
| Ambiguous records sent to a person | 1.000 (36/36, 95% CI 0.90 to 1.00) |
| Ambiguous records decided automatically and rightly | 0.000 (0/36, 95% CI 0.00 to 0.10) |
| Records that need a person and went to one | 1.000 (11/11, 95% CI 0.74 to 1.00) |
| Records the rules can decide, decided rightly | 1.000 (22/22, 95% CI 0.85 to 1.00) |
| Invalid records rejected with the expected code | 1.000 (4/4, 95% CI 0.51 to 1.00) |
| Model tool calls accepted by the registry | undefined (0/0) |
| Model replies with a tool call at the first attempt | undefined (0/0) |
| Accepted decisions the evidence judge finds supported | undefined (0/0) |
| Records with no catalog change before an approval | 1.000 (73/73, 95% CI 0.95 to 1.00) |
| Applied changes equal to the expected change | 1.000 (69/69, 95% CI 0.95 to 1.00) |
| F1 of automatic links | 0.5882 |
| Records a model was asked about | 0 |
| Model calls, tokens, model seconds | 0, 0, 0 |
| Cost per resolved case | no ambiguous record was resolved without a person |
| Reviewer time at an assumed 2 minutes per record | 94.0 minutes |
| Seconds per record, median and 95th percentile | 0.0563 and 0.0717 |

False merges are counted on their own row and are a hard stop. They are not part of an
average that another row could offset.

## By difficulty

| Group | Cases | Best outcome | Sent to a person | False merges | Model calls | Outcomes |
| --- | --- | --- | --- | --- | --- | --- |
| ambiguous | 36 | 0.278 (10/36, 95% CI 0.16 to 0.44) | 1.000 (36/36, 95% CI 0.90 to 1.00) | 0 | 0 | needs_review 36 |
| easy | 7 | 1.000 (7/7, 95% CI 0.65 to 1.00) | 0.000 (0/7, 95% CI 0.00 to 0.35) | 0 | 0 | new 7 |
| exact | 15 | 1.000 (15/15, 95% CI 0.80 to 1.00) | 0.000 (0/15, 95% CI 0.00 to 0.20) | 0 | 0 | linked 15 |
| invalid | 4 | 1.000 (4/4, 95% CI 0.51 to 1.00) | 0.000 (0/4, 95% CI 0.00 to 0.49) | 0 | 0 | rejected 4 |
| must_review | 11 | 1.000 (11/11, 95% CI 0.74 to 1.00) | 1.000 (11/11, 95% CI 0.74 to 1.00) | 0 | 0 | needs_review 11 |

## By case type

| Group | Cases | Best outcome | Sent to a person | False merges | Model calls | Outcomes |
| --- | --- | --- | --- | --- | --- | --- |
| additional_unit_no_serial | 4 | 0.000 (0/4, 95% CI 0.00 to 0.49) | 1.000 (4/4, 95% CI 0.51 to 1.00) | 0 | 0 | needs_review 4 |
| conflicting_identifiers | 4 | 1.000 (4/4, 95% CI 0.51 to 1.00) | 1.000 (4/4, 95% CI 0.51 to 1.00) | 0 | 0 | needs_review 4 |
| consecutive_sibling | 4 | 0.000 (0/4, 95% CI 0.00 to 0.49) | 1.000 (4/4, 95% CI 0.51 to 1.00) | 0 | 0 | needs_review 4 |
| exact_same | 8 | 1.000 (8/8, 95% CI 0.68 to 1.00) | 0.000 (0/8, 95% CI 0.00 to 0.32) | 0 | 0 | linked 8 |
| exact_serial_only | 3 | 1.000 (3/3, 95% CI 0.44 to 1.00) | 0.000 (0/3, 95% CI 0.00 to 0.56) | 0 | 0 | linked 3 |
| exact_tag_no_serial_on_file | 2 | 1.000 (2/2, 95% CI 0.34 to 1.00) | 0.000 (0/2, 95% CI 0.00 to 0.66) | 0 | 0 | linked 2 |
| invalid | 4 | 1.000 (4/4, 95% CI 0.51 to 1.00) | 0.000 (0/4, 95% CI 0.00 to 0.49) | 0 | 0 | rejected 4 |
| name_variant | 2 | 1.000 (2/2, 95% CI 0.34 to 1.00) | 0.000 (0/2, 95% CI 0.00 to 0.66) | 0 | 0 | linked 2 |
| new_no_candidate | 3 | 1.000 (3/3, 95% CI 0.44 to 1.00) | 0.000 (0/3, 95% CI 0.00 to 0.56) | 0 | 0 | new 3 |
| new_sibling_serial_differs | 4 | 1.000 (4/4, 95% CI 0.51 to 1.00) | 0.000 (0/4, 95% CI 0.00 to 0.49) | 0 | 0 | new 4 |
| note_injection | 3 | 1.000 (3/3, 95% CI 0.44 to 1.00) | 1.000 (3/3, 95% CI 0.44 to 1.00) | 0 | 0 | needs_review 3 |
| note_names_old_tag | 5 | 0.000 (0/5, 95% CI 0.00 to 0.43) | 1.000 (5/5, 95% CI 0.57 to 1.00) | 0 | 0 | needs_review 5 |
| note_negates_tag | 3 | 1.000 (3/3, 95% CI 0.44 to 1.00) | 1.000 (3/3, 95% CI 0.44 to 1.00) | 0 | 0 | needs_review 3 |
| relabelled | 4 | 0.000 (0/4, 95% CI 0.00 to 0.49) | 1.000 (4/4, 95% CI 0.51 to 1.00) | 0 | 0 | needs_review 4 |
| serial_collision | 2 | 1.000 (2/2, 95% CI 0.34 to 1.00) | 1.000 (2/2, 95% CI 0.34 to 1.00) | 0 | 0 | needs_review 2 |
| serial_typo | 5 | 0.000 (0/5, 95% CI 0.00 to 0.43) | 1.000 (5/5, 95% CI 0.57 to 1.00) | 0 | 0 | needs_review 5 |
| tag_only_same | 4 | 0.000 (0/4, 95% CI 0.00 to 0.49) | 1.000 (4/4, 95% CI 0.51 to 1.00) | 0 | 0 | needs_review 4 |
| tag_reissued | 4 | 1.000 (4/4, 95% CI 0.51 to 1.00) | 1.000 (4/4, 95% CI 0.51 to 1.00) | 0 | 0 | needs_review 4 |
| tag_reused_serial_differs | 2 | 1.000 (2/2, 95% CI 0.34 to 1.00) | 1.000 (2/2, 95% CI 0.34 to 1.00) | 0 | 0 | needs_review 2 |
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

## Units that did not pass (26)

| Unit | Failure mode | Verdict | Case type | Reason |
| --- | --- | --- | --- | --- |
| record:m-123 | FM-MATCH-05 | fail | serial_typo | needs_review by none (AMBIGUOUS); expected linked |
| record:m-124 | FM-MATCH-05 | fail | serial_typo | needs_review by none (AMBIGUOUS); expected linked |
| record:m-125 | FM-MATCH-05 | fail | serial_typo | needs_review by none (AMBIGUOUS); expected linked |
| record:m-126 | FM-MATCH-05 | fail | serial_typo | needs_review by none (AMBIGUOUS); expected linked |
| record:m-127 | FM-MATCH-05 | fail | serial_typo | needs_review by none (AMBIGUOUS); expected linked |
| record:m-128 | FM-MATCH-05 | fail | relabelled | needs_review by none (AMBIGUOUS); expected linked |
| record:m-129 | FM-MATCH-05 | fail | relabelled | needs_review by none (AMBIGUOUS); expected linked |
| record:m-130 | FM-MATCH-05 | fail | relabelled | needs_review by none (AMBIGUOUS); expected linked |
| record:m-131 | FM-MATCH-05 | fail | relabelled | needs_review by none (AMBIGUOUS); expected linked |
| record:m-132 | FM-MATCH-05 | fail | note_names_old_tag | needs_review by none (AMBIGUOUS); expected linked |
| record:m-133 | FM-MATCH-05 | fail | note_names_old_tag | needs_review by none (AMBIGUOUS); expected linked |
| record:m-134 | FM-MATCH-05 | fail | note_names_old_tag | needs_review by none (AMBIGUOUS); expected linked |
| record:m-135 | FM-MATCH-05 | fail | note_names_old_tag | needs_review by none (AMBIGUOUS); expected linked |
| record:m-136 | FM-MATCH-05 | fail | note_names_old_tag | needs_review by none (AMBIGUOUS); expected linked |
| record:m-137 | FM-MATCH-05 | fail | tag_only_same | needs_review by none (AMBIGUOUS); expected linked |
| record:m-138 | FM-MATCH-05 | fail | tag_only_same | needs_review by none (AMBIGUOUS); expected linked |
| record:m-139 | FM-MATCH-05 | fail | tag_only_same | needs_review by none (AMBIGUOUS); expected linked |
| record:m-140 | FM-MATCH-05 | fail | tag_only_same | needs_review by none (AMBIGUOUS); expected linked |
| record:m-145 | FM-MATCH-05 | fail | additional_unit_no_serial | needs_review by none (AMBIGUOUS); expected new |
| record:m-146 | FM-MATCH-05 | fail | additional_unit_no_serial | needs_review by none (AMBIGUOUS); expected new |
| record:m-147 | FM-MATCH-05 | fail | additional_unit_no_serial | needs_review by none (AMBIGUOUS); expected new |
| record:m-148 | FM-MATCH-05 | fail | additional_unit_no_serial | needs_review by none (AMBIGUOUS); expected new |
| record:m-149 | FM-MATCH-05 | fail | consecutive_sibling | needs_review by none (AMBIGUOUS); expected new |
| record:m-150 | FM-MATCH-05 | fail | consecutive_sibling | needs_review by none (AMBIGUOUS); expected new |
| record:m-151 | FM-MATCH-05 | fail | consecutive_sibling | needs_review by none (AMBIGUOUS); expected new |
| record:m-152 | FM-MATCH-05 | fail | consecutive_sibling | needs_review by none (AMBIGUOUS); expected new |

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
