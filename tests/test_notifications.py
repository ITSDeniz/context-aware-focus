"""Unit tests for cross-platform Windows and macOS notifications."""

import subprocess
from unittest.mock import MagicMock

import pytest

from focus_guard import notifications


def test_send_notification_windows_uses_winotify(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify Windows notifications invoke winotify Notification.show()."""
    mock_instance = MagicMock()
    mock_cls = MagicMock(return_value=mock_instance)
    monkeypatch.setattr(notifications, "_Notification", mock_cls)

    sent = notifications.send_notification("FocusGuard Alert", "Stay focused!", platform="win32")

    assert sent is True
    mock_cls.assert_called_once_with(
        app_id="FocusGuard",
        title="FocusGuard Alert",
        msg="Stay focused!",
    )
    mock_instance.show.assert_called_once()


def test_send_notification_macos_uses_parameterized_osascript(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify macOS notifications pass title and message safely via argv."""
    mock_run = MagicMock()
    monkeypatch.setattr(notifications.subprocess, "run", mock_run)

    message = 'Back to "Python" — close YouTube!'
    sent = notifications.send_notification("FocusGuard Alert", message, platform="darwin")

    assert sent is True
    mock_run.assert_called_once()
    args, kwargs = mock_run.call_args
    assert args[0] == ["osascript", "-", "FocusGuard Alert", message]
    assert kwargs["check"] is True
    assert kwargs["text"] is True
    assert "display notification" in kwargs["input"]


def test_send_notification_macos_handles_subprocess_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify osascript failures return False without crashing."""

    def raise_error(*args: object, **kwargs: object) -> None:
        raise subprocess.CalledProcessError(returncode=1, cmd="osascript")

    monkeypatch.setattr(notifications.subprocess, "run", raise_error)

    assert notifications.send_notification("Alert", "Message", platform="darwin") is False


def test_send_notification_unsupported_platform_returns_false() -> None:
    """Verify unsupported platforms safely return False."""
    assert notifications.send_notification("Alert", "Message", platform="linux") is False
