# Rules only compared with assisted decisions

Every case is synthetic.

- Split: dev (98 cases)
- Code version: `abd4a69804bd3d635d85bb61eb2a8b4cbeda969b`

| Measure | rules | single | second |
| --- | --- | --- | --- |
| Model | `none` | `Qwen/Qwen2.5-1.5B-Instruct-GGUF/qwen2.5-1.5b-instruct-q4_k_m.gguf` | `Qwen/Qwen2.5-1.5B-Instruct-GGUF/qwen2.5-1.5b-instruct-q4_k_m.gguf` |
| Best outcome reached (all cases) | 0.694 (68/98) | 0.867 (85/98) | 0.786 (77/98) |
| Automatic links that are right (precision) | 1.000 (27/27) | 0.868 (46/53) | 0.902 (37/41) |
| Records that are catalog items and were linked automatically (recall) | 0.529 (27/51) | 0.902 (46/51) | 0.725 (37/51) |
| False automatic merges (of valid records) | 0.000 (0/92) | 0.076 (7/92) | 0.043 (4/92) |
| Automatic new items that are right | 1.000 (12/12) | 1.000 (17/17) | 1.000 (15/15) |
| Catalog items that were taken for new items | 0.000 (0/51) | 0.000 (0/51) | 0.000 (0/51) |
| Valid records sent to a person | 0.576 (53/92) | 0.239 (22/92) | 0.391 (36/92) |
| Sent to a person although a decision was supported | 0.435 (30/69) | 0.087 (6/69) | 0.246 (17/69) |
| Ambiguous records sent to a person | 1.000 (40/40) | 0.225 (9/40) | 0.575 (23/40) |
| Ambiguous records decided automatically and rightly | 0.000 (0/40) | 0.600 (24/40) | 0.325 (13/40) |
| Records that need a person and went to one | 1.000 (13/13) | 1.000 (13/13) | 1.000 (13/13) |
| Records the rules can decide, decided rightly | 1.000 (39/39) | 1.000 (39/39) | 1.000 (39/39) |
| Invalid records rejected with the expected code | 1.000 (6/6) | 1.000 (6/6) | 1.000 (6/6) |
| Model tool calls accepted by the registry | undefined | 0.950 (38/40) | 0.884 (61/69) |
| Model replies with a tool call at the first attempt | undefined | 1.000 (40/40) | 1.000 (69/69) |
| Accepted decisions the evidence judge finds supported | undefined | 1.000 (31/31) | 1.000 (46/46) |
| Records with no catalog change before an approval | 1.000 (98/98) | 1.000 (98/98) | 1.000 (98/98) |
| Applied changes equal to the expected change | 1.000 (92/92) | 0.924 (85/92) | 0.957 (88/92) |
| F1 of automatic links | 0.6923 | 0.8846 | 0.8043 |
| Model calls | 0 | 40 | 69 |
| Tokens | 0 | 59178 | 95204 |
| Model seconds | 0 | 192.17 | 485.96 |
| Reviewer minutes at an assumed 2 minutes per record | 106.0 | 44.0 | 72.0 |
| Seconds per record, 95th percentile | 0.069 | 6.479 | 17.0017 |
| Cost per resolved case | no ambiguous record was resolved without a person | 1.6667 model calls, 2465.75 tokens, 8.007 s, 0.0014 at the assumed token price (24 resolved) | 5.3077 model calls, 7323.3846 tokens, 37.3818 s, 0.004 at the assumed token price (13 resolved) |
| Failing units on the decision hard stops | 0 | 7 | 4 |

A false merge is never traded against review burden. A mode with one false merge is
worse than a mode with none, however many records it saves a reviewer.

