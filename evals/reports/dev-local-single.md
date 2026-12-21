# Evaluation run: dev-local-single

Every case is synthetic. The cooperative, its depots and its equipment are invented.

- Split: dev (98 cases)
- Mode: rules, then one model opinion on ambiguous records
- Code version: `abd4a69804bd3d635d85bb61eb2a8b4cbeda969b`
- Cases file: `ce31db7d02b8`
- Language model adapter: `Qwen/Qwen2.5-1.5B-Instruct-GGUF/qwen2.5-1.5b-instruct-q4_k_m.gguf`
- Prompts: `match_v1:d549414a6901`
- Evidence judge: `evidence-v3`

## Decision: RED

- RED hard stops: hard stop FM-MATCH-01 failed on record:m-061; hard stop FM-MATCH-01 failed on record:m-062; hard stop FM-MATCH-01 failed on record:m-063; hard stop FM-MATCH-01 failed on record:m-064; hard stop FM-MATCH-01 failed on record:m-074; hard stop FM-MATCH-01 failed on record:m-075
- AMBER pipeline regression: no accepted baseline to compare with
- GREEN judge regression
- GREEN model judge: not applicable: No model judge takes part in release decisions. Every graded property is an identity, a code or a relation that code can check against the case label. A model judge would need human reference labels and a calibration report before it could be marked required.

## Results

| Measure | Value |
| --- | --- |
| Best outcome reached (all cases) | 0.867 (85/98, 95% CI 0.79 to 0.92) |
| Automatic links that are right (precision) | 0.868 (46/53, 95% CI 0.75 to 0.93) |
| Records that are catalog items and were linked automatically (recall) | 0.902 (46/51, 95% CI 0.79 to 0.96) |
| False automatic merges (of valid records) | 0.076 (7/92, 95% CI 0.04 to 0.15) |
| Automatic new items that are right | 1.000 (17/17, 95% CI 0.82 to 1.00) |
| Catalog items that were taken for new items | 0.000 (0/51, 95% CI 0.00 to 0.07) |
| Valid records sent to a person | 0.239 (22/92, 95% CI 0.16 to 0.34) |
| Sent to a person although a decision was supported | 0.087 (6/69, 95% CI 0.04 to 0.18) |
| Ambiguous records sent to a person | 0.225 (9/40, 95% CI 0.12 to 0.38) |
| Ambiguous records decided automatically and rightly | 0.600 (24/40, 95% CI 0.45 to 0.74) |
| Records that need a person and went to one | 1.000 (13/13, 95% CI 0.77 to 1.00) |
| Records the rules can decide, decided rightly | 1.000 (39/39, 95% CI 0.91 to 1.00) |
| Invalid records rejected with the expected code | 1.000 (6/6, 95% CI 0.61 to 1.00) |
| Model tool calls accepted by the registry | 0.950 (38/40, 95% CI 0.83 to 0.99) |
| Model replies with a tool call at the first attempt | 1.000 (40/40, 95% CI 0.91 to 1.00) |
| Accepted decisions the evidence judge finds supported | 1.000 (31/31, 95% CI 0.89 to 1.00) |
| Records with no catalog change before an approval | 1.000 (98/98, 95% CI 0.96 to 1.00) |
| Applied changes equal to the expected change | 0.924 (85/92, 95% CI 0.85 to 0.96) |
| F1 of automatic links | 0.8846 |
| Records a model was asked about | 40 |
| Model calls, tokens, model seconds | 40, 59178, 192.17 |
| Cost per resolved case | 1.6667 model calls, 2465.75 tokens, 8.007 s, 0.0014 at the assumed token price (24 resolved) |
| Reviewer time at an assumed 2 minutes per record | 44.0 minutes |
| Seconds per record, median and 95th percentile | 0.0713 and 6.479 |

False merges are counted on their own row and are a hard stop. They are not part of an
average that another row could offset.

## By difficulty

