"""Unit tests for the Ollama REST API client using mocked HTTP transport."""

import json
from datetime import UTC, datetime

import httpx
import pytest
from pydantic import ValidationError

from focus_guard.db.models import ActivityLog
from focus_guard.llm.ollama_client import OllamaClient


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
