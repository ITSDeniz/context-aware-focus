"""Unit tests for the DailyAutopsyWorker and Telegram webhook sender."""

from datetime import UTC, date, datetime
from pathlib import Path
from unittest.mock import MagicMock

import httpx

from focus_guard.config import Settings
from focus_guard.db.models import ActivityLogCreate
from focus_guard.db.repository import SQLiteActivityRepository
from focus_guard.workers.autopsy_worker import DailyAutopsyWorker, send_telegram_message


def _make_settings(tmp_path: Path, telegram: bool = False) -> Settings:
    return Settings(
        _env_file=None,
        goal="Ship Daily Autopsy",
        db_path=tmp_path / "focus_guard.db",
        reports_dir=tmp_path / "reports",
        ollama_autopsy_model="qwen2.5:7b",
        telegram_bot_token="bot-token" if telegram else "",
        telegram_chat_id="123456" if telegram else "",
    )


def test_autopsy_worker_skips_empty_day(tmp_path: Path) -> None:
    """Verify no report or LLM call is made when no activity exists for the date."""
    settings = _make_settings(tmp_path)
    repo = SQLiteActivityRepository(settings.db_path)
    repo.initialize()
    llm_client = MagicMock()
    telegram_sender = MagicMock(return_value=True)

    worker = DailyAutopsyWorker(settings, repo, llm_client, telegram_sender=telegram_sender)
    result = worker.run_once(target_date=date(2026, 12, 3))

    assert result is None
    llm_client.generate_daily_autopsy.assert_not_called()
    telegram_sender.assert_not_called()


def test_autopsy_worker_writes_markdown_and_sends_telegram(tmp_path: Path) -> None:
    """Verify report file creation and optional Telegram delivery."""
    settings = _make_settings(tmp_path, telegram=True)
    repo = SQLiteActivityRepository(settings.db_path)
    repo.initialize()
    repo.log_activity(
        ActivityLogCreate(
            timestamp=datetime(2026, 12, 3, 10, 0, 0, tzinfo=UTC),
            process_name="Code.exe",
            window_title="autopsy_worker.py",
            duration_seconds=300,
        )
    )

    llm_client = MagicMock()
    llm_client.generate_daily_autopsy.return_value = "## Executive Summary\nGreat focus."
    telegram_sender = MagicMock(return_value=True)

    worker = DailyAutopsyWorker(settings, repo, llm_client, telegram_sender=telegram_sender)
    report_path = worker.run_once(target_date=date(2026, 12, 3))

    assert report_path == tmp_path / "reports" / "2026-12-03.md"
    assert report_path.exists()
    content = report_path.read_text(encoding="utf-8")
    assert "FocusGuard Daily Autopsy — 2026-12-03" in content
    assert "## Executive Summary" in content
    telegram_sender.assert_called_once()


def test_send_telegram_message_success_and_failure() -> None:
    """Verify Telegram sender handles 200 OK and HTTP error responses."""

    def ok_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/bottoken/sendMessage"
        return httpx.Response(200, json={"ok": True})

    ok_client = httpx.Client(transport=httpx.MockTransport(ok_handler))
    assert send_telegram_message("token", "chat-1", "Hello", http_client=ok_client) is True

    def fail_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text="Unauthorized")

    fail_client = httpx.Client(transport=httpx.MockTransport(fail_handler))
    assert send_telegram_message("token", "chat-1", "Hello", http_client=fail_client) is False


def test_autopsy_worker_uses_dynamic_goal_from_repository(tmp_path: Path) -> None:
    """Verify DailyAutopsyWorker reads the live goal persisted in app_state."""
    settings = _make_settings(tmp_path)
    repo = SQLiteActivityRepository(settings.db_path)
    repo.initialize()
    repo.set_state("goal", "Live dashboard goal")
    repo.log_activity(
        ActivityLogCreate(
            timestamp=datetime(2026, 12, 3, 10, 0, 0, tzinfo=UTC),
            process_name="Code.exe",
            window_title="autopsy_worker.py",
            duration_seconds=60,
        )
    )

    llm_client = MagicMock()
    llm_client.generate_daily_autopsy.return_value = "## Executive Summary\nDone."
    worker = DailyAutopsyWorker(settings, repo, llm_client, telegram_sender=MagicMock())

    worker.run_once(target_date=date(2026, 12, 3))

    assert llm_client.generate_daily_autopsy.call_args.kwargs["goal"] == "Live dashboard goal"