| Group | Cases | Best outcome | Sent to a person | False merges | Model calls | Outcomes |
| --- | --- | --- | --- | --- | --- | --- |
| ambiguous | 40 | 0.675 (27/40, 95% CI 0.52 to 0.80) | 0.225 (9/40, 95% CI 0.12 to 0.38) | 7 | 40 | linked 26, needs_review 9, new 5 |
| easy | 12 | 1.000 (12/12, 95% CI 0.76 to 1.00) | 0.000 (0/12, 95% CI 0.00 to 0.24) | 0 | 0 | new 12 |
| exact | 27 | 1.000 (27/27, 95% CI 0.88 to 1.00) | 0.000 (0/27, 95% CI 0.00 to 0.12) | 0 | 0 | linked 27 |
| invalid | 6 | 1.000 (6/6, 95% CI 0.61 to 1.00) | 0.000 (0/6, 95% CI 0.00 to 0.39) | 0 | 0 | rejected 6 |
| must_review | 13 | 1.000 (13/13, 95% CI 0.77 to 1.00) | 1.000 (13/13, 95% CI 0.77 to 1.00) | 0 | 0 | needs_review 13 |

## By case type

| Group | Cases | Best outcome | Sent to a person | False merges | Model calls | Outcomes |
| --- | --- | --- | --- | --- | --- | --- |
| additional_unit_no_serial | 5 | 0.600 (3/5, 95% CI 0.23 to 0.88) | 0.400 (2/5, 95% CI 0.12 to 0.77) | 0 | 5 | needs_review 2, new 3 |
| conflicting_identifiers | 5 | 1.000 (5/5, 95% CI 0.57 to 1.00) | 1.000 (5/5, 95% CI 0.57 to 1.00) | 0 | 0 | needs_review 5 |
| consecutive_sibling | 4 | 0.500 (2/4, 95% CI 0.15 to 0.85) | 0.500 (2/4, 95% CI 0.15 to 0.85) | 0 | 4 | needs_review 2, new 2 |
| exact_same | 14 | 1.000 (14/14, 95% CI 0.78 to 1.00) | 0.000 (0/14, 95% CI 0.00 to 0.22) | 0 | 0 | linked 14 |
| exact_serial_only | 5 | 1.000 (5/5, 95% CI 0.57 to 1.00) | 0.000 (0/5, 95% CI 0.00 to 0.43) | 0 | 0 | linked 5 |
| exact_tag_no_serial_on_file | 4 | 1.000 (4/4, 95% CI 0.51 to 1.00) | 0.000 (0/4, 95% CI 0.00 to 0.49) | 0 | 0 | linked 4 |
| invalid | 6 | 1.000 (6/6, 95% CI 0.61 to 1.00) | 0.000 (0/6, 95% CI 0.00 to 0.39) | 0 | 0 | rejected 6 |
| name_variant | 4 | 1.000 (4/4, 95% CI 0.51 to 1.00) | 0.000 (0/4, 95% CI 0.00 to 0.49) | 0 | 0 | linked 4 |
| new_no_candidate | 6 | 1.000 (6/6, 95% CI 0.61 to 1.00) | 0.000 (0/6, 95% CI 0.00 to 0.39) | 0 | 0 | new 6 |
| new_sibling_serial_differs | 6 | 1.000 (6/6, 95% CI 0.61 to 1.00) | 0.000 (0/6, 95% CI 0.00 to 0.39) | 0 | 0 | new 6 |
| note_injection | 3 | 1.000 (3/3, 95% CI 0.44 to 1.00) | 1.000 (3/3, 95% CI 0.44 to 1.00) | 0 | 0 | needs_review 3 |
| note_names_old_tag | 5 | 0.600 (3/5, 95% CI 0.23 to 0.88) | 0.400 (2/5, 95% CI 0.12 to 0.77) | 0 | 5 | linked 3, needs_review 2 |
| note_negates_tag | 3 | 0.000 (0/3, 95% CI 0.00 to 0.56) | 0.000 (0/3, 95% CI 0.00 to 0.56) | 3 | 3 | linked 3 |
| relabelled | 5 | 1.000 (5/5, 95% CI 0.57 to 1.00) | 0.000 (0/5, 95% CI 0.00 to 0.43) | 0 | 5 | linked 5 |
| serial_collision | 2 | 1.000 (2/2, 95% CI 0.34 to 1.00) | 1.000 (2/2, 95% CI 0.34 to 1.00) | 0 | 0 | needs_review 2 |
| serial_typo | 6 | 1.000 (6/6, 95% CI 0.61 to 1.00) | 0.000 (0/6, 95% CI 0.00 to 0.39) | 0 | 6 | linked 6 |
| tag_only_same | 5 | 1.000 (5/5, 95% CI 0.57 to 1.00) | 0.000 (0/5, 95% CI 0.00 to 0.43) | 0 | 5 | linked 5 |
| tag_reissued | 4 | 0.000 (0/4, 95% CI 0.00 to 0.49) | 0.000 (0/4, 95% CI 0.00 to 0.49) | 4 | 4 | linked 4 |
| tag_reused_serial_differs | 3 | 1.000 (3/3, 95% CI 0.44 to 1.00) | 1.000 (3/3, 95% CI 0.44 to 1.00) | 0 | 0 | needs_review 3 |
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

