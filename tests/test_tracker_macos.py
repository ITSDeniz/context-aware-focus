"""Unit tests for the macOS window tracker backend and platform factory."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from focus_guard.db.repository import SQLiteActivityRepository
from focus_guard.tracker import (
    MacOSWindowBackend,
    NullWindowBackend,
    WindowsWindowBackend,
    WindowTracker,
    create_window_backend,
    normalize_process_name,
)
from focus_guard.tracker import macos as macos_tracker


def test_create_window_backend_selects_platform() -> None:
    """Verify create_window_backend returns the right backend for each OS."""
    assert isinstance(create_window_backend("win32"), WindowsWindowBackend)
    assert isinstance(create_window_backend("darwin"), MacOSWindowBackend)
    assert isinstance(create_window_backend("linux"), NullWindowBackend)


def test_normalize_process_name_strips_exe_and_lowercases() -> None:
    """Verify Windows .exe blocklist entries match macOS app names."""
    assert normalize_process_name("1password.exe") == "1password"
    assert normalize_process_name("  1Password  ") == "1password"


def test_macos_get_idle_seconds(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify macOS idle seconds uses Quartz CGEventSourceSecondsSinceLastEventType."""
    mock_quartz = SimpleNamespace(
        kCGEventSourceStateCombinedSessionState=0,
        kCGAnyInputEventType=0xFFFFFFFF,
        CGEventSourceSecondsSinceLastEventType=lambda state, event: 42.5,
    )
    monkeypatch.setattr(macos_tracker, "_Quartz", mock_quartz)

    assert macos_tracker.get_idle_seconds() == 42.5


