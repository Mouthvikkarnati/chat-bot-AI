"""Tests for configuration and Pydantic contracts."""

import unittest

from pydantic import ValidationError

from case_study.config import load_settings
from case_study.models import QueryPlan, ReturnRequest

GEMINI_ENV = {
    "GEMINI_API_KEY": "secret-value-123",
    "GEMINI_MODEL": "gemini-test-model",
}


class SettingsTests(unittest.TestCase):
    def test_copilot_provider_does_not_require_gemini_credentials(self):
        settings = load_settings({"CASE_STUDY_AI_ENABLED": "true", "CASE_STUDY_AI_PROVIDER": "copilot"})
        self.assertTrue(settings.ai_enabled)
        self.assertEqual(settings.ai_provider, "copilot")
        self.assertIsNone(settings.gemini)
        self.assertEqual(settings.missing_gemini_variables, ())

    def test_unknown_provider_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "CASE_STUDY_AI_PROVIDER"):
            load_settings({"CASE_STUDY_AI_PROVIDER": "unknown"})

    def test_ai_is_disabled_by_default(self):
        settings = load_settings({})
        self.assertFalse(settings.ai_enabled)
        self.assertIsNone(settings.gemini)
        self.assertIn("disabled", settings.ai_status)

    def test_enabled_without_all_variables_reports_names_only(self):
        settings = load_settings({"CASE_STUDY_AI_ENABLED": "true"})
        self.assertIsNone(settings.gemini)
        self.assertEqual(settings.missing_gemini_variables, ("GEMINI_API_KEY",))
        self.assertIn("GEMINI_API_KEY", settings.ai_status)
        self.assertNotIn("secret-value-123", settings.ai_status)

    def test_complete_configuration_builds_gemini_settings_with_masked_key(self):
        settings = load_settings({"CASE_STUDY_AI_ENABLED": "true", **GEMINI_ENV})
        self.assertEqual(settings.gemini.model, "gemini-test-model")
        self.assertNotIn("secret-value-123", repr(settings))
        self.assertNotIn("secret-value-123", repr(settings.gemini))

    def test_gemini_model_defaults_and_can_be_overridden(self):
        default_settings = load_settings({"CASE_STUDY_AI_ENABLED": "true", "GEMINI_API_KEY": "key"})
        custom_settings = load_settings(
            {"CASE_STUDY_AI_ENABLED": "true", "GEMINI_API_KEY": "key", "GEMINI_MODEL": "custom-model"})
        self.assertEqual(default_settings.gemini.model, "gemini-3.5-flash-lite")
        self.assertEqual(custom_settings.gemini.model, "custom-model")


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
