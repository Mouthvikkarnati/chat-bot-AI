"""Environment-driven settings. Secret values are never printed, logged, or included in reprs."""

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values

PROJECT_DIR = Path(__file__).resolve().parent.parent
DOTENV_PATH = PROJECT_DIR / ".env"

GEMINI_API_KEY_VARIABLE = "GEMINI_API_KEY"
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
TRUE_VALUES = {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class GeminiSettings:
    api_key: str = field(repr=False)
    model: str


@dataclass(frozen=True)
class Settings:
    db_path: str
    log_level: str
    ai_enabled: bool
    gemini: GeminiSettings | None
    missing_gemini_variables: tuple[str, ...] = ()
    ai_provider: str = "gemini"

    @property
    def ai_status(self) -> str:
        if not self.ai_enabled:
            return "disabled (set CASE_STUDY_AI_ENABLED=true after organisational approval)"
        if self.ai_provider == "copilot":
            return "enabled (GitHub Copilot; sign-in required)"
        if self.missing_gemini_variables:
            return "enabled but not configured; missing " + ", ".join(self.missing_gemini_variables)
        return "enabled (Gemini configured)"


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
    ai_provider = source.get("CASE_STUDY_AI_PROVIDER", "gemini").strip().lower()
    if ai_provider not in {"gemini", "copilot"}:
        raise ValueError("CASE_STUDY_AI_PROVIDER must be gemini or copilot.")
    api_key = source.get(GEMINI_API_KEY_VARIABLE, "").strip()
    missing = (GEMINI_API_KEY_VARIABLE,) if not api_key else ()
    model = source.get("GEMINI_MODEL", DEFAULT_GEMINI_MODEL).strip() or DEFAULT_GEMINI_MODEL
    gemini = None
    if ai_enabled and ai_provider == "gemini" and not missing:
        gemini = GeminiSettings(
            api_key=api_key,
            model=model,
        )
    return Settings(
        db_path=source.get("CASE_STUDY_DB", "case_study.db"),
        log_level=source.get("LOG_LEVEL", "INFO").strip().upper(),
        ai_enabled=ai_enabled,
        gemini=gemini,
        ai_provider=ai_provider,
        missing_gemini_variables=missing if ai_enabled and ai_provider == "gemini" else (),
    )
