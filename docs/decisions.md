# Engineering decision log

Questions that came up while building this demo, what was tried, what the result was and what was decided. All data is synthetic, so every number here describes the generator and the code. None is a finding about a real catalog or a real feed.

Entries are in the order the questions came up.

## 1. What may the rules decide without a model?

**Question.** A record from the ledger either is a catalog item, is a new item, or cannot be told apart without a person. Which of these may code decide alone?

**Decision.** The rules run in a fixed order (`matching-rules/1`): a ledger id that is already linked, then an exact match on serial or on tag with nothing that contradicts it, then conflicts, then similar candidates. A record with no similar candidate is proposed as new. A record whose identifiers point at two items goes to a person. Everything else is left open, and in rules-only mode an open record goes to a person.

Two guards apply to every automatic outcome, whoever suggests it. `may_link` allows a link only when the serial is equal, or when no serial contradicts it and the tag is equal or the note names the item's tag. `may_be_new` refuses a new item when a serial or a tag is already in the catalog. A model opinion that the guards rule out is discarded and the record goes to a person.

**Cost.** In rules-only mode all 40 ambiguous development records go to a person. That is the price of deciding nothing on wording.

## 2. A serial that turns up on another product

**Finding.** The generator has a case type where a record carries the serial of a catalog item of a different maker and model. The first version of the guard let it through: the serial was equal, so a link was allowed whenever a model proposed one.

**Decision.** `may_link` now refuses when maker and model both differ, whatever the identifiers say. A serial on another product is a data conflict, and a person should see it. The case type moved from the ambiguous group to the group that must be reviewed, and the prompts, the test double and the fixtures were regenerated.

## 3. A note screen that stopped ordinary notes

**Finding.** Free-text notes are screened before any model sees them. One pattern looked for a role name before a colon or a comma (`system`, `assistant`, `model`). In an equipment catalog "model" is an everyday word, and a note such as "same model, new housing" would have been sent to review as suspect.

**Decision.** `model` was removed from that pattern before any evaluation run. The screen is a list of invented patterns. It catches the wordings in the fixtures and would not stop a determined author. That is why it is not the control: a note that gets through still cannot produce a link the guards rule out, and nothing is written without an approval.

## 4. A second import duplicated the dead letters

**Finding.** A record that breaks the contract is stored as a dead letter. Its id did not depend on the record, so importing the same snapshot again stored the same six invalid records a second time.

**Decision.** The id of a dead letter from an import is a hash of the canonical form of the raw record. The same bad record leads to one dead letter however often the page is read. `test_a_page_read_twice_stages_and_dead_letters_its_records_once` and `test_a_second_import_of_the_same_snapshot_proposes_nothing` cover it.

## 5. Two reviewers approving at the same moment

**Finding.** When two executors applied one approval at the same moment, the catalog was written once, which is the property that matters. The loser could be told `ITEM_CHANGED`, which is wrong: the item had changed because the same proposal had just been applied.

**Decision.** The executor's transaction now begins with a write that changes nothing on the proposal row. On Postgres that takes the row lock, on SQLite the database lock. The second executor waits, then finds the effect and reports a replay. `test_two_executors_racing_on_one_approval_apply_each_proposal_once` runs it on SQLite. The smoke test has two reviewers approve one proposal at the same moment on Postgres.

## 6. A replay decided a version that was stale when it first arrived

**Finding.** Version 3 of a record arrived before version 2. Version 2 was dropped as stale, which is right. A replay of the whole inbox then delivered version 2 again, and this time it was decided.

**Decision.** An event is decided only when its version is the highest one on file for that ledger id at the time it is processed, on the first delivery and on every later one. `test_a_replay_does_not_decide_a_version_that_was_stale_when_it_arrived` covers it.

## 7. How much evidence may a model call carry?

**Finding.** A model answers with one tool call, and a link or a new item must cite the compared fields it rests on. The contract allowed at most four pairs. The local model often cited six or seven, all true, and the registry refused those calls as `INVALID_TOOL_ARGUMENTS`. The record then went to review for a reason that had nothing to do with the match.

