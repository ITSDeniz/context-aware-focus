"""Windows foreground window, idle time, and process tracker backend."""

import ctypes
import logging
from collections.abc import Sequence
from datetime import UTC, datetime

import psutil

from focus_guard.db.repository import ActivityRepository
from focus_guard.tracker.base import ActiveWindowSnapshot, WindowBackend
from focus_guard.tracker.base import WindowTracker as BaseWindowTracker

try:
    import win32gui as _win32gui
    import win32process as _win32process
except ImportError:  # pragma: no cover - non-Windows environments (e.g., Linux CI)
    _win32gui = None
    _win32process = None

logger = logging.getLogger(__name__)


class _LastInputInfo(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]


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


class WindowsWindowBackend(WindowBackend):
    """Windows implementation of WindowBackend using Win32 APIs and psutil."""

    def get_active_window(self) -> ActiveWindowSnapshot | None:
        return get_active_window()

    def get_idle_seconds(self) -> float | None:
        return get_idle_seconds()


class WindowTracker(BaseWindowTracker):
    """Windows-default WindowTracker preserving backwards-compatible construction."""

    def __init__(
        self,
        repository: ActivityRepository,
        interval_seconds: int = 15,
        idle_threshold_seconds: int = 300,
        ignored_processes: Sequence[str] = (),
        backend: WindowBackend | None = None,
    ) -> None:
        super().__init__(
            repository=repository,
            interval_seconds=interval_seconds,
            idle_threshold_seconds=idle_threshold_seconds,
            ignored_processes=ignored_processes,
            backend=backend if backend is not None else WindowsWindowBackend(),
        )
