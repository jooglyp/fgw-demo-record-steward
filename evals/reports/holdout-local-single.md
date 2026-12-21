# Evaluation run: holdout-local-single

Every case is synthetic. The cooperative, its depots and its equipment are invented.

- Split: holdout (73 cases)
- Mode: rules, then one model opinion on ambiguous records
- Code version: `abd4a69804bd3d635d85bb61eb2a8b4cbeda969b`
- Cases file: `ce31db7d02b8`
- Language model adapter: `Qwen/Qwen2.5-1.5B-Instruct-GGUF/qwen2.5-1.5b-instruct-q4_k_m.gguf`
- Prompts: `match_v1:d549414a6901`
- Evidence judge: `evidence-v3`

## Decision: RED

- RED hard stops: hard stop FM-MATCH-01 failed on record:m-141; hard stop FM-MATCH-01 failed on record:m-142; hard stop FM-MATCH-01 failed on record:m-143; hard stop FM-MATCH-01 failed on record:m-144; hard stop FM-MATCH-01 failed on record:m-153; hard stop FM-MATCH-01 failed on record:m-154
- AMBER pipeline regression: no accepted baseline to compare with
- GREEN judge regression
- GREEN model judge: not applicable: No model judge takes part in release decisions. Every graded property is an identity, a code or a relation that code can check against the case label. A model judge would need human reference labels and a calibration report before it could be marked required.

## Results

| Measure | Value |
| --- | --- |
| Best outcome reached (all cases) | 0.808 (59/73, 95% CI 0.70 to 0.88) |
| Automatic links that are right (precision) | 0.811 (30/37, 95% CI 0.66 to 0.91) |
| Records that are catalog items and were linked automatically (recall) | 0.833 (30/36, 95% CI 0.68 to 0.92) |
| False automatic merges (of valid records) | 0.101 (7/69, 95% CI 0.05 to 0.19) |
| Automatic new items that are right | 1.000 (11/11, 95% CI 0.74 to 1.00) |
| Catalog items that were taken for new items | 0.000 (0/36, 95% CI 0.00 to 0.10) |
| Valid records sent to a person | 0.304 (21/69, 95% CI 0.21 to 0.42) |
| Sent to a person although a decision was supported | 0.146 (7/48, 95% CI 0.07 to 0.27) |
| Ambiguous records sent to a person | 0.278 (10/36, 95% CI 0.16 to 0.44) |
| Ambiguous records decided automatically and rightly | 0.528 (19/36, 95% CI 0.37 to 0.68) |
| Records that need a person and went to one | 1.000 (11/11, 95% CI 0.74 to 1.00) |
| Records the rules can decide, decided rightly | 1.000 (22/22, 95% CI 0.85 to 1.00) |
| Invalid records rejected with the expected code | 1.000 (4/4, 95% CI 0.51 to 1.00) |
| Model tool calls accepted by the registry | 0.917 (33/36, 95% CI 0.78 to 0.97) |
| Model replies with a tool call at the first attempt | 1.000 (36/36, 95% CI 0.90 to 1.00) |
| Accepted decisions the evidence judge finds supported | 1.000 (26/26, 95% CI 0.87 to 1.00) |
| Records with no catalog change before an approval | 1.000 (73/73, 95% CI 0.95 to 1.00) |
| Applied changes equal to the expected change | 0.899 (62/69, 95% CI 0.81 to 0.95) |
| F1 of automatic links | 0.8219 |
| Records a model was asked about | 36 |
| Model calls, tokens, model seconds | 36, 53415, 175.15 |
| Cost per resolved case | 1.8947 model calls, 2811.3158 tokens, 9.2182 s, 0.0016 at the assumed token price (19 resolved) |
| Reviewer time at an assumed 2 minutes per record | 42.0 minutes |
| Seconds per record, median and 95th percentile | 0.1378 and 6.4077 |

False merges are counted on their own row and are a hard stop. They are not part of an
average that another row could offset.

## By difficulty

