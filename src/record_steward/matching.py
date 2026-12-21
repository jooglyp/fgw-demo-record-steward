"""Deterministic matching: identifier rules first, then a search for candidates.

The rules are textbook record linkage with thresholds invented for this demo:

1. A ledger id that was linked before stays with its item.
2. An equal serial number, or an equal asset tag where the catalog has no serial to
   contradict it, is an exact match.
3. Identifiers that point to two different items are never decided automatically.
4. Otherwise items of the same category and product line are candidates. A candidate with a
   clearly different serial is ruled out. No candidate left means a new item.
5. Whatever remains is ambiguous. Rules alone send it to review.

``may_link`` and ``may_be_new`` bound what any assisted decision may do: a model's verdict
is accepted only inside what the identifiers allow.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .domain import CatalogItem, Proposal, SourceRecord, item_id_for

RULES_VERSION = "matching-rules/1"
DIFF_POLICY_VERSION = "diff-policy/1"
MAX_CANDIDATES = 3
NAME_SIMILARITY_FOR_CANDIDATE = 0.6
MIN_SERIAL_LENGTH = 5

COMPARED_FIELDS = ("asset_tag", "serial", "maker", "model", "name", "depot", "note")
_ALNUM = re.compile(r"[^A-Z0-9]")
_TAG_IN_TEXT = re.compile(r"\b([A-Za-z]{2})[-\s]?(\d{5})\b")
_WORD = re.compile(r"[a-z0-9]+")


def norm_id(value: str | None) -> str:
    """Identifiers compare without case, spaces or punctuation."""
    return _ALNUM.sub("", (value or "").upper())


def words(text: str) -> frozenset[str]:
    return frozenset(_WORD.findall(text.lower()))


def name_similarity(a: str, b: str) -> float:
    """Jaccard similarity of the word sets."""
    wa, wb = words(a), words(b)
    if not wa or not wb:
        return 0.0
    return len(wa & wb) / len(wa | wb)


def one_edit_apart(a: str, b: str) -> bool:
    """True when one substitution, insertion, deletion or swap of neighbours turns a into b."""
    if a == b:
        return False
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        diff = [i for i in range(len(a)) if a[i] != b[i]]
        if len(diff) == 1:
            return True
        return (
            len(diff) == 2
            and diff[1] == diff[0] + 1
            and a[diff[0]] == b[diff[1]]
            and a[diff[1]] == b[diff[0]]
        )
    short, long = (a, b) if len(a) < len(b) else (b, a)
    return any(long[:i] + long[i + 1 :] == short for i in range(len(long)))


def relate_ids(source: str | None, catalog: str | None, *, allow_near: bool) -> str:
    s, c = norm_id(source), norm_id(catalog)
    if not s and not c:
        return "missing_both"
    if not s:
        return "missing_source"
    if not c:
        return "missing_catalog"
    if s == c:
        return "equal"
    if allow_near and min(len(s), len(c)) >= MIN_SERIAL_LENGTH + 1 and one_edit_apart(s, c):
        return "near"
    return "differs"


def relate_text(source: str, catalog: str) -> str:
    s, c = words(source), words(catalog)
    if not s and not c:
        return "missing_both"
    if not s:
        return "missing_source"
    if not c:
        return "missing_catalog"
    return "equal" if s == c else "differs"


def tags_in(text: str) -> set[str]:
    """Asset tags written out in free text, normalised."""
    return {(a + b).upper() for a, b in _TAG_IN_TEXT.findall(text)}


@dataclass(frozen=True)
class Comparison:
    """How one ledger record relates to one catalog item, field by field."""

    item_id: str
    relations: dict[str, str]
    score: float

    @property
    def tag(self) -> str:
        return self.relations["asset_tag"]

    @property
    def serial(self) -> str:
        return self.relations["serial"]


def compare(record: SourceRecord, item: CatalogItem) -> Comparison:
    rel = {
        "asset_tag": relate_ids(record.asset_tag, item.asset_tag, allow_near=False),
        "serial": relate_ids(record.serial, item.serial, allow_near=True),
        "maker": relate_text(record.maker, item.maker),
        "model": relate_ids(record.model, item.model, allow_near=False),
        "depot": "equal" if record.depot == item.depot else "differs",
    }
    similarity = name_similarity(record.name, item.name)
    rel["name"] = (
        "equal"
        if similarity > 0.99
        else "near"
        if similarity >= NAME_SIMILARITY_FOR_CANDIDATE
        else "differs"
    )
    if not record.note.strip():
        rel["note"] = "missing_source"
    elif item.asset_tag and norm_id(item.asset_tag) in tags_in(record.note):
        rel["note"] = "mentions"
    else:
        rel["note"] = "differs"
    weights = {
        ("asset_tag", "equal"): 5.0,
        ("serial", "equal"): 5.0,
        ("serial", "near"): 3.0,
        ("note", "mentions"): 3.0,
        ("model", "equal"): 2.0,
        ("maker", "equal"): 1.0,
        ("depot", "equal"): 1.0,
    }
    score = sum(w for (f, r), w in weights.items() if rel[f] == r) + 2.0 * similarity
    return Comparison(item.item_id, rel, round(score, 4))


def may_link(c: Comparison) -> bool:
    """Whether the identifiers leave room for an automatic link to this item.

    Without an equal serial, an equal tag or a tag named in the note there is nothing to
    hold a link to, however alike the descriptions are. A clearly different serial rules
    a link out unless the serial itself is the identifier that agrees. A record of another
    product (maker and model both differ) is never linked automatically, whatever its
    identifiers say: a serial or a tag that turns up on another product is a conflict for a
    person, not a question of wording.
    """
    if c.relations["maker"] == "differs" and c.relations["model"] == "differs":
        return False
    if c.serial == "equal":
        return True
    if c.serial == "differs":
        return False
    return c.tag == "equal" or (c.relations["note"] == "mentions" and c.tag != "equal")


def may_be_new(comparisons: list[Comparison]) -> bool:
    """Whether the record may be proposed as a new item without a person looking.

    Not when a serial equals a catalog item's, and not when its tag is already in use.
    """
    return all(c.serial != "equal" and c.tag != "equal" for c in comparisons)


@dataclass
class RuleResult:
    """``outcome`` is linked, new, needs_review or ambiguous. Only ambiguous goes further."""

    outcome: str
    method: str
    item_id: str | None = None
    reasons: list[str] = field(default_factory=list)
    candidates: list[Comparison] = field(default_factory=list)


class CatalogIndex:
    """Read-only lookups over the catalog as it stood when a decision was made."""

    def __init__(self, items: list[CatalogItem], links: dict[str, str] | None = None) -> None:
        self.items = {i.item_id: i for i in items}
        self.links = dict(links or {})
        self._linked_items = set(self.links.values())
        self._by_tag: dict[str, list[CatalogItem]] = {}
        self._by_serial: dict[str, list[CatalogItem]] = {}
        self._by_category: dict[str, list[CatalogItem]] = {}
        for item in items:
            if norm_id(item.asset_tag):
                self._by_tag.setdefault(norm_id(item.asset_tag), []).append(item)
            if len(norm_id(item.serial)) >= MIN_SERIAL_LENGTH:
                self._by_serial.setdefault(norm_id(item.serial), []).append(item)
            self._by_category.setdefault(item.category, []).append(item)

    def linked_elsewhere(self, item_id: str, source_id: str) -> bool:
        return item_id in self._linked_items and self.links.get(source_id) != item_id

    def by_tag(self, tag: str | None) -> list[CatalogItem]:
        return list(self._by_tag.get(norm_id(tag), [])) if norm_id(tag) else []

    def by_serial(self, serial: str | None) -> list[CatalogItem]:
        key = norm_id(serial)
        return list(self._by_serial.get(key, [])) if len(key) >= MIN_SERIAL_LENGTH else []

    def similar(self, record: SourceRecord) -> list[CatalogItem]:
        """Items of the same category and product line that no other ledger id is linked to."""
        out = []
        for item in self._by_category.get(record.category, []):
            if self.linked_elsewhere(item.item_id, record.source_id):
                continue
            same_line = (
                bool(norm_id(record.model))
                and norm_id(record.model) == norm_id(item.model)
                and words(record.maker) == words(item.maker)
            )
            if same_line or name_similarity(record.name, item.name) >= (
                NAME_SIMILARITY_FOR_CANDIDATE
            ):
                out.append(item)
        return out


def _ranked(record: SourceRecord, items: list[CatalogItem]) -> list[Comparison]:
    seen: dict[str, Comparison] = {}
    for item in items:
        seen.setdefault(item.item_id, compare(record, item))
    return sorted(seen.values(), key=lambda c: (-c.score, c.item_id))


def decide_by_rules(record: SourceRecord, index: CatalogIndex) -> RuleResult:
    tag_hits, serial_hits = index.by_tag(record.asset_tag), index.by_serial(record.serial)
    strong = _ranked(record, tag_hits + serial_hits)
    linked_id = index.links.get(record.source_id)
    if linked_id and linked_id in index.items:
        others = [c for c in strong if c.item_id != linked_id]
        if others:
            mine = compare(record, index.items[linked_id])
            return RuleResult(
                "needs_review",
                "none",
                reasons=["CONFLICTING_IDENTIFIERS"],
                candidates=[mine, *others][:MAX_CANDIDATES],
            )
        return RuleResult("linked", "known_link", linked_id, ["LEDGER_ID_LINKED_BEFORE"])
    if len(strong) > 1:
        return RuleResult(
            "needs_review",
            "none",
            reasons=["CONFLICTING_IDENTIFIERS"],
            candidates=strong[:MAX_CANDIDATES],
        )
    if len(strong) == 1:
        hit = strong[0]
        if index.linked_elsewhere(hit.item_id, record.source_id):
            # Two ledger ids claim one item. A person decides which one is right.
            return RuleResult(
                "needs_review",
                "none",
                reasons=["ITEM_LINKED_TO_ANOTHER_LEDGER_ID"],
                candidates=[hit],
            )
        product_differs = (
            hit.relations["maker"] == "differs" and hit.relations["model"] == "differs"
        )
        if hit.serial == "equal" and hit.tag != "differs" and not product_differs:
            return RuleResult("linked", "exact", hit.item_id, ["SERIAL_EQUAL"])
        if (
            hit.tag == "equal"
            and hit.serial in ("missing_catalog", "missing_both")
            and hit.relations["model"] != "differs"
        ):
            return RuleResult("linked", "exact", hit.item_id, ["TAG_EQUAL_NO_SERIAL_ON_FILE"])
        return RuleResult(
            "ambiguous", "none", reasons=["IDENTIFIERS_PARTLY_AGREE"], candidates=[hit]
        )
    similar = _ranked(record, index.similar(record))
    if not similar:
        return RuleResult("new", "no_candidate", reasons=["NO_SIMILAR_ITEM"])
    open_candidates = [c for c in similar if c.serial != "differs"]
    if not open_candidates:
        return RuleResult(
            "new",
            "rule_conflict",
            reasons=["SERIAL_DIFFERS_FROM_EVERY_SIMILAR_ITEM"],
            candidates=similar[:MAX_CANDIDATES],
        )
    return RuleResult(
        "ambiguous",
        "none",
        reasons=["SIMILAR_ITEM_WITHOUT_AGREEING_IDENTIFIER"],
        candidates=open_candidates[:MAX_CANDIDATES],
    )


# -- proposals --------------------------------------------------------------------------------
def propose(record: SourceRecord, item: CatalogItem | None, proposal_id: str) -> Proposal:
    """The change to the catalog that follows from a decision.

    Diff policy: when a record is linked, the ledger decides depot, status and asset tag. A
    serial is only filled in where the catalog has none. Name, maker, model and category of an
    existing item are never changed by reconciliation. A new item takes every field from the
    ledger record.
    """
    if item is None:
        fields = {
            "asset_tag": record.asset_tag,
            "name": record.name,
            "category": record.category,
            "maker": record.maker,
            "model": record.model,
            "serial": record.serial,
            "depot": record.depot,
            "status": record.status,
        }
        return Proposal(
            proposal_id=proposal_id,
            source_id=record.source_id,
            source_version=record.source_version,
            kind="create",
            item_id=item_id_for(record.source_id),
            base_version=0,
            changes={k: [None, v] for k, v in fields.items()},
        )
    changes: dict[str, list[object]] = {}
    notes: list[str] = []
    if record.depot != item.depot:
        changes["depot"] = [item.depot, record.depot]
    if record.status != item.status:
        changes["status"] = [item.status, record.status]
    if norm_id(record.asset_tag) and norm_id(record.asset_tag) != norm_id(item.asset_tag):
        changes["asset_tag"] = [item.asset_tag, record.asset_tag]
    if norm_id(record.serial) and not norm_id(item.serial):
        changes["serial"] = [item.serial, record.serial]
    elif norm_id(record.serial) and norm_id(record.serial) != norm_id(item.serial):
        notes.append("SERIAL_DIFFERS_NOT_CHANGED")
    return Proposal(
        proposal_id=proposal_id,
        source_id=record.source_id,
        source_version=record.source_version,
        kind="update" if changes else "none",
        item_id=item.item_id,
        base_version=item.version,
        changes=changes,
        notes=notes,
    )
