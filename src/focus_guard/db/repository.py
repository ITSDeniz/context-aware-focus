"""Repository abstraction and SQLite implementation for activity logs and app state."""

import sqlite3
from abc import ABC, abstractmethod
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from pathlib import Path

from focus_guard.db.models import (
    ACTIVITY_LOGS_SCHEMA_SQL,
    ActivityLog,
    ActivityLogCreate,
    AppUsageSummary,
    DailyActivitySummary,
    FocusCheckCreate,
    FocusCheckRecord,
)


class ActivityRepository(ABC):
    """Abstract storage interface for activity logs, focus checks, and runtime state."""

    @abstractmethod
    def initialize(self) -> None:
        """Create required database tables and indexes if they do not exist."""

    @abstractmethod
    def log_activity(self, entry: ActivityLogCreate) -> ActivityLog:
        """Persist a single activity snapshot and return the stored record."""

    @abstractmethod
    def get_recent_activities(self, since: datetime) -> list[ActivityLog]:
        """Return activity logs recorded at or after the given UTC timestamp."""

    @abstractmethod
    def get_daily_summary(
        self,
        target_date: date,
        tz: tzinfo | None = None,
    ) -> DailyActivitySummary:
        """Compute aggregated daily activity metrics for the given local date."""

    @abstractmethod
    def prune_old_logs(self, retention_days: int, now: datetime | None = None) -> int:
        """Delete activity logs older than `retention_days` and return deleted row count."""

    @abstractmethod
    def log_focus_check(self, check: FocusCheckCreate) -> FocusCheckRecord:
        """Persist a Focus Guard LLM verdict and return the stored record."""

    @abstractmethod
    def get_recent_focus_checks(self, limit: int = 20) -> list[FocusCheckRecord]:
        """Return the most recent Focus Guard verdicts, newest first."""

    @abstractmethod
    def get_state(self, key: str) -> str | None:
        """Fetch a persisted runtime configuration value by key."""

    @abstractmethod
    def set_state(self, key: str, value: str) -> None:
        """Persist or update a runtime configuration value by key."""


