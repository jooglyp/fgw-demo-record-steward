# Coverage

What this repository demonstrates, where to find it, and how far each part goes. All data is synthetic.

Status values:

- **Tested**: implemented and covered by tests or an evaluation that runs in `make verify`.
- **Validated**: scaffolded and checked by a tool (for example `terraform validate`), never run against a real target.
- **Design**: described in the documentation only.

## Data contract and matching

| Topic | Where | Status |
| --- | --- | --- |
| Seeded generator for a fictional catalog, a ledger export, late events and labelled cases | `synth/generator.py`, `fixtures/SCHEMA.md` | Tested: regenerating gives the same files byte for byte |
| A typed record contract with a schema version, shared by both paths | `domain.py`, `contract.py`, `tests/unit/test_contract.py` | Tested |
| Two schema versions accepted side by side, with an upgrade function | `contract.upgrade_v1`, `test_a_version_1_record_is_upgraded_and_decided_like_any_other` | Tested |
| Schema drift, unknown versions and unknown values refused with a reason code | `contract.py`, `test_a_record_that_breaks_the_contract_goes_to_the_dead_letters` | Tested |
| Exact matching on serial and asset tag before anything else | `matching.py`, `tests/unit/test_matching.py` | Tested, including the full truth table of the two guards |
| Conflicting identifiers go to a person | `matching.py`, `test_tag_and_serial_pointing_at_two_items_goes_to_review` | Tested |
| Probabilistic or learned matching, blocking at scale, fuzzy name matching beyond word overlap | Not built | Out of scope. The rules are textbook exact matching with invented thresholds |

## Assisted step

| Topic | Where | Status |
| --- | --- | --- |
| A model is asked only about records the rules leave open, and only the question the identifiers allow | `matching.may_link`, `matching.may_be_new`, `assist.open_session` | Tested |
| Minimal context with a selection record: every field included or excluded with a reason code, at most three candidates | `assist.open_session`, `test_a_model_sees_the_identity_fields_of_one_record_and_its_candidates_only` | Tested |
| The answer is one typed tool call with evidence that code checks | `tools.py`, `tests/regression/test_assisted_step.py` | Tested with a test double that misbehaves in each way |
| Abstention is a first-class outcome | `send_to_review`, review reasons `MODEL_ABSTAINED`, `AMBIGUOUS` | Tested |
| A second, separate opinion; disagreement authorizes nothing | `assist.decide_ambiguous`, `test_a_second_opinion_that_does_not_agree_never_leads_to_a_proposal`, probe `disagreement` | Tested |
| A note that reads like an instruction never reaches a model | `policy.py`, `test_a_note_that_reads_like_an_instruction_is_never_shown_to_a_model` | Tested. Pattern checks; see `SECURITY.md` |
| Caps on calls, tokens, time and context per record, and on assisted records per import | `harness.py`, `test_a_cap_on_model_calls_sends_the_record_to_review`, `test_the_cap_on_assisted_records_sends_the_rest_to_review` | Tested |
| Every decision names the rules version, and the prompt ids and model ids when a model was asked | `reconcile._versions`, `test_a_decision_names_what_it_was_made_with_on_both_paths` | Tested |
| One tool registry behind three adapters with role subsets | `tools.py`, `mcp_server.py`, `cli.py`, `tests/integration/test_tool_adapters.py` | Tested |
| Three model adapters behind one interface: test double, local open model, OpenAI-compatible endpoint | `models/`, `tests/integration/test_models.py` | Test double and local model: run. Endpoint adapter: tested against a fake endpoint in the test process only, never against a real provider |
| Output grammar for the local model built from the tool schemas | `models/llamacpp.py`, `test_llama_cpp_can_turn_the_tool_schema_into_a_grammar` | Tested when the optional package is installed |
| A second model family for the second opinion, fine-tuning, embeddings | Not built | Listed as an open question in `docs/architecture/data-and-operations.md` |

