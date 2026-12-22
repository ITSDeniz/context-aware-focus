"""Unit tests for deterministic goal keyword matching."""

from datetime import UTC, datetime

from focus_guard.db.models import ActivityLog
from focus_guard.llm.goal_matcher import extract_goal_keywords, match_goal


def _log(process_name: str, window_title: str, seconds: int) -> ActivityLog:
    return ActivityLog(
        id=1,
        timestamp=datetime(2026, 12, 19, 12, 0, 0, tzinfo=UTC),
        process_name=process_name,
        window_title=window_title,
        duration_seconds=seconds,
    )


def test_extract_goal_keywords_drops_filler_words() -> None:
    """Verify filler verbs and short tokens are removed from goals."""
    assert extract_goal_keywords("i wanna hang out in discord") == frozenset({"discord"})
    assert extract_goal_keywords("watching youtube while eating") == frozenset({"youtube"})
    assert extract_goal_keywords("i wanna focus on freecodecamp") == frozenset({"freecodecamp"})


def test_match_goal_does_not_false_match_generic_focus_word() -> None:
    """Verify 'focus' in a goal does not match a 'context-aware-focus' window title."""
    logs = [_log("Antigravity IDE.exe", "context-aware-focus - Antigravity IDE", 60)]
    match = match_goal("i wanna focus on freecodecamp", logs)
    assert match.ratio == 0.0


def test_match_goal_computes_ratio_and_ignores_dashboard() -> None:
    """Verify matched time ratio excludes neutral FocusGuard Dashboard time."""
    logs = [
        _log("Discord.exe", "Friends - Discord", 45),
        _log("WhatsApp.exe", "Chat", 15),
        _log("brave.exe", "FocusGuard Dashboard - Brave", 300),
    ]

    match = match_goal("hang out in discord", logs)

    assert match.total_seconds == 60
    assert match.matched_seconds == 45
    assert match.ratio == 0.75


def test_match_goal_without_keywords_returns_zero() -> None:
    """Verify goals with only filler words never produce a match."""
    match = match_goal("just want to work", [_log("Code.exe", "work.py", 30)])

    assert match.keywords == frozenset()
    assert match.ratio == 0.0
