"""Cross-platform active window tracking abstractions and WindowTracker."""

import logging
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from focus_guard.db.models import ActivityLog, ActivityLogCreate
from focus_guard.db.repository import ActivityRepository

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ActiveWindowSnapshot:
    """Point-in-time snapshot of the user's active foreground window."""

    process_name: str
    window_title: str
    captured_at: datetime


class WindowBackend(ABC):
    """Abstract OS backend for capturing active window metadata and idle duration."""

    @abstractmethod
    def get_active_window(self) -> ActiveWindowSnapshot | None:
        """Capture the current foreground application name and window title."""

    @abstractmethod
    def get_idle_seconds(self) -> float | None:
        """Return seconds since the last user input event, or None if unavailable."""


class NullWindowBackend(WindowBackend):
    """Fallback no-op backend for unsupported platforms (e.g., headless Linux)."""

    def get_active_window(self) -> ActiveWindowSnapshot | None:
        return None

    def get_idle_seconds(self) -> float | None:
        return None


def normalize_process_name(name: str) -> str:
    """Normalize a process name for cross-platform blocklist comparison."""
    return name.strip().lower().removesuffix(".exe")


class WindowTracker:
    """Polls the active window via a platform backend and persists snapshots."""

    def __init__(
        self,
        repository: ActivityRepository,
        interval_seconds: int = 15,
        idle_threshold_seconds: int = 300,
        ignored_processes: Sequence[str] = (),
        backend: WindowBackend | None = None,
    ) -> None:
        self._repository = repository
        self._interval_seconds = interval_seconds
        self._idle_threshold_seconds = idle_threshold_seconds
        self._ignored_processes = {
            normalize_process_name(name) for name in ignored_processes if name.strip()
        }
        self._backend = backend if backend is not None else NullWindowBackend()

    def capture_once(self) -> ActivityLog | None:
        """Capture the current active window if user is active and app is not ignored."""
        if self._idle_threshold_seconds > 0:
            idle_seconds = self._backend.get_idle_seconds()
            if idle_seconds is not None and idle_seconds >= self._idle_threshold_seconds:
                logger.debug("User idle for %.1fs; skipping capture.", idle_seconds)
                return None

        snapshot = self._backend.get_active_window()
        if snapshot is None:
            return None

        if normalize_process_name(snapshot.process_name) in self._ignored_processes:
            logger.debug("Process %s is in privacy blocklist; skipping.", snapshot.process_name)
            return None

        entry = ActivityLogCreate(
            timestamp=snapshot.captured_at,
            process_name=snapshot.process_name,
            window_title=snapshot.window_title,
            duration_seconds=self._interval_seconds,
        )
        return self._repository.log_activity(entry)