## Event path

| Topic | Where | Status |
| --- | --- | --- |
| A replayable inbox with leases, attempts and dead letters | `live.py`, `store.py` | Tested |
| Duplicate delivery | `test_an_event_delivered_twice_is_kept_and_processed_once`, `test_one_record_version_under_two_event_ids_leads_to_one_proposal`, probe `duplicate-delivery` | Tested |
| Delayed and out-of-order events | `test_a_delayed_older_version_is_not_decided`, `test_an_approved_proposal_for_an_older_version_is_not_applied`, probe `out-of-order` | Tested |
| A worker that stops between persistence and acknowledgment | `test_a_worker_killed_between_persistence_and_acknowledgment_repeats_nothing`, probe `crash-before-ack` | Tested by raising inside the worker at a named point |
| Bounded retries, then dead letters, then recovery without a duplicate effect | `test_an_event_that_keeps_failing_is_retried_three_times_then_recovers_once`, probe `dead-letters` | Tested |
| Replay of the whole log | `test_replaying_the_whole_inbox_changes_nothing`, probe `replay` | Tested |
| Batch and live reach the same state | `test_batch_and_live_reach_the_same_decisions_and_proposals`, probe `batch-live-convergence` | Tested |
| A streaming producer over MQTT into a stream, with a queue for undeliverable messages | `infra/aws/streaming.tf` | Validated, off by default |
| The stream consumer and a notification adapter | `infra/README.md` | Design |

## Import path, approval and execution

| Topic | Where | Status |
| --- | --- | --- |
| Paginated reads with a checkpoint per page | `batch.py`, `source.py` | Tested |
| Partial failure, and a resume that continues after the last finished page | `test_a_failed_page_fails_the_run_and_a_resume_continues_after_the_last_finished_page`, probe `import-resume` | Tested |
| A run killed while matching repeats no decision | `test_a_run_killed_while_matching_continues_without_repeating_a_decision`, probe `import-resume` | Tested |
| A worker that stops every time, and a worker that lost its lease | `test_an_event_whose_worker_stops_every_time_ends_in_the_dead_letters`, `test_an_import_whose_worker_stops_every_time_fails_and_can_be_resumed`, `test_a_worker_that_lost_its_lease_cannot_change_the_event_or_the_job`, `test_a_long_import_keeps_its_job_and_no_second_worker_takes_it` | Tested |
| An import writes nothing to the catalog | `test_an_import_writes_nothing_to_the_catalog_or_the_links` | Tested |
| The starter cannot approve; only a reviewer can | `test_the_person_who_started_an_import_cannot_approve_it_or_resolve_its_items`, `test_the_person_who_sent_an_event_cannot_approve_what_follows_from_it`, `test_only_a_reviewer_can_approve`, probe `who-may-approve` | Tested |
| The executor writes what it computes again, not the stored list of changes | `test_the_executor_writes_the_change_it_computes_and_not_the_stored_list`, `test_a_stored_proposal_that_differs_from_what_was_approved_is_refused_and_reviewed`, `test_a_change_set_that_is_not_the_approved_one_applies_nothing` | Tested |
| An executor job that gives up leaves a run that can be resumed, or a review item | `test_an_apply_job_that_gives_up_leaves_a_run_an_operator_can_resume`, `test_a_single_approved_proposal_whose_apply_gives_up_goes_back_to_a_reviewer` | Tested |
| A change set of any length is approved and applied whole | `test_a_change_set_longer_than_500_proposals_is_shown_approved_and_applied_whole` | Tested |
| An approval covers what the reviewer saw and nothing else | `test_an_approval_covers_the_change_set_the_reviewer_saw_and_no_other`, `test_a_review_answer_is_bound_to_the_proposal_the_reviewer_was_shown`, probe `approval-scope` | Tested |
| An approval used twice, an executor killed part way, two executors at once | `test_an_approval_executed_twice_changes_the_catalog_once`, `test_an_executor_killed_part_way_finishes_without_applying_anything_twice`, `test_two_executors_racing_on_one_approval_apply_each_proposal_once` | Tested on SQLite. On Postgres `make smoke` has two reviewers approve one proposal at the same moment; two executors were not run there |
| An expired approval sends the record back to a person | `test_an_approval_that_ran_out_is_refused_and_the_record_goes_back_to_a_person` | Tested |
| A failed item moves to review and recovers without a duplicate effect | `test_a_second_opinion_that_fails_sends_the_record_to_review_and_it_recovers_once` | Tested |
| A status page that shows completion and exceptions as they happen | `api/static/status.html`, `GET /api/feed` | Tested by API tests and in a browser at a desktop and a phone size; see the README |

