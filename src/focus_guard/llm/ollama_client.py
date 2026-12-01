"""Local Ollama REST API client with Pydantic-validated structured outputs."""

import httpx
from pydantic import BaseModel, Field

from focus_guard.db.models import ActivityLog

GUARD_SYSTEM_PROMPT = """
You are FocusGuard, a strict and context-aware productivity assistant.
Given the user's current focus goal and their recent active window logs,
determine whether they are currently distracted.

Respond strictly with valid JSON matching this exact schema:
{
  "is_distracted": boolean,
  "confidence": float between 0.0 and 1.0,
  "reason": "short objective explanation of what the user is doing vs their goal",
  "nudge_message": "brief, constructive 1-sentence reminder if distracted, else empty string"
}
""".strip()


class DistractionVerdict(BaseModel):
    """Structured distraction assessment returned by the local LLM."""

    is_distracted: bool
    confidence: float = Field(ge=0.0, le=1.0)
    reason: str = Field(min_length=1)
    nudge_message: str = Field(default="")


def format_activity_logs(activities: list[ActivityLog]) -> str:
    """Format activity log entries into a concise prompt-friendly timeline."""
    lines = [
        (
            f"- [{entry.timestamp.isoformat()}] "
            f"{entry.process_name} | {entry.window_title or '(untitled)'} "
            f"({entry.duration_seconds}s)"
        )
        for entry in activities
    ]
    return "\n".join(lines)


class OllamaClient:
    """HTTP client for querying a local Ollama instance."""

    def __init__(
        self,
        base_url: str,
        timeout_seconds: int = 60,
        http_client: httpx.Client | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._timeout_seconds = timeout_seconds
        self._http_client = http_client

    def _post_chat(
        self,
        model: str,
        system_prompt: str,
        user_prompt: str,
        json_mode: bool = False,
    ) -> str:
        """Send a chat completion request to Ollama and return the assistant content."""
        payload: dict[str, object] = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "stream": False,
        }
        if json_mode:
            payload["format"] = "json"

        if self._http_client is not None:
            response = self._http_client.post(f"{self._base_url}/api/chat", json=payload)
        else:
            with httpx.Client(timeout=self._timeout_seconds) as client:
                response = client.post(f"{self._base_url}/api/chat", json=payload)

        response.raise_for_status()
        data = response.json()
        message = data.get("message", {})
        content = message.get("content")
        if not isinstance(content, str):
            raise ValueError("Ollama response did not contain a valid message.content string.")
        return content

    def check_distraction(
        self,
        model: str,
        goal: str,
        activities: list[ActivityLog],
    ) -> DistractionVerdict:
        """Evaluate recent activity logs against the user's goal."""
        timeline = format_activity_logs(activities)
        user_prompt = (
            f"Current Focus Goal: {goal}\n\n"
            f"Recent Activity Logs:\n{timeline}\n\n"
            "Return your assessment as JSON."
        )
        raw_json = self._post_chat(
            model=model,
            system_prompt=GUARD_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            json_mode=True,
        )
        return DistractionVerdict.model_validate_json(raw_json)
