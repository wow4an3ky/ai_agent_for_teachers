"""Правила оценивания. Чистые функции без базы данных."""

import math
from dataclasses import dataclass

from app.sandbox.results import RunStatus


@dataclass
class ScoreResult:
    score: float | None  # None: автооценки нет (нужно действие преподавателя)
    ratio: float | None
    penalty_percent: float
    note: str


ZERO_STATUSES = {
    RunStatus.COLLECTION_ERROR.value: "код не импортируется или в нём ошибка",
    RunStatus.TIMEOUT.value: "превышено время выполнения",
    RunStatus.OOM_OR_KILLED.value: "превышен лимит памяти",
    RunStatus.OUTPUT_LIMIT.value: "превышен лимит вывода",
    RunStatus.NO_SOLUTION.value: "в сдаче нет Python-файлов",
}


def compute_auto_score(
    *, max_score: float, run_status: str | None, passed: int, failed: int, errors: int,
    is_late: bool, late_minutes: int, late_policy: str, penalty_per_day: float,
) -> ScoreResult:
    """Балл = доля пройденных тестов × максимальный балл, минус штраф за опоздание."""
    if run_status is None:
        return ScoreResult(None, None, 0.0, "тесты не запускались")
    if run_status == RunStatus.RUNNER_ERROR.value:
        return ScoreResult(None, None, 0.0, "ошибка песочницы: перезапустите проверку")
    if run_status == RunStatus.NO_TESTS.value:
        return ScoreResult(None, None, 0.0, "в файле тестов не найдено ни одной проверки")
    if run_status in ZERO_STATUSES:
        return ScoreResult(0.0, 0.0, 0.0, ZERO_STATUSES[run_status])

    total = passed + failed + errors
    if total == 0:
        return ScoreResult(None, None, 0.0, "нет результатов тестов")
    ratio = passed / total
    penalty = 0.0
    note = f"пройдено тестов: {passed} из {total}"
    if is_late and late_policy == "penalty":
        days = max(1, math.ceil(late_minutes / 1440))
        penalty = min(100.0, days * penalty_per_day)
        note += f"; штраф за опоздание {penalty:g}%"
    score = round(max_score * ratio * (1 - penalty / 100), 2)
    return ScoreResult(score, round(ratio, 4), penalty, note)


@dataclass
class GradeRow:
    id: int
    source: str  # auto | teacher
    score: float | None
    review_status: str  # needs_teacher_review | approved | rejected
    decision: str | None = None  # для teacher: approve | override | reject


@dataclass
class FinalGrade:
    score: float | None
    source: str | None
    review_status: str | None
    state: str  # none | auto | approved | overridden | rejected
    stale_auto: bool = False  # после решения преподавателя автооценка изменилась


def final_grade(rows: list[GradeRow]) -> FinalGrade:
    """Итог: последнее решение преподавателя всегда важнее автооценки.

    Если после него появилась новая автооценка с другим баллом, ставится stale_auto:
    преподаватель увидит, что результат тестов изменился, но балл сам не меняется.
    """
    if not rows:
        return FinalGrade(None, None, None, "none")
    teacher = [r for r in rows if r.source == "teacher"]
    auto = [r for r in rows if r.source != "teacher"]
    last_auto = max(auto, key=lambda r: r.id) if auto else None
    if teacher:
        last = max(teacher, key=lambda r: r.id)
        stale = bool(last_auto and last_auto.id > last.id and last_auto.score != last.score)
        if last.review_status == "rejected" or last.decision == "reject":
            return FinalGrade(None, "teacher", "rejected", "rejected", stale)
        state = "approved" if last.decision == "approve" else "overridden"
        return FinalGrade(last.score, "teacher", last.review_status, state, stale)
    state = "approved" if last_auto.review_status == "approved" else "auto"
    return FinalGrade(last_auto.score, "auto", last_auto.review_status, state)
