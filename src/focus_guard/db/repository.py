"""Repository abstraction and SQLite implementation for activity logs."""

import sqlite3
from abc import ABC, abstractmethod
from datetime import UTC, datetime
from pathlib import Path

from focus_guard.db.models import ACTIVITY_LOGS_SCHEMA_SQL, ActivityLog, ActivityLogCreate


class ActivityRepository(ABC):
    """Abstract storage interface for active window activity logs."""

    @abstractmethod
    def initialize(self) -> None:
        """Create required database tables and indexes if they do not exist."""

    @abstractmethod
    def log_activity(self, entry: ActivityLogCreate) -> ActivityLog:
        """Persist a single activity snapshot and return the stored record."""

    @abstractmethod
    def get_recent_activities(self, since: datetime) -> list[ActivityLog]:
        """Return activity logs recorded at or after the given UTC timestamp."""


class SQLiteActivityRepository(ActivityRepository):
    """SQLite-backed implementation of ActivityRepository."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self._db_path)
        connection.row_factory = sqlite3.Row
        return connection

    def initialize(self) -> None:
        """Ensure the database directory, tables, and indexes exist."""
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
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
