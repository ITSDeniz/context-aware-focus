"""Windows foreground window and process tracker."""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime

import psutil

from focus_guard.db.models import ActivityLog, ActivityLogCreate
from focus_guard.db.repository import ActivityRepository

try:
    import win32gui as _win32gui
    import win32process as _win32process
except ImportError:  # pragma: no cover - non-Windows environments (e.g., Linux CI)
    _win32gui = None
    _win32process = None

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ActiveWindowSnapshot:
    """Point-in-time snapshot of the user's active foreground window."""

    process_name: str
    window_title: str
    captured_at: datetime


def get_active_window() -> ActiveWindowSnapshot | None:
    """Capture the current Windows foreground process name and window title.

    Returns None when no foreground window is active, the process cannot be
    inspected, or pywin32 is unavailable on the current platform.
    """
    if _win32gui is None or _win32process is None:
        logger.warning("pywin32 is unavailable; cannot capture Windows foreground window.")
        return None

    hwnd = _win32gui.GetForegroundWindow()
    if not hwnd:
        return None

    window_title = str(_win32gui.GetWindowText(hwnd) or "").strip()
    _, pid = _win32process.GetWindowThreadProcessId(hwnd)
    if pid <= 0:
        return None

    try:
        process_name = psutil.Process(pid).name()
    except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
        logger.debug("Unable to resolve process name for PID %s.", pid)
        return None

    return ActiveWindowSnapshot(
        process_name=process_name,
        window_title=window_title,
        captured_at=datetime.now(UTC),
    )


class WindowTracker:
    """Polls the active window and persists snapshots via an ActivityRepository."""

    def __init__(self, repository: ActivityRepository, interval_seconds: int = 15) -> None:
        self._repository = repository
        self._interval_seconds = interval_seconds

    def capture_once(self) -> ActivityLog | None:
        """Capture the current active window and save it if available."""
        snapshot = get_active_window()
        if snapshot is None:
            return None

        entry = ActivityLogCreate(
            timestamp=snapshot.captured_at,
            process_name=snapshot.process_name,
            window_title=snapshot.window_title,
            duration_seconds=self._interval_seconds,
        )
        return self._repository.log_activity(entry)
