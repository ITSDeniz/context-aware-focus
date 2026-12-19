"""Unit tests for the FocusGuardWorker and Windows toast notifications."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock

import httpx
import pytest

from focus_guard.config import Settings
from focus_guard.db.models import ActivityLogCreate
from focus_guard.db.repository import SQLiteActivityRepository
from focus_guard.llm.ollama_client import DistractionVerdict
from focus_guard.workers import guard_worker


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        goal="Implement FocusGuard worker",
        db_path=tmp_path / "focus_guard.db",
        lookback_minutes=15,
        ollama_guard_model="qwen2.5:3b",
    )


def test_guard_worker_skips_when_no_recent_activities(tmp_path: Path) -> None:
    """Verify no LLM call or notification occurs when no recent logs exist."""
    settings = _make_settings(tmp_path)
    repo = SQLiteActivityRepository(settings.db_path)
    repo.initialize()

    llm_client = MagicMock()
    notifier = MagicMock(return_value=True)
    worker = guard_worker.FocusGuardWorker(settings, repo, llm_client, notifier=notifier)

    result = worker.run_once(now=datetime(2026, 12, 1, 14, 0, 0, tzinfo=UTC))

    assert result is None
    llm_client.check_distraction.assert_not_called()
    notifier.assert_not_called()


def test_guard_worker_notifies_when_distracted(tmp_path: Path) -> None:
    """Verify toast notification is triggered when Ollama reports distraction."""
    settings = _make_settings(tmp_path)
    repo = SQLiteActivityRepository(settings.db_path)
    repo.initialize()
    now = datetime(2026, 12, 1, 14, 0, 0, tzinfo=UTC)
    repo.log_activity(
        ActivityLogCreate(
            timestamp=now,
            process_name="chrome.exe",
            window_title="Reddit",
            duration_seconds=15,
        )
    )

    llm_client = MagicMock()
    llm_client.check_distraction.return_value = DistractionVerdict(
        is_distracted=True,
        confidence=0.95,
        reason="Browsing Reddit",
        nudge_message="Close Reddit and get back to coding.",
    )
    notifier = MagicMock(return_value=True)
    worker = guard_worker.FocusGuardWorker(settings, repo, llm_client, notifier=notifier)

    verdict = worker.run_once(now=now)

    assert verdict is not None
    assert verdict.is_distracted is True
    notifier.assert_called_once_with(
        "FocusGuard Alert",
        "Close Reddit and get back to coding.",
    )


def test_guard_worker_does_not_notify_when_focused(tmp_path: Path) -> None:
    """Verify no toast notification is sent when the user is on track."""
    settings = _make_settings(tmp_path)
    repo = SQLiteActivityRepository(settings.db_path)
    repo.initialize()
    now = datetime(2026, 12, 1, 14, 0, 0, tzinfo=UTC)
    repo.log_activity(
        ActivityLogCreate(
            timestamp=now,
            process_name="Code.exe",
            window_title="guard_worker.py",
            duration_seconds=15,
        )
    )

    llm_client = MagicMock()
    llm_client.check_distraction.return_value = DistractionVerdict(
        is_distracted=False,
        confidence=0.98,
        reason="Editing Python source code.",
        nudge_message="",
    )
    notifier = MagicMock(return_value=True)
    worker = guard_worker.FocusGuardWorker(settings, repo, llm_client, notifier=notifier)

    verdict = worker.run_once(now=now)

    assert verdict is not None
    assert verdict.is_distracted is False
    notifier.assert_not_called()


def test_guard_worker_handles_ollama_http_error(tmp_path: Path) -> None:
    """Verify HTTP errors from Ollama are caught gracefully."""
    settings = _make_settings(tmp_path)
    repo = SQLiteActivityRepository(settings.db_path)
    repo.initialize()
    now = datetime(2026, 12, 1, 14, 0, 0, tzinfo=UTC)
    repo.log_activity(
        ActivityLogCreate(
            timestamp=now,
            process_name="Code.exe",
            window_title="notes.txt",
            duration_seconds=15,
        )
    )

    llm_client = MagicMock()
    llm_client.check_distraction.side_effect = httpx.ConnectError("Connection refused")
    notifier = MagicMock(return_value=True)
    worker = guard_worker.FocusGuardWorker(settings, repo, llm_client, notifier=notifier)

    assert worker.run_once(now=now) is None
    notifier.assert_not_called()


def test_send_toast_notification_uses_winotify(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify send_toast_notification invokes winotify Notification.show()."""
    mock_instance = MagicMock()
    mock_cls = MagicMock(return_value=mock_instance)
    monkeypatch.setattr(guard_worker, "_Notification", mock_cls)

    sent = guard_worker.send_toast_notification("FocusGuard Alert", "Stay focused!")

    assert sent is True
    mock_cls.assert_called_once_with(
        app_id="FocusGuard",
        title="FocusGuard Alert",
        msg="Stay focused!",
    )
    mock_instance.show.assert_called_once()


