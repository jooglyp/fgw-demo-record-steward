# 1. Rules decide first, and a model only gives an opinion

Status: accepted. Implemented and tested.

## Context

Most ledger records name their catalog item without doubt: the serial number is the same, or the asset tag is the same and nothing speaks against it. A smaller part is open. The tag was changed after a repair, a serial was mistyped, or a second unit of the same product was bought and has no serial on file. For some of these the free-text note says what happened.

A language model can read a note. It can also be wrong with confidence, and a wrong link in a catalog is expensive: two physical pieces share one entry, loans and repairs are booked against the wrong piece, and the mistake is found only when someone stands in front of the shelf.

## Decision

Three layers, in a fixed order.

1. **Contract and exact rules.** A record is validated, then matched on identifiers. A record that the rules can decide never reaches a model. A record whose identifiers contradict each other goes to a reviewer and never reaches a model either.
2. **Guards on what may be asked.** For a record the rules leave open, code decides which outcome the identifiers leave room for. A link may be asked about only when a serial is equal, or a tag is equal, or the note names a tag, and never when the serials differ or when maker and model both differ. A new item may be asked about only when no candidate shares a serial or a tag. If neither is allowed the record goes to a reviewer with no model call.
3. **One opinion, as a typed call.** The model is offered two tools for the question at hand and must call one: propose the allowed outcome with evidence, or send the record to review. The evidence is a list of field relations. Code checks every pair against the relation it computed, checks that the item is one the model was shown, and refuses a link that cites no tie.

In the two-opinion mode a second call with another prompt, the candidates in the opposite order and no sight of the first answer must make the same accepted call. Anything else sends the record to a reviewer.

## Consequences

- A model cannot produce an outcome the identifiers rule out. The worst it can do is propose a link or a new item that the identifiers allow and the note speaks against.
- That worst case is real, and the guards do not remove it. Whether a model reads the note well is a measured property of the model and the prompt. `evals/` scores it on labelled cases, and false links are counted on their own and stop a release.
- Rule-decided records cost no model call. In the fixtures they are the larger part.
- The second opinion costs a second call for every open record and sends more records to review. The evaluation reports both.
- The guards are stricter than a careful person would be. A record with an equal serial on a renamed product goes to a reviewer although a person would link it at a glance.

## Alternatives considered

- **Let the model match from the raw records.** It would see more and could notice more. It could also link across products or invent an item id, and nothing but another model would catch it.
- **A similarity score with a threshold.** Cheap and familiar. A score cannot read "replacement unit, tag reissued", and the threshold would need real data to tune, which this repository does not have.
- **A model that explains its answer in prose.** Easier to read for a reviewer. Prose cannot be checked by code, and the reviewer would be asked to trust it.