class SQLiteActivityRepository(ActivityRepository):
    """SQLite-backed implementation of ActivityRepository."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self._db_path, timeout=10.0)
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def initialize(self) -> None:
        """Ensure the database directory, WAL mode, tables, and indexes exist."""
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.executescript(ACTIVITY_LOGS_SCHEMA_SQL)

    def log_activity(self, entry: ActivityLogCreate) -> ActivityLog:
        """Insert an activity log entry into SQLite and return the created record."""
        utc_timestamp = entry.timestamp.astimezone(UTC).isoformat()
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO activity_logs (
                    timestamp, process_name, window_title, duration_seconds
                )
                VALUES (?, ?, ?, ?)
                """,
                (
                    utc_timestamp,
                    entry.process_name,
                    entry.window_title,
                    entry.duration_seconds,
                ),
            )
            row_id = cursor.lastrowid
            if row_id is None:
                raise RuntimeError("SQLite insert did not return a row ID.")

        return ActivityLog(
            id=row_id,
            timestamp=entry.timestamp.astimezone(UTC),
            process_name=entry.process_name,
            window_title=entry.window_title,
            duration_seconds=entry.duration_seconds,
        )

    def get_recent_activities(self, since: datetime) -> list[ActivityLog]:
        """Fetch activity logs at or after `since`, ordered oldest to newest."""
        since_utc = since.astimezone(UTC).isoformat()
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, timestamp, process_name, window_title, duration_seconds
                FROM activity_logs
                WHERE timestamp >= ?
                ORDER BY timestamp ASC, id ASC
                """,
                (since_utc,),
            ).fetchall()

        return [
            ActivityLog(
                id=int(row["id"]),
                timestamp=datetime.fromisoformat(row["timestamp"]).astimezone(UTC),
                process_name=str(row["process_name"]),
                window_title=str(row["window_title"]),
                duration_seconds=int(row["duration_seconds"]),
            )
            for row in rows
        ]

    def get_daily_summary(
        self,
        target_date: date,
        tz: tzinfo | None = None,
    ) -> DailyActivitySummary:
        """Aggregate per-app time, longest focus block, and context switches via SQL."""
        local_tz = tz or datetime.now().astimezone().tzinfo or UTC
        local_start = datetime.combine(target_date, time.min, tzinfo=local_tz)
        local_end = local_start + timedelta(days=1)
        start_iso = local_start.astimezone(UTC).isoformat()
        end_iso = local_end.astimezone(UTC).isoformat()

        with self._connect() as conn:
            app_rows = conn.execute(
                """
                SELECT process_name, SUM(duration_seconds) AS total_seconds
                FROM activity_logs
                WHERE timestamp >= ? AND timestamp < ?
                GROUP BY process_name
                ORDER BY total_seconds DESC, process_name ASC
                """,
                (start_iso, end_iso),
            ).fetchall()

            switch_row = conn.execute(
                """
                WITH ordered AS (
                    SELECT
                        process_name,
                        LAG(process_name) OVER (ORDER BY timestamp ASC, id ASC) AS prev_process
                    FROM activity_logs
                    WHERE timestamp >= ? AND timestamp < ?
                )
                SELECT COUNT(*) AS switch_count
                FROM ordered
                WHERE prev_process IS NOT NULL AND process_name != prev_process
                """,
                (start_iso, end_iso),
            ).fetchone()

            block_row = conn.execute(
                """
                WITH ordered AS (
                    SELECT
                        id,
                        timestamp,
                        process_name,
                        duration_seconds,
                        LAG(process_name) OVER (ORDER BY timestamp ASC, id ASC) AS prev_process
                    FROM activity_logs
                    WHERE timestamp >= ? AND timestamp < ?
                ),
                islands AS (
                    SELECT
                        timestamp,
                        id,
                        process_name,
                        duration_seconds,
                        SUM(
                            CASE
                                WHEN prev_process IS NULL OR process_name != prev_process THEN 1
                                ELSE 0
                            END
                        ) OVER (ORDER BY timestamp ASC, id ASC) AS block_id
                    FROM ordered
                ),
                blocks AS (
                    SELECT
                        process_name,
                        SUM(duration_seconds) AS block_seconds
                    FROM islands
                    GROUP BY block_id, process_name
                )
                SELECT process_name, block_seconds
                FROM blocks
                ORDER BY block_seconds DESC, process_name ASC
                LIMIT 1
                """,
                (start_iso, end_iso),
            ).fetchone()

        app_breakdown = [
            AppUsageSummary(
                process_name=str(row["process_name"]),
                total_seconds=int(row["total_seconds"]),
            )
            for row in app_rows
        ]
        total_tracked_seconds = sum(item.total_seconds for item in app_breakdown)
        context_switch_count = int(switch_row["switch_count"]) if switch_row else 0
        longest_seconds = int(block_row["block_seconds"]) if block_row else 0
        longest_process = str(block_row["process_name"]) if block_row else None

        return DailyActivitySummary(
            report_date=target_date,
            total_tracked_seconds=total_tracked_seconds,
            app_breakdown=app_breakdown,
            longest_focus_block_seconds=longest_seconds,
            longest_focus_process=longest_process,
            context_switch_count=context_switch_count,
        )

    def prune_old_logs(self, retention_days: int, now: datetime | None = None) -> int:
        """Delete activity logs older than `retention_days` and return deleted count."""
        reference = now.astimezone(UTC) if now is not None else datetime.now(UTC)
        cutoff_iso = (reference - timedelta(days=retention_days)).isoformat()
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM activity_logs WHERE timestamp < ?",
                (cutoff_iso,),
            )
            return int(cursor.rowcount)

    def log_focus_check(self, check: FocusCheckCreate) -> FocusCheckRecord:
        """Insert a Focus Guard verdict into SQLite and return the stored record."""
        utc_timestamp = check.timestamp.astimezone(UTC).isoformat()
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO focus_checks (
                    timestamp, goal, is_distracted, confidence, reason, nudge_message
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    utc_timestamp,
                    check.goal,
                    int(check.is_distracted),
                    check.confidence,
                    check.reason,
                    check.nudge_message,
                ),
            )
            row_id = cursor.lastrowid
            if row_id is None:
                raise RuntimeError("SQLite insert did not return a row ID.")

        return FocusCheckRecord(
            id=row_id,
            timestamp=check.timestamp.astimezone(UTC),
            goal=check.goal,
            is_distracted=check.is_distracted,
            confidence=check.confidence,
            reason=check.reason,
            nudge_message=check.nudge_message,
        )

    def get_recent_focus_checks(self, limit: int = 20) -> list[FocusCheckRecord]:
        """Return the most recent Focus Guard verdicts, ordered newest first."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, timestamp, goal, is_distracted, confidence, reason, nudge_message
                FROM focus_checks
                ORDER BY timestamp DESC, id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()

        return [
            FocusCheckRecord(
                id=int(row["id"]),
                timestamp=datetime.fromisoformat(row["timestamp"]).astimezone(UTC),
                goal=str(row["goal"]),
                is_distracted=bool(row["is_distracted"]),
                confidence=float(row["confidence"]),
                reason=str(row["reason"]),
                nudge_message=str(row["nudge_message"]),
            )
            for row in rows
        ]

    def get_state(self, key: str) -> str | None:
        """Fetch a persisted runtime configuration value by key."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT value FROM app_state WHERE key = ?",
                (key,),
            ).fetchone()
        return str(row["value"]) if row is not None else None

    def set_state(self, key: str, value: str) -> None:
        """Persist or update a runtime configuration value by key."""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO app_state (key, value)
                VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (key, value),
            )