def test_guard_worker_uses_dynamic_goal_and_persists_check(tmp_path: Path) -> None:
    """Verify FocusGuardWorker reads persisted goal and stores each verdict."""
    settings = _make_settings(tmp_path)
    repo = SQLiteActivityRepository(settings.db_path)
    repo.initialize()
    repo.set_state("goal", "Dynamic goal from dashboard")

    now = datetime(2026, 12, 3, 14, 0, 0, tzinfo=UTC)
    repo.log_activity(
        ActivityLogCreate(
            timestamp=now,
            process_name="Code.exe",
            window_title="runtime.py",
            duration_seconds=15,
        )
    )

    llm_client = MagicMock()
    llm_client.check_distraction.return_value = DistractionVerdict(
        is_distracted=False,
        confidence=0.91,
        reason="Working on runtime controller.",
        nudge_message="",
    )
    notifier = MagicMock(return_value=True)
    worker = guard_worker.FocusGuardWorker(settings, repo, llm_client, notifier=notifier)

    worker.run_once(now=now)

    call_kwargs = llm_client.check_distraction.call_args.kwargs
    assert call_kwargs["goal"] == "Dynamic goal from dashboard"

    stored = repo.get_recent_focus_checks(limit=5)
    assert len(stored) == 1
    assert stored[0].goal == "Dynamic goal from dashboard"
    assert stored[0].is_distracted is False


def test_guard_worker_clamps_lookback_to_goal_updated_at(tmp_path: Path) -> None:
    """Verify activity logged before a goal change is excluded from the next check."""
    settings = _make_settings(tmp_path)
    repo = SQLiteActivityRepository(settings.db_path)
    repo.initialize()

    now = datetime(2026, 12, 18, 20, 10, 0, tzinfo=UTC)
    goal_changed_at = now - timedelta(minutes=2)
    repo.set_state("goal", "Plan weekend trip")
    repo.set_state("goal_updated_at", goal_changed_at.isoformat())

    repo.log_activity(
        ActivityLogCreate(
            timestamp=now - timedelta(minutes=10),
            process_name="Code.exe",
            window_title="old_task.py",
            duration_seconds=15,
        )
    )
    repo.log_activity(
        ActivityLogCreate(
            timestamp=now - timedelta(minutes=1),
            process_name="Discord.exe",
            window_title="General - Discord",
            duration_seconds=15,
        )
    )

    llm_client = MagicMock()
    llm_client.check_distraction.return_value = DistractionVerdict(
        is_distracted=False,
        confidence=0.95,
        reason="Using Discord as intended.",
        nudge_message="",
    )
    worker = guard_worker.FocusGuardWorker(settings, repo, llm_client, notifier=MagicMock())
    worker.run_once(now=now)

    passed_activities = llm_client.check_distraction.call_args.kwargs["activities"]
    assert [item.process_name for item in passed_activities] == ["Discord.exe"]


def test_guard_worker_skips_llm_when_activity_matches_goal(tmp_path: Path) -> None:
    """Verify a strong goal keyword match marks the user focused without calling Ollama."""
    settings = _make_settings(tmp_path)
    repo = SQLiteActivityRepository(settings.db_path)
    repo.initialize()
    repo.set_state("goal", "watching youtube while eating")

    now = datetime(2026, 12, 18, 21, 0, 0, tzinfo=UTC)
    repo.log_activity(
        ActivityLogCreate(
            timestamp=now,
            process_name="brave.exe",
            window_title="Cooking video - YouTube - Brave",
            duration_seconds=60,
        )
    )

    llm_client = MagicMock()
    notifier = MagicMock(return_value=True)
    worker = guard_worker.FocusGuardWorker(settings, repo, llm_client, notifier=notifier)

    verdict = worker.run_once(now=now)

    assert verdict is not None
    assert verdict.is_distracted is False
    assert "youtube" in verdict.reason
    llm_client.check_distraction.assert_not_called()
    notifier.assert_not_called()
    assert repo.get_recent_focus_checks(limit=1)[0].is_distracted is False
