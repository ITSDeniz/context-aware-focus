"""Tests for application configuration."""

from pathlib import Path

import pytest

from focus_guard.config import Settings, get_settings


def test_settings_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify default configuration values when no environment overrides exist."""
    monkeypatch.delenv("FOCUS_GUARD_GOAL", raising=False)
    monkeypatch.delenv("FOCUS_GUARD_TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("FOCUS_GUARD_TELEGRAM_CHAT_ID", raising=False)

    settings = Settings(_env_file=None)

    assert settings.db_path == Path("data/focus_guard.db")
    assert settings.reports_dir == Path("reports")
    assert settings.tracker_interval_seconds == 15
    assert settings.idle_threshold_seconds == 300
    assert settings.guard_interval_minutes == 5
    assert settings.lookback_minutes == 5
    assert settings.autopsy_hour == 22
    assert settings.autopsy_minute == 0
    assert settings.ollama_guard_model == "qwen2.5:3b"
    assert settings.ollama_autopsy_model == "qwen2.5:7b"
    assert settings.telegram_enabled is False


def test_settings_env_override(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify environment variables override default settings."""
    monkeypatch.setenv("FOCUS_GUARD_GOAL", "Write unit tests")
    monkeypatch.setenv("FOCUS_GUARD_TRACKER_INTERVAL_SECONDS", "10")
    monkeypatch.setenv("FOCUS_GUARD_TELEGRAM_BOT_TOKEN", "token-123")
    monkeypatch.setenv("FOCUS_GUARD_TELEGRAM_CHAT_ID", "chat-456")

    settings = Settings(_env_file=None)

    assert settings.goal == "Write unit tests"
    assert settings.tracker_interval_seconds == 10
    assert settings.telegram_enabled is True


def test_get_settings_returns_cached_instance() -> None:
    """Verify get_settings caches the Settings object."""
    get_settings.cache_clear()
    first = get_settings()
    second = get_settings()
    assert first is second


def test_settings_parses_comma_separated_ignored_processes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify ignored_processes accepts comma-separated strings from env."""
    monkeypatch.setenv("FOCUS_GUARD_IGNORED_PROCESSES", "keepassxc.exe, 1password.exe")
    settings = Settings(_env_file=None)
    assert settings.ignored_processes == ["keepassxc.exe", "1password.exe"]
