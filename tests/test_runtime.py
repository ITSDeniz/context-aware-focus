"""Unit tests for FocusGuardRuntime lifecycle and state management."""

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from focus_guard.config import Settings
from focus_guard.db.repository import SQLiteActivityRepository
from focus_guard.runtime import FocusGuardRuntime


def _build_runtime(tmp_path: Path) -> tuple[FocusGuardRuntime, MagicMock, MagicMock]:
    settings = Settings(
        _env_file=None,
        goal="Default .env goal",
        db_path=tmp_path / "focus_guard.db",
        tracker_interval_seconds=15,
        guard_interval_minutes=5,
        autopsy_hour=22,
        autopsy_minute=0,
    )
    repo = SQLiteActivityRepository(settings.db_path)
    tracker = MagicMock()
    guard = MagicMock()
    autopsy = MagicMock()
    runtime = FocusGuardRuntime(
        settings=settings,
        repository=repo,
        tracker=tracker,
        guard_worker=guard,
        autopsy_worker=autopsy,
    )
    return runtime, guard, autopsy


def test_runtime_goal_persistence_and_validation(tmp_path: Path) -> None:
    """Verify goal falls back to .env, persists updates, and rejects empty strings."""
    runtime, _, _ = _build_runtime(tmp_path)

    assert runtime.get_goal() == "Default .env goal"
    assert runtime.set_goal("  Build FastAPI backend  ") == "Build FastAPI backend"
    assert runtime.get_goal() == "Build FastAPI backend"
    assert runtime.repository.get_state("goal_updated_at") is not None

    assert runtime.reset_goal_to_default() == "Default .env goal"
    assert runtime.get_goal() == "Default .env goal"

    with pytest.raises(ValueError, match="cannot be empty"):
        runtime.set_goal("   ")


def test_runtime_notifies_pause_listeners(tmp_path: Path) -> None:
    """Verify registered pause listeners are called on pause and resume."""
    runtime, _, _ = _build_runtime(tmp_path)
    events: list[bool] = []
    runtime.add_pause_listener(events.append)

    runtime.pause()
    runtime.resume()

    assert events == [True, False]


def test_runtime_start_pause_resume_stop(tmp_path: Path) -> None:
    """Verify BackgroundScheduler lifecycle and pause/resume state persistence."""
    runtime, guard, autopsy = _build_runtime(tmp_path)

    runtime.start()
    try:
        status = runtime.get_status()
        assert status.is_running is True
        assert status.is_paused is False
        assert status.autopsy_time == "22:00"

        runtime.pause()
        assert runtime.get_status().is_paused is True
        assert runtime.repository.get_state("is_paused") == "true"

        runtime.resume()
        assert runtime.get_status().is_paused is False
        assert runtime.repository.get_state("is_paused") == "false"

        runtime.trigger_guard_now()
        runtime.trigger_autopsy_now()
        guard.run_once.assert_called_once()
        autopsy.run_once.assert_called_once()
    finally:
        runtime.stop()

    assert runtime.get_status().is_running is False
