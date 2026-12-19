"""Active window tracking abstractions and OS backend factory."""

import sys

from focus_guard.tracker.base import (
    ActiveWindowSnapshot,
    NullWindowBackend,
    WindowBackend,
    WindowTracker,
    normalize_process_name,
)
from focus_guard.tracker.macos import MacOSWindowBackend
from focus_guard.tracker.windows import WindowsWindowBackend


def create_window_backend(platform: str | None = None) -> WindowBackend:
    """Return the appropriate active window backend for the given platform."""
    target = platform if platform is not None else sys.platform
    if target == "win32":
        return WindowsWindowBackend()
    if target == "darwin":
        return MacOSWindowBackend()
    return NullWindowBackend()


__all__ = [
    "ActiveWindowSnapshot",
    "MacOSWindowBackend",
    "NullWindowBackend",
    "WindowBackend",
    "WindowTracker",
    "WindowsWindowBackend",
    "create_window_backend",
    "normalize_process_name",
]
