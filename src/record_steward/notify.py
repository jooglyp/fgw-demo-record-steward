"""Operator notifications.

Every notification is a row in the store, which the status page reads, and one line in a
local file, which stands in for a pager or a chat channel. A notification carries a kind,
a severity, identifiers and counts. It never carries a value of a record.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from .store import Store


class Notifier:
    def __init__(self, store: Store, sink_file: str = "") -> None:
        self._store = store
        self._sink = Path(sink_file) if sink_file else None

    def send(
        self,
        kind: str,
        *,
        now: datetime,
        severity: str = "info",
        run_id: str | None = None,
        ref: str | None = None,
        detail: dict[str, Any] | None = None,
    ) -> int:
        seq = self._store.notify(
            kind, severity=severity, now=now, run_id=run_id, ref=ref, detail=detail
        )
        if self._sink is not None:
            line = {
                "seq": seq,
                "ts": now.isoformat(),
                "kind": kind,
                "severity": severity,
                "run_id": run_id,
                "ref": ref,
                "detail": detail or {},
            }
            try:
                self._sink.parent.mkdir(parents=True, exist_ok=True)
                with self._sink.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(line, sort_keys=True) + "\n")
            except OSError:
                # The store row is the record. A sink that cannot be written must not stop work.
                pass
        return seq
