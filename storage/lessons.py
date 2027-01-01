"""Which lessons are on trial or retired, and so hidden."""
from collections.abc import Mapping
from typing import Any

NEW_LESSONS_AFTER = "2026-12-31"


def lesson_status(lesson: Mapping[str, Any]) -> str:
    """The saved status; without one, a new lesson is on trial and an older one trusted."""
    return lesson.get("status") or ("trial" if lesson["date"] > NEW_LESSONS_AFTER else "trusted")


def hidden_lesson(lesson: Mapping[str, Any]) -> bool:
    return bool(lesson.get("retired")) or lesson_status(lesson) == "trial"
