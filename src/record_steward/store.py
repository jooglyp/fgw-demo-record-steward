"""Durable state: catalog sandbox, ledger records, decisions, proposals, reviews, the event inbox.

The same code runs on SQLite (single process demo and tests) and on Postgres (the compose
stack, where the API and the worker are separate processes). Timestamps are ISO-8601 UTC
strings and JSON is text, so both backends behave the same way.

Where record content lives: ``records`` and ``inbox`` hold ledger payloads, ``catalog_items``
holds the catalog. The audit trail, the notifications and the traces hold identifiers,
versions, counts, field names and reason codes, and never a value of a record.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta
from typing import Any

import sqlalchemy as sa
from sqlalchemy import event as sa_event
from sqlalchemy.exc import IntegrityError

from .domain import CatalogItem, Proposal, SourceRecord, change_set_digest
from .errors import ExecutionRefused, InvalidRequest, NotFound

metadata = sa.MetaData()

kv = sa.Table(
    "kv",
    metadata,
    sa.Column("key", sa.String(60), primary_key=True),
    sa.Column("value", sa.Text, nullable=False),
)

catalog = sa.Table(
    "catalog_items",
    metadata,
    sa.Column("item_id", sa.String(40), primary_key=True),
    sa.Column("asset_tag", sa.String(20)),
    sa.Column("name", sa.String(80), nullable=False),
    sa.Column("category", sa.String(24), nullable=False),
    sa.Column("maker", sa.String(40), nullable=False),
    sa.Column("model", sa.String(40), nullable=False),
    sa.Column("serial", sa.String(40)),
    sa.Column("depot", sa.String(8), nullable=False),
    sa.Column("status", sa.String(16), nullable=False),
    sa.Column("version", sa.Integer, nullable=False),
    sa.Column("updated_at", sa.String(40), nullable=False),
)

links = sa.Table(
    "links",
    metadata,
    sa.Column("source_id", sa.String(20), primary_key=True),
    # One ledger id per item. Two executors that link two ledger ids to one item at the
    # same moment cannot both commit.
    sa.Column("item_id", sa.String(40), nullable=False, unique=True),
    sa.Column("proposal_id", sa.String(40), nullable=False),
)

records = sa.Table(
    "records",
    metadata,
    sa.Column("source_id", sa.String(20), primary_key=True),
    sa.Column("source_version", sa.Integer, primary_key=True),
    sa.Column("body", sa.Text, nullable=False),
    sa.Column("origin", sa.String(60), nullable=False),
    sa.Column("staged_at", sa.String(40), nullable=False),
)

decisions = sa.Table(
    "decisions",
    metadata,
    sa.Column("source_id", sa.String(20), primary_key=True),
    sa.Column("source_version", sa.Integer, primary_key=True),
    sa.Column("outcome", sa.String(16), nullable=False),
    sa.Column("method", sa.String(16), nullable=False),
    sa.Column("item_id", sa.String(40)),
    sa.Column("detail", sa.Text, nullable=False),
    sa.Column("run_id", sa.String(40)),
    sa.Column("created_at", sa.String(40), nullable=False),
)

proposals = sa.Table(
    "proposals",
    metadata,
    sa.Column("proposal_id", sa.String(40), primary_key=True),
    sa.Column("source_id", sa.String(20), nullable=False),
    sa.Column("source_version", sa.Integer, nullable=False),
    sa.Column("kind", sa.String(8), nullable=False),
    sa.Column("item_id", sa.String(40), nullable=False),
    sa.Column("base_version", sa.Integer, nullable=False),
    sa.Column("body", sa.Text, nullable=False),
    sa.Column("digest", sa.String(40), nullable=False),
    sa.Column("method", sa.String(16), nullable=False),
    # proposed, approved, applied, rejected, superseded, refused
    sa.Column("state", sa.String(12), nullable=False),
    sa.Column("run_id", sa.String(40)),
    sa.Column("approval_id", sa.String(40)),
    sa.Column("refusal", sa.String(40)),
    sa.Column("created_at", sa.String(40), nullable=False),
)

reviews = sa.Table(
    "review_items",
    metadata,
    sa.Column("review_id", sa.String(40), primary_key=True),
    sa.Column("source_id", sa.String(20), nullable=False),
    sa.Column("source_version", sa.Integer, nullable=False),
    sa.Column("reasons", sa.Text, nullable=False),
    sa.Column("candidates", sa.Text, nullable=False),
    sa.Column("state", sa.String(12), nullable=False),  # open, resolved, superseded
    sa.Column("run_id", sa.String(40)),
    sa.Column("resolution", sa.String(12)),
    sa.Column("resolved_by", sa.String(60)),
    sa.Column("created_at", sa.String(40), nullable=False),
)

approvals = sa.Table(
    "approvals",
    metadata,
    sa.Column("approval_id", sa.String(40), primary_key=True),
    sa.Column("scope", sa.String(12), nullable=False),  # change_set or proposal
    sa.Column("run_id", sa.String(40)),
    sa.Column("subject", sa.String(40), nullable=False),  # run id or proposal id
    sa.Column("digest", sa.String(40), nullable=False),
    sa.Column("reviewer", sa.String(60), nullable=False),
    sa.Column("action", sa.String(12), nullable=False),
    sa.Column("expires_at", sa.String(40), nullable=False),
    sa.Column("created_at", sa.String(40), nullable=False),
)

effects = sa.Table(
    "effects",
    metadata,
    sa.Column("effect_key", sa.String(40), primary_key=True),  # the proposal id
    sa.Column("approval_id", sa.String(40), nullable=False),
    sa.Column("item_id", sa.String(40), nullable=False),
    sa.Column("kind", sa.String(8), nullable=False),
    sa.Column("item_version", sa.Integer, nullable=False),
    sa.Column("applied_at", sa.String(40), nullable=False),
)

inbox = sa.Table(
    "inbox",
    metadata,
    sa.Column("offset", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("event_id", sa.String(40), nullable=False, unique=True),
    sa.Column("payload", sa.Text, nullable=False),
    sa.Column("origin", sa.String(60), nullable=False),
    sa.Column("state", sa.String(12), nullable=False),  # queued, leased, done, dead
    sa.Column("attempts", sa.Integer, nullable=False, default=0),
    sa.Column("leased_by", sa.String(60)),
    sa.Column("lease_until", sa.String(40)),
    sa.Column("result", sa.String(60)),
    sa.Column("traceparent", sa.String(80)),
    sa.Column("received_at", sa.String(40), nullable=False),
)

runs = sa.Table(
    "runs",
    metadata,
    sa.Column("run_id", sa.String(40), primary_key=True),
    sa.Column("kind", sa.String(16), nullable=False),
    sa.Column("status", sa.String(24), nullable=False),
    sa.Column("requested_by", sa.String(60), nullable=False),
    sa.Column("state", sa.Text, nullable=False, default="{}"),
    sa.Column("outcome", sa.Text, nullable=False, default="{}"),
    sa.Column("traceparent", sa.String(80)),
    sa.Column("trace_id", sa.String(40)),
    sa.Column("created_at", sa.String(40), nullable=False),
    sa.Column("updated_at", sa.String(40), nullable=False),
)

jobs = sa.Table(
    "jobs",
    metadata,
    sa.Column("job_id", sa.String(40), primary_key=True),
    sa.Column("run_id", sa.String(40)),
    sa.Column("kind", sa.String(16), nullable=False),
    sa.Column("payload", sa.Text, nullable=False, default="{}"),
    sa.Column("state", sa.String(16), nullable=False),
    sa.Column("attempts", sa.Integer, nullable=False, default=0),
    sa.Column("leased_by", sa.String(60)),
    sa.Column("lease_until", sa.String(40)),
    sa.Column("last_error", sa.String(120)),
    sa.Column("created_at", sa.String(40), nullable=False),
)

notifications = sa.Table(
    "notifications",
    metadata,
    sa.Column("seq", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("ts", sa.String(40), nullable=False),
    sa.Column("kind", sa.String(40), nullable=False),
    sa.Column("severity", sa.String(8), nullable=False),  # info, warning, error
    sa.Column("run_id", sa.String(40)),
    sa.Column("ref", sa.String(60)),
    sa.Column("detail", sa.Text, nullable=False, default="{}"),
)

audit = sa.Table(
    "audit",
    metadata,
    sa.Column("seq", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("ts", sa.String(40), nullable=False),
    sa.Column("run_id", sa.String(40)),
    sa.Column("trace_id", sa.String(40)),
    sa.Column("actor", sa.String(60), nullable=False),
    sa.Column("event", sa.String(40), nullable=False),
    sa.Column("detail", sa.Text, nullable=False, default="{}"),
)

CATALOG_FIELDS = ("asset_tag", "name", "category", "maker", "model", "serial", "depot", "status")
PENDING = ("proposed", "approved")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def _iso(value: datetime) -> str:
    return value.isoformat()


def make_engine(database_url: str) -> sa.Engine:
    if database_url.startswith("sqlite"):
        engine = sa.create_engine(
            database_url, connect_args={"check_same_thread": False, "timeout": 15}
        )

        @sa_event.listens_for(engine, "connect")
        def _pragmas(dbapi_conn: Any, _record: Any) -> None:
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA synchronous=NORMAL")
            cur.execute("PRAGMA busy_timeout=15000")
            cur.close()

        return engine
    return sa.create_engine(database_url, pool_pre_ping=True)


def _row(row: Any, *json_fields: str) -> dict[str, Any]:
    out = dict(row._mapping)
    for name in json_fields:
        out[name] = json.loads(out[name])
    return out


class Store:
    def __init__(self, database_url: str) -> None:
        self.database_url = database_url
        self.engine = make_engine(database_url)

    # -- lifecycle -----------------------------------------------------------------------------
    def create_all(self) -> None:
        metadata.create_all(self.engine)

    def ping(self) -> bool:
        with self.engine.connect() as conn:
            conn.execute(sa.text("SELECT 1"))
        return True

    def close(self) -> None:
        self.engine.dispose()

    def shared_value(self, key: str, default: str) -> str:
        """Return the stored value for ``key``, storing ``default`` first if there is none."""
        try:
            with self.engine.begin() as conn:
                conn.execute(kv.insert().values(key=key, value=default))
        except IntegrityError:
            pass
        with self.engine.connect() as conn:
            return str(conn.execute(sa.select(kv.c.value).where(kv.c.key == key)).scalar_one())

    # -- catalog -------------------------------------------------------------------------------
    def seed_catalog(self, items: list[CatalogItem], now: datetime) -> bool:
        """Load the catalog once. Returns False when a catalog is already there."""
        try:
            with self.engine.begin() as conn:
                conn.execute(kv.insert().values(key="catalog_seeded", value=_iso(now)))
                conn.execute(
                    catalog.insert(), [{**i.model_dump(), "updated_at": _iso(now)} for i in items]
                )
        except IntegrityError:
            return False
        return True

    def catalog_items(self) -> list[CatalogItem]:
        with self.engine.connect() as conn:
            rows = conn.execute(catalog.select().order_by(catalog.c.item_id)).all()
        return [
            CatalogItem(**{k: v for k, v in r._mapping.items() if k != "updated_at"}) for r in rows
        ]

    def get_item(self, item_id: str) -> CatalogItem | None:
        with self.engine.connect() as conn:
            row = conn.execute(catalog.select().where(catalog.c.item_id == item_id)).first()
        if row is None:
            return None
        return CatalogItem(**{k: v for k, v in row._mapping.items() if k != "updated_at"})

    def catalog_revision(self) -> int:
        """Number of effects applied so far. It changes whenever the catalog or a link does."""
        with self.engine.connect() as conn:
            return int(conn.execute(sa.select(sa.func.count()).select_from(effects)).scalar() or 0)

    def all_links(self) -> dict[str, str]:
        with self.engine.connect() as conn:
            return {r.source_id: r.item_id for r in conn.execute(links.select()).all()}

    # -- ledger records ------------------------------------------------------------------------
    def stage(self, record: SourceRecord, origin: str, now: datetime) -> str:
        """Keep one version of a ledger record.

        Returns ``latest`` when it is the highest version seen so far, ``stale`` when a
        higher one is already stored and ``duplicate`` when this very version is.
        """
        with self.engine.connect() as conn:
            highest = conn.execute(
                sa.select(sa.func.max(records.c.source_version)).where(
                    records.c.source_id == record.source_id
                )
            ).scalar()
        try:
            with self.engine.begin() as conn:
                conn.execute(
                    records.insert().values(
                        source_id=record.source_id,
                        source_version=record.source_version,
                        body=record.model_dump_json(),
                        origin=origin,
                        staged_at=_iso(now),
                    )
                )
        except IntegrityError:
            return "duplicate"
        return "latest" if highest is None or record.source_version > highest else "stale"

    def latest_version(self, source_id: str) -> int | None:
        with self.engine.connect() as conn:
            return conn.execute(
                sa.select(sa.func.max(records.c.source_version)).where(
                    records.c.source_id == source_id
                )
            ).scalar()

    def get_record(self, source_id: str, source_version: int) -> SourceRecord:
        with self.engine.connect() as conn:
            row = conn.execute(
                sa.select(records.c.body).where(
                    records.c.source_id == source_id, records.c.source_version == source_version
                )
            ).first()
        if row is None:
            raise NotFound(code="RECORD_NOT_FOUND")
        return SourceRecord.model_validate_json(row.body)

    def record_origin(self, source_id: str, source_version: int) -> str | None:
        """Where a record version came from: ``batch:<run id>`` or ``live:<principal id>``."""
        with self.engine.connect() as conn:
            return conn.execute(
                sa.select(records.c.origin).where(
                    records.c.source_id == source_id, records.c.source_version == source_version
                )
            ).scalar()

    def waiting_origins(self, run_id: str) -> set[str]:
        """Origins of the record versions behind the waiting proposals of a run."""
        stmt = (
            sa.select(records.c.origin)
            .distinct()
            .select_from(
                proposals.join(
                    records,
                    sa.and_(
                        records.c.source_id == proposals.c.source_id,
                        records.c.source_version == proposals.c.source_version,
                    ),
                )
            )
            .where(proposals.c.run_id == run_id, proposals.c.state == "proposed")
        )
        with self.engine.connect() as conn:
            return {str(r[0]) for r in conn.execute(stmt).all()}

    def undecided_latest(self) -> list[tuple[str, int]]:
        """Latest version of every ledger record that has no decision yet, in a stable order."""
        newest = (
            sa.select(records.c.source_id, sa.func.max(records.c.source_version).label("v"))
            .group_by(records.c.source_id)
            .subquery()
        )
        stmt = (
            sa.select(newest.c.source_id, newest.c.v)
            .outerjoin(
                decisions,
                sa.and_(
                    decisions.c.source_id == newest.c.source_id,
                    decisions.c.source_version == newest.c.v,
                ),
            )
            .where(decisions.c.source_id.is_(None))
            .order_by(newest.c.source_id)
        )
        with self.engine.connect() as conn:
            return [(r.source_id, int(r.v)) for r in conn.execute(stmt).all()]

    def record_counts(self) -> dict[str, int]:
        with self.engine.connect() as conn:
            ids = conn.execute(sa.select(sa.func.count(sa.distinct(records.c.source_id)))).scalar()
            versions = conn.execute(sa.select(sa.func.count()).select_from(records)).scalar()
        return {"ledger_records": int(ids or 0), "versions": int(versions or 0)}

    # -- decisions, proposals, reviews ---------------------------------------------------------
    def get_decision(self, source_id: str, source_version: int) -> dict[str, Any] | None:
        with self.engine.connect() as conn:
            row = conn.execute(
                decisions.select().where(
                    decisions.c.source_id == source_id,
                    decisions.c.source_version == source_version,
                )
            ).first()
        return _row(row, "detail") if row else None

    def save_outcome(
        self,
        *,
        decision: dict[str, Any],
        proposal: Proposal | None,
        review: dict[str, Any] | None,
        run_id: str | None,
        now: datetime,
    ) -> str:
        """Store a decision with its proposal or review item in one transaction.

        Returns ``duplicate`` when this record version was decided before; nothing is
        written then. Otherwise ``waiting``, or ``superseded`` when a newer version of the
        record is on file by now: the decision is kept and its proposal or review item is
        stored as superseded. Proposals and review items of older versions are superseded
        here too, so a newer version and its predecessors are never both waiting, whichever
        of them is decided last.
        """
        stale = False
        try:
            with self.engine.begin() as conn:
                conn.execute(
                    decisions.insert().values(
                        source_id=decision["source_id"],
                        source_version=decision["source_version"],
                        outcome=decision["outcome"],
                        method=decision["method"],
                        item_id=decision.get("item_id"),
                        detail=json.dumps(decision, sort_keys=True),
                        run_id=run_id,
                        created_at=_iso(now),
                    )
                )
                self._supersede(conn, decision["source_id"], decision["source_version"])
                newest = conn.execute(
                    sa.select(sa.func.max(records.c.source_version)).where(
                        records.c.source_id == decision["source_id"]
                    )
                ).scalar()
                stale = newest is not None and newest > decision["source_version"]
                if proposal is not None:
                    conn.execute(
                        proposals.insert().values(
                            proposal_id=proposal.proposal_id,
                            source_id=proposal.source_id,
                            source_version=proposal.source_version,
                            kind=proposal.kind,
                            item_id=proposal.item_id,
                            base_version=proposal.base_version,
                            body=proposal.model_dump_json(),
                            digest=proposal.digest,
                            method=decision["method"],
                            state="superseded" if stale else "proposed",
                            refusal="SOURCE_SUPERSEDED" if stale else None,
                            run_id=run_id,
                            created_at=_iso(now),
                        )
                    )
                if review is not None:
                    conn.execute(
                        reviews.insert().values(
                            review_id=review["review_id"],
                            source_id=decision["source_id"],
                            source_version=decision["source_version"],
                            reasons=json.dumps(review["reasons"]),
                            candidates=json.dumps(review["candidates"]),
                            state="superseded" if stale else "open",
                            run_id=run_id,
                            created_at=_iso(now),
                        )
                    )
        except IntegrityError:
            return "duplicate"
        return "superseded" if stale else "waiting"

    @staticmethod
    def _supersede(conn: sa.Connection, source_id: str, below_version: int) -> None:
        conn.execute(
            proposals.update()
            .where(
                proposals.c.source_id == source_id,
                proposals.c.source_version < below_version,
                proposals.c.state.in_(PENDING),
            )
            .values(state="superseded", refusal="SOURCE_SUPERSEDED")
        )
        conn.execute(
            reviews.update()
            .where(
                reviews.c.source_id == source_id,
                reviews.c.source_version < below_version,
                reviews.c.state == "open",
            )
            .values(state="superseded")
        )

    def supersede(self, source_id: str, below_version: int) -> None:
        with self.engine.begin() as conn:
            self._supersede(conn, source_id, below_version)

    def get_proposal(self, proposal_id: str) -> dict[str, Any]:
        with self.engine.connect() as conn:
            row = conn.execute(
                proposals.select().where(proposals.c.proposal_id == proposal_id)
            ).first()
        if row is None:
            raise NotFound(code="PROPOSAL_NOT_FOUND")
        return _row(row, "body")

    def list_proposals(
        self,
        *,
        run_id: str | None = None,
        states: tuple[str, ...] | None = None,
        approval_id: str | None = None,
        standalone: bool = False,
        limit: int | None = 500,
    ) -> list[dict[str, Any]]:
        """Proposals in a stable order. ``limit=None`` returns all of them: anything that
        counts, digests or applies a change set must not work on a cut list."""
        stmt = proposals.select().order_by(proposals.c.created_at, proposals.c.proposal_id)
        if run_id is not None:
            stmt = stmt.where(proposals.c.run_id == run_id)
        if standalone:
            stmt = stmt.where(proposals.c.run_id.is_(None))
        if states is not None:
            stmt = stmt.where(proposals.c.state.in_(states))
        if approval_id is not None:
            stmt = stmt.where(proposals.c.approval_id == approval_id)
        if limit is not None:
            stmt = stmt.limit(limit)
        with self.engine.connect() as conn:
            return [_row(r, "body") for r in conn.execute(stmt).all()]

    def proposal_counts(self) -> dict[str, int]:
        with self.engine.connect() as conn:
            rows = conn.execute(
                sa.select(proposals.c.state, sa.func.count()).group_by(proposals.c.state)
            ).all()
        return {state: int(n) for state, n in rows}

    def mark_proposals(
        self,
        proposal_ids: list[str],
        *,
        state: str,
        expect: str,
        approval_id: str | None = None,
        refusal: str | None = None,
    ) -> int:
        """Move proposals from ``expect`` to ``state``. Returns how many were moved."""
        if not proposal_ids:
            return 0
        values: dict[str, Any] = {"state": state}
        if approval_id is not None:
            values["approval_id"] = approval_id
        if refusal is not None:
            values["refusal"] = refusal
        with self.engine.begin() as conn:
            return int(
                conn.execute(
                    proposals.update()
                    .where(proposals.c.proposal_id.in_(proposal_ids), proposals.c.state == expect)
                    .values(**values)
                ).rowcount
            )

    def decide_change_set(
        self, *, run_id: str, digest: str, approval: dict[str, Any], now: datetime
    ) -> int:
        """Record a reviewer's answer to the waiting change set of a run. One transaction.

        The run's new status, the approval, the state of every waiting proposal and the
        job for the executor are written together or not at all. The digest is computed
        again from the proposals that wait at this moment, inside the transaction, so a
        proposal that was superseded since the reviewer looked refuses the whole answer.
        Returns the number of proposals the answer covers.
        """
        approve = approval["action"] == "approve"
        waiting = sa.and_(proposals.c.run_id == run_id, proposals.c.state == "proposed")
        with self.engine.begin() as conn:
            # The write comes first, so that this transaction holds the lock before it reads.
            moved = conn.execute(
                runs.update()
                .where(runs.c.run_id == run_id, runs.c.status == "awaiting_approval")
                .values(status="applying" if approve else "rejected", updated_at=_iso(now))
            )
            if moved.rowcount != 1:
                raise InvalidRequest(code="RUN_NOT_AWAITING_APPROVAL")
            # Locked, so that a newer record version cannot supersede one of them between
            # this read and the update below.
            rows = conn.execute(
                sa.select(proposals.c.digest).where(waiting).with_for_update()
            ).all()
            if change_set_digest([r.digest for r in rows]) != digest:
                raise ExecutionRefused(code="CHANGE_SET_CHANGED")
            conn.execute(approvals.insert().values(**approval))
            conn.execute(
                proposals.update()
                .where(waiting)
                .values(
                    state="approved" if approve else "rejected",
                    approval_id=approval["approval_id"],
                )
            )
            if approve:
                self._enqueue(conn, run_id, "apply", {"approval_id": approval["approval_id"]}, now)
        return len(rows)

    def decide_proposal(self, *, proposal_id: str, approval: dict[str, Any], now: datetime) -> None:
        """Record a reviewer's answer to one waiting proposal. One transaction."""
        approve = approval["action"] == "approve"
        with self.engine.begin() as conn:
            moved = conn.execute(
                proposals.update()
                .where(
                    proposals.c.proposal_id == proposal_id,
                    proposals.c.state == "proposed",
                    proposals.c.digest == approval["digest"],
                )
                .values(
                    state="approved" if approve else "rejected",
                    approval_id=approval["approval_id"],
                )
            )
            if moved.rowcount != 1:
                raise InvalidRequest(code="PROPOSAL_NOT_WAITING")
            conn.execute(approvals.insert().values(**approval))
            if approve:
                self._enqueue(
                    conn,
                    approval["run_id"],
                    "apply",
                    {"approval_id": approval["approval_id"]},
                    now,
                )

    def resolve_review_with_proposal(
        self,
        *,
        review_id: str,
        resolution: str,
        proposal: Proposal,
        run_id: str | None,
        approval: dict[str, Any],
        now: datetime,
    ) -> None:
        """A reviewer's own resolution of a review item. One transaction.

        The review item is closed, the proposal it leads to is stored as approved with its
        approval, and the job for the executor is queued. A stop in between leaves the
        item open and nothing else, so the reviewer can answer again.
        """
        with self.engine.begin() as conn:
            closed = conn.execute(
                reviews.update()
                .where(reviews.c.review_id == review_id, reviews.c.state == "open")
                .values(state="resolved", resolution=resolution, resolved_by=approval["reviewer"])
            )
            if closed.rowcount != 1:
                raise InvalidRequest(code="REVIEW_ITEM_NOT_OPEN")
            self._insert_reviewed_proposal(
                conn, proposal, run_id=run_id, approval=approval, now=now
            )
            self._enqueue(conn, run_id, "apply", {"approval_id": approval["approval_id"]}, now)

    @staticmethod
    def _insert_reviewed_proposal(
        conn: sa.Connection,
        proposal: Proposal,
        *,
        run_id: str | None,
        approval: dict[str, Any],
        now: datetime,
    ) -> None:
        conn.execute(approvals.insert().values(**approval))
        conn.execute(
            proposals.insert().values(
                proposal_id=proposal.proposal_id,
                source_id=proposal.source_id,
                source_version=proposal.source_version,
                kind=proposal.kind,
                item_id=proposal.item_id,
                base_version=proposal.base_version,
                body=proposal.model_dump_json(),
                digest=proposal.digest,
                method="review",
                state="approved",
                run_id=run_id,
                approval_id=approval["approval_id"],
                created_at=_iso(now),
            )
        )

    def open_review(
        self,
        *,
        review_id: str,
        source_id: str,
        source_version: int,
        reasons: list[str],
        candidates: list[dict[str, Any]],
        run_id: str | None,
        now: datetime,
    ) -> bool:
        """Add a review item. False when one with this id exists."""
        try:
            with self.engine.begin() as conn:
                conn.execute(
                    reviews.insert().values(
                        review_id=review_id,
                        source_id=source_id,
                        source_version=source_version,
                        reasons=json.dumps(reasons),
                        candidates=json.dumps(candidates),
                        state="open",
                        run_id=run_id,
                        created_at=_iso(now),
                    )
                )
        except IntegrityError:
            return False
        return True

    def get_review(self, review_id: str) -> dict[str, Any]:
        with self.engine.connect() as conn:
            row = conn.execute(reviews.select().where(reviews.c.review_id == review_id)).first()
        if row is None:
            raise NotFound(code="REVIEW_ITEM_NOT_FOUND")
        return _row(row, "reasons", "candidates")

    def list_reviews(self, state: str | None = "open", limit: int = 200) -> list[dict[str, Any]]:
        stmt = reviews.select().order_by(reviews.c.created_at, reviews.c.review_id).limit(limit)
        if state is not None:
            stmt = stmt.where(reviews.c.state == state)
        with self.engine.connect() as conn:
            return [_row(r, "reasons", "candidates") for r in conn.execute(stmt).all()]

    def count_reviews(self, run_id: str, state: str = "open") -> int:
        stmt = (
            sa.select(sa.func.count())
            .select_from(reviews)
            .where(reviews.c.run_id == run_id, reviews.c.state == state)
        )
        with self.engine.connect() as conn:
            return int(conn.execute(stmt).scalar() or 0)

    def review_counts(self) -> dict[str, int]:
        with self.engine.connect() as conn:
            rows = conn.execute(
                sa.select(reviews.c.state, sa.func.count()).group_by(reviews.c.state)
            ).all()
        return {state: int(n) for state, n in rows}

    def resolve_review(self, review_id: str, resolution: str, reviewer: str) -> bool:
        """Close an open review item. False when it was no longer open."""
        with self.engine.begin() as conn:
            done = conn.execute(
                reviews.update()
                .where(reviews.c.review_id == review_id, reviews.c.state == "open")
                .values(state="resolved", resolution=resolution, resolved_by=reviewer)
            )
        return done.rowcount == 1

    # -- approvals and effects -----------------------------------------------------------------
    def get_approval(self, approval_id: str) -> dict[str, Any]:
        with self.engine.connect() as conn:
            row = conn.execute(
                approvals.select().where(approvals.c.approval_id == approval_id)
            ).first()
        if row is None:
            raise NotFound(code="APPROVAL_NOT_FOUND")
        return dict(row._mapping)

    def approvals_for_run(self, run_id: str) -> list[dict[str, Any]]:
        with self.engine.connect() as conn:
            rows = conn.execute(
                approvals.select()
                .where(approvals.c.run_id == run_id)
                .order_by(approvals.c.created_at)
            ).all()
        return [dict(r._mapping) for r in rows]

    def get_effect(self, effect_key: str) -> dict[str, Any] | None:
        with self.engine.connect() as conn:
            row = conn.execute(effects.select().where(effects.c.effect_key == effect_key)).first()
        return dict(row._mapping) if row else None

    def count_effects(self) -> int:
        return self.catalog_revision()

    def apply(
        self, proposal_id: str, approval_id: str, now: datetime, fresh: Proposal
    ) -> dict[str, Any]:
        """Apply one approved proposal to the catalog, exactly once.

        ``fresh`` is the change the executor computed again from the stored record version
        and the catalog item as it is now. Its fields are what is written. The stored
        proposal contributes its state, its approval and its digest: when that digest is
        not the digest of ``fresh``, the stored proposal is not what the record and the
        item give, and nothing is written.

        The catalog write, the link, the effect row and the proposal's new state are one
        transaction. The effect key is the proposal id and is unique, so a replay or a second
        executor cannot apply it twice. The write is refused when the ledger has sent a newer
        version of the record since, or when the item is no longer at the version the
        change was computed against.
        """
        done = self.get_effect(proposal_id)
        if done is not None:
            return {**done, "duplicate": True}
        refusal: str | None = None
        version = 0
        try:
            with self.engine.begin() as conn:
                # A write comes first, so that this transaction holds the lock on the proposal
                # (the row in Postgres, the database in SQLite) before it reads anything. A
                # second executor waits here until the first has committed, and then sees
                # the first one's effect instead of a half-updated picture.
                conn.execute(
                    proposals.update()
                    .where(proposals.c.proposal_id == proposal_id)
                    .values(state=proposals.c.state)
                )
                # Another executor may have applied this proposal since the lookup above.
                # That is a replay, not a refusal.
                if conn.execute(
                    sa.select(effects.c.effect_key).where(effects.c.effect_key == proposal_id)
                ).first():
                    raise _Replayed
                row = conn.execute(
                    proposals.select()
                    .where(proposals.c.proposal_id == proposal_id)
                    .with_for_update()
                ).first()
                if row is None:
                    raise NotFound(code="PROPOSAL_NOT_FOUND")
                if row.state == "superseded":
                    raise ExecutionRefused(code="SOURCE_SUPERSEDED")
                if row.state != "approved" or row.approval_id != approval_id:
                    raise ExecutionRefused(code="PROPOSAL_NOT_APPROVED")
                newest = conn.execute(
                    sa.select(sa.func.max(records.c.source_version)).where(
                        records.c.source_id == row.source_id
                    )
                ).scalar()
                same = (
                    row.digest == fresh.digest
                    and row.source_id == fresh.source_id
                    and row.source_version == fresh.source_version
                )
                fields = {k: v[1] for k, v in fresh.changes.items()}
                if newest != row.source_version:
                    refusal = "SOURCE_SUPERSEDED"
                elif not same:
                    refusal = "PROPOSAL_CHANGED"
                elif fresh.kind == "create":
                    conn.execute(
                        catalog.insert().values(
                            item_id=fresh.item_id, version=1, updated_at=_iso(now), **fields
                        )
                    )
                    version = 1
                else:
                    version = fresh.base_version
                    current = conn.execute(
                        sa.select(catalog.c.version).where(catalog.c.item_id == fresh.item_id)
                    ).scalar()
                    if current != fresh.base_version:
                        refusal = "ITEM_CHANGED"
                    elif fresh.kind == "update":
                        changed = conn.execute(
                            catalog.update()
                            .where(
                                catalog.c.item_id == fresh.item_id,
                                catalog.c.version == fresh.base_version,
                            )
                            .values(version=fresh.base_version + 1, updated_at=_iso(now), **fields)
                        )
                        if changed.rowcount != 1:
                            refusal = "ITEM_CHANGED"
                        version = fresh.base_version + 1
                if refusal is None:
                    owner = conn.execute(
                        sa.select(links.c.source_id).where(
                            links.c.item_id == fresh.item_id, links.c.source_id != row.source_id
                        )
                    ).first()
                    if owner is not None:
                        refusal = "ITEM_LINKED_TO_ANOTHER_LEDGER_ID"
                if refusal is not None:
                    raise _Refused
                conn.execute(
                    effects.insert().values(
                        effect_key=proposal_id,
                        approval_id=approval_id,
                        item_id=fresh.item_id,
                        kind=fresh.kind,
                        item_version=version,
                        applied_at=_iso(now),
                    )
                )
                conn.execute(links.delete().where(links.c.source_id == row.source_id))
                conn.execute(
                    links.insert().values(
                        source_id=row.source_id, item_id=fresh.item_id, proposal_id=proposal_id
                    )
                )
                conn.execute(
                    proposals.update()
                    .where(proposals.c.proposal_id == proposal_id)
                    .values(state="applied")
                )
        except _Replayed:
            replay = self.get_effect(proposal_id)
            assert replay is not None
            return {**replay, "duplicate": True}
        except _Refused:
            assert refusal is not None
            self.mark_proposals([proposal_id], state="refused", expect="approved", refusal=refusal)
            raise ExecutionRefused(code=refusal) from None
        except IntegrityError:
            raced = self.get_effect(proposal_id)
            if raced is not None:
                return {**raced, "duplicate": True}
            # A create met an item with its id, or a link met an item that another ledger
            # id took in the same moment.
            code = "ITEM_EXISTS" if fresh.kind == "create" else "ITEM_LINKED_TO_ANOTHER_LEDGER_ID"
            self.mark_proposals([proposal_id], state="refused", expect="approved", refusal=code)
            raise ExecutionRefused(code=code) from None
        applied = self.get_effect(proposal_id)
        assert applied is not None
        return {**applied, "duplicate": False}

    # -- event inbox (the replayable queue of the live path) ------------------------------------
    def enqueue_event(
        self,
        event_id: str,
        payload: str,
        origin: str,
        now: datetime,
        *,
        traceparent: str | None = None,
        state: str = "queued",
        result: str | None = None,
    ) -> tuple[int, bool]:
        """Append an event. Returns (offset, duplicate). The same event id is kept once."""
        try:
            with self.engine.begin() as conn:
                done = conn.execute(
                    inbox.insert().values(
                        event_id=event_id,
                        payload=payload,
                        origin=origin,
                        state=state,
                        attempts=0,
                        result=result,
                        traceparent=traceparent,
                        received_at=_iso(now),
                    )
                )
                key = done.inserted_primary_key
                assert key is not None
                return int(key[0]), False
        except IntegrityError:
            with self.engine.connect() as conn:
                offset = conn.execute(
                    sa.select(inbox.c.offset).where(inbox.c.event_id == event_id)
                ).scalar_one()
            return int(offset), True

    def lease_event(
        self, worker_id: str, now: datetime, lease_seconds: int = 60
    ) -> dict[str, Any] | None:
        """Take the oldest runnable event. An event whose lease ran out is runnable again."""
        now_iso = _iso(now)
        runnable = sa.or_(
            inbox.c.state == "queued",
            sa.and_(inbox.c.state == "leased", inbox.c.lease_until < now_iso),
        )
        with self.engine.begin() as conn:
            candidates = conn.execute(
                sa.select(inbox.c.offset, inbox.c.state, inbox.c.lease_until)
                .where(runnable)
                .order_by(inbox.c.offset)
                .limit(5)
            ).all()
            for cand in candidates:
                claimed = conn.execute(
                    inbox.update()
                    .where(
                        inbox.c.offset == cand.offset,
                        inbox.c.state == cand.state,
                        sa.or_(
                            inbox.c.lease_until == cand.lease_until, inbox.c.lease_until.is_(None)
                        ),
                    )
                    .values(
                        state="leased",
                        leased_by=worker_id,
                        lease_until=_iso(now + timedelta(seconds=lease_seconds)),
                        attempts=inbox.c.attempts + 1,
                    )
                )
                if claimed.rowcount == 1:
                    row = conn.execute(inbox.select().where(inbox.c.offset == cand.offset)).first()
                    assert row is not None
                    return dict(row._mapping)
        return None

    def finish_event(self, offset: int, state: str, result: str, worker_id: str) -> bool:
        """Acknowledge an event as ``done`` or move it to the dead letters as ``dead``.

        Only while ``worker_id`` still holds the lease. A worker that was slower than its
        lease finds the event with another worker and changes nothing.
        """
        with self.engine.begin() as conn:
            done = conn.execute(
                inbox.update()
                .where(
                    inbox.c.offset == offset,
                    inbox.c.state == "leased",
                    inbox.c.leased_by == worker_id,
                )
                .values(state=state, result=result[:60], lease_until=None)
            )
        return done.rowcount == 1

    def release_event(self, offset: int, result: str, worker_id: str) -> bool:
        """Give a leased event back for another attempt. Only by the worker that holds it."""
        with self.engine.begin() as conn:
            done = conn.execute(
                inbox.update()
                .where(
                    inbox.c.offset == offset,
                    inbox.c.state == "leased",
                    inbox.c.leased_by == worker_id,
                )
                .values(state="queued", result=result[:60], lease_until=None)
            )
        return done.rowcount == 1

    def requeue_event(self, offset: int) -> bool:
        """Put a dead letter or a finished event back in the queue with a fresh attempt count."""
        with self.engine.begin() as conn:
            done = conn.execute(
                inbox.update()
                .where(inbox.c.offset == offset, inbox.c.state.in_(("dead", "done")))
                .values(state="queued", attempts=0, lease_until=None)
            )
        return done.rowcount == 1

    def get_event(self, offset: int) -> dict[str, Any]:
        with self.engine.connect() as conn:
            row = conn.execute(inbox.select().where(inbox.c.offset == offset)).first()
        if row is None:
            raise NotFound(code="EVENT_NOT_FOUND")
        return dict(row._mapping)

    def list_events(
        self, *, state: str | None = None, after: int = 0, limit: int = 200
    ) -> list[dict[str, Any]]:
        stmt = inbox.select().where(inbox.c.offset > after).order_by(inbox.c.offset).limit(limit)
        if state is not None:
            stmt = stmt.where(inbox.c.state == state)
        with self.engine.connect() as conn:
            return [dict(r._mapping) for r in conn.execute(stmt).all()]

    def inbox_counts(self) -> dict[str, int]:
        with self.engine.connect() as conn:
            rows = conn.execute(
                sa.select(inbox.c.state, sa.func.count()).group_by(inbox.c.state)
            ).all()
        return {state: int(n) for state, n in rows}

    # -- runs ----------------------------------------------------------------------------------
    def create_run(
        self,
        kind: str,
        requested_by: str,
        now: datetime,
        *,
        traceparent: str | None,
        trace_id: str | None,
        state: dict[str, Any] | None = None,
        status: str = "queued",
    ) -> str:
        run_id = new_id("run")
        with self.engine.begin() as conn:
            conn.execute(
                runs.insert().values(
                    run_id=run_id,
                    kind=kind,
                    status=status,
                    requested_by=requested_by,
                    state=json.dumps(state or {}, sort_keys=True),
                    outcome="{}",
                    traceparent=traceparent,
                    trace_id=trace_id,
                    created_at=_iso(now),
                    updated_at=_iso(now),
                )
            )
        return run_id

    def get_run(self, run_id: str) -> dict[str, Any]:
        with self.engine.connect() as conn:
            row = conn.execute(runs.select().where(runs.c.run_id == run_id)).first()
        if row is None:
            raise NotFound(code="RUN_NOT_FOUND")
        return _row(row, "state", "outcome")

    def list_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        stmt = runs.select().order_by(runs.c.created_at.desc()).limit(limit)
        with self.engine.connect() as conn:
            return [_row(r, "state", "outcome") for r in conn.execute(stmt).all()]

    def update_run(
        self,
        run_id: str,
        now: datetime,
        *,
        status: str | None = None,
        state: dict[str, Any] | None = None,
        outcome: dict[str, Any] | None = None,
        expect_status: str | tuple[str, ...] | None = None,
    ) -> bool:
        """Write to a run. With ``expect_status`` the write happens only while the run still
        has that status, and the return value says whether it happened."""
        values: dict[str, Any] = {"updated_at": _iso(now)}
        if status is not None:
            values["status"] = status
        if state is not None:
            values["state"] = json.dumps(state, sort_keys=True)
        if outcome is not None:
            values["outcome"] = json.dumps(outcome, sort_keys=True)
        stmt = runs.update().where(runs.c.run_id == run_id)
        if isinstance(expect_status, str):
            stmt = stmt.where(runs.c.status == expect_status)
        elif expect_status is not None:
            stmt = stmt.where(runs.c.status.in_(expect_status))
        with self.engine.begin() as conn:
            return conn.execute(stmt.values(**values)).rowcount == 1

    # -- jobs ----------------------------------------------------------------------------------
    def enqueue(self, run_id: str | None, kind: str, payload: dict[str, Any], now: datetime) -> str:
        with self.engine.begin() as conn:
            return self._enqueue(conn, run_id, kind, payload, now)

    @staticmethod
    def _enqueue(
        conn: sa.Connection,
        run_id: str | None,
        kind: str,
        payload: dict[str, Any],
        now: datetime,
    ) -> str:
        job_id = new_id("job")
        conn.execute(
            jobs.insert().values(
                job_id=job_id,
                run_id=run_id,
                kind=kind,
                payload=json.dumps(payload),
                state="queued",
                attempts=0,
                created_at=_iso(now),
            )
        )
        return job_id

    def lease_job(
        self,
        worker_id: str,
        now: datetime,
        lease_seconds: int = 300,
        kinds: tuple[str, ...] | None = None,
    ) -> dict[str, Any] | None:
        """Take one runnable job. A job whose lease ran out is runnable again."""
        now_iso = _iso(now)
        runnable = sa.or_(
            jobs.c.state == "queued",
            sa.and_(jobs.c.state == "leased", jobs.c.lease_until < now_iso),
        )
        if kinds is not None:
            runnable = sa.and_(runnable, jobs.c.kind.in_(kinds))
        with self.engine.begin() as conn:
            candidates = conn.execute(
                sa.select(jobs.c.job_id, jobs.c.state, jobs.c.lease_until)
                .where(runnable)
                .order_by(jobs.c.created_at)
                .limit(5)
            ).all()
            for cand in candidates:
                claimed = conn.execute(
                    jobs.update()
                    .where(
                        jobs.c.job_id == cand.job_id,
                        jobs.c.state == cand.state,
                        sa.or_(
                            jobs.c.lease_until == cand.lease_until, jobs.c.lease_until.is_(None)
                        ),
                    )
                    .values(
                        state="leased",
                        leased_by=worker_id,
                        lease_until=_iso(now + timedelta(seconds=lease_seconds)),
                        attempts=jobs.c.attempts + 1,
                    )
                )
                if claimed.rowcount == 1:
                    row = conn.execute(jobs.select().where(jobs.c.job_id == cand.job_id)).first()
                    assert row is not None
                    return {
                        "job_id": row.job_id,
                        "run_id": row.run_id,
                        "kind": row.kind,
                        "payload": json.loads(row.payload),
                        "attempts": row.attempts,
                    }
        return None

    @staticmethod
    def _held(job_id: str, worker_id: str) -> Any:
        return sa.and_(
            jobs.c.job_id == job_id, jobs.c.state == "leased", jobs.c.leased_by == worker_id
        )

    def renew_job(
        self, job_id: str, worker_id: str, now: datetime, lease_seconds: int = 300
    ) -> bool:
        """Extend the lease of a job that is still being worked. False when it was lost."""
        with self.engine.begin() as conn:
            done = conn.execute(
                jobs.update()
                .where(self._held(job_id, worker_id))
                .values(lease_until=_iso(now + timedelta(seconds=lease_seconds)))
            )
        return done.rowcount == 1

    def finish_job(
        self, job_id: str, state: str, worker_id: str, error_code: str | None = None
    ) -> bool:
        """End a job. Only by the worker that holds its lease."""
        with self.engine.begin() as conn:
            done = conn.execute(
                jobs.update()
                .where(self._held(job_id, worker_id))
                .values(state=state, last_error=error_code, lease_until=None)
            )
        return done.rowcount == 1

    def requeue_job(self, job_id: str, error_code: str, worker_id: str) -> bool:
        """Give a leased job back for another attempt. Only by the worker that holds it."""
        with self.engine.begin() as conn:
            done = conn.execute(
                jobs.update()
                .where(self._held(job_id, worker_id))
                .values(state="queued", last_error=error_code[:120], lease_until=None)
            )
        return done.rowcount == 1

    def job_counts(self) -> dict[str, int]:
        with self.engine.connect() as conn:
            rows = conn.execute(
                sa.select(jobs.c.state, sa.func.count()).group_by(jobs.c.state)
            ).all()
        return {state: int(count) for state, count in rows}

    # -- notifications and audit ---------------------------------------------------------------
    def notify(
        self,
        kind: str,
        *,
        severity: str,
        now: datetime,
        run_id: str | None = None,
        ref: str | None = None,
        detail: dict[str, Any] | None = None,
    ) -> int:
        with self.engine.begin() as conn:
            done = conn.execute(
                notifications.insert().values(
                    ts=_iso(now),
                    kind=kind,
                    severity=severity,
                    run_id=run_id,
                    ref=ref,
                    detail=json.dumps(detail or {}, sort_keys=True),
                )
            )
        key = done.inserted_primary_key
        assert key is not None
        return int(key[0])

    def notifications_after(self, seq: int = 0, limit: int = 200) -> list[dict[str, Any]]:
        stmt = (
            notifications.select()
            .where(notifications.c.seq > seq)
            .order_by(notifications.c.seq)
            .limit(limit)
        )
        with self.engine.connect() as conn:
            return [_row(r, "detail") for r in conn.execute(stmt).all()]

    def last_notifications(self, limit: int = 40) -> list[dict[str, Any]]:
        stmt = notifications.select().order_by(notifications.c.seq.desc()).limit(limit)
        with self.engine.connect() as conn:
            rows = [_row(r, "detail") for r in conn.execute(stmt).all()]
        return rows[::-1]

    def audit(
        self,
        event: str,
        *,
        actor: str,
        now: datetime,
        run_id: str | None = None,
        trace_id: str | None = None,
        detail: dict[str, Any] | None = None,
    ) -> None:
        with self.engine.begin() as conn:
            conn.execute(
                audit.insert().values(
                    ts=_iso(now),
                    run_id=run_id,
                    trace_id=trace_id,
                    actor=actor,
                    event=event,
                    detail=json.dumps(detail or {}, sort_keys=True),
                )
            )

    def list_audit(self, run_id: str | None = None, limit: int = 1000) -> list[dict[str, Any]]:
        stmt = audit.select().order_by(audit.c.seq).limit(limit)
        if run_id:
            stmt = stmt.where(audit.c.run_id == run_id)
        with self.engine.connect() as conn:
            return [_row(r, "detail") for r in conn.execute(stmt).all()]


class _Replayed(Exception):
    pass


class _Refused(Exception):
    pass
