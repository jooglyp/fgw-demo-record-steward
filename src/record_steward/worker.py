"""Worker loop: import jobs, approved changes and the event inbox, one unit of work at a time."""

from __future__ import annotations

import logging
import os
import signal
import threading
from pathlib import Path

from .service import StewardService

log = logging.getLogger("record_steward.worker")


def run_worker(service: StewardService, stop: threading.Event, poll_seconds: float = 0.25) -> None:
    worker_id = f"worker-{os.getpid()}-{threading.get_ident() % 10000}"
    # Container health check: the file's age shows that the loop is still turning.
    heartbeat = os.environ.get("RECORD_STEWARD_WORKER_HEARTBEAT")
    while not stop.is_set():
        if heartbeat:
            Path(heartbeat).touch()
        try:
            worked = service.work_once(worker_id)
        except Exception as exc:
            # Unknown failure: leave the lease in place. The work becomes runnable again when it ends.
            log.error("unit of work failed: %s", type(exc).__name__)
            worked = False
        if not worked:
            stop.wait(poll_seconds)


def main_loop(service: StewardService) -> None:
    """Entry point for the external worker. SIGTERM lets the unit of work in hand finish first."""
    stop = threading.Event()

    def _handle(_signum: int, _frame: object) -> None:
        stop.set()

    signal.signal(signal.SIGTERM, _handle)
    signal.signal(signal.SIGINT, _handle)
    try:
        run_worker(service, stop)
    finally:
        service.close()
