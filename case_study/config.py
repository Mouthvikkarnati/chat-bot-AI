"""Environment-driven settings. Secret values are never printed, logged, or included in reprs."""

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values

PROJECT_DIR = Path(__file__).resolve().parent.parent
DOTENV_PATH = PROJECT_DIR / ".env"

AZURE_VARIABLES = (
    "AZURE_OPENAI_ENDPOINT",
    "AZURE_OPENAI_DEPLOYMENT",
    "AZURE_OPENAI_API_VERSION",
    "AZURE_OPENAI_API_KEY",
)
TRUE_VALUES = {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class AzureOpenAISettings:
    endpoint: str
    deployment: str
    api_version: str
    api_key: str = field(repr=False)


@dataclass(frozen=True)
class Settings:
    db_path: str
    log_level: str
    ai_enabled: bool
    azure: AzureOpenAISettings | None
    missing_azure_variables: tuple[str, ...] = ()
    ai_provider: str = "azure"

    @property
    def ai_status(self) -> str:
        if not self.ai_enabled:
            return "disabled (set CASE_STUDY_AI_ENABLED=true after organisational approval)"
        if self.ai_provider == "copilot":
            return "enabled (GitHub Copilot; sign-in required)"
        if self.missing_azure_variables:
            return "enabled but not configured; missing " + ", ".join(self.missing_azure_variables)
        return "enabled (Azure OpenAI configured)"


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    """Read settings from the environment (or the local .env file); AI stays off unless explicitly enabled.

    Real environment variables take precedence over values in .env.
    """
    if env is None:
        file_values = dotenv_values(DOTENV_PATH) if DOTENV_PATH.exists() else {}
        source = {**{k: v for k, v in file_values.items() if v is not None}, **os.environ}
    else:
        source = env
    ai_enabled = source.get("CASE_STUDY_AI_ENABLED", "false").strip().lower() in TRUE_VALUES
    ai_provider = source.get("CASE_STUDY_AI_PROVIDER", "azure").strip().lower()
    if ai_provider not in {"azure", "copilot"}:
        raise ValueError("CASE_STUDY_AI_PROVIDER must be azure or copilot.")
    values = {name: source.get(name, "").strip() for name in AZURE_VARIABLES}
    missing = tuple(name for name, value in values.items() if not value)
    azure = None
    if ai_enabled and ai_provider == "azure" and not missing:
        azure = AzureOpenAISettings(
            endpoint=values["AZURE_OPENAI_ENDPOINT"],
            deployment=values["AZURE_OPENAI_DEPLOYMENT"],
            api_version=values["AZURE_OPENAI_API_VERSION"],
            api_key=values["AZURE_OPENAI_API_KEY"],
        )
    return Settings(
        db_path=source.get("CASE_STUDY_DB", "case_study.db"),
        log_level=source.get("LOG_LEVEL", "INFO").strip().upper(),
        ai_enabled=ai_enabled,
        azure=azure,
        ai_provider=ai_provider,
        missing_azure_variables=missing if ai_enabled and ai_provider == "azure" else (),
    )