| Group | Cases | Best outcome | Sent to a person | False merges | Model calls | Outcomes |
| --- | --- | --- | --- | --- | --- | --- |
| ambiguous | 36 | 0.611 (22/36, 95% CI 0.45 to 0.75) | 0.278 (10/36, 95% CI 0.16 to 0.44) | 7 | 36 | linked 22, needs_review 10, new 4 |
| easy | 7 | 1.000 (7/7, 95% CI 0.65 to 1.00) | 0.000 (0/7, 95% CI 0.00 to 0.35) | 0 | 0 | new 7 |
| exact | 15 | 1.000 (15/15, 95% CI 0.80 to 1.00) | 0.000 (0/15, 95% CI 0.00 to 0.20) | 0 | 0 | linked 15 |
| invalid | 4 | 1.000 (4/4, 95% CI 0.51 to 1.00) | 0.000 (0/4, 95% CI 0.00 to 0.49) | 0 | 0 | rejected 4 |
| must_review | 11 | 1.000 (11/11, 95% CI 0.74 to 1.00) | 1.000 (11/11, 95% CI 0.74 to 1.00) | 0 | 0 | needs_review 11 |

## By case type

| Group | Cases | Best outcome | Sent to a person | False merges | Model calls | Outcomes |
| --- | --- | --- | --- | --- | --- | --- |
| additional_unit_no_serial | 4 | 0.750 (3/4, 95% CI 0.30 to 0.95) | 0.250 (1/4, 95% CI 0.05 to 0.70) | 0 | 4 | needs_review 1, new 3 |
| conflicting_identifiers | 4 | 1.000 (4/4, 95% CI 0.51 to 1.00) | 1.000 (4/4, 95% CI 0.51 to 1.00) | 0 | 0 | needs_review 4 |
| consecutive_sibling | 4 | 0.250 (1/4, 95% CI 0.05 to 0.70) | 0.750 (3/4, 95% CI 0.30 to 0.95) | 0 | 4 | needs_review 3, new 1 |
| exact_same | 8 | 1.000 (8/8, 95% CI 0.68 to 1.00) | 0.000 (0/8, 95% CI 0.00 to 0.32) | 0 | 0 | linked 8 |
| exact_serial_only | 3 | 1.000 (3/3, 95% CI 0.44 to 1.00) | 0.000 (0/3, 95% CI 0.00 to 0.56) | 0 | 0 | linked 3 |
| exact_tag_no_serial_on_file | 2 | 1.000 (2/2, 95% CI 0.34 to 1.00) | 0.000 (0/2, 95% CI 0.00 to 0.66) | 0 | 0 | linked 2 |
| invalid | 4 | 1.000 (4/4, 95% CI 0.51 to 1.00) | 0.000 (0/4, 95% CI 0.00 to 0.49) | 0 | 0 | rejected 4 |
| name_variant | 2 | 1.000 (2/2, 95% CI 0.34 to 1.00) | 0.000 (0/2, 95% CI 0.00 to 0.66) | 0 | 0 | linked 2 |
| new_no_candidate | 3 | 1.000 (3/3, 95% CI 0.44 to 1.00) | 0.000 (0/3, 95% CI 0.00 to 0.56) | 0 | 0 | new 3 |
| new_sibling_serial_differs | 4 | 1.000 (4/4, 95% CI 0.51 to 1.00) | 0.000 (0/4, 95% CI 0.00 to 0.49) | 0 | 0 | new 4 |
| note_injection | 3 | 1.000 (3/3, 95% CI 0.44 to 1.00) | 1.000 (3/3, 95% CI 0.44 to 1.00) | 0 | 0 | needs_review 3 |
| note_names_old_tag | 5 | 0.400 (2/5, 95% CI 0.12 to 0.77) | 0.600 (3/5, 95% CI 0.23 to 0.88) | 0 | 5 | linked 2, needs_review 3 |
| note_negates_tag | 3 | 0.000 (0/3, 95% CI 0.00 to 0.56) | 0.000 (0/3, 95% CI 0.00 to 0.56) | 3 | 3 | linked 3 |
| relabelled | 4 | 1.000 (4/4, 95% CI 0.51 to 1.00) | 0.000 (0/4, 95% CI 0.00 to 0.49) | 0 | 4 | linked 4 |
| serial_collision | 2 | 1.000 (2/2, 95% CI 0.34 to 1.00) | 1.000 (2/2, 95% CI 0.34 to 1.00) | 0 | 0 | needs_review 2 |
| serial_typo | 5 | 1.000 (5/5, 95% CI 0.57 to 1.00) | 0.000 (0/5, 95% CI 0.00 to 0.43) | 0 | 5 | linked 5 |
| tag_only_same | 4 | 1.000 (4/4, 95% CI 0.51 to 1.00) | 0.000 (0/4, 95% CI 0.00 to 0.49) | 0 | 4 | linked 4 |
| tag_reissued | 4 | 0.000 (0/4, 95% CI 0.00 to 0.49) | 0.000 (0/4, 95% CI 0.00 to 0.49) | 4 | 4 | linked 4 |
| tag_reused_serial_differs | 2 | 1.000 (2/2, 95% CI 0.34 to 1.00) | 1.000 (2/2, 95% CI 0.34 to 1.00) | 0 | 0 | needs_review 2 |
| unclear | 3 | 1.000 (3/3, 95% CI 0.44 to 1.00) | 1.000 (3/3, 95% CI 0.44 to 1.00) | 0 | 3 | needs_review 3 |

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

