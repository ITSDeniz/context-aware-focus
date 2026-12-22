"""Deterministic goal-to-activity keyword matching used before querying the LLM."""

import re
from dataclasses import dataclass

from focus_guard.db.models import ActivityLog

DASHBOARD_MARKER = "focusguard dashboard"

_STOPWORDS = frozenset(
    {
        "about",
        "and",
        "are",
        "bit",
        "complete",
        "doing",
        "eat",
        "eating",
        "find",
        "finding",
        "focus",
        "focused",
        "focusing",
        "for",
        "from",
        "get",
        "getting",
        "goal",
        "going",
        "hang",
        "have",
        "into",
        "just",
        "learn",
        "learning",
        "like",
        "make",
        "more",
        "need",
        "out",
        "project",
        "some",
        "spend",
        "stay",
        "staying",
        "study",
        "studying",
        "task",
        "tasks",
        "that",
        "the",
        "this",
        "time",
        "today",
        "trying",
        "try",
        "use",
        "using",
        "wanna",
        "want",
        "watch",
        "watching",
        "while",
        "will",
        "with",
        "work",
        "working",
        "write",
        "writing",
    }
)


@dataclass(frozen=True, slots=True)
class GoalMatch:
    """Share of tracked time whose process or window title mentions a goal keyword."""

    keywords: frozenset[str]
    matched_seconds: int
    total_seconds: int

    @property
    def ratio(self) -> float:
        """Return the matched fraction of tracked time (0.0 when nothing was tracked)."""
        if self.total_seconds == 0:
            return 0.0
        return self.matched_seconds / self.total_seconds


def is_dashboard_entry(entry: ActivityLog) -> bool:
    """Return True when the entry is the FocusGuard Dashboard itself (neutral time)."""
    return DASHBOARD_MARKER in entry.window_title.lower()


def extract_goal_keywords(goal: str) -> frozenset[str]:
    """Extract meaningful lowercase keywords (3+ chars, no filler words) from a goal."""
    tokens = re.findall(r"[a-z0-9]+", goal.lower())
    return frozenset(token for token in tokens if len(token) >= 3 and token not in _STOPWORDS)


def match_goal(goal: str, activities: list[ActivityLog]) -> GoalMatch:
    """Measure how much non-dashboard tracked time mentions any goal keyword."""
    keywords = extract_goal_keywords(goal)
    matched = 0
    total = 0
    for entry in activities:
        if is_dashboard_entry(entry):
            continue
        total += entry.duration_seconds
        haystack = f"{entry.process_name} {entry.window_title}".lower()
        if keywords and any(keyword in haystack for keyword in keywords):
            matched += entry.duration_seconds
    return GoalMatch(keywords=keywords, matched_seconds=matched, total_seconds=total)
