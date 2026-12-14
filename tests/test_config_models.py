"""Tests for configuration and Pydantic contracts."""

import unittest

from pydantic import ValidationError

from case_study.config import load_settings
from case_study.models import QueryPlan, ReturnRequest

AZURE_ENV = {
    "AZURE_OPENAI_ENDPOINT": "https://example.invalid/",
    "AZURE_OPENAI_DEPLOYMENT": "demo-deployment",
    "AZURE_OPENAI_API_VERSION": "2024-06-01",
    "AZURE_OPENAI_API_KEY": "secret-value-123",
}


class SettingsTests(unittest.TestCase):
    def test_copilot_provider_does_not_require_azure_credentials(self):
        settings = load_settings({"CASE_STUDY_AI_ENABLED": "true", "CASE_STUDY_AI_PROVIDER": "copilot"})
        self.assertTrue(settings.ai_enabled)
        self.assertEqual(settings.ai_provider, "copilot")
        self.assertIsNone(settings.azure)
        self.assertEqual(settings.missing_azure_variables, ())

    def test_unknown_provider_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "CASE_STUDY_AI_PROVIDER"):
            load_settings({"CASE_STUDY_AI_PROVIDER": "unknown"})

    def test_ai_is_disabled_by_default(self):
        settings = load_settings({})
        self.assertFalse(settings.ai_enabled)
        self.assertIsNone(settings.azure)
        self.assertIn("disabled", settings.ai_status)

    def test_enabled_without_all_variables_reports_names_only(self):
        settings = load_settings({"CASE_STUDY_AI_ENABLED": "true", "AZURE_OPENAI_API_KEY": "secret-value-123"})
        self.assertIsNone(settings.azure)
        self.assertNotIn("AZURE_OPENAI_API_KEY", settings.missing_azure_variables)
        self.assertIn("AZURE_OPENAI_ENDPOINT", settings.ai_status)
        self.assertNotIn("secret-value-123", settings.ai_status)

    def test_complete_configuration_builds_azure_settings_with_masked_key(self):
        settings = load_settings({"CASE_STUDY_AI_ENABLED": "true", **AZURE_ENV})
        self.assertEqual(settings.azure.deployment, "demo-deployment")
        self.assertNotIn("secret-value-123", repr(settings))
        self.assertNotIn("secret-value-123", repr(settings.azure))


class ContractTests(unittest.TestCase):
    def test_return_request_rejects_unsafe_order_id(self):
        with self.assertRaises(ValidationError):
            ReturnRequest(order_id="ORD-1 OR 1=1", customer="John Doe", reason="Changed mind",
                          request_type="return")

    def test_return_request_rejects_unknown_request_type(self):
        with self.assertRaises(ValidationError):
            ReturnRequest(order_id="ORD-1", customer="John Doe", reason="Changed mind", request_type="exchange")

    def test_order_plan_allows_all_history_or_requires_a_complete_date_range(self):
        plan = QueryPlan(kind="orders", name="John Doe")
        self.assertIsNone(plan.start)
        self.assertIsNone(plan.end)
        with self.assertRaises(ValidationError):
            QueryPlan(kind="orders", name="John Doe", start="2026-01-01")
        with self.assertRaises(ValidationError):
            QueryPlan(kind="orders", name="John Doe", end="2026-01-31")
        with self.assertRaises(ValidationError):
            QueryPlan(kind="orders", name="John Doe", start="2026-02-01", end="2026-01-01")

    def test_product_plan_rejects_dates(self):
        with self.assertRaises(ValidationError):
            QueryPlan(kind="product", name="Keyboard", start="2026-01-01", end="2026-01-31")
