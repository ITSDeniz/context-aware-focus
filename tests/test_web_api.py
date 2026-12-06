"""Unit tests for the local FastAPI backend."""

from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from focus_guard.config import Settings
from focus_guard.db.models import ActivityLogCreate, FocusCheckCreate
from focus_guard.db.repository import SQLiteActivityRepository
from focus_guard.llm.ollama_client import DistractionVerdict
from focus_guard.runtime import FocusGuardRuntime
from focus_guard.web.api import create_app


def _make_client(
    tmp_path: Path,
) -> tuple[TestClient, SQLiteActivityRepository, MagicMock, MagicMock]:
    settings = Settings(
        _env_file=None,
        goal="Initial goal",
        db_path=tmp_path / "focus_guard.db",
        reports_dir=tmp_path / "reports",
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
    return TestClient(create_app(runtime)), repo, guard, autopsy


def test_status_goal_and_pause_resume(tmp_path: Path) -> None:
    """Verify runtime status, goal updates, and pause/resume endpoints."""
    client, _, _, _ = _make_client(tmp_path)

    resp = client.get("/api/status")
    assert resp.status_code == 200
    assert resp.json()["goal"] == "Initial goal"
    assert resp.json()["is_paused"] is False

    resp = client.post("/api/goal", json={"goal": "Build Phase 7 API"})
    assert resp.status_code == 200
    assert resp.json()["goal"] == "Build Phase 7 API"

    resp = client.post("/api/goal", json={"goal": "   "})
    assert resp.status_code == 400

    assert client.post("/api/tracking/pause").json()["is_paused"] is True
    assert client.post("/api/tracking/resume").json()["is_paused"] is False


def test_actions_summary_and_checks(tmp_path: Path) -> None:
    """Verify on-demand actions, today's summary, and recent focus checks."""
    client, repo, guard, autopsy = _make_client(tmp_path)

    now = datetime.now().astimezone()
    repo.log_activity(
        ActivityLogCreate(
            timestamp=now.astimezone(UTC),
            process_name="Code.exe",
            window_title="api.py",
            duration_seconds=30,
        )
    )
    repo.log_focus_check(
        FocusCheckCreate(
            timestamp=now.astimezone(UTC),
            goal="Build Phase 7 API",
            is_distracted=False,
            confidence=0.95,
            reason="Writing FastAPI endpoints.",
            nudge_message="",
        )
    )

    guard.run_once.return_value = DistractionVerdict(
        is_distracted=False,
        confidence=0.95,
        reason="Focused.",
        nudge_message="",
    )
    autopsy.run_once.return_value = tmp_path / "reports" / "2026-12-05.md"

    guard_resp = client.post("/api/actions/guard")
    assert guard_resp.status_code == 200
    assert guard_resp.json()["executed"] is True

    autopsy_resp = client.post("/api/actions/autopsy")
    assert autopsy_resp.status_code == 200
    assert autopsy_resp.json()["generated"] is True

    summary_resp = client.get("/api/summary/today")
    assert summary_resp.status_code == 200
    assert summary_resp.json()["total_tracked_seconds"] == 30

    checks_resp = client.get("/api/checks/recent?limit=5")
    assert checks_resp.status_code == 200
    assert len(checks_resp.json()) == 1


def test_reports_listing_and_detail(tmp_path: Path) -> None:
    """Verify report listing, valid retrieval, 404, and date validation."""
    client, _, _, _ = _make_client(tmp_path)
    reports_dir = tmp_path / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)
    (reports_dir / "2026-12-05.md").write_text("# Report\nAll good.", encoding="utf-8")

    list_resp = client.get("/api/reports")
    assert list_resp.status_code == 200
    assert list_resp.json() == [{"report_date": "2026-12-05", "filename": "2026-12-05.md"}]

    detail_resp = client.get("/api/reports/2026-12-05")
    assert detail_resp.status_code == 200
    assert "All good." in detail_resp.json()["content"]

    assert client.get("/api/reports/2026-12-04").status_code == 404
    assert client.get("/api/reports/not-a-date").status_code == 400


def test_dashboard_and_static_assets_served(tmp_path: Path) -> None:
    """Verify root dashboard HTML and static CSS/JS assets are served."""
    client, _, _, _ = _make_client(tmp_path)

    home_resp = client.get("/")
    assert home_resp.status_code == 200
    assert "FocusGuard Dashboard" in home_resp.text

    css_resp = client.get("/static/styles.css")
    assert css_resp.status_code == 200

    js_resp = client.get("/static/app.js")
    assert js_resp.status_code == 200
