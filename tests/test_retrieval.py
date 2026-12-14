"""Tests for the retrieval service: validated templates, allowlisted SQL, escalation, and rollback."""

import unittest
from unittest.mock import Mock

from pydantic import ValidationError

from case_study.monitoring import Monitor
from case_study.repository import Repository
from case_study.services.retrieval import RetrievalService
from case_study.ai.planning import ModelQueryPlanner
from tests.support import make_db

JANUARY_QUESTION = "Show me all orders placed in January by customer John Doe"
JANUARY_PLAN = '{"kind": "orders", "name": "John Doe", "start": "2026-01-01", "end": "2026-01-31"}'


def model_planner(reply):
    client = Mock()
    client.complete_json.return_value = reply
    return ModelQueryPlanner(client)


class RetrievalTests(unittest.TestCase):
    def setUp(self):
        self.db = make_db()
        self.conn = self.db.connection
        self.repo = Repository(self.conn)
        self.monitor = Monitor(self.repo)

    def tearDown(self):
        self.db.close()

    def service(self, planner=None):
        return RetrievalService(self.repo, self.monitor, planner or model_planner(JANUARY_PLAN))

    def test_model_plan_returns_factual_rows(self):
        result = self.service().search(JANUARY_QUESTION, 2026)
        self.assertEqual(result.status, "completed")
        self.assertCountEqual([row["order_id"] for row in result.rows], ["ORD-1001", "ORD-1002"])
        self.assertIn("2 order(s)", result.message)
        self.assertNotIn("John Doe", result.sql)

    def test_orders_without_a_date_range_return_all_customer_history(self):
        self.repo.add_order("ORD-1004", "John Doe", "2026-02-10", "Keyboard", "delivered", 19.99)
        planner = model_planner('{"kind": "orders", "name": "John Doe"}')
        result = self.service(planner).search("orders for John Doe across all months", 2026)
        self.assertEqual(result.status, "completed")
        self.assertCountEqual([row["order_id"] for row in result.rows],
                              ["ORD-1001", "ORD-1002", "ORD-1004"])
        self.assertIn("3 order(s)", result.message)
        self.assertIn("across all available history", result.message)

    def test_returns_without_a_date_range_return_all_customer_history(self):
        self.repo.add_order("ORD-1004", "John Doe", "2026-02-10", "Keyboard", "delivered", 19.99)
        with self.repo.transaction():
            self.repo.create_request("req-jan", "corr-jan", "return", '{"order_id": "ORD-1001"}',
                                     "approve", "changed mind")
            self.repo.create_request("req-feb", "corr-feb", "return", '{"order_id": "ORD-1004"}',
                                     "approve", "changed mind")
        planner = model_planner('{"kind": "returns", "name": "John Doe"}')
        result = self.service(planner).search("returns for John Doe across all months", 2026)
        self.assertEqual(result.status, "completed")
        self.assertCountEqual([row["order_id"] for row in result.rows], ["ORD-1001", "ORD-1004"])
        self.assertIn("2 return request(s)", result.message)
        self.assertIn("across all available history", result.message)

    def test_question_is_stored_with_correlation_id(self):
        result = self.service().search(JANUARY_QUESTION, 2026)
        row = self.conn.execute("SELECT correlation_id FROM requests WHERE id = ?", (result.request_id,)).fetchone()
        self.assertEqual(row["correlation_id"], result.correlation_id)

    def test_unsupported_question_is_escalated_with_human_review(self):
        result = self.service(model_planner("not json")).search("write me a poem", 2026)
        self.assertEqual(result.status, "escalate")
        kinds = [row["kind"] for row in self.conn.execute(
            "SELECT kind FROM actions WHERE request_id = ?", (result.request_id,))]
        self.assertEqual(kinds, ["human_review"])

    def test_return_question_lists_return_requests_for_the_customer(self):
        self.repo.create_request("req-return", "corr-return", "return", '{"order_id": "ORD-1001"}',
                                 "approve", "changed mind")
        self.conn.commit()
        planner = model_planner('{"kind": "returns", "name": "John Doe", '
                                '"start": "2026-01-01", "end": "2026-01-31"}')
        result = self.service(planner).search("returns in January 2026 by customer John Doe", 2026)
        self.assertEqual(result.status, "completed")
        self.assertEqual([row["order_id"] for row in result.rows], ["ORD-1001"])
        self.assertIn("1 return request(s)", result.message)

    def test_refund_question_lists_approved_refund_tickets(self):
        self.repo.create_request("req-refund", "corr-refund", "triage", '{"order_id": "ORD-1001"}',
                                 "approve", "within window")
        self.repo.add_action("req-refund", "refund_ticket")
        self.conn.commit()
        result = self.service(model_planner('{"kind": "refunds"}')).search("what are recent refunds", 2026)
        self.assertEqual(result.status, "completed")
        self.assertEqual([row["order_id"] for row in result.rows], ["ORD-1001"])
        self.assertIn("1 recent refund ticket", result.message)

    def test_empty_question_is_rejected_before_any_write(self):
        with self.assertRaises(ValidationError):
            self.service().search("", 2026)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM requests").fetchone()[0], 0)

    def test_planner_failure_rolls_back_the_request(self):
        planner = Mock()
        planner.plan.side_effect = RuntimeError("planner crashed")
        with self.assertRaises(RuntimeError):
            self.service(planner).search(JANUARY_QUESTION, 2026)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM requests").fetchone()[0], 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM audit").fetchone()[0], 0)

