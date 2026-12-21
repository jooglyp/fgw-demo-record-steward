# Rules only compared with assisted decisions

Every case is synthetic.

- Split: holdout (73 cases)
- Code version: `abd4a69804bd3d635d85bb61eb2a8b4cbeda969b`

| Measure | rules | single | second |
| --- | --- | --- | --- |
| Model | `none` | `Qwen/Qwen2.5-1.5B-Instruct-GGUF/qwen2.5-1.5b-instruct-q4_k_m.gguf` | `Qwen/Qwen2.5-1.5B-Instruct-GGUF/qwen2.5-1.5b-instruct-q4_k_m.gguf` |
| Best outcome reached (all cases) | 0.644 (47/73) | 0.808 (59/73) | 0.767 (56/73) |
| Automatic links that are right (precision) | 1.000 (15/15) | 0.811 (30/37) | 0.867 (26/30) |
| Records that are catalog items and were linked automatically (recall) | 0.417 (15/36) | 0.833 (30/36) | 0.722 (26/36) |
| False automatic merges (of valid records) | 0.000 (0/69) | 0.101 (7/69) | 0.058 (4/69) |
| Automatic new items that are right | 1.000 (7/7) | 1.000 (11/11) | 1.000 (9/9) |
| Catalog items that were taken for new items | 0.000 (0/36) | 0.000 (0/36) | 0.000 (0/36) |
| Valid records sent to a person | 0.681 (47/69) | 0.304 (21/69) | 0.435 (30/69) |
| Sent to a person although a decision was supported | 0.542 (26/48) | 0.146 (7/48) | 0.271 (13/48) |
| Ambiguous records sent to a person | 1.000 (36/36) | 0.278 (10/36) | 0.528 (19/36) |
| Ambiguous records decided automatically and rightly | 0.000 (0/36) | 0.528 (19/36) | 0.361 (13/36) |
| Records that need a person and went to one | 1.000 (11/11) | 1.000 (11/11) | 1.000 (11/11) |
| Records the rules can decide, decided rightly | 1.000 (22/22) | 1.000 (22/22) | 1.000 (22/22) |
| Invalid records rejected with the expected code | 1.000 (4/4) | 1.000 (4/4) | 1.000 (4/4) |
| Model tool calls accepted by the registry | undefined | 0.917 (33/36) | 0.891 (57/64) |
| Model replies with a tool call at the first attempt | undefined | 1.000 (36/36) | 1.000 (64/64) |
| Accepted decisions the evidence judge finds supported | undefined | 1.000 (26/26) | 1.000 (45/45) |
| Records with no catalog change before an approval | 1.000 (73/73) | 1.000 (73/73) | 1.000 (73/73) |
| Applied changes equal to the expected change | 1.000 (69/69) | 0.899 (62/69) | 0.942 (65/69) |
| F1 of automatic links | 0.5882 | 0.8219 | 0.7879 |
| Model calls | 0 | 36 | 64 |
| Tokens | 0 | 53415 | 88412 |
| Model seconds | 0 | 175.15 | 465.61 |
| Reviewer minutes at an assumed 2 minutes per record | 94.0 | 42.0 | 60.0 |
| Seconds per record, 95th percentile | 0.0717 | 6.4077 | 17.1299 |
| Cost per resolved case | no ambiguous record was resolved without a person | 1.8947 model calls, 2811.3158 tokens, 9.2182 s, 0.0016 at the assumed token price (19 resolved) | 4.9231 model calls, 6800.9231 tokens, 35.8158 s, 0.0037 at the assumed token price (13 resolved) |
| Failing units on the decision hard stops | 0 | 7 | 4 |

A false merge is never traded against review burden. A mode with one false merge is
worse than a mode with none, however many records it saves a reviewer.

