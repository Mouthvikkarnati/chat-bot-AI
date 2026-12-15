"""Tests for AI adapters, extraction, and query planning using mocked clients only (no network)."""

import unittest
from unittest.mock import AsyncMock, Mock, patch

import openai
from copilot import CopilotClient as SDKCopilotClient

from case_study.ai.client import AIClientError, GeminiChatClient, CopilotAuthenticationError, CopilotChatClient
from case_study.ai.extraction import ExtractionError, ReturnExtractor
from case_study.ai.planning import ModelQueryPlanner
from case_study.config import GeminiSettings
from case_study.models import UnsupportedQuery

SETTINGS = GeminiSettings("secret-value-123", "gemini-test-model")


def completion(content):
    message = Mock(content=content)
    return Mock(choices=[Mock(message=message)])


class GeminiClientTests(unittest.TestCase):
    def test_construction_does_not_create_the_sdk_client(self):
        factory = Mock()
        GeminiChatClient(SETTINGS, client_factory=factory)
        factory.assert_not_called()

    def test_reply_content_is_returned(self):
        sdk = Mock()
        sdk.chat.completions.create.return_value = completion('{"order_id": "ORD-1"}')
        client = GeminiChatClient(SETTINGS, client_factory=Mock(return_value=sdk))
        self.assertEqual(client.complete_json("sys", "user"), '{"order_id": "ORD-1"}')
        self.assertEqual(sdk.chat.completions.create.call_args.kwargs["model"], "gemini-test-model")
        self.assertEqual(sdk.chat.completions.create.call_args.kwargs["response_format"], {"type": "json_object"})

    def test_default_factory_uses_the_gemini_openai_compatible_endpoint(self):
        with patch("case_study.ai.client.openai.OpenAI") as factory:
            GeminiChatClient(SETTINGS)._client_factory(SETTINGS)
        factory.assert_called_once_with(
            api_key="secret-value-123",
            base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
        )

    def test_sdk_errors_are_wrapped_without_leaking_the_key(self):
        sdk = Mock()
        sdk.chat.completions.create.side_effect = openai.OpenAIError("secret-value-123 leaked")
        client = GeminiChatClient(SETTINGS, client_factory=Mock(return_value=sdk))
        with self.assertRaises(AIClientError) as ctx:
            client.complete_json("sys", "user")
        self.assertNotIn("secret-value-123", str(ctx.exception))

    def test_empty_reply_raises(self):
        sdk = Mock()
        sdk.chat.completions.create.return_value = completion("")
        client = GeminiChatClient(SETTINGS, client_factory=Mock(return_value=sdk))
        with self.assertRaises(AIClientError):
            client.complete_json("sys", "user")


