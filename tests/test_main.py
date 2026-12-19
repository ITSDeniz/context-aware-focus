"""Unit tests for CLI argument parsing and runtime wiring."""

import threading
from pathlib import Path
from unittest.mock import MagicMock

from focus_guard.config import Settings
from focus_guard.main import build_runtime, parse_args, run_foreground_loop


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


def test_run_foreground_loop_runs_tray_on_main_thread_for_macos() -> None:
    """Verify macOS runs pystray on the main thread as required by Cocoa."""
    seen_threads: list[threading.Thread] = []
    tray = MagicMock()
    tray.run.side_effect = lambda: seen_threads.append(threading.current_thread())
    stop_event = threading.Event()

    run_foreground_loop(tray=tray, stop_event=stop_event, platform="darwin")

    assert seen_threads == [threading.main_thread()]


def test_run_foreground_loop_runs_tray_in_background_for_windows() -> None:
    """Verify Windows runs pystray on a background thread so Ctrl+C wakes main."""
    seen_threads: list[threading.Thread] = []
    stop_event = threading.Event()

    def fake_run() -> None:
        seen_threads.append(threading.current_thread())
        stop_event.set()

    tray = MagicMock()
    tray.run.side_effect = fake_run

    run_foreground_loop(tray=tray, stop_event=stop_event, platform="win32")

    assert len(seen_threads) == 1
    assert seen_threads[0] is not threading.main_thread()