def test_macos_get_active_window_with_ax_title(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify active app and AXUIElement focused window title are captured."""
    frontmost = SimpleNamespace(
        localizedName=lambda: "Google Chrome",
        processIdentifier=lambda: 777,
    )
    mock_appkit = SimpleNamespace(
        NSWorkspace=SimpleNamespace(
            sharedWorkspace=lambda: SimpleNamespace(frontmostApplication=lambda: frontmost)
        )
    )
    mock_quartz = SimpleNamespace(
        CGSessionCopyCurrentDictionary=lambda: {"CGSSessionScreenIsLocked": False},
    )

    def copy_attr(element: object, attr: str, _unused: object) -> tuple[int, object]:
        if attr == "AXFocusedWindow":
            return (0, "window-ref")
        if attr == "AXTitle":
            return (0, "FocusGuard PR #14 - GitHub")
        return (-1, None)

    mock_ax = SimpleNamespace(
        AXUIElementCreateApplication=lambda pid: f"app-{pid}",
        AXUIElementCopyAttributeValue=copy_attr,
    )

    monkeypatch.setattr(macos_tracker, "_AppKit", mock_appkit)
    monkeypatch.setattr(macos_tracker, "_Quartz", mock_quartz)
    monkeypatch.setattr(macos_tracker, "_ApplicationServices", mock_ax)

    snapshot = macos_tracker.get_active_window()

    assert snapshot is not None
    assert snapshot.process_name == "Google Chrome"
    assert snapshot.window_title == "FocusGuard PR #14 - GitHub"


def test_macos_get_active_window_falls_back_to_quartz_title(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify Quartz window list is used when AXUIElement returns no title."""
    frontmost = SimpleNamespace(
        localizedName=lambda: "Discord",
        processIdentifier=lambda: 888,
    )
    mock_appkit = SimpleNamespace(
        NSWorkspace=SimpleNamespace(
            sharedWorkspace=lambda: SimpleNamespace(frontmostApplication=lambda: frontmost)
        )
    )
    mock_quartz = SimpleNamespace(
        CGSessionCopyCurrentDictionary=lambda: {"CGSSessionScreenIsLocked": False},
        kCGWindowListOptionOnScreenOnly=1,
        kCGWindowListExcludeDesktopElements=16,
        kCGNullWindowID=0,
        CGWindowListCopyWindowInfo=lambda opts, wid: [
            {"kCGWindowOwnerPID": 888, "kCGWindowLayer": 0, "kCGWindowName": "Friends - Discord"}
        ],
    )

    monkeypatch.setattr(macos_tracker, "_AppKit", mock_appkit)
    monkeypatch.setattr(macos_tracker, "_Quartz", mock_quartz)
    monkeypatch.setattr(macos_tracker, "_ApplicationServices", None)

    snapshot = macos_tracker.get_active_window()

    assert snapshot is not None
    assert snapshot.process_name == "Discord"
    assert snapshot.window_title == "Friends - Discord"


def test_macos_get_active_window_skips_locked_screen(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify locked macOS sessions return None instead of logging focus time."""
    mock_appkit = SimpleNamespace(NSWorkspace=SimpleNamespace(sharedWorkspace=lambda: None))
    mock_quartz = SimpleNamespace(
        CGSessionCopyCurrentDictionary=lambda: {"CGSSessionScreenIsLocked": True},
    )

    monkeypatch.setattr(macos_tracker, "_AppKit", mock_appkit)
    monkeypatch.setattr(macos_tracker, "_Quartz", mock_quartz)

    assert macos_tracker.get_active_window() is None


def test_macos_tracker_blocks_password_manager_without_exe(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify Windows-style blocklist entries ('1password.exe') also block macOS '1Password'."""
    frontmost = SimpleNamespace(
        localizedName=lambda: "1Password",
        processIdentifier=lambda: 321,
    )
    mock_appkit = SimpleNamespace(
        NSWorkspace=SimpleNamespace(
            sharedWorkspace=lambda: SimpleNamespace(frontmostApplication=lambda: frontmost)
        )
    )
    mock_quartz = SimpleNamespace(
        CGSessionCopyCurrentDictionary=lambda: {"CGSSessionScreenIsLocked": False},
        kCGEventSourceStateCombinedSessionState=0,
        kCGAnyInputEventType=0xFFFFFFFF,
        CGEventSourceSecondsSinceLastEventType=lambda state, event: 2.0,
        kCGWindowListOptionOnScreenOnly=1,
        kCGWindowListExcludeDesktopElements=16,
        kCGNullWindowID=0,
        CGWindowListCopyWindowInfo=lambda opts, wid: [],
    )

    monkeypatch.setattr(macos_tracker, "_AppKit", mock_appkit)
    monkeypatch.setattr(macos_tracker, "_Quartz", mock_quartz)
    monkeypatch.setattr(macos_tracker, "_ApplicationServices", None)
    monkeypatch.setattr(macos_tracker, "_accessibility_hint_logged", False)

    repo = SQLiteActivityRepository(tmp_path / "focus_guard.db")
    repo.initialize()
    tracker = WindowTracker(
        repository=repo,
        interval_seconds=15,
        idle_threshold_seconds=300,
        ignored_processes=["1password.exe"],
        backend=MacOSWindowBackend(),
    )

    assert tracker.capture_once() is None


def test_prevent_app_nap_begins_and_ends_activity(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify prevent_app_nap acquires and releases an NSProcessInfo activity token."""
    ended: list[object] = []

    class FakeProcessInfo:
        def beginActivityWithOptions_reason_(self, options: int, reason: str) -> str:
            assert options == 0x00FFFFFF
            assert "FocusGuard" in reason
            return "activity-token"

        def endActivity_(self, token: object) -> None:
            ended.append(token)

    mock_appkit = SimpleNamespace(
        NSActivityUserInitiatedAllowingIdleSystemSleep=0x00FFFFFF,
        NSProcessInfo=SimpleNamespace(processInfo=lambda: FakeProcessInfo()),
    )
    monkeypatch.setattr(macos_tracker, "_AppKit", mock_appkit)

    with macos_tracker.prevent_app_nap():
        assert ended == []

    assert ended == ["activity-token"]
