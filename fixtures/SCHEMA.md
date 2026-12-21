# Fixture schema

Everything in this folder is **synthetic**. The Quillmoor Equipment Cooperative, its four depots, the makers, the product lines, the asset tags and the serial numbers were invented for this repository. No record describes a person. The files are written by the seeded generator in `src/record_steward/synth/generator.py` (seed 20310915) and `MANIFEST.json` holds their hashes. `make rubric-check` fails if the files differ from what the generator writes.

No file was sampled, copied or derived from real inventory, and no value was fitted to real data.

## `catalog.json`

The cooperative's catalog before the import. It is the only thing the service may change, and only through an approved proposal.

| Field | Meaning |
| --- | --- |
| `cooperative` | Name of the invented cooperative |
| `depots` | Depot code to depot name: `ASH` Ashby Wharf, `FEN` Fenner Yard, `LOW` Lowmarket Hall, `TRN` Tern Hill |
| `items[].item_id` | Catalog id, `itm-` and four digits |
| `items[].asset_tag` | The cooperative's own label, `QM-` and five digits. May be missing |
| `items[].name` | What the piece is, for example "Chain block 1 tonne" |
| `items[].category` | One of `power_tools`, `hand_tools`, `garden`, `access`, `cleaning`, `lifting`, `measuring`, `lighting` |
| `items[].maker`, `items[].model` | Invented maker and model. Together they are the product line |
| `items[].serial` | Maker's serial number. May be missing |
| `items[].depot` | Depot code |
| `items[].status` | `available`, `on_loan`, `in_repair` or `retired` |
| `items[].version` | Starts at 1 and rises by one with each applied change |

313 items. Items `itm-0001` to `itm-0023` belong to three product lines that no ledger record and no labelled case touches. The examples in the prompts use them.

## `ledger_snapshot.jsonl`

The overnight export of the depot ledger, one record per line, 166 lines. The ledger is the external system. The import reads it in pages.

Two depots export schema version 2 and two still export version 1. The service upgrades version 1 before it does anything else.

| Version 2 field | Version 1 field | Meaning |
| --- | --- | --- |
| `schema_version` | `schema_version` | 2 or 1. Any other value is refused as `SCHEMA_UNSUPPORTED` |
| `source_id` | `id` | Ledger id, `led-`, a depot code in lower case and five digits |
| `source_version` | `rev` | Rises by one with every change the ledger makes to the record |
| `asset_tag` | `tag` | May be missing |
| `name` | `title` | |
| `category` | `kind` | |
| `maker`, `model` | `make_model` | Version 1 joins them with a space |
| `serial` | `serial_no` | May be missing |
| `depot` | `site` | Version 2 holds the code, version 1 the depot's name |
| `status` | `state` | Version 1 uses `ok`, `out`, `repair`, `scrapped` |
| `note` | `remarks` | Free text typed by depot staff, at most 240 characters. Like every text field it may not hold a control character such as a line break |
| `updated_at` | `ts` | Time of the change in the ledger |

A record with a field that is not in this table is refused as `SCHEMA_DRIFT`. The snapshot holds six records that are invalid on purpose: an unsupported version, an added field, an unknown depot, an unknown category and two records with missing fields.

## `ledger_events.jsonl`

Updates the ledger sent after the export was taken, one event per line. The line order is the delivery order, which is not the order in which the changes happened.

| Field | Meaning |
| --- | --- |
| `event_id` | `evt-` and 6 to 24 lower-case letters or digits. The same id on two lines is the same event delivered twice |
| `event_type` | Always `record.upserted` |
| `occurred_at` | Time of the change in the ledger |
| `record` | The whole record after the change, in the schema version of its depot |

Nine lines. They include a late correction to a record of the snapshot, one event that is delivered twice, two versions of one record that arrive in the wrong order, a record the snapshot did not have, a record in schema version 1, an event with an unsupported schema version and an event whose envelope is not valid.

## `identities.json`

Five demo users and their roles. They are role names with a number, not people.

| User | Roles |
| --- | --- |
| `operator-1` | operator, viewer |
| `reviewer-1` | reviewer, viewer |
| `reviewer-2` | reviewer, operator, viewer |
| `viewer-1` | viewer |
| `ledger-feed` | feed |

## Labelled cases

The labelled cases for the evaluation are in `evals/golden/cases.jsonl`, with the split in `evals/golden/split.json`. They come from the same generator and the same seed. `evals/README.md` describes them.