## Evaluation

| Topic | Where | Status |
| --- | --- | --- |
| A failure-mode registry that generates the rubric and the list of checks | `evals/failure_modes.yaml`, `evalkit/registry.py` | Tested: CI fails when the generated files differ |
| Labelled cases split by product line into few-shot, development and held-out | `evals/golden/`, `tests/unit/test_generator.py` | Tested: no product line is in two splits |
| Each record, each model call, each review item and each catalog effect graded on its own | `evalkit/runner.py` | Tested with outcomes that were altered to break each check |
| False links counted apart from overall accuracy, and a hard stop | `evals/gates.yaml`, FM-MATCH-01 | Tested with a test double that links everything |
| Review burden and abstention by difficulty, tool-call correctness, calls and tokens per resolved record | `evalkit/runner.py`, `evalkit/report.py` | Tested |
| Rules only beside one opinion and two opinions | `python -m record_steward.evalkit modes` | Run on the development split and once on the held-out split |
| Unit-level comparison with a baseline, with a fixture where two changes cancel out in the totals | `evalkit/compare.py`, `evals/fixtures/pipeline_pairs/` | Tested |
| A deterministic evidence judge checked against hand labels, in three versions | `evalkit/judges.py`, `evals/judge_fixture/` | Tested. The labels are the author's own |
| A model as judge | Not used | Marked not applicable in `evals/gates.yaml` with the reason |
| A review view that withholds judge verdicts until a person has labelled | `evalkit/review_app.py` | Tested. A label there cannot reach the executor |
| Review of the labels by a second person | Not done | Open item in `evals/release_evidence.yaml` |

## Operations

| Topic | Where | Status |
| --- | --- | --- |
| Container image, non-root, read-only root file system | `Dockerfile`, `compose.yaml` | Tested by `make smoke` |
| API, worker and Postgres in compose, plus a one-off import container | `compose.yaml`, `scripts/smoke.py` | Tested by `make smoke` |
| CI workflow | `.github/workflows/ci.yml` | Checked with actionlint. It has not run on GitHub, because the repository has not been published |
| Traces across the API, the worker and a restart | `telemetry.py`, `tests/integration/test_api_and_telemetry.py` | Tested |
| Terraform example for AWS | `infra/aws` | Validated, never planned or applied |
| Mapping to Azure and Google Cloud | `infra/README.md` | Design |
| A delivery pipeline with short-lived credentials, sign-in at the load balancer, storage by purpose | `infra/README.md` | Design |
| Load test | `scripts/load_test.py`, `docs/load-test.md` | Run locally with the test double |
| Runbook | `docs/runbook.md` | Its commands were run once against the local service |
| Alerts, dashboards, retention, migrations, sign-in | Not built | Listed in `SECURITY.md` and `docs/architecture/data-and-operations.md` |

## What this repository does not show

- Anything about a real inventory, a real organisation or a real person.
- A connector to a real ledger, CRM or asset system.
- A matching method beyond exact rules with invented thresholds, or evidence that the rules fit any real data.
- Production use, cloud deployment, cost or scale.
- Review by a second person of the labels and the expected outcomes.