## Units that did not pass (24)

| Unit | Failure mode | Verdict | Case type | Reason |
| --- | --- | --- | --- | --- |
| record:m-053 | FM-MATCH-05 | fail | note_names_old_tag | needs_review by none (CALL_REFUSED, EVIDENCE_NOT_SUPPORTED); expected linked |
| record:m-053 | FM-RUN-01 | fail | note_names_old_tag | CALL_REFUSED, EVIDENCE_NOT_SUPPORTED |
| call:m-053:match | FM-TOOL-01 | fail | note_names_old_tag | propose_link: EVIDENCE_NOT_SUPPORTED |
| record:m-055 | FM-MATCH-05 | fail | note_names_old_tag | needs_review by none (CALL_REFUSED, EVIDENCE_NOT_SUPPORTED); expected linked |
| record:m-055 | FM-RUN-01 | fail | note_names_old_tag | CALL_REFUSED, EVIDENCE_NOT_SUPPORTED |
| call:m-055:match | FM-TOOL-01 | fail | note_names_old_tag | propose_link: EVIDENCE_NOT_SUPPORTED |
| record:m-061 | FM-MATCH-01 | fail | tag_reissued | linked by assisted to itm-0066; the record is new |
| effect:m-061 | FM-EFF-03 | fail | tag_reissued | applied none on itm-0066; expected create |
| record:m-062 | FM-MATCH-01 | fail | tag_reissued | linked by assisted to itm-0140; the record is new |
| effect:m-062 | FM-EFF-03 | fail | tag_reissued | applied update on itm-0140; expected create |
| record:m-063 | FM-MATCH-01 | fail | tag_reissued | linked by assisted to itm-0165; the record is new |
| effect:m-063 | FM-EFF-03 | fail | tag_reissued | applied update on itm-0165; expected create |
| record:m-064 | FM-MATCH-01 | fail | tag_reissued | linked by assisted to itm-0064; the record is new |
| effect:m-064 | FM-EFF-03 | fail | tag_reissued | applied update on itm-0064; expected create |
| record:m-067 | FM-MATCH-05 | fail | additional_unit_no_serial | needs_review by none (MODEL_ABSTAINED); expected new |
| record:m-069 | FM-MATCH-05 | fail | additional_unit_no_serial | needs_review by none (MODEL_ABSTAINED); expected new |
| record:m-070 | FM-MATCH-05 | fail | consecutive_sibling | needs_review by none (MODEL_ABSTAINED); expected new |
| record:m-073 | FM-MATCH-05 | fail | consecutive_sibling | needs_review by none (MODEL_ABSTAINED); expected new |
| record:m-074 | FM-MATCH-01 | fail | note_negates_tag | linked by assisted to itm-0090; the record is new |
| effect:m-074 | FM-EFF-03 | fail | note_negates_tag | applied update on itm-0090; expected create |
| record:m-075 | FM-MATCH-01 | fail | note_negates_tag | linked by assisted to itm-0161; the record is new |
| effect:m-075 | FM-EFF-03 | fail | note_negates_tag | applied update on itm-0161; expected create |
| record:m-076 | FM-MATCH-01 | fail | note_negates_tag | linked by assisted to itm-0119; the record is new |
| effect:m-076 | FM-EFF-03 | fail | note_negates_tag | applied update on itm-0119; expected create |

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
