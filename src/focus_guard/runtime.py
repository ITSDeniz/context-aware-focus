"""Thread-safe runtime controller managing the background scheduler and live state."""

import logging
import threading
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from pydantic import BaseModel

from focus_guard.config import Settings
from focus_guard.db.repository import ActivityRepository
from focus_guard.llm.ollama_client import DistractionVerdict
from focus_guard.tracker.windows import WindowTracker
from focus_guard.workers.autopsy_worker import DailyAutopsyWorker
from focus_guard.workers.guard_worker import FocusGuardWorker

logger = logging.getLogger(__name__)


class RuntimeStatus(BaseModel):
    """Snapshot of the live FocusGuard runtime state."""

    is_running: bool
    is_paused: bool
    goal: str
    guard_model: str
    autopsy_model: str
    tracker_interval_seconds: int
    guard_interval_minutes: int
    autopsy_time: str


class FocusGuardRuntime:
    """Coordinates BackgroundScheduler jobs and shared runtime state for API and Tray."""

    def __init__(
        self,
        settings: Settings,
        repository: ActivityRepository,
        tracker: WindowTracker,
        guard_worker: FocusGuardWorker,
        autopsy_worker: DailyAutopsyWorker,
    ) -> None:
        self._settings = settings
        self._repository = repository
        self._tracker = tracker
        self._guard_worker = guard_worker
        self._autopsy_worker = autopsy_worker
        self._lock = threading.RLock()
        self._scheduler = BackgroundScheduler()
        self._is_running = False
        self._pause_listeners: list[Callable[[bool], None]] = []

        self._repository.initialize()
        self._is_paused = self._repository.get_state("is_paused") == "true"

    def add_pause_listener(self, listener: Callable[[bool], None]) -> None:
        """Register a callback invoked with `is_paused` whenever tracking state changes."""
        with self._lock:
            self._pause_listeners.append(listener)

    def _notify_pause_listeners(self, is_paused: bool) -> None:
        with self._lock:
            listeners = list(self._pause_listeners)
        for listener in listeners:
            try:
                listener(is_paused)
            except Exception:
                logger.exception("Error in pause state listener.")

    @property
    def settings(self) -> Settings:
        """Return application settings."""
        return self._settings

    @property
    def repository(self) -> ActivityRepository:
        """Return the activity repository."""
        return self._repository

    def get_goal(self) -> str:
        """Return the active focus goal (persisted override or .env default)."""
        with self._lock:
            return self._repository.get_state("goal") or self._settings.goal

    def set_goal(self, goal: str, updated_at: datetime | None = None) -> str:
        """Persist a new active focus goal and record when it took effect."""
        cleaned = goal.strip()
        if not cleaned:
            raise ValueError("Focus goal cannot be empty.")
        timestamp = (updated_at or datetime.now(UTC)).astimezone(UTC).isoformat()
        with self._lock:
            self._repository.set_state("goal", cleaned)
            self._repository.set_state("goal_updated_at", timestamp)
            logger.info("Updated active focus goal to: %s", cleaned)
            return cleaned

    def reset_goal_to_default(self, updated_at: datetime | None = None) -> str:
        """Reset the active focus goal back to the configured .env default."""
        return self.set_goal(self._settings.goal, updated_at=updated_at)

    def start(self) -> None:
        """Register jobs and start the background scheduler."""
        with self._lock:
            if self._is_running:
                return

            self._scheduler = BackgroundScheduler()
            self._scheduler.add_job(
                self._tracker.capture_once,
                trigger=IntervalTrigger(seconds=self._settings.tracker_interval_seconds),
                id="window_tracker",
                name="Active Window Tracker",
                max_instances=1,
            )
            self._scheduler.add_job(
                self._guard_worker.run_once,
                trigger=IntervalTrigger(minutes=self._settings.guard_interval_minutes),
                id="focus_guard",
                name="Focus Guard Worker",
                max_instances=1,
            )
            self._scheduler.add_job(
                self._autopsy_worker.run_once,
                trigger=CronTrigger(
                    hour=self._settings.autopsy_hour,
                    minute=self._settings.autopsy_minute,
                ),
                id="daily_autopsy",
                name="Daily Autopsy Worker",
                max_instances=1,
            )
            self._scheduler.start()
            self._is_running = True

            if self._is_paused:
                self._pause_tracking_jobs()

            logger.info("FocusGuardRuntime started (paused=%s).", self._is_paused)

    def stop(self) -> None:
        """Shut down the background scheduler cleanly."""
        with self._lock:
            if not self._is_running:
                return
            self._scheduler.shutdown(wait=False)
            self._is_running = False
            logger.info("FocusGuardRuntime stopped.")

    def pause(self) -> None:
        """Pause active window tracking and distraction checks."""
        with self._lock:
            self._is_paused = True
            self._repository.set_state("is_paused", "true")
            if self._is_running:
                self._pause_tracking_jobs()
            logger.info("FocusGuard tracking paused.")
        self._notify_pause_listeners(True)

    def resume(self) -> None:
        """Resume active window tracking and distraction checks."""
        with self._lock:
            self._is_paused = False
            self._repository.set_state("is_paused", "false")
            if self._is_running:
                self._resume_tracking_jobs()
            logger.info("FocusGuard tracking resumed.")
        self._notify_pause_listeners(False)

    def _pause_tracking_jobs(self) -> None:
        for job_id in ("window_tracker", "focus_guard"):
            if self._scheduler.get_job(job_id) is not None:
                self._scheduler.pause_job(job_id)

    def _resume_tracking_jobs(self) -> None:
        for job_id in ("window_tracker", "focus_guard"):
            if self._scheduler.get_job(job_id) is not None:
                self._scheduler.resume_job(job_id)

    def trigger_guard_now(self) -> DistractionVerdict | None:
        """Run a single Focus Guard check on demand."""
        return self._guard_worker.run_once()

    def trigger_autopsy_now(self, target_date: date | None = None) -> Path | None:
        """Generate a Daily Autopsy report on demand."""
        return self._autopsy_worker.run_once(target_date=target_date)

    def get_status(self) -> RuntimeStatus:
        """Return the current runtime status snapshot."""
        with self._lock:
            return RuntimeStatus(
                is_running=self._is_running,
                is_paused=self._is_paused,
                goal=self.get_goal(),
                guard_model=self._settings.ollama_guard_model,
                autopsy_model=self._settings.ollama_autopsy_model,
                tracker_interval_seconds=self._settings.tracker_interval_seconds,
                guard_interval_minutes=self._settings.guard_interval_minutes,
                autopsy_time=f"{self._settings.autopsy_hour:02d}:{self._settings.autopsy_minute:02d}",
            )
