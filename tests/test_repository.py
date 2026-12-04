"""Unit tests for the SQLite activity repository."""

from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path

from focus_guard.db.models import ActivityLogCreate, FocusCheckCreate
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


def test_log_and_get_recent_focus_checks(tmp_path: Path) -> None:
    """Verify Focus Guard verdicts are persisted and returned newest first."""
    repo = SQLiteActivityRepository(tmp_path / "focus_guard.db")
    repo.initialize()

    base = datetime(2026, 12, 3, 10, 0, 0, tzinfo=UTC)
    repo.log_focus_check(
        FocusCheckCreate(
            timestamp=base,
            goal="Write tests",
            is_distracted=False,
            confidence=0.9,
            reason="Editing test files.",
            nudge_message="",
        )
    )
    repo.log_focus_check(
        FocusCheckCreate(
            timestamp=base + timedelta(minutes=5),
            goal="Write tests",
            is_distracted=True,
            confidence=0.85,
            reason="Watching YouTube.",
            nudge_message="Return to pytest.",
        )
    )

    checks = repo.get_recent_focus_checks(limit=10)

    assert len(checks) == 2
    assert checks[0].is_distracted is True
    assert checks[0].nudge_message == "Return to pytest."
    assert checks[1].is_distracted is False


def test_app_state_set_and_get(tmp_path: Path) -> None:
    """Verify key-value runtime state persists and updates cleanly."""
    repo = SQLiteActivityRepository(tmp_path / "focus_guard.db")
    repo.initialize()

    assert repo.get_state("goal") is None
    repo.set_state("goal", "Ship Phase 6")
    assert repo.get_state("goal") == "Ship Phase 6"

    repo.set_state("goal", "Ship Phase 7")
    assert repo.get_state("goal") == "Ship Phase 7"


def test_get_daily_summary_respects_local_timezone(tmp_path: Path) -> None:
    """Verify midnight boundaries follow the provided local timezone, not UTC."""
    repo = SQLiteActivityRepository(tmp_path / "focus_guard.db")
    repo.initialize()

    cet = timezone(timedelta(hours=1))
    # 2026-12-03 23:30 UTC is 2026-12-04 00:30 CET -> belongs to Dec 4 in CET
    repo.log_activity(
        ActivityLogCreate(
            timestamp=datetime(2026, 12, 3, 23, 30, 0, tzinfo=UTC),
            process_name="Code.exe",
            window_title="late_night.py",
            duration_seconds=30,
        )
    )

    dec_3 = repo.get_daily_summary(date(2026, 12, 3), tz=cet)
    dec_4 = repo.get_daily_summary(date(2026, 12, 4), tz=cet)

    assert dec_3.total_tracked_seconds == 0
    assert dec_4.total_tracked_seconds == 30


def test_prune_old_logs_deletes_expired_rows(tmp_path: Path) -> None:
    """Verify prune_old_logs removes rows older than retention_days."""
    repo = SQLiteActivityRepository(tmp_path / "focus_guard.db")
    repo.initialize()

    now = datetime(2026, 12, 4, 12, 0, 0, tzinfo=UTC)
    repo.log_activity(
        ActivityLogCreate(
            timestamp=now - timedelta(days=40),
            process_name="chrome.exe",
            window_title="Old",
            duration_seconds=15,
        )
    )
    repo.log_activity(
        ActivityLogCreate(
            timestamp=now - timedelta(days=5),
            process_name="Code.exe",
            window_title="Recent",
            duration_seconds=15,
        )
    )

    deleted = repo.prune_old_logs(retention_days=30, now=now)

    assert deleted == 1
    remaining = repo.get_recent_activities(now - timedelta(days=60))
    assert len(remaining) == 1
    assert remaining[0].window_title == "Recent"
