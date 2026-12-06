"""FastAPI application exposing FocusGuard runtime controls, metrics, and reports."""

from datetime import date, datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from focus_guard.db.models import DailyActivitySummary, FocusCheckRecord
from focus_guard.llm.ollama_client import DistractionVerdict
from focus_guard.runtime import FocusGuardRuntime, RuntimeStatus

STATIC_DIR = Path(__file__).resolve().parent / "static"


class GoalUpdateRequest(BaseModel):
    """Request body for updating the active focus goal."""

    goal: str = Field(min_length=1, max_length=500)


class GuardActionResponse(BaseModel):
    """Response returned after triggering an on-demand Focus Guard check."""

    executed: bool
    verdict: DistractionVerdict | None = None


class AutopsyActionResponse(BaseModel):
    """Response returned after triggering an on-demand Daily Autopsy report."""

    generated: bool
    report_path: str | None = None


class ReportMetadata(BaseModel):
    """Metadata for a generated Markdown autopsy report."""

    report_date: str
    filename: str


class ReportDetail(ReportMetadata):
    """Full Markdown contents of a generated Daily Autopsy report."""

    content: str


def create_app(runtime: FocusGuardRuntime) -> FastAPI:
    """Create and configure the local FocusGuard FastAPI application."""
    app = FastAPI(
        title="FocusGuard Local API",
        version="0.1.0",
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
    )
    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/", include_in_schema=False)
    def dashboard() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/status", response_model=RuntimeStatus)
    def get_status() -> RuntimeStatus:
        return runtime.get_status()

    @app.post("/api/goal", response_model=RuntimeStatus)
    def update_goal(payload: GoalUpdateRequest) -> RuntimeStatus:
        try:
            runtime.set_goal(payload.goal)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return runtime.get_status()

    @app.post("/api/tracking/pause", response_model=RuntimeStatus)
    def pause_tracking() -> RuntimeStatus:
        runtime.pause()
        return runtime.get_status()

    @app.post("/api/tracking/resume", response_model=RuntimeStatus)
    def resume_tracking() -> RuntimeStatus:
        runtime.resume()
        return runtime.get_status()

    @app.post("/api/actions/guard", response_model=GuardActionResponse)
    def run_guard_now() -> GuardActionResponse:
        verdict = runtime.trigger_guard_now()
        return GuardActionResponse(executed=verdict is not None, verdict=verdict)

    @app.post("/api/actions/autopsy", response_model=AutopsyActionResponse)
    def run_autopsy_now() -> AutopsyActionResponse:
        report_path = runtime.trigger_autopsy_now()
        return AutopsyActionResponse(
            generated=report_path is not None,
            report_path=str(report_path) if report_path is not None else None,
        )

    @app.get("/api/summary/today", response_model=DailyActivitySummary)
    def get_today_summary() -> DailyActivitySummary:
        today = datetime.now().astimezone().date()
        return runtime.repository.get_daily_summary(today)

    @app.get("/api/checks/recent", response_model=list[FocusCheckRecord])
    def get_recent_checks(
        limit: int = Query(default=20, ge=1, le=100),
    ) -> list[FocusCheckRecord]:
        return runtime.repository.get_recent_focus_checks(limit=limit)

    @app.get("/api/reports", response_model=list[ReportMetadata])
    def list_reports() -> list[ReportMetadata]:
        reports_dir = runtime.settings.reports_dir
        if not reports_dir.exists():
            return []

        files = sorted(reports_dir.glob("*.md"), key=lambda p: p.name, reverse=True)
        return [ReportMetadata(report_date=path.stem, filename=path.name) for path in files]

    @app.get("/api/reports/{report_date}", response_model=ReportDetail)
    def get_report(report_date: str) -> Any:
        try:
            parsed_date = date.fromisoformat(report_date)
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail="report_date must be in YYYY-MM-DD format.",
            ) from exc

        filename = f"{parsed_date.isoformat()}.md"
        report_path = runtime.settings.reports_dir / filename
        if not report_path.exists():
            raise HTTPException(status_code=404, detail="Report not found.")

        return ReportDetail(
            report_date=parsed_date.isoformat(),
            filename=filename,
            content=report_path.read_text(encoding="utf-8"),
        )

    return app
