"""CLI entry point, local web server, and system tray orchestration for FocusGuard."""

import argparse
import logging
import signal
import sys
import threading
from collections.abc import Sequence

import uvicorn

from focus_guard.config import Settings, get_settings
from focus_guard.db.repository import SQLiteActivityRepository
from focus_guard.llm.ollama_client import OllamaClient
from focus_guard.runtime import FocusGuardRuntime
from focus_guard.tracker import WindowTracker, create_window_backend
from focus_guard.tracker.macos import prevent_app_nap
from focus_guard.tray.app import FocusGuardTray
from focus_guard.web.api import create_app
from focus_guard.workers.autopsy_worker import DailyAutopsyWorker
from focus_guard.workers.guard_worker import FocusGuardWorker

logger = logging.getLogger(__name__)


def configure_logging(level: str) -> None:
    """Configure application-wide structured logging."""
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )


def build_runtime(settings: Settings) -> FocusGuardRuntime:
    """Wire repository, LLM client, tracker, and workers into FocusGuardRuntime."""
    repository = SQLiteActivityRepository(settings.db_path)
    repository.initialize()

    pruned = repository.prune_old_logs(settings.retention_days)
    if pruned > 0:
        logger.info(
            "Pruned %d activity log(s) older than %d days.", pruned, settings.retention_days
        )

    llm_client = OllamaClient(
        base_url=settings.ollama_base_url,
        timeout_seconds=settings.ollama_timeout_seconds,
    )
    tracker = WindowTracker(
        repository=repository,
        interval_seconds=settings.tracker_interval_seconds,
        idle_threshold_seconds=settings.idle_threshold_seconds,
        ignored_processes=settings.ignored_processes,
        backend=create_window_backend(),
    )
    guard_worker = FocusGuardWorker(
        settings=settings,
        repository=repository,
        llm_client=llm_client,
    )
    autopsy_worker = DailyAutopsyWorker(
        settings=settings,
        repository=repository,
        llm_client=llm_client,
    )
    return FocusGuardRuntime(
        settings=settings,
        repository=repository,
        tracker=tracker,
        guard_worker=guard_worker,
        autopsy_worker=autopsy_worker,
    )


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        prog="focus-guard",
        description="Local-first, privacy-preserving productivity monitor.",
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--once-guard",
        action="store_true",
        help="Run a single Focus Guard check and exit.",
    )
    group.add_argument(
        "--once-autopsy",
        action="store_true",
        help="Generate today's Daily Autopsy report and exit.",
    )
    group.add_argument(
        "--headless",
        action="store_true",
        help="Run scheduler and web dashboard without the Windows system tray icon.",
    )
    return parser.parse_args(argv)


def _start_web_server(runtime: FocusGuardRuntime) -> tuple[uvicorn.Server, threading.Thread]:
    """Start the local FastAPI dashboard server in a daemon thread."""
    app = create_app(runtime)
    config = uvicorn.Config(
        app,
        host=runtime.settings.web_host,
        port=runtime.settings.web_port,
        log_level="warning",
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    return server, thread


def run_foreground_loop(
    tray: FocusGuardTray | None,
    stop_event: threading.Event,
    platform: str | None = None,
) -> None:
    """Run the tray/headless loop using the threading model required by the host OS.

    On macOS (Cocoa/AppKit), the Menu Bar icon must run on the main thread.
    On Windows, running the Win32 tray loop in a daemon thread lets Ctrl+C
    wake the main thread cleanly.
    """
    if tray is None:
        while not stop_event.is_set():
            stop_event.wait(timeout=0.5)
        return

    target = platform if platform is not None else sys.platform
    if target == "darwin":
        prev_sigint = signal.getsignal(signal.SIGINT)
        prev_sigterm = signal.getsignal(signal.SIGTERM)

        def _handle_signal(_signum: int, _frame: object) -> None:
            logger.info("Received termination signal; stopping FocusGuard.")
            tray.quit()

        signal.signal(signal.SIGINT, _handle_signal)
        signal.signal(signal.SIGTERM, _handle_signal)
        try:
            tray.run()
        finally:
            signal.signal(signal.SIGINT, prev_sigint)
            signal.signal(signal.SIGTERM, prev_sigterm)
        return

    def _run_tray_thread() -> None:
        try:
            tray.run()
        except Exception:
            logger.exception("System tray failed; initiating shutdown.")
            stop_event.set()

    threading.Thread(target=_run_tray_thread, daemon=True).start()
    while not stop_event.is_set():
        stop_event.wait(timeout=0.5)


def main(argv: Sequence[str] | None = None) -> int:
    """Initialize components and run FocusGuard in CLI, headless, or tray mode."""
    args = parse_args(argv)
    settings = get_settings()
    configure_logging(settings.log_level)
    runtime = build_runtime(settings)

    if args.once_guard:
        runtime.trigger_guard_now()
        return 0

    if args.once_autopsy:
        runtime.trigger_autopsy_now()
        return 0

    runtime.reset_goal_to_default()
    runtime.start()
    server, _ = _start_web_server(runtime)
    dashboard_url = f"http://{settings.web_host}:{settings.web_port}"
    logger.info("Dashboard available at %s", dashboard_url)

    stop_event = threading.Event()
    tray: FocusGuardTray | None = None

    def shutdown() -> None:
        stop_event.set()
        server.should_exit = True
        runtime.stop()

    try:
        with prevent_app_nap():
            if not args.headless:
                tray = FocusGuardTray(
                    runtime=runtime,
                    dashboard_url=dashboard_url,
                    on_quit=shutdown,
                )
            run_foreground_loop(tray=tray, stop_event=stop_event)
    except (KeyboardInterrupt, SystemExit):
        logger.info("Shutting down FocusGuard.")
    finally:
        if tray is not None:
            tray.quit()
        shutdown()

    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
