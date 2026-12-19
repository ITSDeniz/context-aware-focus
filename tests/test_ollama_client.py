"""Unit tests for the Ollama REST API client using mocked HTTP transport."""

import json
from datetime import UTC, date, datetime

import httpx
import pytest
from pydantic import ValidationError

from focus_guard.db.models import ActivityLog, AppUsageSummary, DailyActivitySummary
from focus_guard.llm.ollama_client import OllamaClient, format_activity_logs


def _sample_activities() -> list[ActivityLog]:
    return [
        ActivityLog(
            id=1,
            timestamp=datetime(2026, 12, 1, 14, 0, 0, tzinfo=UTC),
            process_name="chrome.exe",
            window_title="YouTube - Cat Videos",
            duration_seconds=15,
        )
    ]


def test_check_distraction_valid_json() -> None:
    """Verify valid Ollama JSON output is parsed into DistractionVerdict."""

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/chat"
        body = json.loads(request.content.decode("utf-8"))
        assert body["format"] == "json"
        assert body["options"] == {"temperature": 0.0}
        assert body["model"] == "qwen2.5:3b"
        return httpx.Response(
            200,
            json={
                "message": {
                    "content": json.dumps(
                        {
                            "is_distracted": True,
                            "confidence": 0.92,
                            "reason": "Watching YouTube instead of coding.",
                            "nudge_message": "Close YouTube and return to your editor.",
                        }
                    )
                }
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    ollama = OllamaClient(base_url="http://localhost:11434", http_client=client)

    verdict = ollama.check_distraction(
        model="qwen2.5:3b",
        goal="Write Python unit tests",
        activities=_sample_activities(),
    )

    assert verdict.is_distracted is True
    assert verdict.confidence == 0.92
    assert "YouTube" in verdict.reason


def test_check_distraction_invalid_json_raises_validation_error() -> None:
    """Verify malformed LLM JSON raises a Pydantic ValidationError."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"message": {"content": '{"is_distracted": "maybe"}'}})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    ollama = OllamaClient(base_url="http://localhost:11434", http_client=client)

    with pytest.raises(ValidationError):
        ollama.check_distraction(
            model="qwen2.5:3b",
            goal="Write Python unit tests",
            activities=_sample_activities(),
        )


def test_check_distraction_http_error_raises() -> None:
    """Verify non-2xx Ollama responses raise httpx.HTTPStatusError."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="Internal Server Error")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    ollama = OllamaClient(base_url="http://localhost:11434", http_client=client)

    with pytest.raises(httpx.HTTPStatusError):
        ollama.check_distraction(
            model="qwen2.5:3b",
            goal="Write Python unit tests",
            activities=_sample_activities(),
        )


def test_generate_daily_autopsy_returns_markdown() -> None:
    """Verify generate_daily_autopsy sends aggregated metrics and returns Markdown."""

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        assert body["model"] == "qwen2.5:7b"
        assert "format" not in body
        assert "Code.exe" in body["messages"][1]["content"]
        return httpx.Response(
            200,
            json={"message": {"content": "## Executive Summary\nSolid deep work day."}},
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    ollama = OllamaClient(base_url="http://localhost:11434", http_client=client)
    summary = DailyActivitySummary(
        report_date=date(2026, 12, 3),
        total_tracked_seconds=3600,
        app_breakdown=[AppUsageSummary(process_name="Code.exe", total_seconds=3600)],
        longest_focus_block_seconds=3600,
        longest_focus_process="Code.exe",
        context_switch_count=0,
    )

    markdown = ollama.generate_daily_autopsy(
        model="qwen2.5:7b",
        goal="Finish Phase 4",
        summary=summary,
    )

    assert "## Executive Summary" in markdown


def test_format_activity_logs_includes_percentage_breakdown() -> None:
    """Verify format_activity_logs prepends sorted per-app percentages."""
    base = datetime(2026, 12, 18, 20, 0, 0, tzinfo=UTC)
    logs = [
        ActivityLog(
            id=1,
            timestamp=base,
            process_name="Discord.exe",
            window_title="General",
            duration_seconds=45,
        ),
        ActivityLog(
            id=2,
            timestamp=base,
            process_name="WhatsApp.exe",
            window_title="Chat",
            duration_seconds=15,
        ),
    ]

    formatted = format_activity_logs(logs)

    assert "App Breakdown: Discord.exe: 75% (45s), WhatsApp.exe: 25% (15s)" in formatted
    assert "Timeline:" in formatted


def test_format_activity_logs_labels_dashboard_neutrally() -> None:
    """Verify FocusGuard Dashboard tabs do not inflate browser percentages."""
    base = datetime(2026, 12, 18, 20, 0, 0, tzinfo=UTC)
    logs = [
        ActivityLog(
            id=1,
            timestamp=base,
            process_name="brave.exe",
            window_title="FocusGuard Dashboard - Brave",
            duration_seconds=30,
        ),
        ActivityLog(
            id=2,
            timestamp=base,
            process_name="Discord.exe",
            window_title="Friends - Discord",
            duration_seconds=30,
        ),
    ]

    formatted = format_activity_logs(logs)

    assert "FocusGuard Dashboard (neutral): 50% (30s)" in formatted
    assert "brave.exe: " not in formatted
