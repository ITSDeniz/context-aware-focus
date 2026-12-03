"""Unit tests for CLI argument parsing and scheduler job registration."""

from pathlib import Path
from unittest.mock import MagicMock

from focus_guard.config import Settings
from focus_guard.main import build_scheduler, parse_args


def test_parse_args_modes() -> None:
    """Verify CLI flags parse correctly."""
    assert parse_args([]).once_guard is False
    assert parse_args([]).once_autopsy is False
    assert parse_args(["--once-guard"]).once_guard is True
    assert parse_args(["--once-autopsy"]).once_autopsy is True


def test_build_scheduler_registers_three_jobs(tmp_path: Path) -> None:
    """Verify APScheduler registers tracker, guard, and autopsy jobs."""
    settings = Settings(
        _env_file=None,
        db_path=tmp_path / "focus_guard.db",
        tracker_interval_seconds=15,
        guard_interval_minutes=5,
        autopsy_hour=22,
        autopsy_minute=0,
    )
    scheduler = build_scheduler(
        settings=settings,
        tracker=MagicMock(),
        guard_worker=MagicMock(),
        autopsy_worker=MagicMock(),
    )

    job_ids = {job.id for job in scheduler.get_jobs()}
    assert job_ids == {"window_tracker", "focus_guard", "daily_autopsy"}
