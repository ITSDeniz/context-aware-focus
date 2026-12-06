"""Unit tests for CLI argument parsing and runtime wiring."""

from pathlib import Path

from focus_guard.config import Settings
from focus_guard.main import build_runtime, parse_args


def test_parse_args_modes() -> None:
    """Verify CLI flags parse correctly."""
    default = parse_args([])
    assert default.once_guard is False
    assert default.once_autopsy is False
    assert default.headless is False

    assert parse_args(["--once-guard"]).once_guard is True
    assert parse_args(["--once-autopsy"]).once_autopsy is True
    assert parse_args(["--headless"]).headless is True


def test_build_runtime_wires_components(tmp_path: Path) -> None:
    """Verify build_runtime initializes database and scheduler lifecycle cleanly."""
    settings = Settings(
        _env_file=None,
        db_path=tmp_path / "focus_guard.db",
        tracker_interval_seconds=15,
        guard_interval_minutes=5,
        autopsy_hour=22,
        autopsy_minute=0,
    )
    runtime = build_runtime(settings)
    runtime.start()
    try:
        assert runtime.get_status().is_running is True
    finally:
        runtime.stop()
