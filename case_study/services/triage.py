"""Triage service: applies the sample policy and records simulated, duplicate-safe work items."""

import hashlib
import json
import logging
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from uuid import uuid4

from pydantic import ValidationError

from ..ai.extraction import ExtractionError, ReturnExtractor
from ..models import ReturnRequest, TextReturnRequest
from ..monitoring import Monitor
from ..policy import Decision, evaluate
from ..repository import Repository

logger = logging.getLogger(__name__)
NO_EXTRACTOR_REASON = "AI extraction is not enabled; use the structured form or configure an AI provider."
EXTRACTION_FAILED_REASON = "Could not extract an order ID and reason; human review required."


@dataclass(frozen=True)
class TriageResult:
    decision: str
    reason: str
    request_id: str
    correlation_id: str
    duplicate: bool = False


def idempotency_key(*parts: str) -> str:
    """Stable key for a logical request; identical submissions map to the same key."""
    normalized = "\x1f".join(" ".join(part.split()).casefold() for part in parts)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


class TriageService:
    def __init__(self, repo: Repository, monitor: Monitor, today: Callable[[], date] = date.today,
                 extractor: ReturnExtractor | None = None):
        self.repo = repo
        self.monitor = monitor
        self.today = today
        self.extractor = extractor

    def submit(self, order_id: str, customer: str, reason: str, request_type: str) -> TriageResult:
        """Structured submission. Raises pydantic.ValidationError for invalid input."""
        correlation_id = str(uuid4())
        try:
            payload = ReturnRequest(order_id=order_id, customer=customer, reason=reason,
                                    request_type=request_type)
        except ValidationError:
            logger.warning("Return validation failed correlation_id=%s", correlation_id)
            raise
        key = idempotency_key("order", payload.order_id, payload.customer, payload.request_type)
        input_json = json.dumps(payload.model_dump())
        return self._process(correlation_id, key, payload.request_type, input_json,
                             self._order_decision(correlation_id, payload))

    def submit_text(self, text: str, customer: str, request_type: str) -> TriageResult:
        """Natural-language submission. The model only extracts the order ID and reason."""
        correlation_id = str(uuid4())
        try:
            payload = TextReturnRequest(text=text, customer=customer, request_type=request_type)
        except ValidationError:
            logger.warning("Text return validation failed correlation_id=%s", correlation_id)
            raise
        if self.extractor is None:
            return self._escalate(correlation_id, payload, NO_EXTRACTOR_REASON)
        try:
            extracted = self.extractor.extract(payload.text)
        except ExtractionError:
            return self._escalate(correlation_id, payload, EXTRACTION_FAILED_REASON)
        structured = ReturnRequest(order_id=extracted.order_id, customer=payload.customer,
                                   reason=extracted.reason, request_type=payload.request_type)
        key = idempotency_key("order", structured.order_id, structured.customer, structured.request_type)
        input_json = json.dumps({"source": "natural_language", **structured.model_dump()})
        return self._process(correlation_id, key, structured.request_type, input_json,
                             self._order_decision(correlation_id, structured))

    def _escalate(self, correlation_id: str, payload: TextReturnRequest, reason: str) -> TriageResult:
        key = idempotency_key("text", payload.text, payload.customer, payload.request_type)
        input_json = json.dumps({"source": "natural_language", "text": payload.text,
                                 "customer": payload.customer, "type": payload.request_type})
        return self._process(correlation_id, key, payload.request_type, input_json,
                             lambda: Decision("escalate", reason))

    def _order_decision(self, correlation_id: str, payload: ReturnRequest) -> Callable[[], Decision]:
        def decide() -> Decision:
            order = self.repo.get_order(payload.order_id, payload.customer)
            if order is None:
                logger.info("Order not matched correlation_id=%s", correlation_id)
                return Decision("escalate", "Order and customer could not be matched.")
            try:
                order_date = date.fromisoformat(order["order_date"])
            except (ValueError, TypeError):
                logger.warning("Invalid order date correlation_id=%s", correlation_id)
                return Decision("escalate", "Order date is invalid and requires review.")
            return evaluate(order_date, self.today(), payload.reason, order["status"])
        return decide

    def _process(self, correlation_id: str, key: str, request_type: str, input_text: str,
                 decide: Callable[[], Decision]) -> TriageResult:
        """Decide and persist one request atomically; a repeated key returns the first outcome."""
        request_id = str(uuid4())
        try:
            with self.repo.transaction():
                existing = self.repo.find_request_by_key(key)
                if existing is not None:
                    return self._duplicate(existing, correlation_id)
                decision = decide()
                self.repo.create_request(request_id, correlation_id, "triage", input_text,
                                         decision.decision, decision.reason, key)
                with self.monitor.stage(request_id, correlation_id, "processing"):
                    self.monitor.event(request_id, correlation_id, "received", "Return request received.")
                    self.monitor.event(request_id, correlation_id, "evaluation", decision.reason)
                    self.monitor.event(request_id, correlation_id, "decision", decision.decision)
                    self._create_work_items(request_id, correlation_id, decision, request_type)
        except sqlite3.IntegrityError:
            existing = self.repo.find_request_by_key(key)
            if existing is None:
                logger.exception("Triage failed correlation_id=%s", correlation_id)
                raise
            with self.repo.transaction():
                return self._duplicate(existing, correlation_id)
        except Exception:
            logger.exception("Triage failed correlation_id=%s", correlation_id)
            raise
        logger.info("Triage completed correlation_id=%s request_id=%s decision=%s",
                    correlation_id, request_id, decision.decision)
        return TriageResult(decision.decision, decision.reason, request_id, correlation_id)

    def _create_work_items(self, request_id: str, correlation_id: str, decision: Decision, request_type: str):
        if decision.decision == "approve":
            self.repo.add_action(request_id, "shipping_label_request")
            self.monitor.event(request_id, correlation_id, "action", "Shipping label request created.")
            if request_type == "refund":
                self.repo.add_action(request_id, "refund_ticket")
                self.monitor.event(request_id, correlation_id, "action", "Refund ticket created.")
        elif decision.decision == "escalate":
            self.repo.add_action(request_id, "human_review")
            self.monitor.event(request_id, correlation_id, "action", "Human review requested.")
        for audience in ("customer", "internal"):
            self.repo.add_notification(request_id, audience,
                                       f"{request_type.title()} {decision.decision}: {decision.reason}")
            self.monitor.event(request_id, correlation_id, "notification",
                               f"Dashboard notification created for {audience}.")

    def _duplicate(self, existing: dict, correlation_id: str) -> TriageResult:
        self.monitor.event(existing["id"], correlation_id, "duplicate_prevented",
                           f"Matched existing request {existing['id']}; no new actions created.")
        logger.info("Duplicate prevented correlation_id=%s request_id=%s", correlation_id, existing["id"])
        return TriageResult(existing["decision"], existing["reason"], existing["id"], correlation_id, True)
