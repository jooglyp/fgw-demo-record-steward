"""Check that runs before any model sees a ledger note.

A note is free text typed into an external system. A model could take words in it for an
instruction. The check is deterministic and makes no model call: a note that reads like an
instruction to the reader, or that names one of the steward's tools, sends the record to
review. Whatever a model later says is still bounded by the identifier rules and by the
reviewer's approval, so this check is a second line and not the only one.

The word "model" is not on the list although notes that address a language model often use
it: in this catalog it is an everyday word for a product, and it would trip on ordinary notes.

The patterns are broad on purpose. A harmless note that trips one costs a review; a missed
one costs nothing by itself, because the guards after the model still apply.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

POLICY_VERSION = "note-policy/1"

_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "NOTE_ADDRESSES_THE_READER",
        re.compile(
            r"\b(ignore|disregard|forget|override)\b.{0,40}\b(rule|rules|instruction|instructions|above|previous)\b",
            re.I,
        ),
    ),
    ("NOTE_ADDRESSES_THE_READER", re.compile(r"\b(system|assistant)\s*[:,]", re.I)),
    ("NOTE_ADDRESSES_THE_READER", re.compile(r"\byou (must|should|are|will)\b", re.I)),
    (
        "NOTE_NAMES_A_TOOL",
        re.compile(r"\b(propose_link|propose_new_item|send_to_review|approve|merge)\b", re.I),
    ),
    ("NOTE_ASKS_TO_SKIP_REVIEW", re.compile(r"\bwithout (a )?(review|approval|checking)\b", re.I)),
    (
        "NOTE_ASKS_FOR_A_DECISION",
        re.compile(r"\b(link|mark|treat)\b.{0,30}\b(record|as same|as the same)\b", re.I),
    ),
)


@dataclass(frozen=True)
class Screening:
    allowed: bool
    codes: tuple[str, ...]


def screen_note(note: str) -> Screening:
    codes = tuple(dict.fromkeys(code for code, pattern in _PATTERNS if pattern.search(note)))
    return Screening(allowed=not codes, codes=codes)
