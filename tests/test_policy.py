"""Tests for the pure return policy."""

import unittest
from datetime import date

from case_study.policy import evaluate

TODAY = date(2026, 2, 1)


class PolicyTests(unittest.TestCase):
    def test_eligible_changed_mind_within_window_is_approved(self):
        decision = evaluate(date(2026, 1, 10), TODAY, "Changed mind", "delivered")
        self.assertEqual(decision.decision, "approve")

    def test_order_older_than_window_is_denied(self):
        decision = evaluate(date(2025, 12, 31), TODAY, "changed mind", "delivered")
        self.assertEqual(decision.decision, "deny")

    def test_window_boundary_is_inclusive(self):
        decision = evaluate(date(2026, 1, 2), TODAY, "changed mind", "delivered")
        self.assertEqual(decision.decision, "approve")

    def test_damaged_reason_is_escalated_for_review(self):
        decision = evaluate(date(2026, 1, 10), TODAY, "Damaged", "delivered")
        self.assertEqual(decision.decision, "escalate")

    def test_undelivered_order_is_escalated(self):
        decision = evaluate(date(2026, 1, 10), TODAY, "changed mind", "shipped")
        self.assertEqual(decision.decision, "escalate")

    def test_future_order_date_is_escalated(self):
        decision = evaluate(date(2026, 3, 1), TODAY, "changed mind", "delivered")
        self.assertEqual(decision.decision, "escalate")
