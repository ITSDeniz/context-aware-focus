"""Windows foreground window, idle time, and process tracker."""

import ctypes
import logging
from collections.abc import Sequence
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


class _LastInputInfo(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]


@dataclass(frozen=True, slots=True)
class ActiveWindowSnapshot:
    """Point-in-time snapshot of the user's active foreground window."""

    process_name: str
    window_title: str
    captured_at: datetime


def get_idle_seconds() -> float | None:
    """Return seconds since the last keyboard or mouse input on Windows."""
    windll = getattr(ctypes, "windll", None)
    if windll is None:
        return None

    info = _LastInputInfo()
    info.cbSize = ctypes.sizeof(_LastInputInfo)
    if not windll.user32.GetLastInputInfo(ctypes.byref(info)):
        return None

    tick_count = int(windll.kernel32.GetTickCount())
    elapsed_ms = (tick_count - int(info.dwTime)) & 0xFFFFFFFF
    return elapsed_ms / 1000.0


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

    def __init__(
        self,
        repository: ActivityRepository,
        interval_seconds: int = 15,
        idle_threshold_seconds: int = 300,
        ignored_processes: Sequence[str] = (),
    ) -> None:
        self._repository = repository
        self._interval_seconds = interval_seconds
        self._idle_threshold_seconds = idle_threshold_seconds
        self._ignored_processes = {name.strip().lower() for name in ignored_processes if name}

    def capture_once(self) -> ActivityLog | None:
        """Capture the current active window if user is active and app is not ignored."""
        if self._idle_threshold_seconds > 0:
            idle_seconds = get_idle_seconds()
            if idle_seconds is not None and idle_seconds >= self._idle_threshold_seconds:
                logger.debug("User idle for %.1fs; skipping capture.", idle_seconds)
                return None

        snapshot = get_active_window()
        if snapshot is None:
            return None

        if snapshot.process_name.lower() in self._ignored_processes:
            logger.debug("Process %s is in privacy blocklist; skipping.", snapshot.process_name)
            return None

        entry = ActivityLogCreate(
            timestamp=snapshot.captured_at,
            process_name=snapshot.process_name,
            window_title=snapshot.window_title,
            duration_seconds=self._interval_seconds,
        )
        return self._repository.log_activity(entry)
