"""Domain models and SQLite schema definitions for activity logging."""

from datetime import UTC, date, datetime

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

CREATE TABLE IF NOT EXISTS focus_checks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    goal TEXT NOT NULL,
    is_distracted INTEGER NOT NULL,
    confidence REAL NOT NULL,
    reason TEXT NOT NULL,
    nudge_message TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_focus_checks_timestamp
ON focus_checks (timestamp);

CREATE TABLE IF NOT EXISTS app_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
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


class FocusCheckCreate(BaseModel):
    """Payload required to persist a Focus Guard LLM verdict."""

    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    goal: str = Field(min_length=1)
    is_distracted: bool
    confidence: float = Field(ge=0.0, le=1.0)
    reason: str = Field(min_length=1)
    nudge_message: str = Field(default="")


class FocusCheckRecord(FocusCheckCreate):
    """Persisted Focus Guard verdict record."""

    id: int


class AppUsageSummary(BaseModel):
    """Aggregated time spent in a single application."""

    process_name: str
    total_seconds: int = Field(ge=0)


class DailyActivitySummary(BaseModel):
    """Aggregated daily productivity metrics computed via SQL."""

    report_date: date
    total_tracked_seconds: int = Field(ge=0)
    app_breakdown: list[AppUsageSummary] = Field(default_factory=list)
    longest_focus_block_seconds: int = Field(default=0, ge=0)
    longest_focus_process: str | None = None
    context_switch_count: int = Field(default=0, ge=0)
