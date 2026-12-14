"""Tests for the triage service: decisions, duplicate prevention, race handling, and rollback."""

import json
import sqlite3
import unittest
from datetime import date
from unittest.mock import Mock, patch

from pydantic import ValidationError

from case_study.ai.extraction import ReturnExtractor
from case_study.monitoring import Monitor
from case_study.repository import Repository
from case_study.services.triage import (
    EXTRACTION_FAILED_REASON,
    NO_EXTRACTOR_REASON,
    TriageService,
)
from tests.support import fixed_today, make_db

TODAY = date(2026, 2, 1)


class TriageTests(unittest.TestCase):
    def setUp(self):
        self.db = make_db()
        self.conn = self.db.connection
        self.repo = Repository(self.conn)
        self.service = TriageService(self.repo, Monitor(self.repo), fixed_today(TODAY))

    def tearDown(self):
        self.db.close()

    def count(self, table):
        return self.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    def actions_for(self, request_id):
        rows = self.conn.execute("SELECT kind FROM actions WHERE request_id = ?", (request_id,))
        return sorted(row["kind"] for row in rows)

    def test_eligible_return_is_approved_with_shipping_label_only(self):
        result = self.service.submit("ORD-1001", "John Doe", "Changed mind", "return")
        self.assertEqual(result.decision, "approve")
        self.assertEqual(self.actions_for(result.request_id), ["shipping_label_request"])

    def test_eligible_refund_also_creates_refund_ticket(self):
        result = self.service.submit("ORD-1001", "John Doe", "Changed mind", "refund")
        self.assertEqual(self.actions_for(result.request_id), ["refund_ticket", "shipping_label_request"])

    def test_order_outside_window_is_denied_without_actions(self):
        result = self.service.submit("ORD-1002", "John Doe", "Changed mind", "return")
        self.assertEqual(result.decision, "deny")
        self.assertEqual(self.actions_for(result.request_id), [])

    def test_unmatched_order_is_escalated_to_human_review(self):
        result = self.service.submit("ORD-9999", "John Doe", "Changed mind", "return")
        self.assertEqual(result.decision, "escalate")
        self.assertEqual(self.actions_for(result.request_id), ["human_review"])

    def test_repeated_submission_returns_first_outcome_without_new_work(self):
        first = self.service.submit("ORD-1001", "John Doe", "Changed mind", "return")
        second = self.service.submit("ORD-1001", "john doe ", "Changed mind", "return")
        self.assertTrue(second.duplicate)
        self.assertEqual(second.request_id, first.request_id)
        self.assertEqual(self.count("requests"), 1)
        self.assertEqual(self.count("actions"), 1)

    def test_race_on_unique_key_is_reported_as_duplicate(self):
        first = self.service.submit("ORD-1001", "John Doe", "Changed mind", "return")
        existing = self.repo.find_request_by_key(
            self.conn.execute("SELECT idempotency_key FROM requests").fetchone()[0])
        with patch.object(self.repo, "find_request_by_key", side_effect=[None, existing]):
            second = self.service.submit("ORD-1001", "John Doe", "Changed mind", "return")
        self.assertTrue(second.duplicate)
        self.assertEqual(second.request_id, first.request_id)
        self.assertEqual(self.count("requests"), 1)

    def test_text_request_without_extractor_is_escalated(self):
        result = self.service.submit_text("Please return ORD-1001", "John Doe", "return")
        self.assertEqual(result.decision, "escalate")
        self.assertEqual(result.reason, NO_EXTRACTOR_REASON)

    def test_text_request_uses_only_extracted_fields(self):
        client = Mock()
        client.complete_json.return_value = '{"order_id": "ORD-1001", "reason": "changed mind"}'
        service = TriageService(self.repo, Monitor(self.repo), fixed_today(TODAY), ReturnExtractor(client))
        result = service.submit_text("I changed my mind about ORD-1001", "John Doe", "return")
        self.assertEqual(result.decision, "approve")
        client.complete_json.assert_called_once()

    def test_failed_extraction_escalates_with_safe_reason(self):
        client = Mock()
        client.complete_json.return_value = "not json"
        service = TriageService(self.repo, Monitor(self.repo), fixed_today(TODAY), ReturnExtractor(client))
        result = service.submit_text("something unclear", "John Doe", "return")
        self.assertEqual(result.reason, EXTRACTION_FAILED_REASON)

    def test_work_item_failure_rolls_back_request_and_audit(self):
        with patch.object(self.repo, "add_notification", side_effect=RuntimeError("disk full")):
            with self.assertRaises(RuntimeError):
                self.service.submit("ORD-1001", "John Doe", "Changed mind", "return")
        self.assertEqual(self.count("requests"), 0)
        self.assertEqual(self.count("audit"), 0)
        self.assertEqual(self.count("actions"), 0)

    def test_invalid_structured_input_is_rejected(self):
        with self.assertRaises(ValidationError):
            self.service.submit("ORD-1 OR 1=1", "John Doe", "Changed mind", "return")
        self.assertEqual(self.count("requests"), 0)

    def test_audit_detail_is_valid_json_for_timing_rows(self):
        self.service.submit("ORD-1001", "John Doe", "Changed mind", "return")
        timing = self.conn.execute("SELECT detail FROM audit WHERE event = 'timing'").fetchone()[0]
        self.assertEqual(json.loads(timing)["stage"], "processing")
