"""Local Ollama REST API client with Pydantic-validated structured outputs."""

from collections import Counter

import httpx
from pydantic import BaseModel, Field

from focus_guard.db.models import ActivityLog, DailyActivitySummary

GUARD_SYSTEM_PROMPT = """
You are FocusGuard, an objective, context-aware productivity assistant.
Given the user's Current Focus Goal and their Recent Activity Logs,
determine whether the majority of their recent activity aligns with their goal.

Rules:
1. Judge strictly against the stated Current Focus Goal.
2. Focused (is_distracted = false): Only when the majority of recent logs directly
   match the app or topic in the goal (for example, Discord.exe when the goal is
   "hang out in Discord", or code editors/docs when the goal is coding).
3. Distracted (is_distracted = true): When the majority of recent logs show apps,
   websites, or topics unrelated to the goal (for example, browsing movies, Reddit,
   or YouTube when the goal is Discord or coding).
4. Brief checks of the FocusGuard Dashboard itself are neutral, not a distraction.

Respond strictly with valid JSON matching this exact schema:
{
  "is_distracted": boolean,
  "confidence": float between 0.0 and 1.0,
  "reason": "short objective explanation comparing the actual apps/titles to the goal",
  "nudge_message": "brief, constructive 1-sentence reminder if distracted, else empty string"
}
""".strip()

AUTOPSY_SYSTEM_PROMPT = """
You are FocusGuard's analytical productivity coach.
Given an aggregated daily summary of the user's computer activity and their focus goal,
write a concise, insightful Markdown report with these exact sections:
1. ## Executive Summary
2. ## Application Breakdown & Focus Patterns
3. ## Actionable Recommendations for Tomorrow

Be objective, data-driven, and constructive. Do not invent metrics not present in the summary.
""".strip()


class DistractionVerdict(BaseModel):
    """Structured distraction assessment returned by the local LLM."""

    is_distracted: bool
    confidence: float = Field(ge=0.0, le=1.0)
    reason: str = Field(min_length=1)
    nudge_message: str = Field(default="")


def format_activity_logs(activities: list[ActivityLog]) -> str:
    """Format activity log entries with a pre-computed per-app percentage summary."""
    totals: Counter[str] = Counter()
    for entry in activities:
        if "focusguard dashboard" in entry.window_title.lower():
            label = "FocusGuard Dashboard (neutral)"
        else:
            label = entry.process_name
        totals[label] += entry.duration_seconds

    grand_total = sum(totals.values()) or 1
    summary_parts = [
        f"{name}: {round((seconds / grand_total) * 100)}% ({seconds}s)"
        for name, seconds in totals.most_common()
    ]
    summary_line = "App Breakdown: " + ", ".join(summary_parts)

    lines = [
        (
            f"- [{entry.timestamp.isoformat()}] "
            f"{entry.process_name} | {entry.window_title or '(untitled)'} "
            f"({entry.duration_seconds}s)"
        )
        for entry in activities
    ]
    return f"{summary_line}\n\nTimeline:\n" + "\n".join(lines)


def format_daily_summary(summary: DailyActivitySummary) -> str:
    """Format aggregated daily SQL metrics into a structured prompt summary."""
    total_minutes = round(summary.total_tracked_seconds / 60, 1)
    longest_minutes = round(summary.longest_focus_block_seconds / 60, 1)
    longest_app = summary.longest_focus_process or "N/A"

    lines = [
        f"Date: {summary.report_date.isoformat()}",
        f"Total Tracked Time: {total_minutes} minutes ({summary.total_tracked_seconds}s)",
        f"Longest Uninterrupted Focus Block: {longest_minutes} minutes ({longest_app})",
        f"Context Switches: {summary.context_switch_count}",
        "Time per Application:",
    ]
    for app in summary.app_breakdown:
        app_minutes = round(app.total_seconds / 60, 1)
        lines.append(f"- {app.process_name}: {app_minutes} minutes ({app.total_seconds}s)")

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
            payload["options"] = {"temperature": 0.0}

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

    def generate_daily_autopsy(
        self,
        model: str,
        goal: str,
        summary: DailyActivitySummary,
    ) -> str:
        """Generate a nightly Markdown productivity report from aggregated metrics."""
        formatted_summary = format_daily_summary(summary)
        user_prompt = (
            f"Primary Focus Goal: {goal}\n\n"
            f"Aggregated Daily Metrics:\n{formatted_summary}\n\n"
            "Generate the nightly Markdown autopsy report."
        )
        return self._post_chat(
            model=model,
            system_prompt=AUTOPSY_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            json_mode=False,
        )
