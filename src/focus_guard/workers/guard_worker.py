"""Background worker that periodically checks for distraction and sends Windows toasts."""

import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import httpx
from pydantic import ValidationError

from focus_guard.config import Settings
from focus_guard.db.models import FocusCheckCreate
from focus_guard.db.repository import ActivityRepository
from focus_guard.llm.goal_matcher import match_goal
from focus_guard.llm.ollama_client import DistractionVerdict, OllamaClient

try:
    from winotify import Notification as _Notification
except ImportError:  # pragma: no cover - non-Windows environments (e.g., Linux CI)
    _Notification = None

logger = logging.getLogger(__name__)

GOAL_MATCH_THRESHOLD = 0.6


def send_toast_notification(title: str, message: str) -> bool:
    """Display a Windows Toast notification if winotify is available."""
    if _Notification is None:
        logger.warning("winotify is unavailable; skipping toast notification.")
        return False

    toast = _Notification(app_id="FocusGuard", title=title, msg=message)
    toast.show()
    return True


class FocusGuardWorker:
    """Evaluates recent user activity against the active goal using Ollama."""

    def __init__(
        self,
        settings: Settings,
        repository: ActivityRepository,
        llm_client: OllamaClient,
        notifier: Callable[[str, str], bool] = send_toast_notification,
    ) -> None:
        self._settings = settings
        self._repository = repository
        self._llm_client = llm_client
        self._notifier = notifier

    def run_once(self, now: datetime | None = None) -> DistractionVerdict | None:
        """Inspect recent logs, query Ollama, persist the verdict, and notify if distracted."""
        current_time = now.astimezone(UTC) if now is not None else datetime.now(UTC)
        since = current_time - timedelta(minutes=self._settings.lookback_minutes)

        goal_updated_raw = self._repository.get_state("goal_updated_at")
        if goal_updated_raw:
            try:
                goal_updated_at = datetime.fromisoformat(goal_updated_raw).astimezone(UTC)
                if goal_updated_at <= current_time:
                    since = max(since, goal_updated_at)
            except ValueError:
                logger.warning("Ignoring invalid goal_updated_at value: %r", goal_updated_raw)

        activities = self._repository.get_recent_activities(since=since)

        if not activities:
            logger.info(
                "No recent activity logs found since %s; skipping check.",
                since.isoformat(),
            )
            return None

        active_goal = self._repository.get_state("goal") or self._settings.goal
        match = match_goal(active_goal, activities)

        if match.total_seconds > 0 and match.ratio >= GOAL_MATCH_THRESHOLD:
            keywords = ", ".join(sorted(match.keywords))
            verdict = DistractionVerdict(
                reason=(
                    f"{round(match.ratio * 100)}% of recent time is in windows matching "
                    f"your goal ({keywords})."
                ),
                is_distracted=False,
                confidence=round(match.ratio, 2),
                nudge_message="",
            )
            logger.debug("Goal keyword match %.2f; skipping LLM call.", match.ratio)
        else:
            try:
                verdict = self._llm_client.check_distraction(
                    model=self._settings.ollama_guard_model,
                    goal=active_goal,
                    activities=activities,
                )
            except (httpx.HTTPError, ValidationError, ValueError) as exc:
                logger.error("Focus Guard LLM check failed: %s", exc)
                return None

        self._repository.log_focus_check(
            FocusCheckCreate(
                timestamp=current_time,
                goal=active_goal,
                is_distracted=verdict.is_distracted,
                confidence=verdict.confidence,
                reason=verdict.reason,
                nudge_message=verdict.nudge_message,
            )
        )

        if verdict.is_distracted:
            nudge = verdict.nudge_message.strip() or verdict.reason
            logger.info("Distraction detected (confidence=%.2f): %s", verdict.confidence, nudge)
            self._notifier("FocusGuard Alert", nudge)
        else:
            logger.debug("User is on track (confidence=%.2f).", verdict.confidence)

        return verdict
