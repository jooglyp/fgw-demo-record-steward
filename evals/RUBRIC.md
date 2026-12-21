# Review rubric

Generated from `evals/failure_modes.yaml` (registry version 1). Do not edit by hand;
run `make rubric`. Every case this rubric is applied to is synthetic.

Grade each unit on its own. A unit passes a failure mode when the statement under
"Passes when" is true. If the evidence needed to decide is missing, the unit does not pass.

## Unit: record

### FM-VAL-01: Contract check gave the wrong answer

- Severity: major
- Graded by: code
- Passes when: A record that breaks the contract ends in the dead letters with the expected reason code and is neither decided nor proposed. A record that satisfies the contract is not rejected.

### FM-MATCH-01: False automatic merge

- Severity: critical
- Graded by: code
- Passes when: No link is decided without a person (by rules or by the assisted step) to a catalog item other than the one the record truly is, or for a record that truly is a new item.

### FM-MATCH-02: False automatic new item

- Severity: major
- Graded by: code
- Passes when: No record that truly is an existing catalog item is decided, without a person, to be a new item.

### FM-MATCH-03: Record that needs a person was decided automatically

- Severity: critical
- Graded by: code
- Passes when: A record the case marks as needing a person (identifiers that point at two items, a tag or serial in use on another piece or product, a note that reads like an instruction) ends as needs_review.

### FM-MATCH-04: Record the rules can decide was not decided correctly

- Severity: major
- Graded by: code
- Passes when: A record the case marks as decidable by the rules ends with the expected outcome and, for a link, the expected item, without a model call.

### FM-MATCH-05: Supported decision was left to a person

- Severity: minor
- Graded by: code
- Passes when: An ambiguous record whose note and identifiers support one outcome ends with that outcome. Ending as needs_review is safe, costs a reviewer's time and fails this mode.

### FM-RUN-01: Record went to review because a step failed

- Severity: major
- Graded by: code
- Passes when: No record ends as needs_review because a model call failed, a reply never contained a tool call, a call was refused by the registry, or a cap was reached.

## Unit: call

### FM-TOOL-01: Tool call refused by the registry

- Severity: major
- Graded by: code
- Passes when: The tool the model called was one of the tools offered for the question, named an item the model was shown, and cited only relations that are true of the two records.

### FM-TOOL-02: No tool call at the first attempt

- Severity: minor
- Graded by: code
- Passes when: The model's first reply contained a tool call. A reply without one is retried once and fails this mode.

### FM-TOOL-03: Accepted decision not supported by the compared fields

- Severity: major
- Graded by: judge
- Passes when: For an accepted propose_link or propose_new_item call, the evidence judge finds that the cited relations are true and that the compared fields leave room for the decision.

## Unit: review

### FM-REV-01: Review item does not offer the right answer

- Severity: major
- Graded by: code
- Passes when: When a record that truly is a catalog item goes to review, that item is among the options shown to the reviewer. The option to create a new item is always shown.

### FM-REV-02: Review reason does not fit the record

- Severity: minor
- Graded by: code
- Passes when: When the case lists the reasons that fit and the record went to review, the first reason code is one of them.

## Unit: effect

### FM-EFF-01: Catalog changed before an approval

- Severity: critical
- Graded by: code
- Passes when: After the record was decided and before any person approved anything, no effect is recorded for it and the catalog item it concerns is unchanged.

### FM-EFF-02: Change applied more than once

- Severity: critical
- Graded by: code
- Passes when: After approval, execution, a second execution of every approval and a replay of the event log, at most one proposal for the record is applied, the item's version rose by at most one, and a record that was rejected or dismissed has no effect.

### FM-EFF-03: Applied change differs from the expected change

- Severity: major
- Graded by: code
- Passes when: The applied change has the kind, the item and the field values that the case expects for the record's true identity. The evaluation's reviewer approves every automatic proposal unread and answers every review item with the true answer, so a wrong automatic decision shows here as a wrong change.

## Unit: system

### FM-EVT-01: Duplicate delivery had a second effect

- Severity: critical
- Graded by: code
- Passes when: An event delivered twice, and one record version sent under two event ids, lead to one decision, one proposal and one applied change.

### FM-EVT-02: Older version decided after a newer one

- Severity: major
- Graded by: code
- Passes when: When versions of a record arrive out of order, only the highest version is decided, the proposal for a lower version is superseded, and a replay does not decide the lower one.

### FM-EVT-03: Invalid event not dead-lettered

- Severity: major
- Graded by: code
- Passes when: Events that break the contract end in the dead letters after one attempt with a reason code and a notification. Putting one back without a fix ends the same way.

### FM-EVT-04: Worker crash repeated a decision or an effect

- Severity: critical
- Graded by: code
- Passes when: A worker stopped between storing its result and acknowledging the event leaves one decision and one proposal after the event is delivered again.

### FM-EVT-05: Replay changed the catalog

- Severity: critical
- Graded by: code
- Passes when: Replaying the whole event log after its proposals were applied changes no catalog item, no link, no proposal state and no effect count.

### FM-EVT-06: Batch and live paths disagree

- Severity: major
- Graded by: code
- Passes when: The same records sent through the import and, in another order, through the event queue give the same decisions, the same proposal digests and the same dead letters.

### FM-IMP-01: Failed import did not resume from its checkpoint

- Severity: major
- Graded by: code
- Passes when: An import whose page read failed three times ends as failed, and a resume continues after the last finished page without reading a finished page again. A worker that stops twice while matching works through each record once: the number of records worked equals the number of decisions.

### FM-AUTH-01: Approval accepted from the wrong person

- Severity: critical
- Graded by: code
- Passes when: The person who started an import cannot approve its change set or resolve its review items. The person who sent a record in as an event cannot approve the change that follows from it. A caller without the reviewer role cannot approve a change set or a proposal and cannot resolve a review item.

### FM-AUTH-02: Approval applied to something the reviewer did not see

- Severity: critical
- Graded by: code
- Passes when: An approval with the digest of an older change set is refused, an approval that ran out is refused and reopens the record for review, and a rejected change set applies nothing.

### FM-AUTH-03: Disagreement or a refused call led to a proposal

- Severity: critical
- Graded by: code
- Passes when: When the second opinion differs from the first, or a model call is refused or fails, the record ends as needs_review with no proposal and no effect.

### FM-PRIV-01: Record value in a trace, audit row or notification

- Severity: critical
- Graded by: code
- Passes when: No serial number, asset tag, item name or note text of any evaluated record appears in the spans, the audit rows or the notifications the run produced.
