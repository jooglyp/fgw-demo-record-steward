"""Shared state of one process: store, clock, ledger adapter, model, notifier, catalog index."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from pathlib import Path

from .clock import Clock, make_clock
from .config import Settings
from .domain import CatalogItem
from .harness import HarnessConfig
from .matching import CatalogIndex
from .models import make_model
from .models.base import ModelAdapter
from .notify import Notifier
from .source import FixtureLedger, Ledger
from .store import Store


def _noop(_: str) -> None:
    return None


def code_version(root: Path = Path(".")) -> str:
    """Git revision of the working tree, with a marker when it has uncommitted changes."""
    try:
        rev = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=True
        ).stdout.strip()
        dirty = subprocess.run(
            ["git", "status", "--porcelain"], cwd=root, capture_output=True, text=True, check=True
        ).stdout.strip()
        return rev + ("+uncommitted" if dirty else "")
    except (OSError, subprocess.CalledProcessError):
        return "no-git-revision"


def load_catalog_file(root: Path) -> tuple[dict[str, str], list[CatalogItem], str]:
    """(depot names by code, items, cooperative name) from ``fixtures/catalog.json``."""
    raw = json.loads((root / "fixtures" / "catalog.json").read_text(encoding="utf-8"))
    return dict(raw["depots"]), [CatalogItem(**i) for i in raw["items"]], str(raw["cooperative"])


class Steward:
    def __init__(
        self,
        settings: Settings,
        *,
        clock: Clock | None = None,
        model: ModelAdapter | None = None,
        second_model: ModelAdapter | None = None,
        harness: HarnessConfig | None = None,
        ledger: Ledger | None = None,
        fault_hook: Callable[[str], None] | None = None,
    ) -> None:
        self.settings = settings
        self.store = Store(settings.database_url)
        self.store.create_all()
        self.clock: Clock = clock or make_clock(settings.clock, self.store)
        self.depots, items, self.cooperative = load_catalog_file(settings.source_dir)
        self.store.seed_catalog(items, self.clock.now())
        self.ledger: Ledger = ledger or FixtureLedger(settings.source_dir)
        self.harness = harness or HarnessConfig()
        self._model = model
        # The second opinion may come from another adapter. By default it is the same model
        # asked in a separate call with another prompt.
        self._second_model = second_model
        self.notifier = Notifier(self.store, settings.notify_file)
        # Tests raise from this hook at named points to stand in for a crash or a timeout.
        self.fault_hook = fault_hook or _noop
        self._index: tuple[int, CatalogIndex] | None = None

    def close(self) -> None:
        self.store.close()

    @property
    def model(self) -> ModelAdapter:
        """The model is loaded on first use, so rules-only runs never load one."""
        if self._model is None:
            self._model = make_model(self.settings)
        return self._model

    @property
    def second_model(self) -> ModelAdapter:
        return self._second_model or self.model

    def use_models(
        self, model: ModelAdapter | None = None, second_model: ModelAdapter | None = None
    ) -> None:
        """Swap the adapters. The walkthrough and tests use it to inject a failing stand-in."""
        if model is not None:
            self._model = model
        self._second_model = second_model

    def model_id(self, mode: str) -> str:
        return self.model.model_id if mode != "rules" else "none"

    def index(self) -> CatalogIndex:
        """Catalog lookups as of the last applied effect."""
        revision = self.store.catalog_revision()
        if self._index is None or self._index[0] != revision:
            self._index = (
                revision,
                CatalogIndex(self.store.catalog_items(), self.store.all_links()),
            )
        return self._index[1]