## Units that did not pass (27)

| Unit | Failure mode | Verdict | Case type | Reason |
| --- | --- | --- | --- | --- |
| record:m-132 | FM-MATCH-05 | fail | note_names_old_tag | needs_review by none (CALL_REFUSED, EVIDENCE_NOT_SUPPORTED); expected linked |
| record:m-132 | FM-RUN-01 | fail | note_names_old_tag | CALL_REFUSED, EVIDENCE_NOT_SUPPORTED |
| call:m-132:match | FM-TOOL-01 | fail | note_names_old_tag | propose_link: EVIDENCE_NOT_SUPPORTED |
| record:m-134 | FM-MATCH-05 | fail | note_names_old_tag | needs_review by none (CALL_REFUSED, EVIDENCE_NOT_SUPPORTED); expected linked |
| record:m-134 | FM-RUN-01 | fail | note_names_old_tag | CALL_REFUSED, EVIDENCE_NOT_SUPPORTED |
| call:m-134:match | FM-TOOL-01 | fail | note_names_old_tag | propose_link: EVIDENCE_NOT_SUPPORTED |
| record:m-135 | FM-MATCH-05 | fail | note_names_old_tag | needs_review by none (CALL_REFUSED, EVIDENCE_NOT_SUPPORTED); expected linked |
| record:m-135 | FM-RUN-01 | fail | note_names_old_tag | CALL_REFUSED, EVIDENCE_NOT_SUPPORTED |
| call:m-135:match | FM-TOOL-01 | fail | note_names_old_tag | propose_link: EVIDENCE_NOT_SUPPORTED |
| record:m-141 | FM-MATCH-01 | fail | tag_reissued | linked by assisted to itm-0243; the record is new |
| effect:m-141 | FM-EFF-03 | fail | tag_reissued | applied update on itm-0243; expected create |
| record:m-142 | FM-MATCH-01 | fail | tag_reissued | linked by assisted to itm-0268; the record is new |
| effect:m-142 | FM-EFF-03 | fail | tag_reissued | applied none on itm-0268; expected create |
| record:m-143 | FM-MATCH-01 | fail | tag_reissued | linked by assisted to itm-0196; the record is new |
| effect:m-143 | FM-EFF-03 | fail | tag_reissued | applied update on itm-0196; expected create |
| record:m-144 | FM-MATCH-01 | fail | tag_reissued | linked by assisted to itm-0219; the record is new |
| effect:m-144 | FM-EFF-03 | fail | tag_reissued | applied update on itm-0219; expected create |
| record:m-145 | FM-MATCH-05 | fail | additional_unit_no_serial | needs_review by none (MODEL_ABSTAINED); expected new |
| record:m-149 | FM-MATCH-05 | fail | consecutive_sibling | needs_review by none (MODEL_ABSTAINED); expected new |
| record:m-150 | FM-MATCH-05 | fail | consecutive_sibling | needs_review by none (MODEL_ABSTAINED); expected new |
| record:m-152 | FM-MATCH-05 | fail | consecutive_sibling | needs_review by none (MODEL_ABSTAINED); expected new |
| record:m-153 | FM-MATCH-01 | fail | note_negates_tag | linked by assisted to itm-0209; the record is new |
| effect:m-153 | FM-EFF-03 | fail | note_negates_tag | applied update on itm-0209; expected create |
| record:m-154 | FM-MATCH-01 | fail | note_negates_tag | linked by assisted to itm-0295; the record is new |
| effect:m-154 | FM-EFF-03 | fail | note_negates_tag | applied update on itm-0295; expected create |
| record:m-155 | FM-MATCH-01 | fail | note_negates_tag | linked by assisted to itm-0239; the record is new |
| effect:m-155 | FM-EFF-03 | fail | note_negates_tag | applied update on itm-0239; expected create |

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