class CopilotClientTests(unittest.TestCase):
    def test_reply_uses_isolated_session_without_tools(self):
        client = AsyncMock()
        session = AsyncMock()
        client.__aenter__.return_value = client
        client.create_session.return_value = session
        session.__aenter__.return_value = session
        session.send_and_wait.return_value = Mock(data=Mock(content='{"kind":"refunds"}'))
        def verify_sdk_configuration(**kwargs):
            SDKCopilotClient(**kwargs)
            return client

        with patch("case_study.ai.client.CopilotClient", side_effect=verify_sdk_configuration) as factory:
            result = CopilotChatClient().complete_json("system rules", "question")
        self.assertEqual(result, '{"kind":"refunds"}')
        self.assertEqual(factory.call_args.kwargs["mode"], "empty")
        client.create_session.assert_awaited_once_with(
            model="auto", system_message={"mode": "replace", "content": "system rules"},
            tools={"available_tools": []}, enable_config_discovery=False)
        session.send_and_wait.assert_awaited_once_with("question")
        session.__aexit__.assert_awaited_once()
        client.__aexit__.assert_awaited_once()

    def test_copilot_failure_is_sanitized(self):
        client = AsyncMock()
        client.__aenter__.side_effect = RuntimeError("private credential")
        with patch("case_study.ai.client.CopilotClient", return_value=client):
            with self.assertRaises(AIClientError) as error:
                CopilotChatClient().complete_json("system rules", "question")
        self.assertNotIn("private credential", str(error.exception))

    def test_signed_out_copilot_is_reported_before_session_creation(self):
        client = AsyncMock()
        client.__aenter__.return_value = client
        client.get_auth_status.return_value = Mock(is_authenticated=False)
        with patch("case_study.ai.client.CopilotClient", return_value=client):
            with self.assertRaises(CopilotAuthenticationError):
                CopilotChatClient().complete_json("system rules", "question")
        client.create_session.assert_not_awaited()

    def test_invalid_runtime_configuration_is_reported_as_ai_error(self):
        with patch("case_study.ai.client.CopilotClient", side_effect=ValueError("private credential")):
            with self.assertRaises(AIClientError) as error:
                CopilotChatClient().complete_json("system rules", "question")
        self.assertNotIn("private credential", str(error.exception))

    def test_empty_reply_is_rejected(self):
        client = AsyncMock()
        session = AsyncMock()
        client.__aenter__.return_value = client
        client.create_session.return_value = session
        session.__aenter__.return_value = session
        session.send_and_wait.return_value = None
        with patch("case_study.ai.client.CopilotClient", return_value=client):
            with self.assertRaises(AIClientError):
                CopilotChatClient().complete_json("system rules", "question")

    def test_copilot_session_error_is_sanitized(self):
        client = AsyncMock()
        session = AsyncMock()
        client.__aenter__.return_value = client
        client.create_session.return_value = session
        session.__aenter__.return_value = session
        session.send_and_wait.side_effect = Exception("private credential")
        with patch("case_study.ai.client.CopilotClient", return_value=client):
            with self.assertRaises(AIClientError) as error:
                CopilotChatClient().complete_json("system rules", "question")
        self.assertNotIn("private credential", str(error.exception))


class ExtractionTests(unittest.TestCase):
    def test_valid_reply_is_validated_into_model(self):
        client = Mock()
        client.complete_json.return_value = '{"order_id": "ORD-1001", "reason": "changed mind"}'
        result = ReturnExtractor(client).extract("return ORD-1001")
        self.assertEqual(result.order_id, "ORD-1001")

    def test_invalid_reply_raises_extraction_error(self):
        client = Mock()
        client.complete_json.return_value = '{"order_id": "1; DROP TABLE orders", "reason": "x"}'
        with self.assertRaises(ExtractionError):
            ReturnExtractor(client).extract("return it")

    def test_client_failure_raises_extraction_error(self):
        client = Mock()
        client.complete_json.side_effect = AIClientError("down")
        with self.assertRaises(ExtractionError):
            ReturnExtractor(client).extract("return it")


class PlanningTests(unittest.TestCase):
    def planner_replying(self, reply):
        client = Mock()
        client.complete_json.return_value = reply
        return ModelQueryPlanner(client), client

    def test_model_reply_is_validated_into_a_plan(self):
        planner, client = self.planner_replying(
            '{"kind": "orders", "name": "John Doe", "start": "2026-01-01", "end": "2026-01-31"}')
        plan = planner.plan("orders for John Doe in January", 2026)
        self.assertEqual((plan.kind, plan.name), ("orders", "John Doe"))
        self.assertEqual(client.complete_json.call_args.args[1], "orders for John Doe in January")

    def test_orders_for_all_months_use_a_plan_without_dates(self):
        planner, client = self.planner_replying('{"kind": "orders", "name": "John Doe"}')
        plan = planner.plan("orders for John Doe across all months", 2026)
        self.assertIsNone(plan.start)
        self.assertIsNone(plan.end)
        self.assertIn("all available history", client.complete_json.call_args.args[0])

    def test_invalid_model_plan_is_unsupported(self):
        planner, _ = self.planner_replying(
            '{"kind": "orders", "name": "John Doe", "start": "2026-01-01"}')
        with self.assertRaises(UnsupportedQuery):
            planner.plan("write me a poem", 2026)

    def test_model_failure_is_unsupported(self):
        client = Mock()
        client.complete_json.side_effect = AIClientError("down")
        with self.assertRaises(UnsupportedQuery):
            ModelQueryPlanner(client).plan("orders for John Doe in January", 2026)

