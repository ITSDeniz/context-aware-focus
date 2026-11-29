"""Domain models and SQLite schema definitions for activity logging."""

from datetime import UTC, datetime

from pydantic import BaseModel, Field

ACTIVITY_LOGS_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS activity_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    process_name TEXT NOT NULL,
    window_title TEXT NOT NULL,
    duration_seconds INTEGER NOT NULL DEFAULT 15
);

CREATE INDEX IF NOT EXISTS idx_activity_logs_timestamp
ON activity_logs (timestamp);
"""


class ActivityLogCreate(BaseModel):
    """Payload required to record a new active window snapshot."""

    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    process_name: str = Field(min_length=1)
    window_title: str = Field(default="")
    duration_seconds: int = Field(default=15, ge=1)


class ActivityLog(ActivityLogCreate):
    """Persisted activity log record including its database identifier."""

    id: int
