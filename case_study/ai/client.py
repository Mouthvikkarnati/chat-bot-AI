"""AI client adapters. Constructing them performs no network I/O."""

import asyncio
import logging
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

import openai
from copilot import CopilotClient, JsonRpcError, RuntimeConnection

from ..config import AzureOpenAISettings

logger = logging.getLogger(__name__)


class AIClientError(Exception):
    """The model call failed or returned no usable content. Messages never include credentials."""


class AIAuthenticationError(AIClientError):
    """The AI service rejected the configured credentials."""


class CopilotAuthenticationError(AIAuthenticationError):
    """The Copilot runtime has no signed-in account."""


class ChatClient(Protocol):
    """Minimal contract the services depend on, so tests can substitute a mock."""

    def complete_json(self, system_prompt: str, user_content: str) -> str: ...


def _default_factory(settings: AzureOpenAISettings) -> Any:
    return openai.AzureOpenAI(
        azure_endpoint=settings.endpoint,
        api_version=settings.api_version,
        api_key=settings.api_key,
    )


class AzureOpenAIChatClient:
    """Sends a system prompt and one user message, and returns the raw JSON text reply."""

    def __init__(self, settings: AzureOpenAISettings,
                 client_factory: Callable[[AzureOpenAISettings], Any] = _default_factory):
        self._settings = settings
        self._client_factory = client_factory
        self._client: Any = None

    def complete_json(self, system_prompt: str, user_content: str) -> str:
        if self._client is None:
            self._client = self._client_factory(self._settings)
        try:
            response = self._client.chat.completions.create(
                model=self._settings.deployment,
                messages=[{"role": "system", "content": system_prompt},
                          {"role": "user", "content": user_content}],
                response_format={"type": "json_object"},
                max_completion_tokens=1000,
            )
        except openai.AuthenticationError as exc:
            logger.warning("Azure OpenAI request failed error_type=%s", type(exc).__name__)
            raise AIAuthenticationError("Azure OpenAI authentication failed.") from exc
        except openai.OpenAIError as exc:
            logger.warning("Azure OpenAI request failed error_type=%s", type(exc).__name__)
            raise AIClientError("The AI service request failed.") from exc
        content = response.choices[0].message.content if response.choices else None
        if not content:
            finish_reason = response.choices[0].finish_reason if response.choices else None
            logger.warning("Azure OpenAI returned no content finish_reason=%s", finish_reason)
            raise AIClientError("The AI service returned no content.")
        return content


class CopilotChatClient:
    """Run one tool-free Copilot session per request using the signed-in user."""

    def complete_json(self, system_prompt: str, user_content: str) -> str:
        try:
            return asyncio.run(self._complete_json(system_prompt, user_content))
        except (JsonRpcError, OSError, RuntimeError, TimeoutError, ValueError) as exc:
            logger.warning("Copilot request failed error_type=%s", type(exc).__name__)
            raise AIClientError("Copilot request failed. Check sign-in, access and application logs.") from exc

    async def _complete_json(self, system_prompt: str, user_content: str) -> str:
        copilot_home = os.environ.get("COPILOT_HOME") or str(Path.home() / ".copilot")
        runtime = RuntimeConnection.for_default(base_directory=copilot_home)
        async with CopilotClient(mode="empty", runtime=runtime) as client:
            auth = await client.get_auth_status()
            if not auth.is_authenticated:
                logger.warning("Copilot is not signed in")
                raise CopilotAuthenticationError("Copilot is not signed in.")
            async with await client.create_session(
                model="auto",
                system_message={"mode": "replace", "content": system_prompt},
                tools={"available_tools": []},
                enable_config_discovery=False,
            ) as session:
                # The SDK emits a bare Exception for session errors, so inspect it without catching unrelated errors.
                task = asyncio.create_task(session.send_and_wait(user_content))
                await asyncio.wait({task})
                error = task.exception()
                if error is not None and type(error) is Exception:
                    logger.warning("Copilot session failed error_type=%s", type(error).__name__)
                    raise AIClientError("Copilot request failed. Check sign-in, access and application logs.")
                response = task.result()
        if response is None or not response.data.content:
            logger.warning("Copilot returned no content")
            raise AIClientError("Copilot returned no content.")
        return response.data.content
