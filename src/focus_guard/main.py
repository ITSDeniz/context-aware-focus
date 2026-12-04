"""CLI entry point and APScheduler orchestration for FocusGuard."""

import argparse
import logging
from collections.abc import Sequence

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from focus_guard.config import Settings, get_settings
from focus_guard.db.repository import SQLiteActivityRepository
from focus_guard.llm.ollama_client import OllamaClient
from focus_guard.tracker.windows import WindowTracker
from focus_guard.workers.autopsy_worker import DailyAutopsyWorker
from focus_guard.workers.guard_worker import FocusGuardWorker

logger = logging.getLogger(__name__)


def configure_logging(level: str) -> None:
    """Configure application-wide structured logging."""
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )


def build_scheduler(
    settings: Settings,
    tracker: WindowTracker,
    guard_worker: FocusGuardWorker,
    autopsy_worker: DailyAutopsyWorker,
) -> BlockingScheduler:
    """Create and configure the APScheduler instance with all background jobs."""
    scheduler = BlockingScheduler()
    scheduler.add_job(
        tracker.capture_once,
        trigger=IntervalTrigger(seconds=settings.tracker_interval_seconds),
        id="window_tracker",
        name="Active Window Tracker",
        max_instances=1,
    )
    scheduler.add_job(
        guard_worker.run_once,
        trigger=IntervalTrigger(minutes=settings.guard_interval_minutes),
        id="focus_guard",
        name="Focus Guard Worker",
        max_instances=1,
    )
    scheduler.add_job(
        autopsy_worker.run_once,
        trigger=CronTrigger(hour=settings.autopsy_hour, minute=settings.autopsy_minute),
        id="daily_autopsy",
        name="Daily Autopsy Worker",
        max_instances=1,
    )
    return scheduler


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
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """Initialize components and run FocusGuard in CLI or scheduler mode."""
    args = parse_args(argv)
    settings = get_settings()
    configure_logging(settings.log_level)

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

    if args.once_guard:
        guard_worker.run_once()
        return 0

    if args.once_autopsy:
        autopsy_worker.run_once()
        return 0

    scheduler = build_scheduler(settings, tracker, guard_worker, autopsy_worker)
    logger.info("Starting FocusGuard scheduler (goal=%r)...", settings.goal)
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        logger.info("Shutting down FocusGuard scheduler.")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
