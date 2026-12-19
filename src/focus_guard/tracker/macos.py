"""macOS foreground window, idle time, and screen-lock tracker backend using PyObjC."""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

from focus_guard.tracker.base import ActiveWindowSnapshot, WindowBackend

try:
    import AppKit as _AppKit
except ImportError:  # pragma: no cover - non-macOS environments
    _AppKit = None

try:
    import Quartz as _Quartz
except ImportError:  # pragma: no cover - non-macOS environments
    _Quartz = None

try:
    import ApplicationServices as _ApplicationServices
except ImportError:  # pragma: no cover - non-macOS environments
    _ApplicationServices = None

logger = logging.getLogger(__name__)

_LOCKED_APPS = frozenset({"loginwindow", "screensaverengine"})
_accessibility_hint_logged = False
_APP_NAP_USER_INITIATED_ALLOWING_IDLE_SLEEP = 0x00FFFFFF


@contextmanager
def prevent_app_nap() -> Iterator[None]:
    """Disable macOS App Nap timer throttling while still allowing idle system sleep."""
    if _AppKit is None:
        yield
        return

    process_info_cls = getattr(_AppKit, "NSProcessInfo", None)
    if process_info_cls is None:
        yield
        return

    process_info = process_info_cls.processInfo()
    options = getattr(
        _AppKit,
        "NSActivityUserInitiatedAllowingIdleSystemSleep",
        _APP_NAP_USER_INITIATED_ALLOWING_IDLE_SLEEP,
    )
    activity = process_info.beginActivityWithOptions_reason_(
        options,
        "FocusGuard periodic active window tracking",
    )
    try:
        yield
    finally:
        process_info.endActivity_(activity)


def is_screen_locked() -> bool:
    """Return True when the macOS user session screen is currently locked."""
    if _Quartz is None:
        return False

    copy_dict = getattr(_Quartz, "CGSessionCopyCurrentDictionary", None)
    if copy_dict is None:
        return False

    session = copy_dict()
    if not session:
        return False
    return bool(session.get("CGSSessionScreenIsLocked", False))


def get_idle_seconds() -> float | None:
    """Return seconds since the last keyboard, mouse, or trackpad input on macOS."""
    if _Quartz is None:
        return None

    elapsed = _Quartz.CGEventSourceSecondsSinceLastEventType(
        _Quartz.kCGEventSourceStateCombinedSessionState,
        _Quartz.kCGAnyInputEventType,
    )
    return max(0.0, float(elapsed))


def _get_ax_window_title(pid: int) -> str | None:
    """Read the focused window title via macOS Accessibility (AXUIElement) API."""
    if _ApplicationServices is None:
        return None

    app_ref = _ApplicationServices.AXUIElementCreateApplication(pid)
    if app_ref is None:
        return None

    err, focused_window = _ApplicationServices.AXUIElementCopyAttributeValue(
        app_ref,
        "AXFocusedWindow",
        None,
    )
    if err != 0 or focused_window is None:
        return None

    err, title = _ApplicationServices.AXUIElementCopyAttributeValue(
        focused_window,
        "AXTitle",
        None,
    )
    if err != 0 or not title:
        return None
    return str(title).strip() or None


def _get_quartz_window_title(pid: int) -> str | None:
    """Fallback window title lookup using Quartz CGWindowListCopyWindowInfo."""
    if _Quartz is None:
        return None

    options = _Quartz.kCGWindowListOptionOnScreenOnly | _Quartz.kCGWindowListExcludeDesktopElements
    windows: Any = _Quartz.CGWindowListCopyWindowInfo(options, _Quartz.kCGNullWindowID)
    if not windows:
        return None

    for window in windows:
        if int(window.get("kCGWindowOwnerPID", -1)) != pid:
            continue
        if int(window.get("kCGWindowLayer", -1)) != 0:
            continue
        title = str(window.get("kCGWindowName") or "").strip()
        if title:
            return title
    return None


def get_active_window() -> ActiveWindowSnapshot | None:
    """Capture the current macOS frontmost application name and window title.

    Returns None when the screen is locked, no frontmost app is available,
    or PyObjC AppKit is unavailable on the current platform.
    """
    global _accessibility_hint_logged

    if _AppKit is None:
        logger.warning("PyObjC AppKit is unavailable; cannot capture macOS foreground window.")
        return None

    if is_screen_locked():
        logger.debug("macOS screen is locked; skipping capture.")
        return None

    workspace = _AppKit.NSWorkspace.sharedWorkspace()
    frontmost = workspace.frontmostApplication() if workspace is not None else None
    if frontmost is None:
        return None

    process_name = str(frontmost.localizedName() or "").strip()
    if not process_name or process_name.lower() in _LOCKED_APPS:
        return None

    pid = int(frontmost.processIdentifier())
    window_title = ""
    if pid > 0:
        window_title = _get_ax_window_title(pid) or _get_quartz_window_title(pid) or ""

    if not window_title and not _accessibility_hint_logged:
        _accessibility_hint_logged = True
        logger.info(
            "macOS window title unavailable; grant Accessibility access in "
            "System Settings -> Privacy & Security -> Accessibility for full window titles."
        )

    return ActiveWindowSnapshot(
        process_name=process_name,
        window_title=window_title,
        captured_at=datetime.now(UTC),
    )


class MacOSWindowBackend(WindowBackend):
    """macOS implementation of WindowBackend using PyObjC frameworks."""

    def get_active_window(self) -> ActiveWindowSnapshot | None:
        return get_active_window()

    def get_idle_seconds(self) -> float | None:
        return get_idle_seconds()
