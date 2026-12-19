"""Local Ollama REST API client with Pydantic-validated structured outputs."""

from collections import Counter

import httpx
from pydantic import BaseModel, Field

from focus_guard.db.models import ActivityLog, DailyActivitySummary
from focus_guard.llm.goal_matcher import is_dashboard_entry, match_goal

GUARD_SYSTEM_PROMPT = """
You are FocusGuard, a neutral assistant that checks whether a user's recent computer
activity matches the goal THEY chose. You have no opinion about which apps are good
or bad: any app or website is acceptable if the goal mentions or implies it.

How to decide:
1. Read the Current Focus Goal literally.
2. Look at the App Breakdown and window titles.
3. If most tracked time is on what the goal describes, the user is focused.
4. If most tracked time is on things the goal does not mention or imply, the user
   is distracted.
5. FocusGuard Dashboard time is neutral and must be ignored.

Write the "reason" FIRST, then decide. Respond with valid JSON in exactly this order:
{
  "reason": "one sentence comparing the main apps/titles to the goal",
  "is_distracted": boolean,
  "confidence": float between 0.0 and 1.0,
  "nudge_message": "one constructive sentence if distracted, else empty string"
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

    reason: str = Field(min_length=1)
    is_distracted: bool
    confidence: float = Field(ge=0.0, le=1.0)
    nudge_message: str = Field(default="")


def format_activity_logs(activities: list[ActivityLog]) -> str:
    """Format activity log entries with a pre-computed per-app percentage summary."""
    totals: Counter[str] = Counter()
    for entry in activities:
        if is_dashboard_entry(entry):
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
        match = match_goal(goal, activities)
        keywords = ", ".join(sorted(match.keywords)) or "none"
        user_prompt = (
            f"Current Focus Goal: {goal}\n"
            f"Goal keywords: {keywords}\n"
            f"Time in windows mentioning a goal keyword: {round(match.ratio * 100)}%\n\n"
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
