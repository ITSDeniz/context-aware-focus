"""Unit tests for the SQLite activity repository."""

from datetime import UTC, date, datetime, timedelta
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


def test_get_daily_summary_empty_day(tmp_path: Path) -> None:
    """Verify get_daily_summary returns zeroed metrics when no logs exist."""
    repo = SQLiteActivityRepository(tmp_path / "focus_guard.db")
    repo.initialize()

    summary = repo.get_daily_summary(date(2026, 12, 3))

    assert summary.report_date == date(2026, 12, 3)
    assert summary.total_tracked_seconds == 0
    assert summary.app_breakdown == []
    assert summary.longest_focus_block_seconds == 0
    assert summary.longest_focus_process is None
    assert summary.context_switch_count == 0


def test_get_daily_summary_aggregates_apps_blocks_and_switches(tmp_path: Path) -> None:
    """Verify SQL aggregation computes per-app totals, longest block, and switches."""
    repo = SQLiteActivityRepository(tmp_path / "focus_guard.db")
    repo.initialize()

    target = date(2026, 12, 3)
    base = datetime(2026, 12, 3, 9, 0, 0, tzinfo=UTC)
    entries = [
        ("Code.exe", 15, 0),
        ("Code.exe", 15, 15),
        ("Code.exe", 15, 30),
        ("chrome.exe", 15, 45),
        ("chrome.exe", 15, 60),
        ("Code.exe", 15, 75),
        # Next day row should be excluded
        ("spotify.exe", 60, 86400),
    ]
    for process_name, duration, offset in entries:
        repo.log_activity(
            ActivityLogCreate(
                timestamp=base + timedelta(seconds=offset),
                process_name=process_name,
                window_title=process_name,
                duration_seconds=duration,
            )
        )

    summary = repo.get_daily_summary(target)

    assert summary.total_tracked_seconds == 90
    assert [(a.process_name, a.total_seconds) for a in summary.app_breakdown] == [
        ("Code.exe", 60),
        ("chrome.exe", 30),
    ]
    assert summary.longest_focus_block_seconds == 45
    assert summary.longest_focus_process == "Code.exe"
    assert summary.context_switch_count == 2
