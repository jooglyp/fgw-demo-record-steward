"""Mock adapter for the depot ledger, the external system the catalog is reconciled against.

It reads two fixture files and behaves like a remote service would: the snapshot comes in
pages with an opaque cursor, and the day's update events come as a list a producer would
publish. Nothing here opens a network connection. A real adapter would implement the same
two methods.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

from .domain import Page
from .errors import InvalidRequest


class Ledger(Protocol):
    def page(self, cursor: str | None, page_size: int) -> Page: ...

    def events(self) -> list[dict[str, Any]]: ...


def _noop(_cursor: str | None) -> None:
    return None


class FixtureLedger:
    def __init__(self, root: Path, before_page: Callable[[str | None], None] | None = None) -> None:
        self._snapshot = root / "fixtures" / "ledger_snapshot.jsonl"
        self._events = root / "fixtures" / "ledger_events.jsonl"
        # Tests put a fault here, for example a timeout on the third page.
        self.before_page = before_page or _noop
        self._rows: list[dict[str, Any]] | None = None

    def _load(self) -> list[dict[str, Any]]:
        if self._rows is None:
            lines = self._snapshot.read_text(encoding="utf-8").splitlines()
            self._rows = [json.loads(line) for line in lines if line.strip()]
        return self._rows

    def page(self, cursor: str | None, page_size: int) -> Page:
        self.before_page(cursor)
        rows = self._load()
        if cursor is None:
            start = 0
        elif cursor.startswith("p:") and cursor[2:].isdigit():
            start = int(cursor[2:])
        else:
            raise InvalidRequest(code="UNKNOWN_CURSOR")
        end = min(start + page_size, len(rows))
        return Page(records=rows[start:end], next_cursor=f"p:{end}" if end < len(rows) else None)

    def events(self) -> list[dict[str, Any]]:
        lines = self._events.read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines if line.strip()]
