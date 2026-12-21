"""Shared fixtures. Every test gets its own SQLite file, clock and notification file."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from record_steward import telemetry
from record_steward.clock import ManualClock
from record_steward.config import Settings
from record_steward.domain import (
    CatalogItem,
    ChangeSetDecision,
    ImportRequest,
    Principal,
    ProposalDecision,
    ReviewDecision,
)
from record_steward.harness import HarnessConfig
from record_steward.models.scripted import ScriptedModel
from record_steward.service import StewardService

ROOT = Path(__file__).resolve().parents[1]
IDENTITIES = ROOT / "fixtures" / "identities.json"

OPERATOR = Principal(principal_id="operator-1", roles=["operator", "viewer"])
REVIEWER = Principal(principal_id="reviewer-1", roles=["reviewer", "viewer"])
BOTH = Principal(principal_id="reviewer-2", roles=["reviewer", "operator", "viewer"])
VIEWER = Principal(principal_id="viewer-1", roles=["viewer"])
FEED = Principal(principal_id="ledger-feed", roles=["feed"])

# A string that must never show up in a trace, an audit row or a notification.
CANARY = "CANARY-7Q4-do-not-log"


class Killed(BaseException):
    """Stands in for a killed process. Not an Exception, so the worker's handlers do not see it."""


def base_settings(workdir: Path, **over: Any) -> Settings:
    return dataclasses.replace(
        Settings(),
        database_url=f"sqlite:///{workdir}/steward.db",
        source_dir=ROOT,
        trace_dir=workdir / "traces",
        notify_file=str(workdir / "notifications.jsonl"),
        model_provider="scripted",
        match_mode="second",
        clock="demo",
        **over,
    )


@pytest.fixture(scope="session", autouse=True)
def _tracing() -> None:
    telemetry.init_tracing("tests", None)


@dataclass
class Env:
    service: StewardService
    clock: ManualClock
    settings: Settings
    new_service: Callable[..., StewardService]
    _events: int = field(default=0)
    _ledger: int = field(default=0)

    # -- catalog helpers -------------------------------------------------------------------
    def item(self, want: Callable[[CatalogItem], bool] | None = None, skip: int = 0) -> CatalogItem:
        """A catalog item of the few-shot product lines, which no fixture record touches."""
        pool = [
            i
            for i in self.service.store.catalog_items()
            if i.item_id <= "itm-0023" and i.serial and i.asset_tag and (want is None or want(i))
        ]
        return pool[skip]

    def record(self, item: CatalogItem | None = None, **over: Any) -> dict[str, Any]:
        """A ledger record in schema version 2, by default an exact copy of ``item``."""
        self._ledger += 1
        base: dict[str, Any] = {
            "schema_version": 2,
            "source_id": f"led-ash-{80000 + self._ledger:05d}",
            "source_version": 1,
            "asset_tag": item.asset_tag if item else None,
            "name": item.name if item else "Bench vice",
            "category": item.category if item else "hand_tools",
            "maker": item.maker if item else "Pellam",
            "model": item.model if item else "BV-100",
            "serial": item.serial if item else None,
            "depot": item.depot if item else "ASH",
            "status": item.status if item else "available",
            "note": "",
            "updated_at": self.clock.now().isoformat(),
        }
        base.update(over)
        return base

    def event(self, record: dict[str, Any], event_id: str | None = None) -> dict[str, Any]:
        self._events += 1
        return {
            "event_id": event_id or f"evt-test{self._events:04d}",
            "event_type": "record.upserted",
            "occurred_at": self.clock.now().isoformat(),
            "record": record,
        }

    def send(self, record: dict[str, Any], event_id: str | None = None) -> dict[str, Any]:
        """Ingest one record as an event and let the worker process everything."""
        out = self.service.ingest(self.event(record, event_id), FEED)
        self.service.drain()
        return out

    # -- flows -----------------------------------------------------------------------------
    def import_to_review(self, who: Principal = OPERATOR, mode: str | None = None) -> str:
        run_id = self.service.start_import(ImportRequest(mode=mode), who)  # type: ignore[arg-type]
        self.service.drain()
        return run_id

    def approve_change_set(self, run_id: str, who: Principal = REVIEWER) -> dict[str, Any]:
        digest = self.service.run_view(run_id, who)["change_set"]["digest"]
        out = self.service.decide_change_set(
            run_id, who, ChangeSetDecision(action="approve", digest=digest)
        )
        return out

    def approve_waiting(self, who: Principal = REVIEWER) -> list[str]:
        """Approve every proposal from the live path that waits. Returns the approval ids."""
        ids = []
        for row in self.service.waiting_proposals(who):
            done = self.service.decide_proposal(
                row["proposal_id"], who, ProposalDecision(action="approve", digest=row["digest"])
            )
            ids.append(done["approval_id"])
        return ids

    def resolve(
        self, review_id: str, resolution: str = "link", who: Principal = REVIEWER
    ) -> dict[str, Any]:
        options = self.service.review_item(review_id, who)["options"]
        choice = next(o for o in options if o["resolution"] == resolution)
        return self.service.decide_review(
            review_id,
            who,
            ReviewDecision(
                resolution=resolution,  # type: ignore[arg-type]
                item_id=choice["item_id"],
                digest=choice["digest"],
            ),
        )

    def decision_for(self, source_id: str, version: int = 1) -> dict[str, Any]:
        row = self.service.store.get_decision(source_id, version)
        assert row is not None
        return row["detail"]

    def open_reviews(self, source_id: str | None = None) -> list[dict[str, Any]]:
        rows = self.service.store.list_reviews("open")
        return [r for r in rows if source_id is None or r["source_id"] == source_id]

    def effects(self) -> int:
        return self.service.store.count_effects()


@pytest.fixture
def env(tmp_path: Path) -> Iterator[Env]:
    settings = base_settings(tmp_path)
    clock = ManualClock()
    opened: list[StewardService] = []

    def new_service(**kwargs: Any) -> StewardService:
        kwargs.setdefault("clock", clock)
        kwargs.setdefault("model", ScriptedModel())
        kwargs.setdefault("harness", HarnessConfig())
        service = StewardService(kwargs.pop("settings", settings), **kwargs)
        opened.append(service)
        return service

    yield Env(service=new_service(), clock=clock, settings=settings, new_service=new_service)
    for service in opened:
        service.close()