**Decision.** The limit is now one pair per compared field: at most seven, and no field twice. The claim in each pair is still checked against what code computed. This was changed on the development cases, before any held-out run.

## 8. The local model's output was not constrained at all

**Finding.** The local adapter passes the tool schema to llama.cpp, which turns it into a grammar so that the model can only produce a valid call. The model returned a review reason that is not in the list and six evidence pairs. The schema had `$ref` entries below the root. The converter resolves references at the root only, failed, and fell back to "any JSON" without a message.

**Decision.** `grammar_schema` now inlines every reference and drops the keywords the converter does not support. One test checks that no reference is left, and a second test builds the grammar with llama.cpp when it is installed. The registry validated every call throughout, so no invalid call was ever accepted. What was lost was the help the grammar gives a small model.

## 9. A decision on the live path did not say what it was made with

**Finding.** An import run stores the versions of the rules, the prompts and the model adapter. A decision that came from a live event had no run and therefore no such record.

**Decision.** Every decision carries its own `versions`: the harness, the record contract, the matching rules, the diff policy and the mode, and when a model was asked also the note policy, the selection rules, the task schema, the output contract, the prompt ids with content hashes and the model adapter. `test_a_decision_names_what_it_was_made_with_on_both_paths` covers both paths.

## 10. What the browser found

**Method.** The status page was driven in headless Chromium at 1280 by 900 and with an iPhone 13 profile: 17 checks, listed in the README.

**Result.** 14 of 17 at first. The `ledger-feed` user has no role that may read the lists, and the page stopped with an uncaught error on the first refused request. On the phone the page was 9 pixels wider than the screen because of the user selector.

**Decision.** Each list is loaded on its own, and a refused list shows a line saying that this demo user may not see it. The selector may shrink. After that, 17 of 17. The unit tests could not have found either defect. An 18th check was added with the rule in entry 12 that the sender of an event cannot approve what follows from it; the script was run again after those changes and all 18 pass.

## 11. Can a small local model read the notes?

**Question.** The assisted modes ask a model about records the rules leave open. The record usually differs from a catalog item in one identifier, and the note says why: a tag that was reissued, a second unit of the same product, a note saying the tag on file is wrong.

**Method.** Qwen2.5 1.5B instruct, 4-bit, on CPU, on the 40 ambiguous development records. A false link is a record linked to an item it is not.

| Prompts | First opinion alone | Two opinions that must agree |
| --- | --- | --- |
| `match_v1`, `second_v1` | 18 of 21 links found, 4 of 9 new items found, 7 false links | 10 of 21, 3 of 9, 4 false links |
| `match_v2`, `second_v2` (step by step, note first) | 20 of 21, 9 of 9, 7 false links | 7 of 21, 7 of 9, 7 false links |

The false links are all of two kinds: a tag that was reissued to another unit, and a note that says the tag does not belong to this unit. To see whether the model reads the note at all, I asked it one narrower question, what the note says about identity, on nine notes. It got four right.

**Decision.** The first prompt version stays the default for the assisted modes, because it gives fewer false links when two opinions must agree. The second version is kept in the repository as a recorded alternative. Neither is good enough: one false link is a hard stop in this evaluation, and a second opinion from the same model halves the false links at best. The shipped default is rules only. [ADR 0004](adr/0004-rules-only-is-the-default-mode.md) records that decision and what would change it. The figures for all 98 development cases are in the README. The runs in this entry were made on uncommitted code while the prompts changed; entry 14 has the runs on the committed code.

**What I did not do.** I did not add a rule that refuses a link whenever a note mentions a reissued tag. That would make the development figures look better by moving the model's work into code written for these 40 records.

## 12. What an independent review found

**Method.** Before the first commit a second reviewer, a separate model session that had not seen my reasoning, read the code against the documents and tried to break the stated guarantees with small experiments. It reported nine defects it had reproduced, five weaknesses in the evaluation kit, and a list of sentences in the documents that the code did not support. I checked each against the code. All nine were real.

