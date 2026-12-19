"""Cross-platform native desktop notifications for Windows and macOS."""

import logging
import subprocess
import sys

try:
    from winotify import Notification as _Notification
except ImportError:  # pragma: no cover - non-Windows environments
    _Notification = None

logger = logging.getLogger(__name__)

_MACOS_NOTIFY_SCRIPT = (
    "on run argv\n    display notification (item 2 of argv) with title (item 1 of argv)\nend run\n"
)


def send_windows_notification(title: str, message: str) -> bool:
    """Display a Windows Toast notification using winotify."""
    if _Notification is None:
        logger.warning("winotify is unavailable; skipping Windows notification.")
        return False

    toast = _Notification(app_id="FocusGuard", title=title, msg=message)
    toast.show()
    return True


def send_macos_notification(title: str, message: str) -> bool:
    """Display a native macOS Notification Center banner via parameterized osascript."""
    try:
        subprocess.run(
            ["osascript", "-", title, message],
            input=_MACOS_NOTIFY_SCRIPT,
            text=True,
            capture_output=True,
            timeout=5,
            check=True,
        )
    except (FileNotFoundError, subprocess.SubprocessError) as exc:
        logger.warning("macOS notification failed: %s", exc)
        return False
    return True


def send_notification(title: str, message: str, platform: str | None = None) -> bool:
    """Send a native desktop notification for the active operating system."""
    target = platform if platform is not None else sys.platform
    if target == "win32":
        return send_windows_notification(title, message)
    if target == "darwin":
        return send_macos_notification(title, message)

    logger.debug("Desktop notifications are not supported on platform %r.", target)
    return False
