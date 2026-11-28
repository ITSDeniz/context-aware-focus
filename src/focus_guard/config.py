"""Application configuration loaded from environment variables and .env files."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Central configuration for FocusGuard."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_prefix="FOCUS_GUARD_",
        extra="ignore",
    )

    goal: str = Field(
        default="Deep work on focused software engineering tasks",
        description="Current user focus objective used for distraction evaluation.",
    )
    db_path: Path = Field(
        default=Path("data/focus_guard.db"),
        description="Path to the SQLite database file.",
    )
    reports_dir: Path = Field(
        default=Path("reports"),
        description="Directory where daily Markdown autopsy reports are saved.",
    )

    tracker_interval_seconds: int = Field(
        default=15,
        ge=1,
        le=300,
        description="Polling interval in seconds for active window capture.",
    )
    guard_interval_minutes: int = Field(
        default=5,
        ge=1,
        le=60,
        description="Execution interval in minutes for the Focus Guard worker.",
    )
    lookback_minutes: int = Field(
        default=15,
        ge=1,
        le=120,
        description="Activity log lookback window in minutes for distraction checks.",
    )
    autopsy_hour: int = Field(
        default=22,
        ge=0,
        le=23,
        description="Hour of the day (0-23) to run the Daily Autopsy worker.",
    )
    autopsy_minute: int = Field(
        default=0,
        ge=0,
        le=59,
        description="Minute of the hour (0-59) to run the Daily Autopsy worker.",
    )

    ollama_base_url: str = Field(
        default="http://localhost:11434",
        description="Base URL for the local Ollama REST API.",
    )
    ollama_guard_model: str = Field(
        default="qwen2.5:3b",
        description="Lightweight Ollama model used for 5-minute distraction checks.",
    )
    ollama_autopsy_model: str = Field(
        default="qwen2.5:7b",
        description="Larger Ollama model used for nightly analytical reports.",
    )
    ollama_timeout_seconds: int = Field(
        default=60,
        ge=5,
        le=600,
        description="HTTP request timeout in seconds for Ollama API calls.",
    )

    telegram_bot_token: str = Field(
        default="",
        description="Optional Telegram bot token for daily report delivery.",
    )
    telegram_chat_id: str = Field(
        default="",
        description="Optional Telegram chat ID for daily report delivery.",
    )

    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = Field(
        default="INFO",
        description="Application logging level.",
    )

    @property
    def telegram_enabled(self) -> bool:
        """Return True when both Telegram bot token and chat ID are configured."""
        return bool(self.telegram_bot_token.strip() and self.telegram_chat_id.strip())


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
