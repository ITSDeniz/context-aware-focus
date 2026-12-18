"""Nightly worker that generates Markdown autopsy reports and optionally notifies Telegram."""

import logging
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path

import httpx

from focus_guard.config import Settings
from focus_guard.db.repository import ActivityRepository
from focus_guard.llm.ollama_client import OllamaClient

logger = logging.getLogger(__name__)


def send_telegram_message(
    bot_token: str,
    chat_id: str,
    text: str,
    http_client: httpx.Client | None = None,
) -> bool:
    """Send a Markdown report summary to a Telegram chat via Bot API."""
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text[:4096],
    }

    try:
        if http_client is not None:
            response = http_client.post(url, json=payload)
        else:
            with httpx.Client(timeout=15) as client:
                response = client.post(url, json=payload)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        logger.error("Failed to send Telegram report: %s", exc)
        return False

    return True


class DailyAutopsyWorker:
    """Aggregates daily activity logs, queries Ollama, and writes a Markdown report."""

    def __init__(
        self,
        settings: Settings,
        repository: ActivityRepository,
        llm_client: OllamaClient,
        telegram_sender: Callable[[str, str, str], bool] = send_telegram_message,
    ) -> None:
        self._settings = settings
        self._repository = repository
        self._llm_client = llm_client
        self._telegram_sender = telegram_sender

    def run_once(self, target_date: date | None = None) -> Path | None:
        """Generate the daily Markdown autopsy report for `target_date`."""
        report_date = target_date or datetime.now().astimezone().date()
        summary = self._repository.get_daily_summary(report_date)

        if summary.total_tracked_seconds == 0:
            logger.info("No tracked activity for %s; skipping daily autopsy.", report_date)
            return None

        active_goal = self._repository.get_state("goal") or self._settings.goal

        try:
            report_body = self._llm_client.generate_daily_autopsy(
                model=self._settings.ollama_autopsy_model,
                goal=active_goal,
                summary=summary,
            )
        except (httpx.HTTPError, ValueError) as exc:
            logger.error("Daily autopsy LLM generation failed: %s", exc)
            return None

        self._settings.reports_dir.mkdir(parents=True, exist_ok=True)
        report_path = self._settings.reports_dir / f"{report_date.isoformat()}.md"
        full_markdown = f"# FocusGuard Daily Autopsy — {report_date.isoformat()}\n\n{report_body}\n"
        report_path.write_text(full_markdown, encoding="utf-8")
        logger.info("Saved daily autopsy report to %s", report_path)

        if self._settings.telegram_enabled:
            self._telegram_sender(
                self._settings.telegram_bot_token,
                self._settings.telegram_chat_id,
                full_markdown,
            )

        return report_path
