"""Interface tests: the Streamlit app renders and runs one triage submission without a live AI client."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import httpx
import openai
import streamlit as st
from streamlit.testing.v1 import AppTest

from case_study.ai.client import CopilotAuthenticationError

APP = Path(__file__).resolve().parents[1] / "app.py"


class AppInterfaceTests(unittest.TestCase):
    def setUp(self):
        st.cache_resource.clear()
        self.folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.env = patch.dict(os.environ, {"CASE_STUDY_DB": str(Path(self.folder.name) / "ui.db"),
                                           "CASE_STUDY_AI_ENABLED": "false",
                                           "CASE_STUDY_AI_PROVIDER": "azure"})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        st.cache_resource.clear()
        self.folder.cleanup()

    def test_app_renders_without_exceptions(self):
        at = AppTest.from_file(str(APP), default_timeout=30).run()
        self.assertFalse(at.exception)

    def test_chat_question_returns_a_reply(self):
        plan = '{"kind": "product", "name": "Wireless Mouse"}'
        azure_env = {"CASE_STUDY_AI_ENABLED": "true",
                     "AZURE_OPENAI_ENDPOINT": "https://example.invalid/",
                     "AZURE_OPENAI_DEPLOYMENT": "demo",
                     "AZURE_OPENAI_API_VERSION": "2024-06-01",
                     "AZURE_OPENAI_API_KEY": "dummy-test-key"}
        with patch.dict(os.environ, azure_env), \
                patch("case_study.ai.client.AzureOpenAIChatClient.complete_json", return_value=plan):
            st.cache_resource.clear()
            at = AppTest.from_file(str(APP), default_timeout=30).run()
            at.chat_input[0].set_value("product availability for Wireless Mouse").run()
        self.assertFalse(at.exception)
        self.assertTrue(any("Wireless Mouse" in m.value for m in at.markdown))

    def test_copilot_chat_works_without_azure_configuration(self):
        plan = '{"kind": "product", "name": "Wireless Mouse"}'
        with patch.dict(os.environ, {"CASE_STUDY_AI_ENABLED": "true", "CASE_STUDY_AI_PROVIDER": "copilot"}), \
                patch("case_study.ai.client.CopilotChatClient.complete_json", return_value=plan):
            st.cache_resource.clear()
            at = AppTest.from_file(str(APP), default_timeout=30).run()
            at.chat_input[0].set_value("stock for Wireless Mouse").run()
        self.assertFalse(at.exception)
        self.assertTrue(any("Wireless Mouse" in m.value for m in at.markdown))

    def test_copilot_chat_explains_when_signed_out(self):
        with patch.dict(os.environ, {"CASE_STUDY_AI_ENABLED": "true", "CASE_STUDY_AI_PROVIDER": "copilot"}), \
                patch("case_study.ai.client.CopilotChatClient.complete_json",
                      side_effect=CopilotAuthenticationError("not signed in")):
            st.cache_resource.clear()
            at = AppTest.from_file(str(APP), default_timeout=30).run()
            at.chat_input[0].set_value("stock for Wireless Mouse").run()
        self.assertFalse(at.exception)
        self.assertTrue(any("not signed in" in m.value.lower() and "copilot" in m.value.lower()
                            for m in at.markdown))

    def test_chat_explains_azure_authentication_failure_without_exposing_key(self):
        azure_env = {"CASE_STUDY_AI_ENABLED": "true",
                     "AZURE_OPENAI_ENDPOINT": "https://example.invalid/",
                     "AZURE_OPENAI_DEPLOYMENT": "demo",
                     "AZURE_OPENAI_API_VERSION": "2024-06-01",
                     "AZURE_OPENAI_API_KEY": "dummy-test-key"}
        response = httpx.Response(401, request=httpx.Request("POST", "https://example.invalid/"))
        sdk = Mock()
        sdk.chat.completions.create.side_effect = openai.AuthenticationError(
            "dummy-test-key", response=response, body=None)
        with patch.dict(os.environ, azure_env), \
                patch("openai.AzureOpenAI", return_value=sdk):
            st.cache_resource.clear()
            at = AppTest.from_file(str(APP), default_timeout=30).run()
            at.chat_input[0].set_value("stock for Wireless Mouse").run()
        self.assertFalse(at.exception)
        replies = [element.value for element in at.markdown]
        self.assertTrue(any("authentication failed" in reply.lower() for reply in replies))
        self.assertTrue(any("human-review work item" in reply for reply in replies))
        self.assertFalse(any("dummy-test-key" in reply for reply in replies))

    def test_chat_explains_when_azure_is_not_configured(self):
        at = AppTest.from_file(str(APP), default_timeout=30).run()
        self.assertTrue(any("Azure OpenAI is not configured" in e.value for e in at.error))

    def test_chat_identifies_missing_azure_setting(self):
        azure_env = {"CASE_STUDY_AI_ENABLED": "true",
                     "AZURE_OPENAI_ENDPOINT": "https://example.invalid/",
                     "AZURE_OPENAI_DEPLOYMENT": "demo",
                     "AZURE_OPENAI_API_VERSION": "2024-06-01",
                     "AZURE_OPENAI_API_KEY": ""}
        with patch.dict(os.environ, azure_env):
            st.cache_resource.clear()
            at = AppTest.from_file(str(APP), default_timeout=30).run()
        self.assertTrue(any("AZURE_OPENAI_API_KEY" in e.value for e in at.error))


    def test_structured_triage_submission_shows_a_decision(self):
        at = AppTest.from_file(str(APP), default_timeout=30).run()
        at.text_input(key="t_order").input("ORD-1001")
        at.text_input(key="t_customer").input("John Doe")
        submit = next(button for button in at.button if button.label == "Evaluate request")
        submit.click().run()
        self.assertFalse(at.exception)
        self.assertTrue(at.success[0].value.startswith("Decision:"))
