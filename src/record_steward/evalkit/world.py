"""Services the evaluation runs against. Each one has its own database, clock and files."""

from __future__ import annotations

import dataclasses
import shutil
from pathlib import Path
from typing import Any

from ..clock import ManualClock
from ..config import Settings
from ..domain import CatalogItem, Principal
from ..harness import HarnessConfig
from ..models.base import ModelAdapter
from ..service import StewardService

OPERATOR = Principal(principal_id="eval-operator", roles=["operator", "viewer"])
REVIEWER = Principal(principal_id="eval-reviewer", roles=["reviewer", "viewer"])
BOTH = Principal(principal_id="eval-both", roles=["reviewer", "operator", "viewer"])
VIEWER = Principal(principal_id="eval-viewer", roles=["viewer"])
FEED = Principal(principal_id="eval-feed", roles=["feed"])


def catalog_only_source(work: Path, root: Path = Path(".")) -> Path:
    """A source folder with the catalog and an empty ledger, for runs that send their own records."""
    source = work / "source"
    (source / "fixtures").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(root / "fixtures" / "catalog.json", source / "fixtures" / "catalog.json")
    for name in ("ledger_snapshot.jsonl", "ledger_events.jsonl"):
        (source / "fixtures" / name).write_text("", encoding="utf-8")
    return source


def make_service(
    work: Path,
    name: str,
    *,
    source_dir: Path,
    mode: str,
    model: ModelAdapter | None,
    second_model: ModelAdapter | None = None,
    harness: HarnessConfig | None = None,
    clock: ManualClock | None = None,
    **kwargs: Any,
) -> StewardService:
    work.mkdir(parents=True, exist_ok=True)
    settings = dataclasses.replace(
        Settings(),
        database_url=f"sqlite:///{work}/{name}.db",
        source_dir=source_dir,
        trace_dir=work / "traces",
        notify_file=str(work / f"{name}-notifications.jsonl"),
        model_provider="scripted",
        match_mode=mode,
        clock="demo",
    )
    return StewardService(
        settings,
        clock=clock or ManualClock(),
        model=model,
        second_model=second_model,
        harness=harness or HarnessConfig(),
        **kwargs,
    )


def few_shot_items(service: StewardService) -> list[CatalogItem]:
    """Items of the product lines that no labelled case and no fixture record touches."""
    return [
        i
        for i in service.store.catalog_items()
        if i.item_id <= "itm-0023" and i.serial and i.asset_tag
    ]


def record_for(item: CatalogItem, number: int, now: str, **over: Any) -> dict[str, Any]:
    """A ledger record in schema version 2, by default an exact copy of ``item``."""
    base: dict[str, Any] = {
        "schema_version": 2,
        "source_id": f"led-ash-{90000 + number:05d}",
        "source_version": 1,
        "asset_tag": item.asset_tag,
        "name": item.name,
        "category": item.category,
        "maker": item.maker,
        "model": item.model,
        "serial": item.serial,
        "depot": item.depot,
        "status": item.status,
        "note": "",
        "updated_at": now,
    }
    base.update(over)
    return base


def event_for(record: dict[str, Any], event_id: str, now: str) -> dict[str, Any]:
    return {
        "event_id": event_id,
        "event_type": "record.upserted",
        "occurred_at": now,
        "record": record,
    }
