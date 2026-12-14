"""Monitoring agent: records audit events, correlation IDs, errors, and stage timings."""

import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from time import perf_counter

from .repository import Repository

logger = logging.getLogger(__name__)


class Monitor:
    """Writes audit rows through the caller's transaction so failed work rolls back with it."""

    def __init__(self, repo: Repository):
        self.repo = repo

    def event(self, request_id: str, correlation_id: str, event: str, detail: str):
        self.repo.add_audit(request_id, correlation_id, event, detail)
        logger.info("correlation_id=%s request_id=%s event=%s", correlation_id, request_id, event)

    @contextmanager
    def stage(self, request_id: str, correlation_id: str, name: str) -> Iterator[None]:
        """Record how long a block takes, including blocks that fail."""
        started = perf_counter()
        try:
            yield
        finally:
            elapsed_ms = round((perf_counter() - started) * 1000, 3)
            self.event(request_id, correlation_id, "timing",
                       json.dumps({"stage": name, "ms": elapsed_ms}))


def average_processing_ms(audit_rows: list[dict]) -> float | None:
    """Average the ``processing`` stage timings from audit rows, or None if there are none."""
    durations = [json.loads(row["detail"])["ms"] for row in audit_rows
                 if row["event"] == "timing" and json.loads(row["detail"])["stage"] == "processing"]
    return sum(durations) / len(durations) if durations else None
