"""Unit tests for the SQLite activity repository."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from focus_guard.db.models import ActivityLogCreate
from focus_guard.db.repository import SQLiteActivityRepository


def test_repository_initialize_and_log_activity(tmp_path: Path) -> None:
    """Verify database initialization and activity insertion."""
    db_path = tmp_path / "nested" / "focus_guard.db"
    repo = SQLiteActivityRepository(db_path)
    repo.initialize()

    assert db_path.exists()

    now = datetime(2026, 11, 29, 12, 0, 0, tzinfo=UTC)
    created = repo.log_activity(
        ActivityLogCreate(
            timestamp=now,
            process_name="Code.exe",
            window_title="repository.py - Visual Studio Code",
            duration_seconds=15,
        )
    )

    assert created.id >= 1
    assert created.process_name == "Code.exe"
    assert created.window_title == "repository.py - Visual Studio Code"
    assert created.duration_seconds == 15
    assert created.timestamp == now


def test_get_recent_activities_filters_and_orders(tmp_path: Path) -> None:
    """Verify get_recent_activities filters by timestamp and returns chronological order."""
    repo = SQLiteActivityRepository(tmp_path / "focus_guard.db")
    repo.initialize()

    base = datetime(2026, 11, 29, 12, 0, 0, tzinfo=UTC)
    repo.log_activity(
        ActivityLogCreate(
            timestamp=base - timedelta(minutes=30),
            process_name="chrome.exe",
            window_title="Old Tab",
            duration_seconds=15,
        )
    )
    repo.log_activity(
        ActivityLogCreate(
            timestamp=base + timedelta(minutes=5),
            process_name="Code.exe",
            window_title="main.py",
            duration_seconds=15,
        )
    )
    repo.log_activity(
        ActivityLogCreate(
            timestamp=base,
            process_name="WindowsTerminal.exe",
            window_title="PowerShell",
            duration_seconds=15,
        )
    )

    recent = repo.get_recent_activities(since=base)

    assert len(recent) == 2
    assert [item.process_name for item in recent] == ["WindowsTerminal.exe", "Code.exe"]
