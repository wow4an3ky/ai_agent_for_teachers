"""Чистые правила сдачи: опоздание и выбор засчитываемой попытки."""

import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from app.database.models.enums import CountedAttemptPolicy


def as_utc(value: datetime) -> datetime:
    """Дата без часового пояса считается UTC (так возвращает SQLite в тестах)."""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def compute_lateness(
    submitted_at: datetime, deadline_utc: datetime | None, grace_minutes: int
) -> tuple[bool, int]:
    """(опоздала ли работа, на сколько минут позже дедлайна с учётом допуска)."""
    if deadline_utc is None:
        return False, 0
    effective = as_utc(deadline_utc) + timedelta(minutes=grace_minutes)
    submitted = as_utc(submitted_at)
    if submitted <= effective:
        return False, 0
    return True, math.ceil((submitted - effective).total_seconds() / 60)


@dataclass
class Attempt:
    attempt_no: int
    eligible: bool  # может ли попытка быть засчитанной
    is_late: bool


def choose_counted(attempts: list[Attempt], policy: CountedAttemptPolicy) -> int | None:
    """Номер засчитываемой попытки или None.

    last_on_time: последняя попытка до дедлайна, а если таких нет — последняя из опоздавших.
    BEST пока ведёт себя как last: оценок ещё нет (появятся на этапе LLM-проверки).
    """
    eligible = sorted((a for a in attempts if a.eligible), key=lambda a: a.attempt_no)
    if not eligible:
        return None
    if policy == CountedAttemptPolicy.FIRST:
        return eligible[0].attempt_no
    if policy == CountedAttemptPolicy.LAST_ON_TIME:
        on_time = [a for a in eligible if not a.is_late]
        return (on_time or eligible)[-1].attempt_no
    return eligible[-1].attempt_no
