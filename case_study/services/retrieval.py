"""Retrieval service: coordinates planning, allowlisted SQL, formatting, and monitoring."""

import logging
from dataclasses import dataclass
from uuid import uuid4

from pydantic import ValidationError

from ..ai.planning import ModelQueryPlanner
from ..models import RetrievalQuery, UnsupportedQuery
from ..monitoring import Monitor
from ..repository import Repository
from .formatting import summarize
from .sql_compiler import compile_plan

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RetrievalResult:
    status: str
    request_id: str
    correlation_id: str
    rows: list
    sql: str
    message: str


class RetrievalService:
    def __init__(self, repo: Repository, monitor: Monitor, planner: ModelQueryPlanner):
        self.repo = repo
        self.monitor = monitor
        self.planner = planner

    def search(self, text: str, default_year: int) -> RetrievalResult:
        """Answer a support question. Raises ValueError for empty or oversized input."""
        correlation_id = str(uuid4())
        request_id = str(uuid4())
        try:
            query = RetrievalQuery(text=text)
        except ValidationError:
            logger.warning("Retrieval input rejected correlation_id=%s length=%d", correlation_id, len(text))
            raise
        try:
            with self.repo.transaction():
                try:
                    plan = self.planner.plan(query.text, default_year)
                except UnsupportedQuery as exc:
                    return self._escalate(request_id, correlation_id, query.text, str(exc))
                compiled = compile_plan(plan)
                with self.monitor.stage(request_id, correlation_id, "processing"):
                    rows = self.repo.run_query(compiled)
                    message = summarize(plan, rows)
                    self.repo.create_request(request_id, correlation_id, "retrieval", query.text,
                                             "completed", f"{len(rows)} result(s)")
                    self.monitor.event(request_id, correlation_id, "received", query.text)
                    self.monitor.event(request_id, correlation_id, "query", compiled.sql)
                    self.monitor.event(request_id, correlation_id, "retrieval_results", repr(rows))
                    self.monitor.event(request_id, correlation_id, "response", message)
        except Exception:
            logger.exception("Retrieval failed correlation_id=%s", correlation_id)
            raise
        logger.info("Retrieval completed correlation_id=%s request_id=%s count=%d",
                    correlation_id, request_id, len(rows))
        return RetrievalResult("completed", request_id, correlation_id, rows, compiled.sql, message)

    def _escalate(self, request_id: str, correlation_id: str, text: str, message: str) -> RetrievalResult:
        self.repo.create_request(request_id, correlation_id, "retrieval", text, "escalate", message)
        self.monitor.event(request_id, correlation_id, "received", text)
        self.monitor.event(request_id, correlation_id, "error", message)
        self.repo.add_action(request_id, "human_review")
        self.monitor.event(request_id, correlation_id, "action", "Human review requested.")
        self.repo.add_notification(request_id, "internal", "Unsupported support query requires review.")
        self.monitor.event(request_id, correlation_id, "notification", "Internal dashboard notification created.")
        logger.info("Retrieval escalated correlation_id=%s request_id=%s", correlation_id, request_id)
        return RetrievalResult("escalate", request_id, correlation_id, [], "", message)
