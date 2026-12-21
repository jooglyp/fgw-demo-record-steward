"""Remove local run outputs, traces, notifications and demo databases. Models are kept.

Only fixed paths under ``var/`` inside this repository are touched.
"""

from __future__ import annotations

import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGETS = ["var/runs", "var/traces", "var/demo", "var/load-test"]

for rel in TARGETS:
    path = ROOT / rel
    if path.is_dir():
        shutil.rmtree(path)
        print("removed", rel)
for pattern in ("demo.db*", "notifications.jsonl"):
    for path in (ROOT / "var").glob(pattern):
        path.unlink()
        print("removed", path.relative_to(ROOT))
