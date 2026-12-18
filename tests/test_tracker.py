"""Unit tests for the Windows active window tracker using mocks."""

from pathlib import Path
from types import SimpleNamespace

import psutil
import pytest

from focus_guard.db.repository import SQLiteActivityRepository
from focus_guard.tracker import windows


def test_get_active_window_success(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify active window snapshot is captured when Win32 APIs and psutil succeed."""
    mock_win32gui = SimpleNamespace(
        GetForegroundWindow=lambda: 12345,
        GetWindowText=lambda hwnd: "  pyproject.toml - Visual Studio Code  ",
    )
    mock_win32process = SimpleNamespace(
        GetWindowThreadProcessId=lambda hwnd: (1, 9999),
    )

    monkeypatch.setattr(windows, "_win32gui", mock_win32gui)
    monkeypatch.setattr(windows, "_win32process", mock_win32process)
    monkeypatch.setattr(
        windows.psutil,
        "Process",
        lambda pid: SimpleNamespace(name=lambda: "Code.exe"),
    )

    snapshot = windows.get_active_window()

    assert snapshot is not None
    assert snapshot.process_name == "Code.exe"
    assert snapshot.window_title == "pyproject.toml - Visual Studio Code"


def test_get_active_window_returns_none_without_foreground_hwnd(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify None is returned when no foreground window handle exists."""
    mock_win32gui = SimpleNamespace(GetForegroundWindow=lambda: 0, GetWindowText=lambda hwnd: "")
    mock_win32process = SimpleNamespace(GetWindowThreadProcessId=lambda hwnd: (0, 0))

    monkeypatch.setattr(windows, "_win32gui", mock_win32gui)
    monkeypatch.setattr(windows, "_win32process", mock_win32process)

    assert windows.get_active_window() is None


def test_get_active_window_handles_access_denied(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify psutil errors are handled gracefully without raising."""
    mock_win32gui = SimpleNamespace(
        GetForegroundWindow=lambda: 12345,
        GetWindowText=lambda hwnd: "Task Manager",
    )
    mock_win32process = SimpleNamespace(GetWindowThreadProcessId=lambda hwnd: (1, 4242))

    def raise_access_denied(pid: int) -> object:
        raise psutil.AccessDenied(pid=pid)

    monkeypatch.setattr(windows, "_win32gui", mock_win32gui)
    monkeypatch.setattr(windows, "_win32process", mock_win32process)
    monkeypatch.setattr(windows.psutil, "Process", raise_access_denied)

    assert windows.get_active_window() is None


def test_window_tracker_capture_once_persists_record(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify WindowTracker.capture_once persists captured snapshots to the repository."""
    mock_win32gui = SimpleNamespace(
        GetForegroundWindow=lambda: 987,
        GetWindowText=lambda hwnd: "PowerShell",
    )
    mock_win32process = SimpleNamespace(GetWindowThreadProcessId=lambda hwnd: (1, 555))

    monkeypatch.setattr(windows, "get_idle_seconds", lambda: 0.0)
    monkeypatch.setattr(windows, "_win32gui", mock_win32gui)
    monkeypatch.setattr(windows, "_win32process", mock_win32process)
    monkeypatch.setattr(
        windows.psutil,
        "Process",
        lambda pid: SimpleNamespace(name=lambda: "WindowsTerminal.exe"),
    )

    repo = SQLiteActivityRepository(tmp_path / "focus_guard.db")
    repo.initialize()
    tracker = windows.WindowTracker(repository=repo, interval_seconds=15)

    saved = tracker.capture_once()

    assert saved is not None
    assert saved.id == 1
    assert saved.process_name == "WindowsTerminal.exe"
    assert saved.duration_seconds == 15


def test_window_tracker_skips_when_idle(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify capture_once skips logging when user is idle past threshold."""
    monkeypatch.setattr(windows, "get_idle_seconds", lambda: 120.0)
    monkeypatch.setattr(
        windows,
        "get_active_window",
        lambda: (_ for _ in ()).throw(AssertionError("Should not inspect window while idle")),
    )

    repo = SQLiteActivityRepository(tmp_path / "focus_guard.db")
    repo.initialize()
    tracker = windows.WindowTracker(
        repository=repo,
        interval_seconds=15,
        idle_threshold_seconds=60,
    )

    assert tracker.capture_once() is None


def test_window_tracker_skips_ignored_process(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify privacy blocklist excludes matching processes case-insensitively."""
    monkeypatch.setattr(windows, "get_idle_seconds", lambda: 5.0)
    monkeypatch.setattr(
        windows,
        "get_active_window",
        lambda: windows.ActiveWindowSnapshot(
            process_name="KeePassXC.exe",
            window_title="Personal Vault",
            captured_at=windows.datetime.now(windows.UTC),
        ),
    )

    repo = SQLiteActivityRepository(tmp_path / "focus_guard.db")
    repo.initialize()
    tracker = windows.WindowTracker(
        repository=repo,
        interval_seconds=15,
        idle_threshold_seconds=60,
        ignored_processes=["keepassxc.exe"],
    )

    assert tracker.capture_once() is None