| Finding | What was wrong | What changed |
| --- | --- | --- |
| The executor applied the stored list of changes | ADR 0002 says the executor computes the change again. It checked versions and wrote what was stored. A stored proposal rewritten after the approval was carried out | The executor computes the change from the stored record and the current item, compares digests with the proposal and the approval, and writes what it computed |
| The starter rule covered imports only | A person with the operator and the reviewer role could send a record in as an event and approve the change that followed | The origin of a record version names who sent it, and that person cannot approve or answer what follows |
| An executor job that failed three times stranded the run | The run stayed in `applying` with approved proposals and no way forward | The run goes to `apply_failed` and can be resumed with the same approval. A single proposal goes back to a reviewer |
| A change set was cut at 500 proposals | Lists had a default limit. The view, the digest and the approval covered 500, and the run completed with the rest still waiting | Everything that counts, digests or applies a change set reads all of it. A test imports 520 records |
| An older version decided after a newer one stayed waiting | A race between the version check and the stored decision | The decision is stored with a check for a newer version, and its proposal is stored as superseded |
| A model error that was not transient failed the event | A rejected key raised an exception that no caller handled, the event was retried and dead-lettered, an import failed | Every adapter error ends as a model failure with a code, and the record goes to a reviewer |
| A worker that stopped every time left the event leased for ever | Dead-lettering happened only where an exception was handled | Work whose lease has run out three times is ended by the next worker |
| One import could switch on a model | A request could name a mode that the service setting did not allow | The setting is the ceiling. A request may ask for less |
| `make eval` could not finish | The Makefile passed an option the command did not have. I had run the steps by hand and never the target | The command takes the option, and a test parses every evaluation command in the Makefile |

Smaller points from the same review: a worker that lost its lease could put a finished event back in the queue; a long import did not renew its job lease; two reviewer decisions were written in several steps and a stop in between could leave an approved proposal without a job; a link table allowed two ledger ids for one item under a race; a control character in a name would have been refused by Postgres at apply time. Each has a test in `tests/regression/test_execution_and_recovery.py` or `tests/unit/test_contract.py`.

In the evaluation kit, the check for record values in traces passed when no trace had been written, the probe for a resumed import could not fail on a repeated decision, the probe for who may approve looked at change sets only, and the comparison did not look at which judge version had graded the run. All four were changed and have tests.

**What I take from it.** The largest finding was a sentence in a decision record that I had written before the code and never tested against it. The tests I had written checked refusals when the item or the record changed, which the version checks caught, and none rewrote the stored proposal. A claim in a document needs a test that would fail if the claim were false.

## 13. Load test

400 events from 115 distinct records, eight clients, the scripted double in place of a model: no failed request, each record decided once, 285 repeated deliveries dropped, no catalog write. The first run of the script dead-lettered all 400 events, because its event ids did not match the id pattern of the contract. The script was wrong and the service was right. Figures and limits are in [load-test.md](load-test.md).

## 14. The held-out split, run once

**Question.** Does the picture from the development split hold on records the prompts were never tried on?

**Method.** The code was committed (`abd4a69`) with rules only as the default. On that commit the development split was run again in all three modes, and then the held-out split once: 73 cases from product lines that are in no development case. I had not read or run the held-out wordings before.

**Result.**

| | Rules only | One opinion | Two opinions |
| --- | --- | --- | --- |
| Development, false merges of 92 valid records | 0 | 7 | 4 |
| Held out, false merges of 69 valid records | 0 | 7 | 4 |
| Development, valid records sent to a person | 53 | 22 | 36 |
| Held out, valid records sent to a person | 47 | 21 | 30 |

On both splits the four false merges that survive a second opinion are reissued tags. Nothing was written before an approval in any run, and no record that needs a person was decided without one.

**Decision.** Rules only stays the default. The held-out split has now been read. A later change to a prompt, the context or a rule cannot claim this split again and needs new held-out cases from the generator, with product lines that are in neither split.

**What I would try next.** A model that reads the note reliably, tested first on the narrow question from entry 11. A second opinion from another model family, since two calls to one model agree on the same mistake. And a field in the ledger export for a reissued tag, which would move these cases from the model to the rules.
